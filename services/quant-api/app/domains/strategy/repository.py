"""PGC-AI v7.0 Strategy Arena Persistence, Multi-Horizon Verification, Self-Evolving Agent & 15:25 Scheduler Service."""

from __future__ import annotations

import gc
import json
import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.domains.market.emotion_service import strategy_inputs
from app.domains.strategy.bundle_loader import (
    apply_dynamic_qfq_to_bars,
    index_theme_flow_with_name_aliases,
    load_adr007_bundle_extras,
)
from app.engines.strategy_arena import (
    get_exit_profile,
    get_strategy_track,
    resolve_canonical_entry_price,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena_engine import (
    BUILTIN_UPGRADES,
    STRATEGY_CATALOG,
    MarketHistoryBundle,
    compute_pick_outcome,
    evaluate_strategy_on_date,
    simulate_dual_track_metrics,
)
from app.services.market_data_service import ensure_starter_directory
from app.services.screener_service import ensure_offline_screener_baseline
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.strategy_evolution")

_evo_lock = threading.Lock()
_bundle_load_lock = threading.Lock()
_last_bundle_cache: tuple[float, tuple[Any, ...], MarketHistoryBundle] | None = None


def clear_bundle_cache() -> None:
    """Clear the cached MarketHistoryBundle across repository & verification services."""
    global _last_bundle_cache
    with _bundle_load_lock:
        _last_bundle_cache = None


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def ensure_default_strategy_versions(db: DuckDBClient) -> list[dict[str, Any]]:
    """Idempotently seed v1.0 and migrate built-in v2.0 ACTIVE versions without overwriting user rollbacks."""
    if getattr(db, "read_only", False):
        return list_strategy_versions(db)

    now = datetime.now(UTC).replace(tzinfo=None)
    v1_ts = now - timedelta(seconds=1)
    existing_rows = db.fetchall_dicts(
        "SELECT version_id, strategy_id, status FROM strategy_versions"
    )
    by_sid: dict[str, list[dict[str, str]]] = {}
    existing_vids: set[str] = set()
    for r in existing_rows:
        vid = str(r["version_id"])
        sid = str(r["strategy_id"])
        existing_vids.add(vid)
        by_sid.setdefault(sid, []).append({"version_id": vid, "status": str(r["status"])})

    insert_rows: list[tuple[Any, ...]] = []
    archive_vids: list[str] = []

    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        track = get_strategy_track(sid)
        upgrade = BUILTIN_UPGRADES.get(sid)
        v1_vid = f"{sid}@v1.0"

        if sid not in by_sid:
            if upgrade:
                v2_tag = str(upgrade["version_tag"])
                v2_vid = f"{sid}@{v2_tag}"
                insert_rows.append(
                    (
                        v1_vid,
                        sid,
                        spec["name"],
                        "v1.0",
                        "",
                        "ARCHIVED",
                        json.dumps(upgrade["legacy_v1_params"], ensure_ascii=False),
                        json.dumps({}, ensure_ascii=False),
                        "初始标准实盘规则版本",
                        v1_ts,
                        v1_ts,
                        track,
                    )
                )
                insert_rows.append(
                    (
                        v2_vid,
                        sid,
                        spec["name"],
                        v2_tag,
                        v1_vid,
                        "ACTIVE",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        json.dumps({}, ensure_ascii=False),
                        str(upgrade["change_note"]),
                        now,
                        now,
                        track,
                    )
                )
            else:
                insert_rows.append(
                    (
                        v1_vid,
                        sid,
                        spec["name"],
                        "v1.0",
                        "",
                        "ACTIVE",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        json.dumps({}, ensure_ascii=False),
                        "初始标准实盘规则版本",
                        now,
                        now,
                        track,
                    )
                )
        elif upgrade:
            v2_tag = str(upgrade["version_tag"])
            v2_vid = f"{sid}@{v2_tag}"
            if v2_vid not in existing_vids:
                active_vids = {v["version_id"] for v in by_sid[sid] if v["status"] == "ACTIVE"}
                promote_v2 = active_vids == {v1_vid} or not active_vids
                if promote_v2 and v1_vid in active_vids:
                    archive_vids.append(v1_vid)
                insert_rows.append(
                    (
                        v2_vid,
                        sid,
                        spec["name"],
                        v2_tag,
                        v1_vid,
                        "ACTIVE" if promote_v2 else "ARCHIVED",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        json.dumps({}, ensure_ascii=False),
                        str(upgrade["change_note"]),
                        now,
                        now if promote_v2 else None,
                        track,
                    )
                )

    for vid in archive_vids:
        db.execute("UPDATE strategy_versions SET status = 'ARCHIVED' WHERE version_id = ?", [vid])

    if insert_rows:
        db.executemany(
            """
            INSERT OR IGNORE INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at, strategy_track)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            insert_rows,
        )
    return list_strategy_versions(db)


def list_strategy_versions(db: DuckDBClient, status_filter: str | None = None) -> list[dict[str, Any]]:
    where = "WHERE status = ?" if status_filter else ""
    params = [status_filter] if status_filter else None
    rows = db.fetchall_dicts(
        f"""
        SELECT version_id, strategy_id, strategy_name, version_tag, parent_version_id,
               status, params_json, summary_json, change_note, created_at, promoted_at
        FROM strategy_versions
        {where}
        ORDER BY strategy_id ASC, created_at DESC
        """,
        params,
    )
    out = []
    for r in rows:
        out.append(
            {
                "version_id": str(r["version_id"]),
                "strategy_id": str(r["strategy_id"]),
                "strategy_name": str(r["strategy_name"]),
                "strategy_track": get_strategy_track(str(r["strategy_id"])),
                "version_tag": str(r["version_tag"]),
                "parent_version_id": str(r.get("parent_version_id") or ""),
                "status": str(r["status"]),
                "params": _parse_json(r.get("params_json"), {}),
                "summary": _parse_json(r.get("summary_json"), {}),
                "change_note": str(r.get("change_note") or ""),
                "created_at": str(r.get("created_at") or ""),
                "promoted_at": str(r.get("promoted_at") or ""),
            }
        )
    return out


def load_market_history_bundle(
    db: DuckDBClient, max_days: int = 60, use_cache: bool = True, *, initialize: bool = True,
    as_of: str | None = None,
) -> MarketHistoryBundle:
    """Load up to `max_days` trading days of quotes, limit-pools, market pulse, LHB & hot ranks into RAM.

    Protected by a process-wide single-flight lock (`_bundle_load_lock`) so concurrent requests
    never build duplicate ~1GB bundles simultaneously, and frees stale cached bundles before rebuilding.
    """
    global _last_bundle_cache
    with _bundle_load_lock:
        if initialize and not getattr(db, "read_only", False):
            ensure_starter_directory(db)
            ensure_offline_screener_baseline(db)

        snap_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot") or 0)
        lim_sig = db.fetchone_dict(
            "SELECT COUNT(*) AS cnt, "
            "COALESCE(SUM(CASE WHEN is_break THEN 1 ELSE 0 END), 0) AS brk_cnt, "
            "COALESCE(SUM(fd_amount_yi), 0.0) AS fd_sum "
            "FROM limit_pool_history"
        ) or {}
        val_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM daily_valuation") or 0)
        adj_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM stock_adj_factors") or 0)
        cache_sig = (
            id(db),
            int(max_days), as_of,
            snap_cnt,
            int(lim_sig.get("cnt") or 0),
            int(lim_sig.get("brk_cnt") or 0),
            round(safe_float(lim_sig.get("fd_sum"), 0.0), 2),
            val_cnt,
            adj_cnt,
        )
        now = time.time()
        if use_cache and _last_bundle_cache is not None:
            ts, cached_sig, cached_bundle = _last_bundle_cache
            if cached_sig == cache_sig and (now - ts) < 90.0:
                return cached_bundle

        # Release stale cached bundle BEFORE building a new one so peak RSS never doubles
        if _last_bundle_cache is not None:
            _last_bundle_cache = None
            gc.collect()

        return _load_market_history_bundle_unlocked(db, max_days=max_days, cache_sig=cache_sig, now=now, as_of=as_of)


def _load_market_history_bundle_unlocked(
    db: DuckDBClient,
    *,
    max_days: int,
    cache_sig: tuple[Any, ...],
    now: float,
    as_of: str | None = None,
) -> MarketHistoryBundle:
    global _last_bundle_cache
    str_pool: dict[str, str] = {}

    def intern(val: str) -> str:
        return str_pool.setdefault(val, val)

    date_rows = db.fetchall_tuples(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [as_of or "9999-12-31", max_days],
    )
    dates = sorted([intern(str(r[0])[:10]) for r in date_rows if r and r[0]])
    del date_rows
    if not dates:
        return MarketHistoryBundle([], {}, {}, {}, {}, {}, {}, {}, {})

    min_td = dates[0]
    date_to_idx = {d: i for i, d in enumerate(dates)}

    # 1. Directory industry map
    if as_of:
        dir_rows = db.fetchall_tuples(
            """SELECT upper(symbol), min(sector_name) FROM sector_member_map
               WHERE trade_date=? AND level='INDUSTRY' AND sector_name<>''
               GROUP BY upper(symbol) HAVING count(DISTINCT sector_code)=1""", [as_of],
        )
    else:
        dir_rows = db.fetchall_tuples("SELECT UPPER(symbol), COALESCE(industry, 'A股') FROM stock_directory")
    industry_map = {intern(str(sym_raw).upper()): intern(str(ind_raw or "A股")) for sym_raw, ind_raw in dir_rows}
    del dir_rows

    # 2. Daily bars (tuple cursor + dict literal + string pooling eliminates 2x peak copy)
    bar_rows = db.fetchall_tuples(
        """
        SELECT CAST(s.trade_date AS VARCHAR) AS td, UPPER(s.symbol) AS symbol, s.name,
               s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.vol, s.amount_yi,
               COALESCE(
                   NULLIF(a.adj_factor, 0),
                   CASE WHEN s.adj_factor IS NOT NULL AND s.adj_factor > 0 AND ABS(s.adj_factor - 1.0) > 1e-6
                        THEN s.adj_factor ELSE NULL END
               ) AS adj_factor
        FROM screener_daily_snapshot s
        LEFT JOIN stock_adj_factors a ON a.trade_date = s.trade_date AND UPPER(a.symbol) = UPPER(s.symbol)
        WHERE s.trade_date BETWEEN ? AND ?
        ORDER BY s.trade_date ASC
        """,
        [min_td, dates[-1]],
    )
    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, name_raw, o_v, h_v, l_v, c_v, pc_v, pct_v, vol_v, amt_v, adj_v in bar_rows:
        td = intern(str(td_raw)[:10])
        if td not in date_to_idx:
            continue
        sym = intern(str(sym_raw).upper())
        c_raw = safe_float(c_v)
        item = {
            "trade_date": td,
            "symbol": sym,
            "name": intern(str(name_raw)),
            "open": safe_float(o_v),
            "high": safe_float(h_v),
            "low": safe_float(l_v),
            "close": c_raw,
            "raw_close": c_raw,
            "prev_close": safe_float(pc_v),
            "pct_chg": safe_float(pct_v),
            "vol": safe_float(vol_v),
            "amount_yi": safe_float(amt_v),
            "adj_factor": safe_float(adj_v, 0.0),
        }
        bars_by_date[td].append(item)
        bars_by_sym.setdefault(sym, {})[td] = item
    del bar_rows
    apply_dynamic_qfq_to_bars(bars_by_sym, dates)

    # 3. Limit pool history
    lim_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi
        FROM limit_pool_history
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, name_raw, lt_raw, brk_raw, ltimes_raw, fd_raw, ft_raw, ot_raw, c_v, pct_v, amt_v in lim_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        limits_by_date.setdefault(td, {})[sym] = {
            "symbol": sym,
            "name": intern(str(name_raw)),
            "limit_type": intern(str(lt_raw or "u")),
            "is_break": bool(brk_raw),
            "limit_times": int(ltimes_raw or 1),
            "fd_amount_yi": safe_float(fd_raw),
            "first_time": intern(str(ft_raw or "15:00")),
            "open_times": int(ot_raw or 0),
            "close": safe_float(c_v),
            "pct_chg": safe_float(pct_v),
            "amount_yi": safe_float(amt_v),
        }
    del lim_rows

    # 4. Market pulse daily
    pulse_by_date, emotion_by_date = strategy_inputs(db, dates)

    # 5. LHB summary & hot ranks
    lhb_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               buy_yi, sell_yi, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    lhb_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in lhb_rows:
        td = intern(str(r["td"])[:10])
        lhb_by_date.setdefault(td, {})[intern(str(r["symbol"]).upper())] = r
    del lhb_rows

    hot_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               MIN(rank_num) AS rank_num, MAX(rank_change) AS rank_change, MAX(heat_score) AS heat_score
        FROM intel_hot_ranks
        WHERE trade_date BETWEEN ? AND ?
        GROUP BY trade_date, UPPER(symbol)
        """,
        [min_td, dates[-1]],
    )
    hot_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in hot_rows:
        td = intern(str(r["td"])[:10])
        hot_by_date.setdefault(td, {})[intern(str(r["symbol"]).upper())] = r
    del hot_rows

    # 6. ADR-006 wide-table context (unified emotion, valuation, theme flow & KPL/JX members, seat win-rate)


    val_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               circ_mv_yi, free_mv_yi, total_mv_yi, turnover_rate, turnover_rate_f,
               volume_ratio, pe_ttm, pb, ps_ttm, dv_ratio
        FROM daily_valuation
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    valuation_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, cmv, fmv, tmv, tr, trf, vr, pe, pb, ps, dv in val_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        valuation_by_date.setdefault(td, {})[sym] = {
            "td": td,
            "symbol": sym,
            "circ_mv_yi": cmv,
            "free_mv_yi": fmv,
            "total_mv_yi": tmv,
            "turnover_rate": tr,
            "turnover_rate_f": trf,
            "volume_ratio": vr,
            "pe_ttm": pe,
            "pb": pb,
            "ps_ttm": ps,
            "dv_ratio": dv,
        }
    del val_rows

    tf_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name,
               close_idx, mf_net_yi, above_ma10, cum_5d_pct
        FROM theme_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    theme_flow_by_date = index_theme_flow_with_name_aliases(tf_rows)
    del tf_rows

    extras = load_adr007_bundle_extras(db, min_td, dates[-1], intern=intern)
    symbol_themes_by_date: dict[str, dict[str, list[tuple[str, str]]]] = {}
    seen_sym_th: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for td, sym_map in extras["symbol_sectors_by_date"].items():
        for sym, sec_list in sym_map.items():
            for sec in sec_list:
                if sec.get("level") in ("CONCEPT", "INDUSTRY"):
                    pair = (intern(str(sec["sector_code"])), intern(str(sec.get("sector_name") or sec["sector_code"])))
                    if pair not in seen_sym_th.setdefault((td, sym), set()):
                        seen_sym_th[(td, sym)].add(pair)
                        symbol_themes_by_date.setdefault(td, {}).setdefault(sym, []).append(pair)
    kpl_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               theme_code, theme_name
        FROM theme_kpl_members
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    for td_raw, sym_raw, tc_raw, tn_raw in kpl_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        tc = intern(str(tc_raw))
        pair = (tc, intern(str(tn_raw or tc)))
        if pair not in seen_sym_th.setdefault((td, sym), set()):
            seen_sym_th[(td, sym)].add(pair)
            symbol_themes_by_date.setdefault(td, {}).setdefault(sym, []).append(pair)
    del kpl_rows
    del seen_sym_th

    auc_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               m_price, auc_pct_chg, auc_amt, auc_vol, auc_vol_ratio,
               auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio, auc_net,
               auc_buy, auc_sell, kp_nuke_flag
        FROM daily_auction
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    auction_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, name_raw, mp, apc, aa, av, avr, atp, atpa, anet, abuy, asell, knf in auc_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        auction_by_date.setdefault(td, {})[sym] = {
            "td": td,
            "symbol": sym,
            "name": intern(str(name_raw or "")),
            "m_price": mp,
            "auc_pct_chg": apc,
            "auc_amt": aa,
            "auc_vol": av,
            "auc_vol_ratio": avr,
            "auc_to_pre_vol_pct": atp,
            "auc_to_pre_auc_vol_ratio": atpa,
            "auc_net": anet,
            "auc_buy": abuy,
            "auc_sell": asell,
            "kp_nuke_flag": knf,
        }
    del auc_rows

    fd_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               ztwme_0920, ztwme_0925, seal_state, fd_ratio
        FROM daily_auction_fd_frames
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    fd_frames_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, z20, z25, sstate, fdr in fd_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        fd_frames_by_date.setdefault(td, {})[sym] = {
            "td": td,
            "symbol": sym,
            "ztwme_0920": z20,
            "ztwme_0925": z25,
            "seal_state": intern(str(sstate)) if sstate is not None else None,
            "fd_ratio": fdr,
        }
    del fd_rows

    seat_winrate_map: dict[str, dict[str, Any]] = {}
    try:
        from app.domains.review.seat_analytics_service import get_cached_trader_winrate_map

        seat_winrate_map = {} if as_of else get_cached_trader_winrate_map(db, days=30)
    except Exception:
        seat_winrate_map = {}

    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map=industry_map,
        pulse_by_date=pulse_by_date,
        lhb_by_date=lhb_by_date,
        hot_by_date=hot_by_date,
        emotion_by_date=emotion_by_date,
        valuation_by_date=valuation_by_date,
        theme_flow_by_date=theme_flow_by_date,
        symbol_themes_by_date=symbol_themes_by_date,
        auction_by_date=auction_by_date,
        fd_frames_by_date=fd_frames_by_date,
        seat_winrate_map=seat_winrate_map,
        benchmark_by_date=extras["benchmark_by_date"],
        etf_flow_by_date=extras["etf_flow_by_date"],
        capital_flow_by_date=extras["capital_flow_by_date"],
        fundamental_risk_by_sym=extras["fundamental_risk_by_sym"],
        sector_universe_by_date=extras["sector_universe_by_date"],
        symbol_sectors_by_date=extras["symbol_sectors_by_date"],
    )
    _last_bundle_cache = (now, cache_sig, bundle)
    return bundle


