"""Offline DuckDB fallback panoramic review builder."""

from __future__ import annotations

from typing import Any

from app.domains.market.broken_board_rebound import build_postmarket_broken_watch
from app.domains.market.sessions import prior_session
from app.domains.review.panoramic.assembler import _assemble_final_payload
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.diffusion_map import build_diffusion_map, load_stock_5d_metrics
from app.domains.review.panoramic.evidence import classify_days, high_feedback, local_days, previous_pool
from app.domains.review.panoramic.ladder_and_noodles import (
    _compute_ladder_gaps,
    _format_space_dragons,
    _scan_noodles,
)
from app.domains.review.panoramic.lhb_loader import directory_at
from app.domains.review.panoramic.metadata import ReviewMetadata
from app.storage.duckdb_client import DuckDBClient

from .clean_mainlines import build_lines
from .group_review import industry_sample


def _build_offline_panoramic(db: DuckDBClient, target_td: str, metadata: ReviewMetadata | None = None, *, capture=None, at=None) -> dict[str, Any]:
    """Deterministic fallback built purely from DuckDB tables (for offline mode & pytest)."""
    quote_td = target_td
    days = local_days(db, target_td)
    prior = prior_session(target_td)
    feedback = previous_pool(db, target_td, prior)
    header = classify_days(days, target_td, feedback, local=True)

    # Pull local limit_pool_history & screener_daily_snapshot for space dragons, mainlines & noodles
    lp_rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
               lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi
        FROM limit_pool_history lp
        WHERE lp.trade_date = ? AND (lp.limit_type='d' OR (UPPER(lp.name) NOT LIKE '%ST%' AND lp.name NOT LIKE '%退%'))
        ORDER BY lp.limit_times DESC, lp.first_time ASC
        """,
        [quote_td],
    )
    snap_rows = db.fetchall_dicts(
        """
        SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi
        FROM screener_daily_snapshot s
        WHERE s.trade_date = ?
        """,
        [quote_td],
    )

    dir_map, industries = directory_at(db, target_td)
    for row in [*lp_rows, *snap_rows]:
        row["industry"] = industries.get(str(row["symbol"]).upper(), "核心板块")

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

    by_symbol = {str(r["symbol"]).upper(): r for r in snap_rows if "ST" not in str(r.get("name")).upper() and "退" not in str(r.get("name"))}
    sealed_map = {str(r["symbol"]).upper(): r for r in sealed}
    failed_map = {str(r["symbol"]).upper(): r for r in lp_rows if r.get("is_break") and r.get("limit_type") == "u"}
    state=build_lines(db,target_td,header,sealed_map,failed_map,at=at)
    state["limit_complete"]=bool(lp_rows)
    mainlines,memberships=state["lines"],state["members"]
    high_rows = high_feedback(feedback, {str(r["symbol"]).upper() for r in sealed})
    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(lp_rows, snap_rows, high_rows)

    snap_by_sym = by_symbol
    zt_by_sym = {
        str(r["symbol"]).upper(): r
        for r in lp_rows
        if r.get("limit_type") == "u" and not r.get("is_break")
    }
    broken_board_watch = build_postmarket_broken_watch(
        yesterday_high_feedback=high_rows,
        broken_boards=broken_boards,
        lpy_clean=feedback,
        sealed_syms=set(zt_by_sym.keys()),
    )

    sections=briefing_sections(
            db, target_td, metadata=metadata,state=state,capture=capture, industries=industries, mainlines=mainlines, mem_map=memberships, dir_map=dir_map,
            snap_by_sym=snap_by_sym, sealed=zt_by_sym, stage_key=header["stage_key"],
            space_dragons=space_dragons, broken_board_watch=broken_board_watch, broken_boards=broken_boards,
            limit_downs_and_nukes=limit_downs_and_nukes, deep_retrace_traps=deep_retrace_traps,
        )
    stock_5d_map = load_stock_5d_metrics(db, quote_td) if memberships else {}
    themes, history = state["themes"],state["history"]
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
    result = _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        **header,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=high_rows,
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        **sections,
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )
    if not mainlines:
        result["industry_sample"] = industry_sample(snap_rows)
    return result
