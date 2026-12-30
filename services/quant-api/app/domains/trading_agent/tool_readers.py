"""Read-only evidence tool executors for the ReAct Trading Agent (ADR-005 / R3)."""

from __future__ import annotations

from datetime import UTC, date
from typing import Any

from duckdb import CatalogException

from app.connectors.meoz_flagship import fetch_stock_risk_and_fundamentals
from app.domains.auction.auction_projection import main_labels
from app.domains.auction.v6_evidence import BatchChanged
from app.domains.auction.v6_recovery import restore
from app.domains.market import sessions
from app.domains.market.chan_service import compact_chan, get_chan_overlay
from app.domains.research.memory_facade import public_cases
from app.domains.sector.super_sectors import normalize_theme_key
from app.domains.trading_agent.stock_evidence import intel_evidence, price_evidence
from app.domains.trading_agent.tool_readers_structure import capital_evidence, stock_structure, tail_snapshot
from app.engines.strategy_arena import get_exit_profile
from app.services.intel_service import get_stock_intel_dossier
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def get_stock_chan_structure(db: DuckDBClient, symbol: str, period: str = "day", adjust: str = "qfq") -> dict[str, Any]:
    if period not in ("day", "week", "month") or adjust not in ("qfq", "none"):
        return {"error": "周期或复权口径无效"}
    data = get_chan_overlay(db, symbol, period, adjust=adjust)
    return dict(symbol=data.symbol, trade_date=data.latest_trade_date,
                **compact_chan(data.model_dump(), period, data.adjust_mode, data.adj_applied))


def exec_stock_full_dossier(db: DuckDBClient, sym: str, user_id: str) -> dict[str, Any]:
    k = get_universal_kline(db, sym, period="day", range_key="6m")
    prices = price_evidence(k)
    as_of = prices["as_of"]
    result = {"symbol": sym, "name": k.get("name"), "industry": k.get("industry"), **prices}
    if not as_of:
        return {**result, **intel_evidence({}, ""), "auction_snapshot": {}, "theme_flow": [], "risk_and_fundamentals": {}}
    dossier = get_stock_intel_dossier(db, sym, as_of=as_of)
    theme_flow: list[dict[str, Any]] = []
    latest_tf_td = db.fetch_scalar("SELECT trade_date FROM theme_daily_flow WHERE trade_date = ? LIMIT 1", [as_of])
    if latest_tf_td:
        tf_all = db.fetchall_dicts(
            """
            SELECT theme_code, theme_name, pct_chg, mf_net_yi, cum_5d_pct, zt_cnt
            FROM theme_daily_flow
            WHERE trade_date = ?
            """,
            [str(latest_tf_td)],
        )
        tf_by_code = {str(r["theme_code"]): r for r in tf_all}
        tf_by_name = {
            normalize_theme_key(str(r.get("theme_name") or "")): r
            for r in tf_all
            if normalize_theme_key(str(r.get("theme_name") or ""))
        }
        mem_pairs: list[tuple[str, str]] = [
            (str(r["sector_code"]), str(r.get("sector_name") or r["sector_code"]))
            for r in db.fetchall_dicts(
                """
                SELECT sector_code, sector_name
                FROM sector_member_map
                WHERE UPPER(symbol) = ? AND trade_date = ? AND level IN ('CONCEPT', 'INDUSTRY')
                ORDER BY trade_date DESC
                LIMIT 20
                """,
                [sym.upper(), as_of],
            )
        ]
        if not mem_pairs:
            mem_pairs = [
                (str(r["theme_code"]), str(r.get("theme_name") or r["theme_code"]))
                for r in db.fetchall_dicts(
                    """
                    SELECT theme_code, theme_name
                    FROM theme_kpl_members
                    WHERE theme_code NOT LIKE 'KPLLIB:%' AND UPPER(symbol) = ? AND trade_date = ?
                    ORDER BY trade_date DESC
                    LIMIT 20
                    """,
                    [sym.upper(), as_of],
                )
            ]
        matched_tf: dict[str, dict[str, Any]] = {}
        for tcode, tname in mem_pairs:
            raw_code = tcode.removeprefix("KPL:").removeprefix("IND:")
            nk = normalize_theme_key(tname)
            hit = tf_by_code.get(tcode) or tf_by_code.get(raw_code) or (tf_by_name.get(nk) if nk else None)
            if hit:
                matched_tf[str(hit["theme_code"])] = {
                    "theme_name": hit["theme_name"],
                    "pct_chg": hit["pct_chg"],
                    "mf_net_yi": hit["mf_net_yi"],
                    "cum_5d_pct": hit["cum_5d_pct"],
                    "zt_cnt": hit["zt_cnt"],
                }
        theme_flow = sorted(matched_tf.values(), key=lambda x: -float(x.get("mf_net_yi") or 0.0))[:3]
    auc_row = db.fetchone_dict(
        """
        SELECT a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct, a.auc_net, a.kp_nuke_flag,
               f.seal_state, f.ztwme_0920, f.ztwme_0925
        FROM daily_auction a
        LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
        WHERE UPPER(a.symbol) = ? AND a.trade_date = ?
        ORDER BY a.trade_date DESC LIMIT 1
        """,
        [sym.upper(), as_of],
    )
    risk_meta: dict[str, Any] = {}
    try:
        rf = fetch_stock_risk_and_fundamentals(sym, as_of)
        risk_meta = {
            "is_st": rf.get("is_st"),
            "is_suspended": rf.get("is_suspended"),
            "pe_ttm": rf.get("pe_ttm"),
            "pb": rf.get("pb"),
            "roe": rf.get("roe"),
            "net_profit_yoy": rf.get("net_profit_yoy"),
            "latest_forecast": rf.get("latest_forecast"),
            "risk_alerts": (rf.get("risk_alerts") or [])[:5],
        }
    except Exception:
        risk_meta = {}
    return {
        **result, **intel_evidence(dossier, as_of),
        "theme_flow": theme_flow,
        "auction_snapshot": {**(auc_row or {}), **tail_snapshot(db,sym,as_of)},
        "structure": stock_structure(db,sym,as_of,prices.get("price")),
        "capital_camps": capital_evidence(db,sym,as_of),
        "risk_and_fundamentals": risk_meta,
    }