def _persist_version_picks_and_outcomes(
    db: DuckDBClient,
    bundle: MarketHistoryBundle,
    version: dict[str, Any],
    *,
    force_rescan: bool = False,
    per_day_limit: int = 12,
) -> dict[str, Any]:
    """Backfill missing daily picks and refresh forward T+1/T+3/T+5 outcomes for a single strategy version."""
    if getattr(db, "read_only", False):
        return {"picks_written": 0, "outcomes_written": 0, "skipped": True}
    vid = version["version_id"]
    sid = version["strategy_id"]
    params = version["params"]

    window = bundle.evaluation_dates
    if not window:
        return {"picks": [], "metrics": {}}
    bounds = [vid, window[0], window[-1]]
    if not force_rescan:
        force_rescan = bool(db.fetch_scalar(
            """
            SELECT COUNT(*) FROM strategy_pick_outcomes
            WHERE version_id = ? AND trade_date BETWEEN ? AND ?
              AND (ABS(COALESCE(next_close_pct, 0)) > 100.0 OR ABS(COALESCE(next_high_pct, 0)) > 120.0)
            """,
            bounds,
        ))

    latest_td = window[-1]
    # Only replace the requested interval. Older outcomes are not pending just because the
    # worker loaded less history on this run. Refresh both tables for the latest session.
    sweep = bounds if force_rescan else [vid, latest_td, latest_td]
    existing_dates: set[str] = set()
    if not force_rescan:
        existing_dates = {
            str(r["td"])[:10]
            for r in db.fetchall_dicts(
                """SELECT DISTINCT trade_date AS td FROM strategy_daily_picks
                   WHERE version_id = ? AND trade_date BETWEEN ? AND ?""",
                bounds,
            )
        }
    target_dates = [d for d in window if d not in existing_dates or d == latest_td]

    pick_batch = []
    for td in target_dates:
        picks = evaluate_strategy_on_date(bundle, sid, params, td, limit=per_day_limit)
        d_obj = date.fromisoformat(td)
        for p in picks:
            pick_batch.append(
                (
                    d_obj,
                    vid,
                    sid,
                    p["symbol"],
                    p["name"],
                    p["industry"],
                    int(p.get("rank_idx") or 1),
                    safe_float(p["score"]),
                    p["grade"],
                    safe_float(p["price"]),
                    safe_float(p["pct_chg"]),
                    safe_float(p["amount_yi"]),
                    p["emotion_stage"],
                    int(p["emotion_temp"]),
                    p.get("sector_zt_count"),
                    json.dumps(p["factors"], ensure_ascii=False),
                    p["reason_brief"],
                )
            )
    for table in ("strategy_daily_picks", "strategy_pick_outcomes"):
        db.execute(f"DELETE FROM {table} WHERE version_id = ? AND trade_date BETWEEN ? AND ?", sweep)
    if pick_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_daily_picks
            (trade_date, version_id, strategy_id, symbol, name, industry, rank_idx,
             score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
             sector_zt_count, factors_json, reason_brief)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pick_batch,
        )

    # Warmup and earlier sessions must not enter the sample or be rewritten.
    saved_picks = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS trade_date, symbol, name, industry, rank_idx,
               score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
               sector_zt_count, factors_json, reason_brief
        FROM strategy_daily_picks
        WHERE version_id = ? AND trade_date BETWEEN ? AND ?
        ORDER BY trade_date ASC, rank_idx ASC
        """,
        bounds,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    profile = get_exit_profile(sid)
    outcome_batch = []
    entry_fix_batch: list[tuple[float, date, str, str]] = []
    combined_for_sim: list[dict[str, Any]] = []
    for sp in saved_picks:
        td = str(sp["trade_date"])[:10]
        sym = str(sp["symbol"])
        stored_entry = safe_float(sp["entry_close"])
        entry_mode = ""
        try:
            f_obj = json.loads(str(sp.get("factors_json") or "{}"))
            entry_mode = str(f_obj.get("entry_mode") or "")
        except Exception:
            entry_mode = ""
        entry_c = resolve_canonical_entry_price(
            bundle, sym, td, stored_entry, strategy_id=sid, entry_mode=entry_mode
        )
        if entry_c > 0 and stored_entry > 0 and abs(entry_c - stored_entry) / max(stored_entry, 0.01) > 0.02:
            entry_fix_batch.append((round(entry_c, 2), date.fromisoformat(td), vid, sym))
            sp["entry_close"] = round(entry_c, 2)
        out = compute_pick_outcome(bundle, sym, td, entry_c, strategy_id=sid, entry_mode=entry_mode)
        nxt_d = date.fromisoformat(out["next_trade_date"]) if out.get("next_trade_date") else None
        split_ret: float | None = None
        exit_rsn = ""
        if profile.mode == "split_trail" and entry_c > 0:
            ex = simulate_trade_exit_on_bundle(bundle, sym, td, entry_c, profile)
            if ex is not None:
                split_ret = safe_float(ex.get("net_ret_pct"), 0.0)
                exit_rsn = str(ex.get("exit_reason") or "")
        outcome_batch.append(
            (
                date.fromisoformat(td),
                vid,
                sid,
                sym,
                nxt_d,
                out.get("next_open_pct"),
                out.get("next_high_pct"),
                out.get("next_close_pct"),
                out.get("t3_max_pct"),
                out.get("t3_close_pct"),
                out.get("t5_max_pct"),
                out.get("t5_close_pct"),
                out.get("t10_max_pct"),
                out.get("t10_close_pct"),
                out.get("t20_max_pct"),
                out.get("t20_close_pct"),
                out.get("max_dd_20d_pct"),
                split_ret,
                exit_rsn,
                bool(out.get("is_big_noodle", False)),
                str(out.get("outcome_status") or "PENDING"),
                now,
            )
        )
        combined_for_sim.append(
            {
                **sp,
                "trade_date": td,
                **out,
                "split_trail_ret_pct": split_ret,
                "exit_reason": exit_rsn,
            }
        )

    if entry_fix_batch:
        db.executemany(
            "UPDATE strategy_daily_picks SET entry_close = ? WHERE trade_date = ? AND version_id = ? AND symbol = ?",
            entry_fix_batch,
        )
    if outcome_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_pick_outcomes
            (trade_date, version_id, strategy_id, symbol, next_trade_date,
             next_open_pct, next_high_pct, next_close_pct, t3_max_pct, t3_close_pct,
             t5_max_pct, t5_close_pct, t10_max_pct, t10_close_pct, t20_max_pct, t20_close_pct,
             max_dd_20d_pct, split_trail_ret_pct, exit_reason, is_big_noodle, outcome_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            outcome_batch,
        )

    metrics = simulate_dual_track_metrics(
        bundle,
        combined_for_sim,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
        strategy_id=sid,
    )
    metrics.update(start_date=window[0], end_date=window[-1], history_days=len(window))
    compact_summary = {k: v for k, v in metrics.items() if k != "equity_curve"}
    db.execute(
        "UPDATE strategy_versions SET summary_json = ? WHERE version_id = ?",
        [json.dumps(compact_summary, ensure_ascii=False), vid],
    )
    return {"picks": combined_for_sim, "metrics": metrics}


