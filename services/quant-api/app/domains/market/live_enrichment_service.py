"""Read-only MeoZ Live Enrichment domain service with strict `as_of` causality, validated v3 cache & DB enrichment."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors import meoz_live_enrichment as connector
from app.domains.market import live_enrichment_schemas as sc
from app.domains.market import sessions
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
    cutoff = (
        datetime(as_of_date.year, as_of_date.month, as_of_date.day, 23, 59, 59, tzinfo=CN_TZ)
        if (is_historical and as_of_date is not None)
        else None
    )

    candidates: list[tuple[datetime, sc.InteractiveQaItem]] = []
    for item in source:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        q_raw, a_raw = item.get("question_time"), item.get("answer_time")
        ev_raw = item.get("event_date")
        ev_invalid = bool(item.get("event_date_invalid"))
        ver_ambig = bool(item.get("version_ambiguous"))

        q_dt = parse_strict_cn_datetime(q_raw) if q_raw else None
        a_dt = parse_strict_cn_datetime(a_raw) if a_raw else None
        ev_day = parse_strict_cn_date(ev_raw) if ev_raw else None
        if ev_raw and ev_day is None:
            ev_invalid = True

        if cutoff is not None and as_of_date is not None:
            # Fail-closed on ambiguous revisions or malformed/future event dates
            if ver_ambig or ev_invalid or (ev_day is not None and ev_day > as_of_date):
                continue
            if q_raw and q_dt is None:
                continue
            if a_raw and a_dt is None:
                continue
            if q_dt is not None and q_dt > cutoff:
                continue

            if answer:
                # Independently prove answer visibility <= cutoff; NEVER backfill answer to question_time!
                if a_dt is None or a_dt > cutoff:
                    answer = ""
                    a_raw = None
                    a_dt = None
                    ev_day = None
                    if not question or q_dt is None or q_dt > cutoff:
                        continue
            elif q_dt is None or q_dt > cutoff:
                continue

        sort_dt = a_dt or q_dt or (
            datetime(ev_day.year, ev_day.month, ev_day.day, 0, 0, 0, tzinfo=CN_TZ)
            if (ev_day is not None and not is_historical)
            else datetime(1990, 1, 1, 0, 0, 0, tzinfo=CN_TZ)
        )
        pub_at = (
            a_dt.strftime("%Y-%m-%d %H:%M:%S")
            if a_dt is not None
            else (q_dt.strftime("%Y-%m-%d %H:%M:%S") if (not answer and q_dt is not None) else (a_raw or (q_raw if not answer else None)))
        )
        try:
            model = sc.InteractiveQaItem(
                qa_id=str(item.get("qa_id") or ""),
                question=question,
                answer=answer,
                question_time=q_raw if isinstance(q_raw, str) else None,
                answer_time=a_raw if isinstance(a_raw, str) else None,
                event_date=ev_day.isoformat() if ev_day else None,
                published_at=pub_at if isinstance(pub_at, str) else None,
                revision_no=item.get("revision_no") if isinstance(item.get("revision_no"), int) else None,
                version_ambiguous=ver_ambig,
            )
        except Exception:
            continue
        candidates.append((sort_dt, model))

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    kept = [m for _, m in candidates[:limit]]
    note = None if kept else ("该日期前暂无公开互动易问答" if is_historical else "近期暂无董秘互动易问答")
    return sc.InteractiveQaSection(status="ok" if kept else "empty", items=kept, note=note)


def _build_holders_section(
    raw: dict[str, Any], *, as_of_date: date | None, is_historical: bool
) -> sc.Top10HoldersSection:
    if raw.get("status") != "ok":
        return sc.Top10HoldersSection(status="unavailable", items=[], note=raw.get("note") or "十大流通股东数据暂不可用")
    rows = raw.get("rows")
    if not isinstance(rows, list):
        return sc.Top10HoldersSection(status="unavailable", items=[], note="十大流通股东数据结构异常")

    eligible: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rep_d = parse_strict_cn_date(row.get("report_date"))
        ann_d = parse_strict_cn_date(row.get("announce_date"))
        disc_invalid = bool(row.get("disclosure_invalid"))
        if is_historical and as_of_date is not None:
            if disc_invalid or ann_d is None or ann_d > as_of_date:
                continue
            if rep_d is not None and rep_d > as_of_date:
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
    prev_rows = by_period.get(prev_period, []) if prev_period else []
    prev_names = {str(r.get("holder_name") or "").strip() for r in prev_rows if str(r.get("holder_name") or "").strip()}
    prev_qty = {
        str(r.get("holder_name") or "").strip(): float(r["hold_shares"])
        for r in prev_rows
        if r.get("hold_shares") is not None and str(r.get("holder_name") or "").strip()
    }
    prev_complete = len(prev_rows) >= 10

    def _safe_rank(r: dict[str, Any]) -> int:
        v = r.get("rank")
        return v if (isinstance(v, int) and not isinstance(v, bool) and v >= 1) else 99

    latest_rows = sorted(by_period[target], key=_safe_rank)[:10]
    ann_dates = [r["_ann"].isoformat() for r in latest_rows if r.get("_ann") is not None]
    items: list[sc.Top10FloatHolderItem] = []
    ratio_sum, has_ratio = 0.0, False
    for idx, row in enumerate(latest_rows, start=1):
        name = str(row.get("holder_name") or "").strip()
        if not name:
            continue
        shares, chg_shares, chg_label = row.get("hold_shares"), row.get("change_shares"), row.get("change_label")
        if chg_label is None and prev_period is not None:
            if name not in prev_names:
                if prev_complete:
                    chg_label = "新进"
                    chg_shares = round(float(shares), 2) if shares is not None else None
            elif name in prev_qty and shares is not None:
                delta = round(float(shares) - prev_qty[name], 2)
                chg_shares = delta
                chg_label = "增持" if delta > 0 else ("减持" if delta < 0 else "不变")
        ratio = row.get("hold_ratio_pct")
        try:
            model = sc.Top10FloatHolderItem(
                rank=_safe_rank(row) if _safe_rank(row) < 99 else idx,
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

    return sc.Top10HoldersSection(
        status="ok" if items else "empty",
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
    source = raw.get("raw_items") if isinstance(raw.get("raw_items"), list) else (raw.get("items") or [])
    kept: list[sc.StockExRightsItem] = []
    for row in source:
        if not isinstance(row, dict):
            continue
        ex_d = parse_strict_cn_date(row.get("ex_date"))
        ann_d = parse_strict_cn_date(row.get("ann_date"))
        ann_invalid = bool(row.get("ann_date_invalid"))
        if ex_d is None:
            continue
        if is_historical and as_of_date is not None:
            if ann_invalid:
                continue
            if not (ex_d <= as_of_date or (ann_d is not None and ann_d <= as_of_date)):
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
    """Aggregate read-only Top-10 holders, Interactive Q&A, and Ex-Rights with Shanghai-day v3 validated cache."""
    cfg = settings or get_settings()
    sym = validate_ashare_symbol(symbol)
    as_of_date = parse_query_iso_date(as_of, "截止日期")
    now_cn = sessions.now_cn()
    today_cn = now_cn.date()
    is_historical = as_of_date is not None and as_of_date < today_cn
    ref_day = as_of_date if (is_historical and as_of_date is not None) else today_cn
    scope = f"hist:{as_of_date.isoformat()}" if (is_historical and as_of_date is not None) else f"live:{today_cn.isoformat()}"
    rt = get_redis_runtime(cfg)

    def _cached(key: str, validator: Any, ttl_max: float, loader: Any) -> dict[str, Any]:
        hit = validator(safe_cache_get(rt, key))
        if hit is not None:
            return hit
        fresh = loader()
        if validator(fresh) is not None:
            ttl = ttl_max if is_historical else ttl_until_cn_midnight(ttl_max, now_cn)
            safe_cache_set(rt, key, fresh, ttl_seconds=ttl)
        return fresh if isinstance(fresh, dict) else {"status": "unavailable"}

    hist_iso = as_of_date.isoformat() if (is_historical and as_of_date) else None
    qa_raw = _cached(
        f"pgc:meoz:enrich:{CACHE_VER}:qa:{sym}:{scope}",
        validate_cached_qa,
        _TTL_QA,
        lambda: connector.fetch_interactive_qa(sym, limit=max(qa_limit, QA_CACHE_LIMIT), enddate=hist_iso, settings=cfg),
    )
    holders_raw = _cached(
        f"pgc:meoz:enrich:{CACHE_VER}:top10:{sym}:{scope}",
        validate_cached_holders,
        _TTL_HOLDERS,
        lambda: connector.fetch_top10_float_holders(sym, as_of=hist_iso, settings=cfg),
    )
    ex_raw = _cached(
        f"pgc:meoz:enrich:{CACHE_VER}:exr:{sym}:{scope}",
        validate_cached_ex_rights,
        _TTL_EX_RIGHTS,
        lambda: connector.fetch_stock_ex_rights(sym, limit=max(ex_limit, EX_CACHE_LIMIT), enddate=hist_iso, settings=cfg),
    )
    qa_sec = _filter_qa_section(qa_raw, limit=qa_limit, as_of_date=as_of_date, is_historical=is_historical)
    holders_sec = _build_holders_section(holders_raw, as_of_date=as_of_date, is_historical=is_historical)
    ex_sec = _filter_ex_rights_section(ex_raw, limit=ex_limit, ref_day=ref_day, as_of_date=as_of_date, is_historical=is_historical)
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


def _enrich_hot_themes_from_db(
    items: list[dict[str, Any]], db: DuckDBClient | None, target_date: str | None
) -> list[dict[str, Any]]:
    """Enrich hot themes using same-date `sector_universe_daily` + constituents + quotes via `fetchall_dicts`."""
    if db is None or not items or not target_date or not hasattr(db, "fetchall_dicts"):
        return items
    by_code: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    leaders_by_code: dict[str, dict[str, Any]] = {}
    try:
        sec_rows = db.fetchall_dicts(
            "SELECT sector_code, sector_name, avg_pct, resonance_score FROM sector_universe_daily "
            "WHERE trade_date = ? AND level = 'CONCEPT'",
            [target_date],
        )
        for r in sec_rows:
            code = str(r.get("sector_code") or "").strip()
            name = str(r.get("sector_name") or "").strip()
            if code:
                by_code[code.lower()] = r
                if ":" in code:
                    by_code[code.split(":", 1)[1].lower()] = r
            if name:
                by_name[name] = r
    except Exception:
        return items

    try:
        lead_rows = db.fetchall_dicts(
            """
            SELECT m.theme_code, UPPER(m.symbol) AS symbol, q.name AS stock_name, q.pct_chg, q.amount_yi
            FROM (
                SELECT theme_code, symbol FROM theme_kpl_members WHERE trade_date = ?
                UNION ALL
                SELECT sector_code AS theme_code, symbol FROM sector_member_map WHERE trade_date = ? AND level = 'CONCEPT'
            ) m
            JOIN screener_daily_snapshot q ON q.trade_date = ? AND UPPER(q.symbol) = UPPER(m.symbol)
            WHERE q.pct_chg IS NOT NULL
            ORDER BY q.pct_chg DESC, COALESCE(q.amount_yi, 0) DESC
            """,
            [target_date, target_date, target_date],
        )
        for r in lead_rows:
            code = str(r.get("theme_code") or "").strip()
            for k in ({code.lower(), code.split(":", 1)[1].lower()} if ":" in code else {code.lower()}):
                if k and k not in leaders_by_code:
                    leaders_by_code[k] = r
    except Exception:
        pass

    out: list[dict[str, Any]] = []
    for it in items:
        rec = dict(it)
        t_sym = str(rec.get("theme_symbol") or "").strip()
        t_name = str(rec.get("theme_name") or "").strip()
        sec = by_code.get(t_sym.lower()) or by_name.get(t_name)
        matched_code = str(sec.get("sector_code") or t_sym).strip() if sec else t_sym
        if sec:
            if rec.get("pct_chg") is None and sec.get("avg_pct") is not None:
                rec["pct_chg"] = round(float(sec["avg_pct"]), 2)
            if rec.get("heat_score") is None and sec.get("resonance_score") is not None:
                rec["heat_score"] = round(float(sec["resonance_score"]), 1)
        lead = leaders_by_code.get(t_sym.lower()) or leaders_by_code.get(matched_code.lower())
        if lead and rec.get("lead_stock_symbol") is None:
            rec["lead_stock_symbol"] = str(lead.get("symbol") or "").strip() or None
            rec["lead_stock_name"] = str(lead.get("stock_name") or "").strip() or None
            if lead.get("pct_chg") is not None:
                rec["lead_stock_pct"] = round(float(lead["pct_chg"]), 2)
        out.append(rec)
    return out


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
    if raw is None:
        fresh = connector.fetch_theme_hot_kp(limit=max(limit, THEME_HOT_CACHE_LIMIT), settings=cfg)
        if validate_cached_theme_hot(fresh) is not None:
            safe_cache_set(rt, cache_key, fresh, ttl_seconds=ttl_until_cn_midnight(_TTL_THEME_HOT, now_cn))
        raw = fresh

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
    data_date = next((it.get("board_date") for it in raw_items if isinstance(it, dict) and it.get("board_date")), None)
    if not data_date and upd_dt is not None:
        data_date = upd_dt.date().isoformat()

    enriched = _enrich_hot_themes_from_db(raw_items, db, data_date)
    models: list[sc.ThemeHotLiveItem] = []
    for item in enriched[:limit]:
        try:
            models.append(sc.ThemeHotLiveItem(**item))
        except Exception:
            continue
    return sc.ThemeHotLiveResponse(
        as_of=as_of_date.isoformat() if as_of_date else None,
        is_historical=False,
        status="ok" if models else "empty",
        data_date=data_date,
        updated_at=updated_at,
        is_stale=is_stale,
        age_seconds=age_seconds,
        items=models,
        note=None if models else "当前暂无热门题材上榜",
    )
