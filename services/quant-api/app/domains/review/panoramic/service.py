"""Entrypoint service orchestrating live MeoZ fetch + DuckDB fallback for panoramic review."""

from __future__ import annotations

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
    _fetch_theme_window_10d as _fetch_theme_window_10d,
)
from app.domains.review.panoramic.helpers import (
    _iso_from_compact,
    _load_hotmoney_seat_dict,
)
from app.domains.review.panoramic.ladder_and_noodles import (
    _compute_ladder_gaps,
    _format_space_dragons,
    _scan_noodles,
)
from app.domains.review.panoramic.lhb_loader import directory_at, selected
from app.domains.review.panoramic.metadata import ReviewMetadata, review_metadata
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.infra.redis_client import get_redis_runtime
from app.infra.snapshot_cache import snapshot_cache
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

from .clean_mainlines import build_lines


def _default_review_date(db: DuckDBClient) -> str:
    latest = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if not latest:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    return str(latest or datetime.now(ZoneInfo("Asia/Shanghai")).date())


class _Drift(Exception):
    pass


def _unavailable(day, public, reason):
    from .focus_qualification import quota_policy
    from .focus_watchlist import render_focus

    base = dict(
        avoid_zone=[],
        risk_version=2,
        hard_blocked_symbols=[],
        soft_warning_symbols=[],
        blocked_symbols=[],
        quota_policy=quota_policy("unknown", "UNKNOWN", False),
    )
    focus = render_focus(base, [])
    if public:
        focus["ai_judge"] = dict(
            status=reason,
            note="收盘资料尚未核齐，暂停筛选。" if reason == "NOT_PUBLISHED" else "该时点没有可核实的收盘归档。",
        )
    return _assemble_final_payload(
        target_td=day,
        quote_td=day,
        **classify_days([], day, [], local=True),
        mainlines=[],
        space_dragons=[],
        yesterday_high_feedback=[],
        ladder_gaps=[],
        gap_alert="",
        capital_camps={},
        focus_watchlist=focus,
        dragon_tiger={},
        flow_map={},
        broken_boards=[],
        limit_downs_and_nukes=[],
        deep_retrace_traps=[],
    )


def get_hotmoney_panoramic_review(db, trade_date=None, settings=None, *, view_as_of=None, projection="internal"):
    from datetime import UTC, timedelta

    from app.domains.market import sessions

    from . import focus_ai_store as store
    from .focus_qualification import cutoff

    cfg = settings or get_settings()
    day = (trade_date or _default_review_date(db))[:10]
    now = sessions.now_cn()
    past = day < str(now.date())
    public = projection == "public"
    if view_as_of is not None and view_as_of.tzinfo is None:
        raise ValueError("观察时间需要时区")
    as_of = view_as_of.astimezone(UTC).replace(tzinfo=None) if view_as_of else None
    mode = "strict" if as_of else "historical" if past else "latest"
    connected = not past and not as_of and cfg.has_meoz_api_key()
    waiting = not past and not as_of and now.astimezone(UTC).replace(tzinfo=None) >= cutoff(day)

    def generation():
        return getattr(getattr(db, "olap", db), "snapshot_version", None)

    def load(attempt):
        gen = generation()
        try:
            head = store.published(db, day, as_of)
        except Exception:
            if as_of or waiting:
                return _unavailable(day, public, "UNAVAILABLE")
            payload = _build_offline_panoramic(db, day)
            if public:
                payload["focus_watchlist"]["ai_judge"] = dict(status="UNAVAILABLE", note="归档暂不可用")
            return payload
        if as_of:
            return store.project(db, head, public=public) if head else _unavailable(day, public, "UNARCHIVED")
        if not head and waiting:
            return _unavailable(day, public, "NOT_PUBLISHED")
        metadata = review_metadata(db, day, cutoff(day) + timedelta(microseconds=1))
        key = (
            "v6",
            day,
            "online" if connected else "local",
            mode,
            "latest",
            projection,
            store.RULES,
            metadata.fingerprint,
            gen,
            (head or {}).get("run_id", "NO_RUN"),
            (head or {}).get("input_digest", ""),
        )
        cache_key = "pgc:review:panoramic:" + ":".join(map(str, key))
        rt = get_redis_runtime(cfg) if metadata.cacheable and gen else None

        def compute():
            if rt is not None:
                hit = rt.get_json(cache_key)
                if isinstance(hit, dict) and hit.get("trade_date") == day:
                    return hit
            if head:
                current = None if past else _build_offline_panoramic(db, day, metadata)
                data = store.project(db, head, public=public, current=current)
            else:
                data = (
                    _build_panoramic(db, day, cfg, metadata)
                    if connected
                    else _build_offline_panoramic(db, day, metadata)
                )
                if public:
                    data["focus_watchlist"]["ai_judge"] = dict(
                        status="UNARCHIVED" if past else "NOT_PUBLISHED",
                        note="历史未归档，仅供复盘" if past else "当日收盘研判尚未发布",
                    )
            if generation() != gen or store.published(db, day) != head:
                raise _Drift
            if rt is not None:
                rt.set_json(cache_key, data, ttl_seconds=60.0)
            return data

        try:
            if not metadata.cacheable:
                return compute()
            result = snapshot_cache(
                db, "panoramic", key, compute, trade_date=day, swr=False, max_entries=8, postmarket_ttl_s=60
            )
            if generation() != gen or store.published(db, day) != head:
                raise _Drift
            return result
        except _Drift:
            if not attempt:
                return load(1)
            return _unavailable(day, public, "UNAVAILABLE")

    return load(0)


