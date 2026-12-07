"""Offline DuckDB fallback panoramic review builder."""

from __future__ import annotations

from typing import Any

from app.domains.market.broken_board_rebound import build_postmarket_broken_watch
from app.domains.review.panoramic.assembler import _assemble_final_payload
from app.domains.review.panoramic.diffusion_map import build_diffusion_map, load_stock_5d_metrics
from app.domains.review.panoramic.flow_map import _build_flow_map
from app.domains.review.panoramic.helpers import _compute_day_temp_and_stage
from app.domains.review.panoramic.ladder_and_noodles import (
    _compose_theme_battle_summary,
    _compute_ladder_gaps,
    _derive_feel_tag,
    _format_space_dragons,
    _pick_local_roles_for_theme,
    _scan_noodles,
)
from app.engines.seat_authenticity import classify_theme_multiday
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import clamp, safe_div, safe_float


def _build_offline_panoramic(db: DuckDBClient, target_td: str) -> dict[str, Any]:
    """Deterministic fallback built purely from DuckDB tables (for offline mode & pytest)."""
    pulse_rows = db.fetchall_dicts(
        """
        SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, turnover_yi,
               limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
               promotion_rate, sentiment_temp, regime_label
        FROM market_pulse_daily
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 15
        """,
        [target_td],
    )
    if not pulse_rows:
        pulse_rows = db.fetchall_dicts(
            """
            SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, turnover_yi,
                   limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
                   promotion_rate, sentiment_temp, regime_label
            FROM market_pulse_daily
            ORDER BY trade_date DESC
            LIMIT 15
            """
        )
    pulse_rows = list(reversed(pulse_rows))

    snap_dates = [
        str(r["trade_date"])
        for r in db.fetchall_dicts(
            "SELECT DISTINCT trade_date FROM screener_daily_snapshot ORDER BY trade_date DESC LIMIT 10"
        )
    ]
    quote_td = target_td if target_td in snap_dates else (snap_dates[0] if snap_dates else target_td)

    cycle_15d: list[dict[str, Any]] = []
    prev_t: int | None = None
    prev_d: int | None = None
    prev_z: int | None = None
    cur_stage = ("ferment", "发酵", 2, "主线震荡走强 · 聚焦前排")
    cur_temp = 66
    latest_pulse = pulse_rows[-1] if pulse_rows else None

    for pr in pulse_rows:
        iso = str(pr["trade_date"])
        zt = int(pr.get("limit_up_cnt") or 0)
        dt = int(pr.get("limit_down_cnt") or 0)
        seal = safe_float(pr.get("seal_rate"), 75.0)
        brk_rate = round(max(0.0, 100.0 - seal), 1)
        max_b = int(pr.get("max_board") or 3)
        prom = safe_float(pr.get("promotion_rate"), 35.0)
        sh_pct = safe_float(pr.get("sh_pct"), 0.0)
        up_est = int(clamp(2600 + sh_pct * 950 + (zt - 60) * 14, 450, 5000))
        dn_est = max(120, 5300 - up_est)
        dr_est = int(max(1, brk_rate * 0.45))
        t, sk, sl, si, infl = _compute_day_temp_and_stage(
            up_cnt=up_est,
            down_cnt=dn_est,
            zt_cnt=zt,
            dt_cnt=dt,
            break_rate=brk_rate,
            max_board=max_b,
            l2_up_rate=prom,
            deep_retrace=dr_est,
            prev_temp=prev_t,
            prev_dt=prev_d,
            prev_zt=prev_z,
        )
        cycle_15d.append(
            {
                "iso": iso,
                "mmdd": iso[5:],
                "temp": t,
                "stage_key": sk,
                "stage_label": sl,
                "zt_count": zt,
                "dt_count": dt,
                "max_board": max_b,
                "break_rate": brk_rate,
                "deep_retrace": dr_est,
                "turnover_yi": round(safe_float(pr.get("turnover_yi"), 16000.0), 0),
                "up_count": up_est,
                "down_count": dn_est,
            }
        )
        prev_t, prev_d, prev_z = t, dt, zt
        cur_temp = t
        cur_stage = (sk, sl, si, infl)

    latest_c = cycle_15d[-1] if cycle_15d else {
        "up_count": 3200,
        "down_count": 2000,
        "zt_count": 72,
        "dt_count": 4,
        "max_board": 5,
        "break_rate": 24.0,
        "deep_retrace": 9,
        "turnover_yi": 17500.0,
    }
    prev_c = cycle_15d[-2] if len(cycle_15d) >= 2 else latest_c
    amt_diff = round(safe_float(latest_c["turnover_yi"]) - safe_float(prev_c["turnover_yi"]), 0)
    up_cnt = int(latest_c["up_count"])
    dn_cnt = int(latest_c["down_count"])
    zt_cnt = int(latest_c["zt_count"])
    dt_cnt = int(latest_c["dt_count"])
    brk_rate = safe_float(latest_c["break_rate"], 22.0)
    brk_cnt = int(round(safe_div(zt_cnt * brk_rate, max(1.0, 100.0 - brk_rate), 12.0)))
    max_b = int(latest_c["max_board"])
    l2_rate = safe_float((latest_pulse or {}).get("promotion_rate"), 36.0)
    dr_cnt = int(latest_c["deep_retrace"])

    # Pull local limit_pool_history & screener_daily_snapshot for space dragons, mainlines & noodles
    lp_rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
               lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
               COALESCE(d.industry, '核心板块') AS industry
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ? AND UPPER(lp.name) NOT LIKE '%ST%'
        ORDER BY lp.limit_times DESC, lp.first_time ASC
        """,
        [quote_td],
    )
    snap_rows = db.fetchall_dicts(
        """
        SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi,
               COALESCE(d.industry, '核心板块') AS industry
        FROM screener_daily_snapshot s
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
        WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%'
        """,
        [quote_td],
    )

    # Space dragons from local limit_pool_history or echelon_ladder_daily
    sealed = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    if not sealed:
        ech_rows = db.fetchall_dicts(
            """
            SELECT symbol, name, theme_name AS industry, board_count AS limit_times,
                   seal_time AS first_time, seal_amount_yi AS fd_amount_yi,
                   pct_chg, turnover_yi AS amount_yi, promotion_status
            FROM echelon_ladder_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM echelon_ladder_daily WHERE trade_date <= ?)
              AND board_count >= 1
            ORDER BY board_count DESC, pct_chg DESC
            """,
            [target_td],
        )
        sealed = [
            {**r, "open_times": 0, "is_break": r.get("promotion_status") == "BROKEN", "limit_type": "u"}
            for r in ech_rows
            if r.get("promotion_status") != "BROKEN"
        ]

    space_dragons = _format_space_dragons(sealed)
    ladder_gaps, gap_alert = _compute_ladder_gaps(sealed)

    # Themes from theme_rotation_daily or local snapshot industries
    tr_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi, catalyst_note
        FROM theme_rotation_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_rotation_daily WHERE trade_date <= ?)
        ORDER BY heat_score DESC, net_inflow_yi DESC
        LIMIT 6
        """,
        [target_td],
    )
    mainlines: list[dict[str, Any]] = []
    for idx, tr in enumerate(tr_rows):
        tname = str(tr["theme_name"])
        pct_c = round(safe_float(tr.get("sector_gain_pct"), 0.0), 2)
        net_yi = round(safe_float(tr.get("net_inflow_yi"), 0.0), 1)
        roles = _pick_local_roles_for_theme(snap_rows, sealed, tname)
        zt_c = sum(1 for r in roles if r["boards"] >= 1)
        # Query multi-day history from theme_rotation_daily if available
        hist_rows = db.fetchall_dicts(
            """
            SELECT trade_date, sector_gain_pct, net_inflow_yi, heat_score
            FROM theme_rotation_daily
            WHERE theme_id = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 10
            """,
            [str(tr["theme_id"]), target_td],
        )
        hist_asc = list(reversed(hist_rows))
        prior_rows = hist_asc[:-1]
        prior4 = prior_rows[-4:]
        last5 = hist_asc[-5:]
        cls = classify_theme_multiday(
            theme_name=tname,
            pct_today=pct_c,
            main_net_today_yi=net_yi,
            zt_count=zt_c,
            has_multi_board=any(r["boards"] >= 2 for r in roles),
            prior_4d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in prior4),
            prior_9d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in prior_rows),
            cum_5d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in last5),
            cum_10d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in hist_asc),
            net_5d_yi=sum(safe_float(h.get("net_inflow_yi")) for h in last5),
            top_days_5d=sum(1 for h in last5 if safe_float(h.get("heat_score")) >= 1),
            has_history=len(hist_asc) >= 4,
        )
        mainlines.append(
            {
                "theme_symbol": str(tr["theme_id"]),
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
                "zt_count": zt_c,
                "strength": round(safe_float(tr.get("heat_score"), 1.0) * 20000, 0),
                "catalyst_reason": str(tr.get("catalyst_note") or "主线资金回流共振"),
                "battle_summary": _compose_theme_battle_summary(tname, idx, roles, pct_c, cls["tier_tag"], cls["trend_pos"]),
                "roles": roles,
            }
        )

    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(lp_rows, snap_rows, [])

    pulse_metrics = {
        "up_count": up_cnt,
        "down_count": dn_cnt,
        "flat_count": max(0, 5350 - up_cnt - dn_cnt),
        "red_ratio_pct": round(safe_div(up_cnt, max(1, up_cnt + dn_cnt), 0.5) * 100.0, 1),
        "turnover_yi": round(safe_float(latest_c["turnover_yi"], 16000.0), 0),
        "turnover_diff_yi": amt_diff,
        "main_net_yi": round(amt_diff * 0.12, 1),
        "zt_count": zt_cnt,
        "break_count": brk_cnt,
        "break_rate_pct": round(brk_rate, 1),
        "dt_count": dt_cnt,
        "max_board": max_b,
        "one_word_count": min(10, max(1, zt_cnt // 12)),
        "one_word_yi": round(max(1.5, zt_cnt * 0.18), 1),
        "yes_zt_avg_pct": round((cur_temp - 48) * 0.12, 2),
        "yes_zt_open_pct": round((cur_temp - 50) * 0.08, 2),
        "yes_zt_red_rate": round(clamp(cur_temp * 0.85, 18.0, 92.0), 1),
        "yes_high_avg_pct": round((cur_temp - 45) * 0.15, 2),
        "l1_to_2_rate": round(l2_rate * 0.85, 1),
        "l2_up_rate": round(l2_rate, 1),
        "big_noodle_count": max(dr_cnt, len(deep_retrace_traps)),
        "feel_tag": _derive_feel_tag(cur_stage[0], round(safe_div(up_cnt, max(1, up_cnt + dn_cnt), 0.5) * 100.0, 1), round((cur_temp - 48) * 0.12, 2), dr_cnt),
    }

    dragon_tiger = {
        "data_date": target_td,
        "has_seat_detail": False,
        "summary_stats": {
            "total_stocks": 0,
            "hotmoney_buy_stocks": 0,
            "inst_buy_stocks": 0,
            "lasa_warn_stocks": 0,
            "suspect_warn_stocks": 0,
            "active_traders_count": 0,
            "high_conf_traders_count": 0,
        },
        "active_traders": [],
        "listed_stocks": [],
    }
    flow_map = _build_flow_map(target_td, dragon_tiger, mainlines, {})
    snap_by_sym = {str(r["symbol"]).upper(): r for r in snap_rows}
    zt_by_sym = {
        str(r["symbol"]).upper(): r
        for r in lp_rows
        if r.get("limit_type") == "u" and not r.get("is_break")
    }
    stock_5d_map = load_stock_5d_metrics(db, quote_td)
    diffusion_map = build_diffusion_map(
        target_td=target_td,
        mainlines=mainlines,
        all_themes_today=[],
        theme_10d_stats={},
        mem_map={},
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=stock_5d_map,
    )
    broken_board_watch = build_postmarket_broken_watch(
        yesterday_high_feedback=[],
        broken_boards=broken_boards,
        lpy_clean=[],
        sealed_syms=set(zt_by_sym.keys()),
    )

    return _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        stage_key=cur_stage[0],
        stage_label=cur_stage[1],
        stage_idx=cur_stage[2],
        inflection_tag=cur_stage[3],
        temperature=cur_temp,
        pulse_metrics=pulse_metrics,
        cycle_15d=cycle_15d,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=[],
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        dragon_tiger=dragon_tiger,
        flow_map=flow_map,
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )


