"""Read-only MeoZ Live Enrichment domain service with strict `as_of` causality, validated v4 cache & DB enrichment."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors import meoz_live_enrichment as connector
from app.domains.market import live_enrichment_schemas as sc
from app.domains.market import sessions
from app.domains.market.live_enrichment_boards import enrich_boards
from app.domains.market.live_enrichment_cache import (
    CACHE_VER,
    EX_CACHE_LIMIT,
    QA_CACHE_LIMIT,
    THEME_HOT_CACHE_LIMIT,
    safe_cache_get,
    safe_cache_set,
    ttl_until_cn_midnight,
    validate_cached_ex_rights,
    validate_cached_holders,
    validate_cached_qa,
    validate_cached_theme_hot,
)
from app.domains.market.live_enrichment_validators import (
    CN_TZ,
    parse_query_iso_date,
    parse_strict_cn_date,
    parse_strict_cn_datetime,
    resolve_latest_disclosure_date,
    row_matches_symbol,
    unsigned_int,
    validate_ashare_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.live_enrichment")
_CN_TZ = CN_TZ


_TTL_QA, _TTL_HOLDERS, _TTL_EX_RIGHTS, _TTL_THEME_HOT = 600.0, 6 * 3600.0, 6 * 3600.0, 90.0
_STALE_THRESHOLD_SEC = 1800
_STATE_KW = ("中央汇金", "证金", "社保基金", "全国社保", "基本养老", "梧桐树", "国有资本", "国资委")
_INST_KW = (
    "基金", "证券", "保险", "人寿", "养老", "香港中央结算", "陆股通", "QFII", "信托", "私募",
    "资管", "资产管理", "投资管理", "投资中心", "银行", "财务公司", "有限公司", "合伙企业",
)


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


def _filter_qa_section(
    raw: dict[str, Any], *, limit: int, as_of_date: date | None, is_historical: bool
) -> sc.InteractiveQaSection:
    if raw.get("status") != "ok":
        return sc.InteractiveQaSection(status="unavailable", items=[], note=raw.get("note") or "互动易数据暂不可用")
    source = raw.get("raw_items") if isinstance(raw.get("raw_items"), list) else (raw.get("items") or [])
    today = sessions.now_cn()
    cutoff = as_of_date if is_historical and as_of_date else today.date()

    def visible(stamp: datetime) -> bool:
        return stamp.date() <= cutoff if is_historical else stamp <= today

    candidates: list[tuple[datetime, sc.InteractiveQaItem]] = []
    for item in source:
        if not isinstance(item, dict) or item.get("version_ambiguous") or item.get("event_date_invalid"):
            continue
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        q_raw, a_raw, event = item.get("question_time"), item.get("answer_time"), item.get("event_date")
        q_dt, a_dt = parse_strict_cn_datetime(q_raw), parse_strict_cn_datetime(a_raw)
        ev_day = parse_strict_cn_date(event)
        if event and (ev_day is None or ev_day > cutoff):
            continue
        if q_raw and (q_dt is None or not visible(q_dt)):
            continue
        if a_raw and a_dt is None:
            continue
        if not answer or a_dt is None or not visible(a_dt) or (q_dt and a_dt < q_dt):
            if not question or q_dt is None:
                continue
            answer, a_dt, ev_day = "", None, None

        sort_dt = a_dt or q_dt
        if sort_dt is None:
            continue
        model = sc.InteractiveQaItem(
            qa_id=str(item.get("qa_id") or ""),
            question=question,
            answer=answer,
            question_time=q_dt.isoformat(sep=" ") if q_dt else None,
            answer_time=a_dt.isoformat(sep=" ") if a_dt else None,
            event_date=ev_day.isoformat() if ev_day else None,
            published_at=sort_dt.replace(tzinfo=None).isoformat(sep=" "),
            revision_no=unsigned_int(item.get("revision_no")) if a_dt else None,
        )
        candidates.append((sort_dt, model))

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    kept = [m for _, m in candidates[:limit]]
    note = None if kept else ("该日期前暂无公开互动易问答" if is_historical else "近期暂无董秘互动易问答")
    return sc.InteractiveQaSection(status="ok" if kept else "empty", items=kept, note=note)


def _consolidate_holders(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
    """Collapse identical observations within one period, keeping only agreed values."""
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_rank: dict[int, set[str]] = defaultdict(set)
    for row in rows:
        name = row["holder_name"]
        by_name[name].append(row)
        by_rank[row["rank"]].add(name)

    conflicts = {name for names in by_rank.values() if len(names) > 1 for name in names}
    merged = []
    for name, observations in by_name.items():
        ranks = {r["rank"] for r in observations}
        if len(ranks) > 1:
            conflicts.add(name)
        # Use the earliest reported position for display only, never to choose financial data.
        item = {"holder_name": name, "rank": min(ranks)}
        for field in ("hold_shares", "hold_ratio_pct", "nature", "holder_type", "change_label", "change_shares", "_ann"):
            values = {r.get(field) for r in observations}
            if len(values) > 1:
                conflicts.add(name)
                item[field] = None
            else:
                item[field] = values.pop()
        merged.append(item)
    return sorted(merged, key=lambda r: (r["rank"], r["holder_name"])), conflicts


def _build_holders_section(
    raw: dict[str, Any], *, as_of_date: date | None, is_historical: bool
) -> sc.Top10HoldersSection:
    if raw.get("status") != "ok":
        return sc.Top10HoldersSection(status="unavailable", items=[], note=raw.get("note") or "十大流通股东数据暂不可用")
    rows = raw.get("rows")
    if not isinstance(rows, list):
        return sc.Top10HoldersSection(status="unavailable", items=[], note="十大流通股东数据结构异常")

    by_period: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not isinstance(row, dict):
            continue
        rank = unsigned_int(row.get("rank"))
        name = str(row.get("holder_name") or "").strip()
        if rank not in range(1, 11) or not name:
            continue
        rep_d = parse_strict_cn_date(row.get("report_date"))
        ann_d, invalid = resolve_latest_disclosure_date(row)
        if invalid or row.get("disclosure_invalid") or (row.get("report_date") is not None and rep_d is None):
            continue
        if is_historical and as_of_date is not None:
            if ann_d is None or ann_d > as_of_date or (rep_d and rep_d > as_of_date):
                continue
        period = rep_d.isoformat() if rep_d else "unknown"
        by_period[period].append({**row, "rank": rank, "holder_name": name, "_ann": ann_d})

    if not by_period:
        if is_historical:
            return sc.Top10HoldersSection(status="historical_unavailable", items=[], note="该历史日期暂无已披露的十大流通股东快照")
        return sc.Top10HoldersSection(status="empty", items=[], note="暂无十大流通股东数据")

    dated = sorted((k for k in by_period if k != "unknown"), reverse=True)
    target = dated[0] if dated else "unknown"
    current, conflicts = _consolidate_holders(by_period[target])
    previous, prior_conflicts = _consolidate_holders(by_period[dated[1]] if len(dated) > 1 else [])
    prev_qty = {r["holder_name"]: r["hold_shares"] for r in previous}
    prev_complete = (
        not prior_conflicts and len(previous) == 10
        and {r["rank"] for r in previous} == set(range(1, 11))
    )
    latest_rows = current[:10]
    ann_dates = [r["_ann"].isoformat() for r in latest_rows if r.get("_ann") is not None]
    items: list[sc.Top10FloatHolderItem] = []
    ratio_sum, has_ratio = 0.0, False
    for row in latest_rows:
        name = row["holder_name"]
        shares, chg_shares, chg_label = row.get("hold_shares"), row.get("change_shares"), row.get("change_label")
        if name in conflicts or name in prior_conflicts:
            chg_label, chg_shares = None, None
        elif chg_label is None:
            if prev_complete and name not in prev_qty:
                chg_label, chg_shares = "新进", shares
            elif prev_qty.get(name) is not None and shares is not None:
                delta = round(float(shares) - float(prev_qty[name]), 2)
                chg_shares = delta
                chg_label = "增持" if delta > 0 else ("减持" if delta < 0 else "不变")
        ratio = row.get("hold_ratio_pct")
        try:
            model = sc.Top10FloatHolderItem(
                rank=row["rank"],
                holder_name=name,
                holder_type=row.get("holder_type"),
                nature=row.get("nature"),
                hold_shares=shares,
                hold_ratio_pct=ratio,
                change_shares=chg_shares,
                change_label=chg_label,
                tag=_classify_holder_tag(name, row.get("holder_type")),
            )
        except Exception:
            continue
        if isinstance(model.hold_ratio_pct, (int, float)):
            ratio_sum, has_ratio = ratio_sum + float(model.hold_ratio_pct), True
        items.append(model)

    total = round(ratio_sum, 2)
    return sc.Top10HoldersSection(
        status="ok" if items else "empty",
        report_date=None if target == "unknown" else target,
        announce_date=max(ann_dates) if ann_dates else None,
        total_ratio_pct=total if has_ratio and not conflicts and total <= 100 else None,
        note="同一报告期股东记录存在冲突，相关变动和合计占比暂不可用" if conflicts else None,
        items=items,
    )


def _filter_ex_rights_section(
    raw: dict[str, Any], *, limit: int, ref_day: date, as_of_date: date | None, is_historical: bool
) -> sc.StockExRightsSection:
    if raw.get("status") != "ok":
        return sc.StockExRightsSection(status="unavailable", items=[], note=raw.get("note") or "除权除息数据暂不可用")
    source = raw.get("raw_items") if isinstance(raw.get("raw_items"), list) else (raw.get("items") or [])
    kept: list[sc.StockExRightsItem] = []
    for row in source:
        if not isinstance(row, dict):
            continue
        ex_d = parse_strict_cn_date(row.get("ex_date"))
        ann_d, invalid = resolve_latest_disclosure_date(row, require_agreement=True)
        ann_invalid = invalid or bool(row.get("ann_date_invalid"))
        if ex_d is None or ann_invalid:
            continue
        if is_historical and as_of_date is not None and (ann_d or ex_d) > as_of_date:
            continue
        delta = (ex_d - ref_day).days
        phase: sc.ExRightsPhase = "upcoming" if delta > 0 else ("today" if delta == 0 else "past")
        try:
            kept.append(
                sc.StockExRightsItem(
                    ex_date=ex_d.isoformat(),
                    ann_date=ann_d.isoformat() if ann_d else None,
                    cash_div_per_10=float(row.get("cash_div_per_10") or 0.0),
                    bonus_per_10=float(row.get("bonus_per_10") or 0.0),
                    transfer_per_10=float(row.get("transfer_per_10") or 0.0),
                    rights_per_10=float(row.get("rights_per_10") or 0.0),
                    rights_price=row.get("rights_price"),
                    dr=row.get("dr"),
                    plan_summary=str(row.get("plan_summary") or "除权除息"),
                    days_from_ref=delta,
                    phase=phase,
                )
            )
        except Exception:
            continue
        if len(kept) >= limit:
            break
    return sc.StockExRightsSection(status="ok" if kept else "empty", items=kept, note=None if kept else "近期暂无除权除息记录")


def get_stock_live_enrichment(
    symbol: str, *, as_of: str | None = None, qa_limit: int = 15, ex_limit: int = 10, settings: Settings | None = None
) -> sc.StockLiveEnrichmentResponse:
    """Aggregate read-only Top-10 holders, Interactive Q&A, and Ex-Rights with Shanghai-day v4 validated cache."""
    cfg = settings or get_settings()
    sym = validate_ashare_symbol(symbol)
    as_of_date = parse_query_iso_date(as_of, "截止日期")
    now_cn = sessions.now_cn()
    today_cn = now_cn.date()
    is_historical = as_of_date is not None and as_of_date < today_cn
    ref_day = as_of_date if (is_historical and as_of_date is not None) else today_cn
    scope = f"hist:{as_of_date.isoformat()}" if (is_historical and as_of_date is not None) else f"live:{today_cn.isoformat()}"
    hist_iso = as_of_date.isoformat() if (is_historical and as_of_date) else None

    def section(kind: str, validator: Any, ttl_max: float, loader: Any, normalize: Any, fallback: Any) -> Any:
        try:
            rt = get_redis_runtime(cfg)
            key = f"pgc:meoz:enrich:{CACHE_VER}:{kind}:{sym}:{scope}"
            hit = validator(safe_cache_get(rt, key))
            if hit is not None and all(row_matches_symbol(row, sym) for row in hit["rows" if kind == "top10" else "raw_items"]):
                # Validators prove temporal integrity, not visibility at a historical cutoff.
                cached = normalize(hit)
                if cached.items or is_historical:
                    return cached
            fresh = loader()
            result = normalize(fresh)
            if result.items and validator(fresh) is not None:
                ttl = ttl_max if is_historical else ttl_until_cn_midnight(ttl_max, now_cn)
                safe_cache_set(rt, key, fresh, ttl_seconds=ttl)
            return result
        except Exception as exc:
            logger.warning("Live enrichment %s unavailable (%s)", kind, type(exc).__name__)
            return fallback(status="unavailable")

    qa_sec = section(
        "qa", validate_cached_qa, _TTL_QA,
        lambda: connector.fetch_interactive_qa(sym, limit=max(qa_limit, QA_CACHE_LIMIT), enddate=hist_iso, settings=cfg),
        lambda raw: _filter_qa_section(raw, limit=qa_limit, as_of_date=as_of_date, is_historical=is_historical),
        sc.InteractiveQaSection,
    )
    holders_sec = section(
        "top10", lambda raw: validate_cached_holders(raw, require_disclosure=is_historical), _TTL_HOLDERS,
        lambda: connector.fetch_top10_float_holders(sym, as_of=hist_iso, settings=cfg),
        lambda raw: _build_holders_section(raw, as_of_date=as_of_date, is_historical=is_historical),
        sc.Top10HoldersSection,
    )
    ex_sec = section(
        "exr", validate_cached_ex_rights, _TTL_EX_RIGHTS,
        lambda: connector.fetch_stock_ex_rights(sym, limit=max(ex_limit, EX_CACHE_LIMIT), enddate=hist_iso, settings=cfg),
        lambda raw: _filter_ex_rights_section(raw, limit=ex_limit, ref_day=ref_day, as_of_date=as_of_date, is_historical=is_historical),
        sc.StockExRightsSection,
    )
    return sc.StockLiveEnrichmentResponse(
        symbol=sym,
        as_of=as_of_date.isoformat() if as_of_date else None,
        is_historical=is_historical,
        holders_status=holders_sec.status,
        qa_status=qa_sec.status,
        ex_rights_status=ex_sec.status,
        top10_holders=holders_sec,
        interactive_qa=qa_sec,
        ex_rights=ex_sec,
    )


def get_theme_hot_live(
    *, as_of: str | None = None, limit: int = 20, db: DuckDBClient | None = None, settings: Settings | None = None
) -> sc.ThemeHotLiveResponse:
    """Return live intraday hot themes (`theme_hot_kp`); historical `as_of < today_cn` skips MeoZ completely."""
    as_of_date = parse_query_iso_date(as_of, "截止日期")
    now_cn = sessions.now_cn()
    today_cn = now_cn.date()
    if as_of_date is not None and as_of_date < today_cn:
        return sc.ThemeHotLiveResponse(
            as_of=as_of_date.isoformat(),
            is_historical=True,
            status="historical_unavailable",
            items=[],
            note="盘中实时热门题材榜仅在实时盘中可用，历史复盘日不支持回溯",
        )

    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    cache_key = f"pgc:meoz:enrich:{CACHE_VER}:theme_hot_kp:live:{today_cn.isoformat()}"
    raw = validate_cached_theme_hot(safe_cache_get(rt, cache_key))
    cache_miss = raw is None
    if cache_miss:
        raw = connector.fetch_theme_hot_kp(limit=max(limit, THEME_HOT_CACHE_LIMIT), settings=cfg)

    if not isinstance(raw, dict) or raw.get("status") != "ok":
        return sc.ThemeHotLiveResponse(
            as_of=as_of_date.isoformat() if as_of_date else None,
            is_historical=False,
            status="unavailable",
            items=[],
            note=(raw.get("note") if isinstance(raw, dict) else None) or "盘中实时热门题材榜暂不可用",
        )

    raw_items = raw.get("items") or []
    updated_at = raw.get("updated_at") if isinstance(raw.get("updated_at"), str) else None
    upd_dt = parse_strict_cn_datetime(updated_at) if updated_at else None
    age_seconds = max(0, int((now_cn - upd_dt).total_seconds())) if upd_dt is not None else None
    is_stale = bool(raw.get("is_stale") is True) or (age_seconds is not None and age_seconds > _STALE_THRESHOLD_SEC)
    enriched = enrich_boards(raw_items[:limit], db)
    dates = {item.get("board_date") for item in enriched}
    data_date = dates.pop() if len(dates) == 1 else None
    is_stale = is_stale or any(it["board_date"] and it["board_date"] < today_cn.isoformat() for it in enriched)
    note = "部分题材涨幅或领涨股暂不可用" if any(
        it.get("pct_chg") is None or not it.get("lead_stock_symbol") for it in enriched
    ) else None
    models: list[sc.ThemeHotLiveItem] = []
    for item in enriched[:limit]:
        try:
            models.append(sc.ThemeHotLiveItem(**item))
        except Exception:
            continue
    if cache_miss and models and validate_cached_theme_hot(raw) is not None:
        safe_cache_set(rt, cache_key, raw, ttl_seconds=ttl_until_cn_midnight(_TTL_THEME_HOT, now_cn))
    return sc.ThemeHotLiveResponse(
        as_of=as_of_date.isoformat() if as_of_date else None,
        is_historical=False,
        status="ok" if models else "empty",
        data_date=data_date,
        updated_at=updated_at,
        is_stale=is_stale,
        age_seconds=age_seconds,
        items=models,
        note=note if models else "当前暂无热门题材上榜",
    )
