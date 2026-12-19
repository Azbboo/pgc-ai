"""Entrypoint service orchestrating live MeoZ fetch + DuckDB fallback for panoramic review."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.market.broken_board_rebound import build_postmarket_broken_watch
from app.domains.review.panoramic.assembler import _assemble_final_payload
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.diffusion_map import build_diffusion_map, load_stock_5d_metrics
from app.domains.review.panoramic.evidence import (
    classify_days,
    connected_day,
    high_feedback,
    local_days,
    reconcile_connected_days,
)
from app.domains.review.panoramic.helpers import (
    _fetch_theme_window_10d,
    _iso_from_compact,
    _load_hotmoney_seat_dict,
    _match_theme_catalyst,
)
from app.domains.review.panoramic.ladder_and_noodles import (
    _compose_theme_battle_summary,
    _compute_ladder_gaps,
    _dissect_theme_roles,
    _format_space_dragons,
    _scan_noodles,
)
from app.domains.review.panoramic.lhb_loader import selected
from app.domains.review.panoramic.metadata import ReviewMetadata, review_metadata
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.domains.sector.membership import member_lists
from app.engines.seat_authenticity import classify_theme_multiday
from app.infra.redis_client import get_redis_runtime
from app.infra.snapshot_cache import snapshot_cache
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _default_review_date(db: DuckDBClient) -> str:
    latest = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if not latest:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    return str(latest or datetime.now(ZoneInfo("Asia/Shanghai")).date())


def get_hotmoney_panoramic_review(
    db: DuckDBClient,
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build the complete hot-money post-market review payload for a selected trading date."""
    cfg = settings or get_settings()
    connected = cfg.has_meoz_api_key()
    resolved_td = (trade_date or _default_review_date(db))[:10]
    metadata = review_metadata(db, resolved_td)
    if not metadata.cacheable:
        return _build_panoramic(db, resolved_td, cfg, metadata)
    return snapshot_cache(
        db, "panoramic", (resolved_td, connected, metadata.fingerprint),
        lambda: _build_panoramic(db, resolved_td, cfg, metadata), trade_date=resolved_td, swr=True, max_entries=8,
    )


def _query(
    cfg: Settings, td_compact: str, apiname: str, params: dict[str, Any], force_history: bool = False,
) -> list[dict[str, Any]]:
    ad = get_meoz_adapter(cfg)
    try:
        return ad.query(apiname, params=params, task_id=f"hmrev-{apiname}-{td_compact}", force_history=force_history)
    except MeoZError:
        return []
    finally:
        ad.close()