def _query(
    cfg: Settings,
    td_compact: str,
    apiname: str,
    params: dict[str, Any],
    force_history: bool = False,
) -> list[dict[str, Any]]:
    ad = get_meoz_adapter(cfg)
    try:
        return ad.query(apiname, params=params, task_id=f"hmrev-{apiname}-{td_compact}", force_history=force_history)
    except MeoZError:
        return []
    finally:
        ad.close()


def _load_session_evidence(
    db: DuckDBClient,
    cfg: Settings,
    target_td: str,
    pool: ThreadPoolExecutor,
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
    has_local_lp = (
        int(db.fetch_scalar("SELECT COUNT(*) FROM limit_pool_history WHERE trade_date = ?", [target_td]) or 0) > 0
    )
    if has_local_lp:
        lp_rows = db.fetchall_dicts(
            """
            SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
                   lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi
            FROM limit_pool_history lp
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
        observations,
        local_days(db, target_td, size=len(observations) + 1),
        target=target_td,
        sealed_max_board=sealed_max_board,
    )

    return observations, lp_rows


def _session_evidence(
    db: DuckDBClient,
    cfg: Settings,
    target_td: str,
    pool: ThreadPoolExecutor,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    # Only share the dated observations and limit pool. No themes, seats or review payload on the index path.
    return snapshot_cache(
        db,
        "session_evidence",
        (target_td,),
        lambda: _load_session_evidence(db, cfg, target_td, pool),
        trade_date=target_td,
        intraday_ttl_s=60,
        postmarket_ttl_s=60,
        max_entries=4,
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
        "emotion_score": header["temperature"],
        "stage_label": header["stage_label"],
        "zt_cnt": metrics["zt_count"],
        "dt_cnt": metrics["dt_count"],
        "max_board": metrics["max_board"],
        "broken_cnt": metrics["break_count"],
        "seal_rate": round(100 - rate, 1) if rate is not None else None,
        "promotion_rate": metrics["l2_up_rate"],
        "market_amount_yi": metrics["turnover_yi"],
    }


def _build_panoramic(
    db: DuckDBClient,
    target_td: str,
    cfg: Settings,
    metadata: ReviewMetadata | None = None,
) -> dict[str, Any]:
    metadata = metadata or review_metadata(db, target_td)
    if not cfg.has_meoz_api_key():
        return _build_offline_panoramic(db, target_td, metadata)

    td_compact = target_td.replace("-", "")

    _q = partial(_query, cfg, td_compact)
    # Parallel fetch of real MeoZ post-market hot-money datasets
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_lpy = pool.submit(_q, "limit_pool_yes", {"tradedate": td_compact})
        f_lp_ub = pool.submit(_q, "limit_pool", {"tradedate": td_compact, "type": "ub"})
        f_lhb_stk = pool.submit(_q, "longhubang_stock", {"tradedate": td_compact}, True)
        f_lhb_seat = pool.submit(_q, "longhubang_seat", {"tradedate": td_compact}, True)
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        f_hm_dict = (
            pool.submit(_load_hotmoney_seat_dict, cfg) if metadata.aliases_available and target_td == today else None
        )

        observations, lp_rows = _session_evidence(db, cfg, target_td, pool)
        lpy_raw = selected(f_lpy.result(), target_td)
        lp_ub_raw = selected(f_lp_ub.result(), target_td)
        lhb_stocks_raw = f_lhb_stk.result()
        lhb_seats_raw = f_lhb_seat.result()
        hm_entries = f_hm_dict.result() if f_hm_dict else []

    # Never classify a different day when the selected observation is missing.
    if not observations:
        return _build_offline_panoramic(db, target_td, metadata)

    # Local DuckDB lookups (full-market daily snapshot, limit_pool_history, theme members, stock directory)
    quote_td = target_td
    dir_map, industries = directory_at(db, target_td)

    snap_rows: list[dict[str, Any]] = []
    if quote_td:
        snap_rows = db.fetchall_dicts(
            """
            SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi
            FROM screener_daily_snapshot s
            WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            """,
            [quote_td],
        )
    for row in [*lp_rows, *snap_rows]:
        row["industry"] = industries.get(str(row["symbol"]).upper(), "A股")

    # Always merge real broken limit-up stocks from limit_pool(type="ub")
    existing_brk_syms = {
        normalize_symbol(str(r["symbol"])) for r in lp_rows if r.get("limit_type") == "u" and r.get("is_break")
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
        r for r in lpy_raw if "ST" not in str(r.get("name") or "").upper() and "退" not in str(r.get("name") or "")
    ]
    sealed_rows = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    sealed_syms = {normalize_symbol(str(r["symbol"])) for r in sealed_rows}
    yesterday_high_feedback = high_feedback(lpy_clean, sealed_syms)

    # 3. Space dragons & ladder gaps
    space_dragons = _format_space_dragons(sealed_rows)
    ladder_gaps, gap_alert = _compute_ladder_gaps(sealed_rows)

    snap_by_sym = {normalize_symbol(str(r["symbol"])): r for r in snap_rows}
    zt_by_sym = {normalize_symbol(str(r["symbol"])): r for r in sealed_rows}
    brk_by_sym = {
        normalize_symbol(str(r["symbol"])): r for r in lp_rows if r.get("limit_type") == "u" and r.get("is_break")
    }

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
    state = build_lines(db, target_td, header, zt_by_sym, brk_by_sym)
    state["limit_complete"] = bool(lp_rows)
    mainlines, mem_map = state["lines"], state["members"]
    sections = briefing_sections(
        db,
        target_td,
        industries=industries,
        mainlines=mainlines,
        mem_map=mem_map,
        dir_map=dir_map,
        snap_by_sym=snap_by_sym,
        sealed=zt_by_sym,
        stage_key=header["stage_key"],
        space_dragons=space_dragons,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
        metadata=metadata,
        state=state,
        lhb_stocks=lhb_stocks_raw,
        lhb_seats=lhb_seats_raw,
        hm_entries=hm_entries,
    )
    diffusion_map = build_diffusion_map(
        target_td=target_td,
        mainlines=mainlines,
        all_themes_today=state["themes"],
        theme_10d_stats=state["history"],
        mem_map=mem_map,
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=load_stock_5d_metrics(db, quote_td),
    )
    payload = _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        **header,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=yesterday_high_feedback,
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        **sections,
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )

    return payload