def _auction_day(db, at):
    bound = sessions.opening_limit(at)
    # The analytical snapshot and transactional ledger can be on separate stores.
    days = [
        db.fetch_scalar(f"SELECT MAX(trade_date) FROM {table} WHERE trade_date<=?", [bound])
        for table in ("daily_auction", "theme_auction_daily")
    ]
    try:
        days.append(db.fetch_scalar(
            "SELECT MAX(trade_date) FROM daily_auction_tick_features WHERE trade_date<=?", [bound]
        ))
    except CatalogException:
        pass  # Older read-only snapshots may predate the optional tick table.
    days.append(db.fetch_scalar(
        """SELECT MAX(trade_date) FROM auction_candidates_daily
           WHERE trade_date<=? AND is_frozen AND created_at<=?""",
        [bound, at.astimezone(UTC).replace(tzinfo=None)],
    ))
    return max((str(d)[:10] for d in days if d and sessions.session_day(date.fromisoformat(str(d)[:10]))),
               default=None)


def _auction_candidate(row, day):
    fields = ("symbol", "name", "dual_ai_prob", "sector_name", "sector_score", "seal_state",
              "verdict_tier", "dual_veto", "m_price", "auc_pct_chg", "tail_label", "tail_hard_block",
              "tail_60s_chg", "drop_from_0920_peak", "late_smash_zt")
    return dict({k: row[k] for k in fields if k in row}, trade_date=day,
                auction_score=row["hunter_score"], strategy_labels=main_labels(row.get("strategy_tags")))


