"""Read-only evidence tool executors for the ReAct Trading Agent (ADR-005 / R3)."""

from __future__ import annotations

from typing import Any

from app.connectors.meoz_flagship import fetch_stock_risk_and_fundamentals
from app.domains.sector.super_sectors import normalize_theme_key
from app.engines.strategy_arena import get_exit_profile
from app.services.intel_service import get_stock_intel_dossier
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _bar_close(bar: Any) -> float:
    if not isinstance(bar, dict):
        return 0.0
    raw = bar.get("c") if bar.get("c") is not None else bar.get("close")
    return safe_float(raw, 0.0)


def exec_stock_full_dossier(db: DuckDBClient, sym: str, user_id: str) -> dict[str, Any]:
    k = get_universal_kline(db, sym, period="day", range_key="6m")
    q = k.get("quote") or {}
    bars = k.get("bars") or []
    chip_bins = k.get("chip_bins") or []
    peak_chip = (
        round(safe_float(max(chip_bins, key=lambda b: b.get("weight", 0))["price"], 0.0), 2)
        if chip_bins
        else q.get("price")
    )
    c_now = safe_float(q.get("price"), 0.0)
    c_5d = _bar_close(bars[-6]) if len(bars) >= 6 else 0.0
    c_10d = _bar_close(bars[-11]) if len(bars) >= 11 else 0.0
    ret_5d = round(((c_now / c_5d) - 1.0) * 100.0, 2) if c_now > 0 and c_5d > 0 else 0.0
    ret_10d = round(((c_now / c_10d) - 1.0) * 100.0, 2) if c_now > 0 and c_10d > 0 else 0.0

    dossier = get_stock_intel_dossier(db, sym, user_id=user_id)
    lhb_full = dossier.get("lhb") or {}
    lhb = lhb_full.get("latest") or {}
    crowd = dossier.get("crowding") or {}
    anom = dossier.get("anomaly") or {}
    cats = [
        {"title": c.get("title"), "strength": c.get("strength")}
        for c in (dossier.get("catalysts") or [])[:3]
        if isinstance(c, dict)
    ]
    theme_flow: list[dict[str, Any]] = []
    latest_tf_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_daily_flow")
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
                WHERE UPPER(symbol) = ? AND level IN ('CONCEPT', 'INDUSTRY')
                ORDER BY trade_date DESC
                LIMIT 20
                """,
                [sym.upper()],
            )
        ]
        if not mem_pairs:
            mem_pairs = [
                (str(r["theme_code"]), str(r.get("theme_name") or r["theme_code"]))
                for r in db.fetchall_dicts(
                    """
                    SELECT theme_code, theme_name
                    FROM theme_kpl_members
                    WHERE UPPER(symbol) = ?
                    ORDER BY trade_date DESC
                    LIMIT 20
                    """,
                    [sym.upper()],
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
        WHERE UPPER(a.symbol) = ?
        ORDER BY a.trade_date DESC LIMIT 1
        """,
        [sym.upper()],
    )
    risk_meta: dict[str, Any] = {}
    try:
        rf = fetch_stock_risk_and_fundamentals(sym, str(k.get("latest_trade_date") or ""))
        risk_meta = {
            "is_st": bool(rf.get("is_st")),
            "is_suspended": bool(rf.get("is_suspended")),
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
        "symbol": sym,
        "name": k.get("name"),
        "industry": k.get("industry"),
        "price": q.get("price"),
        "pct_chg": q.get("pctChg"),
        "vol_mult": q.get("volMult"),
        "turnover_yi": q.get("turnoverYi"),
        "ma5": q.get("ma5"),
        "ma10": q.get("ma10"),
        "ma20": q.get("ma20"),
        "ma60": q.get("ma60"),
        "dif": q.get("dif"),
        "dea": q.get("dea"),
        "macd": q.get("macd"),
        "peak_chip_price": peak_chip,
        "ret_5d": ret_5d,
        "ret_10d": ret_10d,
        "crowd_label": crowd.get("signal_label"),
        "crowd_score": crowd.get("crowd_score"),
        "lhb_profile": lhb.get("seat_profile"),
        "lhb_net_yi": lhb.get("net_yi"),
        "lhb_buy_seats": (lhb_full.get("buy_seats") or [])[:3],
        "lhb_sell_seats": (lhb_full.get("sell_seats") or [])[:3],
        "catalysts": cats,
        "anomaly_risk": anom.get("risk_level"),
        "anomaly_room_pct": anom.get("room_to_trigger_pct"),
        "t1_safe_cap_price": anom.get("t1_safe_cap_price"),
        "dev_10d_pct": anom.get("dev_10d_pct"),
        "dev_30d_pct": anom.get("dev_30d_pct"),
        "theme_flow": theme_flow,
        "auction_snapshot": auc_row or {},
        "risk_and_fundamentals": risk_meta,
    }


def exec_auction_snapshot(db: DuckDBClient, arguments: dict[str, Any]) -> dict[str, Any]:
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
            WHERE UPPER(a.symbol) = ?
            ORDER BY a.trade_date DESC LIMIT 1
            """,
            [sym.upper()],
        )
        cand = db.fetchone_dict(
            """
            SELECT strategy_tags_json, hunter_score, sector_name, sector_score, dual_ai_prob, verdict_tier, dual_veto
            FROM auction_candidates_daily
            WHERE UPPER(symbol) = ?
            ORDER BY trade_date DESC LIMIT 1
            """,
            [sym.upper()],
        )
        return {"symbol": sym, "auction": row or {}, "matrix_candidate": cand or {}}
    top_themes = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS trade_date, theme_name, sector_score, strong_cnt, stock_count, auc_net
        FROM theme_auction_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_auction_daily)
        ORDER BY sector_score DESC, auc_net DESC LIMIT 6
        """
    )
    top_cands = db.fetchall_dicts(
        """
        SELECT symbol, name, hunter_score, dual_ai_prob, sector_name, sector_score, seal_state, verdict_tier
        FROM auction_candidates_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM auction_candidates_daily)
        ORDER BY dual_ai_prob DESC, hunter_score DESC LIMIT 8
        """
    )
    return {"top_themes": top_themes, "top_candidates": top_cands}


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
            "exit_mode_label": get_exit_profile(s["strategy_id"]).label,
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
    mems = db.fetchall_dicts(
        """
        SELECT memory_id, scope, lesson_type, emotion_stage, persona_id, title, lesson_text, weight
        FROM agent_episodic_memories
        WHERE is_active = TRUE
          AND (scope = 'PLATFORM' OR (scope = 'USER' AND user_id = ?))
        ORDER BY CASE WHEN emotion_stage = ? THEN 0 ELSE 1 END, weight DESC, created_at DESC
        LIMIT 4
        """,
        [user_id.strip(), stage],
    )
    clips = (
        db.fetchall_dicts(
            "SELECT title, ai_summary AS summary, author_name FROM intel_clips WHERE user_id = ? ORDER BY created_at DESC LIMIT 3",
            [user_id.strip()],
        )
        if user_id.strip()
        else []
    )
    return {"memories": mems, "personal_clips": clips}