def _load_session_evidence(
    db: DuckDBClient, cfg: Settings, target_td: str, pool: ThreadPoolExecutor,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    td_compact = target_td.replace("-", "")
    _q = partial(_query, cfg, td_compact)
    recent = pool.submit(_q, "emoindic_daily", {"recentdays": 15})
    selected = pool.submit(_q, "emoindic_daily", {"tradedate": td_compact})
    emo15_raw, emo_day_raw = recent.result(), selected.result()
    # 1. Build 15-day emotion cycle timeline + selected-day emotion classification
    emo_by_iso: dict[str, dict[str, Any]] = {}
    for er in emo15_raw:
        iso = _iso_from_compact(str(er.get("tradedate") or ""))
        if iso:
            emo_by_iso[iso] = er
    if emo_day_raw:
        iso_sel = _iso_from_compact(str(emo_day_raw[0].get("tradedate") or target_td))
        if iso_sel:
            emo_by_iso[iso_sel] = emo_day_raw[0]

    ordered_isos = sorted(iso for iso in emo_by_iso if iso <= target_td)[-15:]
    if target_td not in emo_by_iso:
        return [], []
    observations = [connected_day(iso, emo_by_iso[iso]) for iso in ordered_isos]

    # If chosen historical date wasn't in local snapshot, fetch daily limit_pool directly from MeoZ
    lp_rows: list[dict[str, Any]] = []
    has_local_lp = int(
        db.fetch_scalar("SELECT COUNT(*) FROM limit_pool_history WHERE trade_date = ?", [target_td]) or 0
    ) > 0
    if has_local_lp:
        lp_rows = db.fetchall_dicts(
            """
            SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
                   lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
                   COALESCE(d.industry, 'A股') AS industry
            FROM limit_pool_history lp
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
            WHERE lp.trade_date = ? AND UPPER(lp.name) NOT LIKE '%ST%' AND lp.name NOT LIKE '%退%'
            """,
            [target_td],
        )
    else:
        raw_lp = _q("limit_pool", {"tradedate": td_compact, "type": ["u", "d"]})
        for r in raw_lp:
            nm = str(r.get("name") or "")
            raw_day = r.get("tradedate") or r.get("trade_date")
            if raw_day and _iso_from_compact(str(raw_day)) != target_td:
                continue
            if "ST" in nm.upper() or "退" in nm:
                continue
            sym = normalize_symbol(str(r.get("symbol") or ""))
            lp_rows.append(
                {
                    "symbol": sym,
                    "name": nm or sym,
                    "limit_type": str(r.get("type") or "u"),
                    "is_break": bool(r.get("is_break")),
                    "limit_times": int(safe_float(r.get("limit_times"), 1)),
                    "fd_amount_yi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                    "first_time": str(r.get("first_time") or ""),
                    "open_times": int(safe_float(r.get("open_times"), 0)),
                    "close": safe_float(r.get("close"), 0.0),
                    "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                    "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
                }
            )

    sealed_rows = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    sealed_max_board = max((int(r.get("limit_times") or 0) for r in sealed_rows), default=0)
    observations = reconcile_connected_days(
        observations, local_days(db, target_td, size=len(observations) + 1),
        target=target_td, sealed_max_board=sealed_max_board,
    )

    return observations, lp_rows


def _session_evidence(
    db: DuckDBClient, cfg: Settings, target_td: str, pool: ThreadPoolExecutor,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    # Only share the dated observations and limit pool. No themes, seats or review payload on the index path.
    return snapshot_cache(
        db, "session_evidence", (target_td,), lambda: _load_session_evidence(db, cfg, target_td, pool),
        trade_date=target_td, intraday_ttl_s=60, postmarket_ttl_s=60, max_entries=4,
    )


def intraday_emotion(db: DuckDBClient, cfg: Settings, target_td: str) -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        days, _ = _session_evidence(db, cfg, target_td, pool)
    if not days:
        return {}
    header = classify_days(days, target_td, [], local=False)
    metrics = header["pulse_metrics"]
    rate = metrics["break_rate_pct"]
    return {
        "emotion_score": header["temperature"], "stage_label": header["stage_label"],
        "zt_cnt": metrics["zt_count"], "dt_cnt": metrics["dt_count"], "max_board": metrics["max_board"],
        "broken_cnt": metrics["break_count"], "seal_rate": round(100 - rate, 1) if rate is not None else None,
        "promotion_rate": metrics["l2_up_rate"], "market_amount_yi": metrics["turnover_yi"],
    }


def _build_panoramic(
    db: DuckDBClient, target_td: str, cfg: Settings, metadata: ReviewMetadata | None = None,
) -> dict[str, Any]:
    metadata = metadata or review_metadata(db, target_td)
    if not cfg.has_meoz_api_key():
        return _build_offline_panoramic(db, target_td, metadata)

    rt = get_redis_runtime(cfg) if metadata.cacheable else None
    version = getattr(getattr(db, "olap", db), "snapshot_version", "uncached")
    cache_key = f"pgc:review:panoramic:v5:{version}:{metadata.fingerprint}:{target_td}"
    cached_hit = rt.get_json(cache_key) if rt is not None else None
    if isinstance(cached_hit, dict) and cached_hit.get("trade_date"):
        return cached_hit

    td_compact = target_td.replace("-", "")

    _q = partial(_query, cfg, td_compact)
    # Parallel fetch of real MeoZ post-market hot-money datasets
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_lpy = pool.submit(_q, "limit_pool_yes", {"tradedate": td_compact})
        f_lp_ub = pool.submit(_q, "limit_pool", {"tradedate": td_compact, "type": "ub"})
        f_themes = pool.submit(_q, "themedaily_jx", {"tradedate": td_compact})
        f_fengk = pool.submit(_q, "fengk_kp", {"tradedate": td_compact})
        f_reasons = pool.submit(_q, "theme_reason", {"tradedate": td_compact, "source": "xgb"})
        f_lhb_stk = pool.submit(_q, "longhubang_stock", {"tradedate": td_compact}, True)
        f_lhb_seat = pool.submit(_q, "longhubang_seat", {"tradedate": td_compact}, True)
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        f_hm_dict = pool.submit(_load_hotmoney_seat_dict, cfg) if metadata.aliases_available and target_td == today else None

        observations, lp_rows = _session_evidence(db, cfg, target_td, pool)
        lpy_raw = selected(f_lpy.result(), target_td)
        lp_ub_raw = selected(f_lp_ub.result(), target_td)
        themes_raw = selected(f_themes.result(), target_td)
        fengk_raw = selected(f_fengk.result(), target_td)
        reasons_raw = selected(f_reasons.result(), target_td)
        lhb_stocks_raw = f_lhb_stk.result()
        lhb_seats_raw = f_lhb_seat.result()
        hm_entries = f_hm_dict.result() if f_hm_dict else []

    # Never classify a different day when the selected observation is missing.
    if not observations:
        return _build_offline_panoramic(db, target_td, metadata)

    # Local DuckDB lookups (full-market daily snapshot, limit_pool_history, theme members, stock directory)
    quote_td = target_td
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory")
    dir_map = {str(r["sym"]): r for r in dir_rows}

    snap_rows: list[dict[str, Any]] = []
    if quote_td:
        snap_rows = db.fetchall_dicts(
            """
            SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi,
                   COALESCE(d.industry, 'A股') AS industry
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            """,
            [quote_td],
        )
    for row in lp_rows:
        if "industry" not in row:
            row["industry"] = str(dir_map.get(row["symbol"], {}).get("industry") or "A股")

    # Always merge real broken limit-up stocks from limit_pool(type="ub")
    existing_brk_syms = {
        normalize_symbol(str(r["symbol"]))
        for r in lp_rows
        if r.get("limit_type") == "u" and r.get("is_break")
    }
    for r in lp_ub_raw:
        nm = str(r.get("name") or "")
        if "ST" in nm.upper() or "退" in nm:
            continue
        sym = normalize_symbol(str(r.get("symbol") or ""))
        if sym in existing_brk_syms:
            continue
        existing_brk_syms.add(sym)
        lp_rows.append(
            {
                "symbol": sym,
                "name": nm or sym,
                "limit_type": "u",
                "is_break": True,
                "limit_times": int(safe_float(r.get("pre_limit_times"), 0)),
                "fd_amount_yi": 0.0,
                "first_time": str(r.get("first_time") or ""),
                "open_times": max(1, int(safe_float(r.get("open_times"), 1))),
                "close": safe_float(r.get("close"), 0.0),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
                "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
            }
        )

    # 2. Yesterday limit-up today performance (limit_pool_yes)
    lpy_clean = [
        r for r in lpy_raw
        if "ST" not in str(r.get("name") or "").upper() and "退" not in str(r.get("name") or "")
    ]
    sealed_rows = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    sealed_syms = {normalize_symbol(str(r["symbol"])) for r in sealed_rows}
    yesterday_high_feedback = high_feedback(lpy_clean, sealed_syms)

    # 3. Space dragons & ladder gaps
    space_dragons = _format_space_dragons(sealed_rows)
    ladder_gaps, gap_alert = _compute_ladder_gaps(sealed_rows)

    # 4. Mainline role dissection + 10-day honest trend classification + real XBG catalysts
    theme_10d_stats = _fetch_theme_window_10d(
        settings=cfg,
        target_td=target_td,
        candidate_isos=[day["iso"] for day in observations],
        today_rows=themes_raw,
    )
    reasons_list = [
        (str(r.get("name") or ""), str(r.get("reason") or ""))
        for r in reasons_raw
        if r.get("name") and r.get("reason")
    ]
    mem_map = member_lists(db, target_td)
    snap_by_sym = {normalize_symbol(str(r["symbol"])): r for r in snap_rows}
    zt_by_sym = {normalize_symbol(str(r["symbol"])): r for r in sealed_rows}
    brk_by_sym = {
        normalize_symbol(str(r["symbol"])): r
        for r in lp_rows
        if r.get("limit_type") == "u" and r.get("is_break")
    }

    ranked_themes = sorted(themes_raw, key=lambda r: -safe_float(r.get("strength"), 0.0))[:8]
    mainlines: list[dict[str, Any]] = []
    for idx, r in enumerate(ranked_themes):
        tsym = str(r.get("theme_symbol") or "")
        tname = str(r.get("theme_name") or tsym)
        pct_c = round(safe_float(r.get("pct_chg"), 0.0), 2)
        net_yi = round(safe_float(r.get("main_net_amount"), 0.0) / 1e8, 1)
        strength = round(safe_float(r.get("strength"), 0.0), 0)

        m_syms = mem_map.get(tsym, [])
        zt_cnt_theme = sum(1 for s in m_syms if s in zt_by_sym)
        members = [snap_by_sym[s] for s in m_syms if s in snap_by_sym]
        if not members and fengk_raw:
            # Fallback to real fengk_kp wind-mouth leaders tagged with this theme
            for fk in fengk_raw:
                st_themes = str(fk.get("selected_themes") or "")
                if tname in re.split(r"[,，、|;/；\s]+", st_themes):
                    fsym = normalize_symbol(str(fk.get("symbol") or ""))
                    members.append(
                        {
                            "symbol": fsym,
                            "name": str(fk.get("name") or fsym),
                            "pct_chg": safe_float(fk.get("pct_chg"), 0.0),
                            "amount_yi": round(
                                (safe_float(fk.get("main_buy_amount"), 0.0) + safe_float(fk.get("main_sell_amount"), 0.0)) / 1e8,
                                1,
                            ),
                        }
                    )
        roles = _dissect_theme_roles(members, zt_by_sym, brk_by_sym)
        if zt_cnt_theme == 0:
            zt_cnt_theme = sum(1 for rl in roles if rl["boards"] >= 1)
        catalyst = _match_theme_catalyst(tname, reasons_list) or (
            "尚无可核对的催化消息"
        )
        t10 = theme_10d_stats.get(tsym) or {}
        cls = classify_theme_multiday(
            theme_name=tname,
            pct_today=pct_c,
            main_net_today_yi=net_yi,
            zt_count=zt_cnt_theme,
            has_multi_board=any(rl["boards"] >= 2 for rl in roles),
            prior_4d_pct=safe_float(t10.get("prior_4d_pct"), 0.0),
            prior_9d_pct=safe_float(t10.get("prior_9d_pct"), 0.0),
            cum_5d_pct=safe_float(t10.get("cum_5d_pct"), pct_c),
            cum_10d_pct=safe_float(t10.get("cum_10d_pct"), pct_c),
            net_5d_yi=safe_float(t10.get("net_5d_yi"), net_yi),
            top_days_5d=int(t10.get("top_days_5d") or 1),
            has_history=bool(t10.get("has_history")),
        )
        mainlines.append(
            {
                "theme_symbol": tsym,
                "theme_name": tname,
                "rank": idx + 1,
                "tier_tag": cls["tier_tag"],
                "trend_pos": cls["trend_pos"],
                "trend_evidence": {
                    "cum_5d_pct": cls["cum_5d_pct"],
                    "cum_10d_pct": cls["cum_10d_pct"],
                    "prior_9d_pct": cls["prior_9d_pct"],
                    "net_5d_yi": cls["net_5d_yi"],
                    "top_days_5d": cls["top_days_5d"],
                    "evidence_text": cls["evidence_text"],
                },
                "pct_chg": pct_c,
                "main_net_yi": net_yi,
                "zt_count": zt_cnt_theme,
                "strength": strength,
                "catalyst_reason": catalyst,
                "battle_summary": _compose_theme_battle_summary(tname, idx, roles, pct_c, cls["tier_tag"], cls["trend_pos"]),
                "roles": roles,
            }
        )

    stock_5d_map = load_stock_5d_metrics(db, quote_td)
    diffusion_map = build_diffusion_map(
        target_td=target_td,
        mainlines=mainlines,
        all_themes_today=themes_raw,
        theme_10d_stats=theme_10d_stats,
        mem_map=mem_map,
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=stock_5d_map,
    )

    # 6. Big-noodle & loss-effect traps + Tomorrow broken-board red-open watch pool
    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(
        lp_rows=lp_rows,
        snap_rows=snap_rows,
        yes_high_feedback=yesterday_high_feedback,
    )
    broken_board_watch = build_postmarket_broken_watch(
        yesterday_high_feedback=yesterday_high_feedback,
        broken_boards=broken_boards,
        lpy_clean=lpy_clean,
        sealed_syms=sealed_syms,
    )

    header = classify_days(observations, target_td, lpy_clean, local=False)
    payload = _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        **header,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=yesterday_high_feedback,
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        **briefing_sections(
            db, target_td, mainlines=mainlines, mem_map=mem_map, dir_map=dir_map,
            snap_by_sym=snap_by_sym, sealed=zt_by_sym, stage_key=header["stage_key"],
            space_dragons=space_dragons, broken_board_watch=broken_board_watch, broken_boards=broken_boards,
            limit_downs_and_nukes=limit_downs_and_nukes, deep_retrace_traps=deep_retrace_traps,
            metadata=metadata, lhb_stocks=lhb_stocks_raw, lhb_seats=lhb_seats_raw, hm_entries=hm_entries,
        ),
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )

    if rt is not None:
        rt.set_json(cache_key, payload, ttl_seconds=60.0)
    return payload