def exec_auction_snapshot(db: DuckDBClient, arguments: dict[str, Any]) -> dict[str, Any]:
    at = sessions.now_cn()
    day = _auction_day(db, at)
    try:
        pool = restore(db, day, at)["candidates"] if day else []
    except BatchChanged:
        pool = []
    raw_sym = str(arguments.get("symbol") or "").strip()
    if raw_sym:
        sym = normalize_symbol(raw_sym)
        row = db.fetchone_dict(
            """
            SELECT CAST(a.trade_date AS VARCHAR) AS trade_date, UPPER(a.symbol) AS symbol, a.name,
                   a.m_price, a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct,
                   a.auc_net, a.kp_nuke_flag, f.seal_state, f.ztwme_0920, f.ztwme_0925
            FROM daily_auction a
            LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
            WHERE UPPER(a.symbol) = ? AND a.trade_date = ? LIMIT 1
            """,
            [sym.upper(), day],
        ) if day else None
        candidate = next((_auction_candidate(c, day) for c in pool if c["symbol"] == sym), {})
        if row and not candidate:
            tail = tail_snapshot(db, sym, day)
            row.update({k: tail[k] for k in ("tail_label", "hard_block", "tail_60s_chg",
                                              "drop_from_0920_peak", "late_smash_zt") if k in tail})
        return {"trade_date": day, "symbol": sym, "auction": row or {}, "matrix_candidate": candidate}
    themes = db.fetchall_dicts(
        """SELECT CAST(trade_date AS VARCHAR) AS trade_date, theme_name, sector_score, strong_cnt, stock_count, auc_net
           FROM theme_auction_daily WHERE trade_date=? ORDER BY sector_score DESC, auc_net DESC LIMIT 6""",
        [day],
    ) if day else []
    return {"trade_date": day, "top_themes": themes,
            "top_candidates": [_auction_candidate(c, day) for c in pool[:8]]}


def exec_sector_echelon(db: DuckDBClient, arguments: dict[str, Any]) -> dict[str, Any]:
    ind = str(arguments.get("industry") or "").strip()
    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM limit_pool_history")
    if latest_td:
        sql = (
            "SELECT d.industry, COUNT(*) AS zt_cnt FROM limit_pool_history lp "
            "JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol) "
            "WHERE lp.trade_date = ? AND lp.limit_type = 'u' AND lp.is_break = FALSE "
        )
        params: list[Any] = [latest_td]
        if ind:
            sql += "AND d.industry LIKE ? "
            params.append(f"%{ind}%")
        sql += "GROUP BY d.industry ORDER BY zt_cnt DESC LIMIT 8"
        rows = db.fetchall_dicts(sql, params)
    else:
        rows = []
    theme_flows = db.fetchall_dicts(
        """
        SELECT theme_name, pct_chg, mf_net_yi, cum_5d_pct, zt_cnt
        FROM theme_daily_flow
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_daily_flow)
        ORDER BY mf_net_yi DESC LIMIT 6
        """
    )
    return {"trade_date": str(latest_td or ""), "top_sectors": rows, "top_theme_flows": theme_flows}


def exec_sector_resonance_radar(db: DuckDBClient, arguments: dict[str, Any]) -> dict[str, Any]:
    """Return dual-engine 4D sector resonance Top 5 focus sectors, crowded warnings & core leaders."""
    from app.domains.sector.radar_service import get_dual_engine_sector_board

    lvl = str(arguments.get("level") or "SUPER").upper()
    if lvl not in ("SUPER", "INDUSTRY", "CONCEPT"):
        lvl = "SUPER"
    lim = max(3, min(15, int(safe_float(arguments.get("limit"), 8))))
    board = get_dual_engine_sector_board(db, level=lvl, limit=lim)

    def _compact(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "sector_code": row.get("sector_code", ""),
            "sector_name": row.get("sector_name", ""),
            "lifecycle_label": row.get("lifecycle_label", "轮动观察"),
            "resonance_score": row.get("resonance_score", 0.0),
            "red_ratio_pct": row.get("red_ratio_pct", 0.0),
            "rs_1d_pct": row.get("rs_1d_pct", 0.0),
            "rs_5d_pct": row.get("rs_5d_pct", 0.0),
            "vol_ratio_5d": row.get("vol_ratio_5d", 1.0),
            "zt_cnt": row.get("zt_cnt", 0),
            "etf_net_5d_yi": row.get("etf_net_5d_yi", 0.0),
            "reason_brief": row.get("reason_brief", ""),
            "core_leaders": [
                {
                    "symbol": c.get("symbol", ""),
                    "name": c.get("name", ""),
                    "pct_chg": c.get("pct_chg", 0.0),
                    "boards": c.get("boards", 0),
                }
                for c in (row.get("core_leaders") or [])[:4]
            ],
        }

    sectors = board.get("sectors") or []
    crowded = [_compact(s) for s in sectors if str(s.get("lifecycle_stage") or "").upper() == "CROWDED"][:3]
    return {
        "trade_date": board.get("trade_date", ""),
        "level": lvl,
        "focus_top5": [_compact(s) for s in (board.get("focus_top5") or [])[:5]],
        "crowded_warnings": crowded,
        "sectors": [_compact(s) for s in sectors[:lim]],
    }


def exec_strategy_arena_signals(db: DuckDBClient, arguments: dict[str, Any]) -> dict[str, Any]:
    from app.domains.strategy.query_service import get_strategy_arena_payload

    req_sid = str(arguments.get("strategy_id") or "resonance").strip() or "resonance"
    limit = max(1, min(15, int(safe_float(arguments.get("limit"), 8))))
    payload = get_strategy_arena_payload(db, strategy_id=req_sid, refresh=False)
    strategies_brief = [
        {
            "strategy_id": s["strategy_id"],
            "strategy_track": s.get("strategy_track", "SHORT_TERM"),
            "eval_horizon": s.get("eval_horizon", "T1_T3"),
            "name": s["name"],
            "suitability": s["suitability"],
            "exit_mode_label": get_exit_profile(s["strategy_id"], s.get("version_tag")).label,
            "today_hit_count": s.get("today_hit_count", 0),
            "win_rate": s["win_rate"],
            "avg_close_pct": s["avg_close_pct"],
            "avg_t10_pct": s.get("avg_t10_pct", 0.0),
            "avg_t20_pct": s.get("avg_t20_pct", 0.0),
            "big_noodle_rate": s["big_noodle_rate"],
            "portfolio_return_pct": s["portfolio_return_pct"],
        }
        for s in (payload.get("strategies") or [])[:15]
    ]
    picks_brief = [
        {
            "symbol": p["symbol"],
            "name": p["name"],
            "industry": p.get("industry", ""),
            "grade": p.get("grade", "A"),
            "score": p.get("score", 0),
            "price": p.get("price", 0),
            "pct_chg": p.get("pct_chg", 0),
            "signal_tag": p.get("signal_tag", ""),
            "reason_brief": p.get("reason_brief", ""),
            "levels": p.get("levels") or {},
        }
        for p in (payload.get("items") or [])[:limit]
    ]
    return {
        "trade_date": payload.get("trade_date", ""),
        "selected_strategy": (payload.get("selected_strategy") or {}).get("name", req_sid),
        "emotion": payload.get("emotion") or {},
        "pending_evolution_proposals": payload.get("pending_proposals", 0),
        "strategies": strategies_brief,
        "picks": picks_brief,
    }


def exec_user_portfolio_and_plan(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    if not user_id.strip():
        return {"authenticated": False, "watchlist": [], "research_pool": []}
    wl = db.fetchall_dicts(
        "SELECT symbol, group_name, origin_type FROM user_watchlists WHERE user_id = ? LIMIT 15",
        [user_id],
    )
    rp = db.fetchall_dicts(
        """
        SELECT p.symbol, p.name, p.ai_grade, p.strike_low, p.strike_high, p.stop_price,
               COALESCE(p.lifecycle_stage, 'WATCHING') AS lifecycle_stage,
               COALESCE(p.tp1_price, 0.0) AS tp1_price,
               COALESCE(p.trailing_stop, 0.0) AS trailing_stop,
               COALESCE(m.plan_status, 'READY') AS plan_status
        FROM user_research_pool p
        LEFT JOIN user_battle_plan_meta m ON m.user_id = p.user_id AND UPPER(m.symbol) = UPPER(p.symbol)
        WHERE p.user_id = ?
        ORDER BY p.analyzed_at DESC LIMIT 12
        """,
        [user_id],
    )
    return {"authenticated": True, "watchlist": wl, "research_pool": rp}


def exec_user_clips_and_memories(db: DuckDBClient, user_id: str, stage: str) -> dict[str, Any]:
    """The advisor shares only public case studies. Confirmed personal notes stay in the member UI."""
    mems = public_cases(db, user_id, stage, sessions.now_cn().date(), exact=True)
    return {"memories": mems, "personal_clips": []}
