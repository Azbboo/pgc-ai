"""Read-only MeoZ Live Enrichment domain service with strict `as_of` causality and positive-only Redis caching."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.connectors import meoz_live_enrichment as connector
from app.domains.market import live_enrichment_schemas as sc
from app.domains.market import sessions
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.live_enrichment")
_CN_TZ = ZoneInfo("Asia/Shanghai")

_EXCHANGE_PREFIXES = {"SH": ("60", "68", "90"), "SZ": ("00", "30"), "BJ": ("43", "83", "87", "92")}
_SYM_WITH_EXCH_RE = re.compile(r"^(?:(SH|SZ|BJ)([0-9]{6})|([0-9]{6})\.(SH|SZ|BJ))$")
_BARE_CODE_RE = re.compile(r"^[0-9]{6}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MIN_DATE, _MAX_DATE = date(1990, 1, 1), date(2099, 12, 31)

_TTL_QA, _TTL_HOLDERS, _TTL_EX_RIGHTS, _TTL_THEME_HOT = 600.0, 6 * 3600.0, 6 * 3600.0, 90.0
_STATE_KW = ("中央汇金", "证金", "社保基金", "全国社保", "基本养老", "梧桐树", "国有资本", "国资委")
_INST_KW = (
    "基金", "证券", "保险", "人寿", "养老", "香港中央结算", "陆股通", "QFII", "信托", "私募",
    "资管", "资产管理", "投资管理", "投资中心", "银行", "财务公司", "有限公司", "合伙企业",
)


def validate_ashare_symbol(raw_symbol: str) -> str:
    """Validate A-share symbol and exchange-prefix consistency; raise HTTP 422 on mismatch."""
    clean = str(raw_symbol or "").strip().upper()
    m = _SYM_WITH_EXCH_RE.fullmatch(clean)
    if m:
        exch, code6 = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        if code6.startswith(_EXCHANGE_PREFIXES[exch]):
            return f"{code6}.{exch}"
        raise HTTPException(status_code=422, detail="股票代码与交易所后缀不匹配")
    if _BARE_CODE_RE.fullmatch(clean):
        for exch, prefixes in _EXCHANGE_PREFIXES.items():
            if clean.startswith(prefixes):
                return f"{clean}.{exch}"
    raise HTTPException(status_code=422, detail="股票代码格式无效，请输入标准 A 股代码")


def parse_as_of_date(raw: str | None) -> date | None:
    """Strictly parse optional `as_of` ISO date within [1990-01-01, 2099-12-31]."""
    if raw is None or not str(raw).strip():
        return None
    txt = str(raw).strip()
    if not _ISO_DATE_RE.fullmatch(txt):
        raise HTTPException(status_code=422, detail="截止日期格式无效，请使用 YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(txt)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="截止日期不存在") from exc
    if parsed < _MIN_DATE or parsed > _MAX_DATE:
        raise HTTPException(status_code=422, detail="截止日期超出有效范围（1990-01-01 至 2099-12-31）")
    return parsed


def _parse_optional_date(raw: Any) -> date | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    iso = txt[:10] if (len(txt) >= 10 and txt[4] == "-" and txt[7] == "-") else ""
    if not iso:
        digits = "".join(ch for ch in txt if ch.isdigit())
        iso = f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) >= 8 else ""
    if not _ISO_DATE_RE.fullmatch(iso):
        return None
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return None
    return d if (_MIN_DATE <= d <= _MAX_DATE) else None


def _parse_cn_timestamp(raw: Any) -> datetime | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    norm = txt.replace(" ", "T", 1) if (" " in txt and "T" not in txt) else txt
    if norm.endswith(("Z", "z")):
        norm = norm[:-1] + "+00:00"
    if _ISO_DATE_RE.fullmatch(norm):
        d = _parse_optional_date(norm)
        return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=_CN_TZ) if d else None
    try:
        dt = datetime.fromisoformat(norm)
    except ValueError:
        return None
    dt = dt.replace(tzinfo=_CN_TZ) if dt.tzinfo is None else dt.astimezone(_CN_TZ)
    return dt if (_MIN_DATE <= dt.date() <= _MAX_DATE) else None


def _classify_holder_tag(name: str, holder_type: str | None) -> sc.HolderTag:
    hay = f"{name} {holder_type or ''}"
    if any(kw in hay for kw in _STATE_KW):
        return "state"
    if any(kw in hay for kw in _INST_KW):
        return "institution"
    if holder_type and any(kw in holder_type for kw in ("个人", "自然人")):
        return "individual"
    s = name.strip()
    return "individual" if (2 <= len(s) <= 4 and all("\u4e00" <= ch <= "\u9fff" for ch in s)) else "other"


def _safe_cache_get(rt: RedisRuntime, key: str) -> Any | None:
    try:
        return rt.get_json(key)
    except Exception as exc:
        logger.debug("Redis get failed for %s (%s); degrading cleanly.", key, type(exc).__name__)
        return None


def _safe_cache_set(rt: RedisRuntime, key: str, payload: Any, ttl_seconds: float) -> bool:
    try:
        return bool(rt.set_json(key, payload, ttl_seconds=ttl_seconds))
    except Exception as exc:
        logger.debug("Redis set failed for %s (%s); continuing uncached.", key, type(exc).__name__)
        return False


def _filter_qa_section(raw: dict[str, Any], *, limit: int, as_of_date: date | None, is_historical: bool) -> sc.InteractiveQaSection:
    if raw.get("status") != "ok":
        return sc.InteractiveQaSection(status="unavailable", items=[], note=raw.get("note") or "互动易数据暂不可用")
    source_items = raw.get("raw_items") if isinstance(raw.get("raw_items"), list) else (raw.get("items") or [])
    cutoff = datetime(as_of_date.year, as_of_date.month, as_of_date.day, 23, 59, 59, tzinfo=_CN_TZ) if (is_historical and as_of_date) else None

    kept: list[sc.InteractiveQaItem] = []
    for item in source_items:
        if not isinstance(item, dict):
            continue
        if cutoff is not None and as_of_date is not None:
            ev_raw, a_raw, q_raw, pub_raw = item.get("event_date"), item.get("answer_time"), item.get("question_time"), item.get("published_at")
            ev_day = _parse_optional_date(ev_raw) if ev_raw else None
            a_dt = _parse_cn_timestamp(a_raw) if a_raw else None
            q_dt = _parse_cn_timestamp(q_raw) if q_raw else None
            if (ev_raw and ev_day is None) or (ev_day is not None and ev_day > as_of_date):
                continue
            if (a_raw and a_dt is None) or (q_raw and q_dt is None):
                continue
            if (a_dt is not None and a_dt > cutoff) or (q_dt is not None and q_dt > cutoff):
                continue
            primary = a_dt or q_dt or (_parse_cn_timestamp(pub_raw) if pub_raw else None)
            if primary is None or primary > cutoff:
                continue
        kept.append(
            sc.InteractiveQaItem(
                qa_id=str(item.get("qa_id") or ""),
                question=str(item.get("question") or ""),
                answer=str(item.get("answer") or ""),
                question_time=item.get("question_time"),
                answer_time=item.get("answer_time"),
                event_date=item.get("event_date"),
                published_at=item.get("published_at"),
            )
        )
        if len(kept) >= limit:
            break
    note = None if kept else ("该日期前暂无公开互动易问答" if is_historical else "近期暂无董秘互动易问答")
    return sc.InteractiveQaSection(status="ok" if kept else "empty", items=kept, note=note)


def _build_holders_section(raw: dict[str, Any], *, as_of_date: date | None, is_historical: bool) -> sc.Top10HoldersSection:
    if raw.get("status") != "ok":
        return sc.Top10HoldersSection(status="unavailable", items=[], note=raw.get("note") or "十大流通股东数据暂不可用")
    rows = raw.get("rows")
    if not isinstance(rows, list):
        return sc.Top10HoldersSection(status="unavailable", items=[], note="十大流通股东数据结构异常")

    eligible: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rep_d, ann_d = _parse_optional_date(row.get("report_date")), _parse_optional_date(row.get("announce_date"))
        if is_historical and as_of_date is not None:
            if ann_d is None or ann_d > as_of_date or (rep_d is not None and rep_d > as_of_date):
                continue
        eligible.append({**row, "_rep": rep_d, "_ann": ann_d})

    if not eligible:
        if is_historical:
            return sc.Top10HoldersSection(status="historical_unavailable", items=[], note="该历史日期暂无已披露的十大流通股东快照")
        return sc.Top10HoldersSection(status="empty", items=[], note="暂无十大流通股东数据")

    by_period: dict[str, list[dict[str, Any]]] = {}
    for row in eligible:
        by_period.setdefault(row["_rep"].isoformat() if row["_rep"] else "unknown", []).append(row)
    dated = sorted((k for k in by_period if k != "unknown"), reverse=True)
    target = dated[0] if dated else "unknown"
    prev_period = dated[1] if len(dated) > 1 else None
    prev_map = {
        str(r.get("holder_name") or ""): float(r["hold_shares"])
        for r in (by_period.get(prev_period, []) if prev_period else [])
        if r.get("hold_shares") is not None
    }

    latest_rows = sorted(by_period[target], key=lambda r: int(r.get("rank") or 99))[:10]
    ann_dates = [r["_ann"].isoformat() for r in latest_rows if r.get("_ann") is not None]
    items: list[sc.Top10FloatHolderItem] = []
    ratio_sum, has_ratio = 0.0, False
    for idx, row in enumerate(latest_rows, start=1):
        name = str(row.get("holder_name") or "").strip()
        shares, chg_shares, chg_label = row.get("hold_shares"), row.get("change_shares"), row.get("change_label")
        if chg_label is None and prev_period is not None and shares is not None:
            if name not in prev_map:
                chg_label, chg_shares = "新进", round(float(shares), 2)
            else:
                delta = round(float(shares) - prev_map[name], 2)
                chg_shares, chg_label = delta, ("增持" if delta > 0 else ("减持" if delta < 0 else "不变"))
        ratio = row.get("hold_ratio_pct")
        if isinstance(ratio, (int, float)):
            ratio_sum, has_ratio = ratio_sum + float(ratio), True
        items.append(
            sc.Top10FloatHolderItem(
                rank=int(row.get("rank") or idx), holder_name=name, holder_type=row.get("holder_type"),
                nature=row.get("nature"), hold_shares=shares, hold_ratio_pct=ratio,
                change_shares=chg_shares, change_label=chg_label, tag=_classify_holder_tag(name, row.get("holder_type")),
            )
        )
    return sc.Top10HoldersSection(
        status="ok",
        report_date=None if target == "unknown" else target,
        announce_date=max(ann_dates) if ann_dates else None,
        total_ratio_pct=round(ratio_sum, 2) if has_ratio else None,
        items=items,
    )


def _filter_ex_rights_section(
    raw: dict[str, Any], *, limit: int, ref_day: date, as_of_date: date | None, is_historical: bool
) -> sc.StockExRightsSection:
    if raw.get("status") != "ok":
        return sc.StockExRightsSection(status="unavailable", items=[], note=raw.get("note") or "除权除息数据暂不可用")
    source_items = raw.get("raw_items") if isinstance(raw.get("raw_items"), list) else (raw.get("items") or [])
    kept: list[sc.StockExRightsItem] = []
    for row in source_items:
        if not isinstance(row, dict):
            continue
        ex_d, ann_d = _parse_optional_date(row.get("ex_date")), _parse_optional_date(row.get("ann_date"))
        if ex_d is None:
            continue
        if is_historical and as_of_date is not None and not (ex_d <= as_of_date or (ann_d is not None and ann_d <= as_of_date)):
            continue
        delta = (ex_d - ref_day).days
        phase: sc.ExRightsPhase = "upcoming" if delta > 0 else ("today" if delta == 0 else "past")
        kept.append(
            sc.StockExRightsItem(
                ex_date=ex_d.isoformat(), ann_date=ann_d.isoformat() if ann_d else None,
                cash_div_per_10=float(row.get("cash_div_per_10") or 0.0), bonus_per_10=float(row.get("bonus_per_10") or 0.0),
                transfer_per_10=float(row.get("transfer_per_10") or 0.0), rights_per_10=float(row.get("rights_per_10") or 0.0),
                rights_price=row.get("rights_price"), dr=row.get("dr"),
                plan_summary=str(row.get("plan_summary") or "除权除息"), days_from_ref=delta, phase=phase,
            )
        )
        if len(kept) >= limit:
            break
    return sc.StockExRightsSection(status="ok" if kept else "empty", items=kept, note=None if kept else "近期暂无除权除息记录")


def get_stock_live_enrichment(
    symbol: str, *, as_of: str | None = None, qa_limit: int = 15, ex_limit: int = 10, settings: Settings | None = None
) -> sc.StockLiveEnrichmentResponse:
    """Aggregate read-only Top-10 holders, Interactive Q&A, and Ex-Rights with positive-only Redis caching."""
    cfg = settings or get_settings()
    sym, as_of_date = validate_ashare_symbol(symbol), parse_as_of_date(as_of)
    today_cn = sessions.now_cn().date()
    is_historical = as_of_date is not None and as_of_date < today_cn
    ref_day = as_of_date if (is_historical and as_of_date is not None) else today_cn
    scope = f"hist:{as_of_date.isoformat()}" if (is_historical and as_of_date is not None) else "live"
    rt = get_redis_runtime(cfg)

    def _cached(key: str, list_field: str, ttl: float, loader: Any) -> dict[str, Any]:
        hit = _safe_cache_get(rt, key)
        if isinstance(hit, dict) and hit.get("status") == "ok" and isinstance(hit.get(list_field), list):
            return hit
        fresh = loader()
        if isinstance(fresh, dict) and fresh.get("status") == "ok" and isinstance(fresh.get(list_field), list):
            _safe_cache_set(rt, key, fresh, ttl_seconds=ttl)
        return fresh if isinstance(fresh, dict) else {"status": "unavailable"}

    hist_iso = as_of_date.isoformat() if (is_historical and as_of_date) else None
    qa_raw = _cached(
        f"pgc:meoz:enrich:qa:v1:{sym}:{scope}", "items", _TTL_QA,
        lambda: connector.fetch_interactive_qa(sym, limit=max(qa_limit, 15), enddate=hist_iso, settings=cfg),
    )
    holders_raw = _cached(
        f"pgc:meoz:enrich:top10:v1:{sym}:{scope}", "rows", _TTL_HOLDERS,
        lambda: connector.fetch_top10_float_holders(sym, as_of=hist_iso, settings=cfg),
    )
    ex_raw = _cached(
        f"pgc:meoz:enrich:exr:v1:{sym}:{scope}", "items", _TTL_EX_RIGHTS,
        lambda: connector.fetch_stock_ex_rights(sym, limit=max(ex_limit, 10), enddate=hist_iso, settings=cfg),
    )
    qa_sec = _filter_qa_section(qa_raw, limit=qa_limit, as_of_date=as_of_date, is_historical=is_historical)
    holders_sec = _build_holders_section(holders_raw, as_of_date=as_of_date, is_historical=is_historical)
    ex_sec = _filter_ex_rights_section(ex_raw, limit=ex_limit, ref_day=ref_day, as_of_date=as_of_date, is_historical=is_historical)
    return sc.StockLiveEnrichmentResponse(
        symbol=sym, as_of=as_of_date.isoformat() if as_of_date else None, is_historical=is_historical,
        holders_status=holders_sec.status, qa_status=qa_sec.status, ex_rights_status=ex_sec.status,
        top10_holders=holders_sec, interactive_qa=qa_sec, ex_rights=ex_sec,
    )


def _enrich_hot_themes_from_db(items: list[dict[str, Any]], db: DuckDBClient | None) -> list[dict[str, Any]]:
    if db is None or not items or not any(it.get("pct_chg") is None for it in items):
        return items
    try:
        rows = db.fetchall_dict(
            "SELECT sector_name, avg_pct, resonance_score FROM sector_universe_daily "
            "WHERE trade_date = (SELECT MAX(trade_date) FROM sector_universe_daily)"
        )
        by_name = {str(r.get("sector_name") or "").strip(): r for r in rows if r.get("sector_name")}
    except Exception:
        return items
    out: list[dict[str, Any]] = []
    for it in items:
        rec = dict(it)
        match = by_name.get(str(rec.get("theme_name") or "").strip())
        if match:
            if rec.get("pct_chg") is None and match.get("avg_pct") is not None:
                rec["pct_chg"] = round(float(match["avg_pct"]), 2)
            if rec.get("heat_score") is None and match.get("resonance_score") is not None:
                rec["heat_score"] = round(float(match["resonance_score"]), 1)
        out.append(rec)
    return out


def get_theme_hot_live(
    *, as_of: str | None = None, limit: int = 20, db: DuckDBClient | None = None, settings: Settings | None = None
) -> sc.ThemeHotLiveResponse:
    """Return live intraday hot themes (`theme_hot_kp`); historical `as_of < today_cn` skips MeoZ completely."""
    as_of_date = parse_as_of_date(as_of)
    today_cn = sessions.now_cn().date()
    if as_of_date is not None and as_of_date < today_cn:
        return sc.ThemeHotLiveResponse(
            as_of=as_of_date.isoformat(), is_historical=True, status="historical_unavailable",
            updated_at=None, items=[], note="盘中实时热门题材榜仅在实时盘中可用，历史复盘日不支持回溯",
        )

    cfg, rt = settings or get_settings(), get_redis_runtime(settings or get_settings())
    cache_key = "pgc:meoz:enrich:theme_hot_kp:v1"
    raw = _safe_cache_get(rt, cache_key)
    if not (isinstance(raw, dict) and raw.get("status") == "ok" and isinstance(raw.get("items"), list)):
        raw = connector.fetch_theme_hot_kp(limit=max(limit, 20), settings=cfg)
        if isinstance(raw, dict) and raw.get("status") == "ok" and isinstance(raw.get("items"), list):
            _safe_cache_set(rt, cache_key, raw, ttl_seconds=_TTL_THEME_HOT)

    if not isinstance(raw, dict) or raw.get("status") != "ok":
        return sc.ThemeHotLiveResponse(
            as_of=as_of_date.isoformat() if as_of_date else None, is_historical=False, status="unavailable",
            updated_at=None, items=[], note=(raw.get("note") if isinstance(raw, dict) else None) or "盘中实时热门题材榜暂不可用",
        )

    models = [sc.ThemeHotLiveItem(**item) for item in _enrich_hot_themes_from_db(raw.get("items") or [], db)[:limit]]
    return sc.ThemeHotLiveResponse(
        as_of=as_of_date.isoformat() if as_of_date else None, is_historical=False,
        status="ok" if models else "empty", updated_at=raw.get("updated_at"),
        items=models, note=None if models else "当前暂无热门题材上榜",
    )
