"""Offline DuckDB fallback panoramic review builder."""

from __future__ import annotations

from typing import Any

from app.domains.market.broken_board_rebound import build_postmarket_broken_watch
from app.domains.review.panoramic.assembler import _assemble_final_payload
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.diffusion_map import build_diffusion_map, load_stock_5d_metrics
from app.domains.review.panoramic.evidence import classify_days, high_feedback, local_days, previous_pool
from app.domains.review.panoramic.group_review import industry_sample, theme_window
from app.domains.review.panoramic.ladder_and_noodles import (
    _compose_theme_battle_summary,
    _compute_ladder_gaps,
    _dissect_theme_roles,
    _format_space_dragons,
    _scan_noodles,
)
from app.domains.review.panoramic.metadata import ReviewMetadata
from app.domains.sector.membership import member_lists
from app.engines.seat_authenticity import classify_theme_multiday
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _build_offline_panoramic(db: DuckDBClient, target_td: str, metadata: ReviewMetadata | None = None) -> dict[str, Any]:
    """Deterministic fallback built purely from DuckDB tables (for offline mode & pytest)."""
    quote_td = target_td
    days = local_days(db, target_td)
    prior = next((day["iso"] for day in reversed(days) if day["iso"] < target_td), None)
    feedback = previous_pool(db, target_td, prior)
    header = classify_days(days, target_td, feedback, local=True)

    # Pull local limit_pool_history & screener_daily_snapshot for space dragons, mainlines & noodles
    lp_rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
               lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
               COALESCE(d.industry, '核心板块') AS industry
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ? AND UPPER(lp.name) NOT LIKE '%ST%' AND lp.name NOT LIKE '%退%'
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
        WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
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
            WHERE trade_date = ?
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
        WHERE trade_date = ?
        ORDER BY heat_score DESC, net_inflow_yi DESC
        LIMIT 6
        """,
        [target_td],
    )
    mainlines: list[dict[str, Any]] = []
    memberships = member_lists(db, target_td) if tr_rows else {}
    by_symbol = {str(r["symbol"]).upper(): r for r in snap_rows}
    sealed_map = {str(r["symbol"]).upper(): r for r in sealed}
    failed_map = {str(r["symbol"]).upper(): r for r in lp_rows if r.get("is_break") and r.get("limit_type") == "u"}
    for idx, tr in enumerate(tr_rows):
        tname = str(tr["theme_name"])
        pct_c = round(safe_float(tr.get("sector_gain_pct"), 0.0), 2)
        net_yi = round(safe_float(tr.get("net_inflow_yi"), 0.0), 1)
        symbols = memberships.get(str(tr["theme_id"]), [])
        roles = _dissect_theme_roles([by_symbol[s] for s in symbols if s in by_symbol], sealed_map, failed_map)
        zt_c = sum(1 for s in symbols if s in sealed_map)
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
                "strength": round(safe_float(tr.get("heat_score")), 2),
                "catalyst_reason": str(tr.get("catalyst_note") or "尚无可核对的催化消息"),
                "battle_summary": _compose_theme_battle_summary(tname, idx, roles, pct_c, cls["tier_tag"], cls["trend_pos"]),
                "roles": roles,
            }
        )

    high_rows = high_feedback(feedback, {str(r["symbol"]).upper() for r in sealed})
    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(lp_rows, snap_rows, high_rows)

    dir_map = {r["sym"]: r for r in db.fetchall_dicts("SELECT upper(symbol) AS sym, name, industry FROM stock_directory")}
    snap_by_sym = by_symbol
    zt_by_sym = {
        str(r["symbol"]).upper(): r
        for r in lp_rows
        if r.get("limit_type") == "u" and not r.get("is_break")
    }
    stock_5d_map = load_stock_5d_metrics(db, quote_td) if memberships else {}
    themes, history = theme_window(db, target_td) if memberships else ([], {})
    diffusion_map = build_diffusion_map(
        target_td=target_td,
        mainlines=mainlines,
        all_themes_today=themes,
        theme_10d_stats=history,
        mem_map=memberships,
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=stock_5d_map,
    )
    broken_board_watch = build_postmarket_broken_watch(
        yesterday_high_feedback=high_rows,
        broken_boards=broken_boards,
        lpy_clean=feedback,
        sealed_syms=set(zt_by_sym.keys()),
    )

    result = _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        **header,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=high_rows,
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        **briefing_sections(
            db, target_td, metadata=metadata, mainlines=mainlines, mem_map=memberships, dir_map=dir_map,
            snap_by_sym=snap_by_sym, sealed=zt_by_sym, stage_key=header["stage_key"],
            space_dragons=space_dragons, broken_board_watch=broken_board_watch, broken_boards=broken_boards,
            limit_downs_and_nukes=limit_downs_and_nukes, deep_retrace_traps=deep_retrace_traps,
        ),
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )
    if not mainlines:
        result["industry_sample"] = industry_sample(snap_rows)
    return result
