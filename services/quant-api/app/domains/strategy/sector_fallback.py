"""Causal sector & industry fallback helpers for Strategy Arena bundle loading.

Keeps `bundle_loader.py` modular and strictly under 500 lines while guaranteeing:
  - 5-trading-day backward-only `CONCEPT` inheritance when a session lacks concept rows
    (never overwriting same-day `INDUSTRY`/`SUPER`, never looking ahead to future dates).
  - Pre-history `stock_directory` industry fallback strictly before the earliest
    `stock_industry_history` observation date (never overwriting recorded revisions at or
    after `min_observed_at` and never leaking future industry reclassifications).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from app.domains.market.industry_history import CLOSE
from app.domains.market.sessions import confirmed_between, recent_sessions
from app.domains.strategy.compact_rows import SectorMemberRow, iter_olap_tuple_chunks
from app.engines.strategy_arena.as_of import Revisions
from app.storage.duckdb_client import DuckDBClient


def _safe_scalar(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> Any:
    try:
        return db.fetch_scalar(sql, params or [])
    except Exception:
        return None


def _safe_tuples(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    try:
        return db.fetchall_tuples(sql, params or [])
    except Exception:
        return []


def apply_pre_history_industry_fallback(
    db: DuckDBClient,
    result: Revisions[str],
    start: str,
    symbols: set[str] | None = None,
) -> Revisions[str]:
    """Backfill static industries strictly for dates before `stock_industry_history` baseline."""
    exists = _safe_scalar(
        db,
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name='stock_industry_history'",
    )
    if not exists:
        return result

    # Load each symbol's earliest valid observation to identify the bulk-history inception day
    # (resilient to isolated earlier rows) and avoid leaking later reclassifications backward.
    earliest_by_sym: dict[str, tuple[str, str]] = {}
    for sym_raw, ind_raw, obs_at in _safe_tuples(
        db,
        """
        SELECT UPPER(symbol), TRIM(COALESCE(industry, '')), observed_at
        FROM stock_industry_history
        WHERE isfinite(observed_at)
        QUALIFY row_number() OVER (PARTITION BY UPPER(symbol) ORDER BY observed_at ASC) = 1
        """,
    ):
        if obs_at is None:
            continue
        sym = str(sym_raw or "").strip().upper()
        if not sym:
            continue
        eff = (obs_at.date() + timedelta(days=int(obs_at.time() > CLOSE))).isoformat()
        ind = str(ind_raw or "").strip()
        earliest_by_sym[sym] = (eff, ind if ind and ind != "A股" else "")

    if not earliest_by_sym:
        return result

    eff_days = sorted(eff for eff, _ in earliest_by_sym.values())
    baseline_day = eff_days[(len(eff_days) - 1) // 2]
    if start >= baseline_day:
        return result

    dir_rows = _safe_tuples(
        db,
        "SELECT UPPER(symbol), TRIM(COALESCE(industry, '')) FROM stock_directory",
    )
    for sym_raw, ind_raw in dir_rows:
        sym = str(sym_raw or "").strip().upper()
        if not sym or (symbols is not None and sym not in symbols):
            continue
        first_rec = earliest_by_sym.get(sym)
        fallback_ind = first_rec[1] if first_rec is not None else str(ind_raw or "").strip()
        if not fallback_ind or fallback_ind == "A股":
            continue

        existing = result.history.get(sym)
        if existing:
            first_day = existing[0][0]
            if first_day <= start:
                continue
            # Never leak a future revision into `[baseline_day, first_day)` for symbols first
            # observed strictly after the history baseline inception day.
            if first_day > baseline_day and (first_rec is None or first_rec[0] > baseline_day):
                continue
            existing.insert(0, (start, fallback_ind))
        else:
            if first_rec is not None and first_rec[0] > baseline_day:
                continue
            result.record(sym, start, fallback_ind)
    return result


def load_symbol_sectors_with_concept_fallback(
    db: DuckDBClient,
    window_start: str,
    max_td: str,
    *,
    intern: Callable[[str], str],
    trade_dates: list[str] | None = None,
) -> dict[str, dict[str, list[Any]]]:
    """Load `sector_member_map` and causally inherit `CONCEPT` rows from up to 5 prior sessions."""
    symbol_sectors_by_date: dict[str, dict[str, list[Any]]] = {}
    concept_by_date: dict[str, dict[str, list[SectorMemberRow]]] = {}
    lookback_start = recent_sessions(window_start, 6)[0]

    try:
        for sec_chunk in iter_olap_tuple_chunks(
            db,
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, level, sector_code, sector_name,
                   parent_sector_id, UPPER(symbol) AS symbol, source
            FROM sector_member_map
            WHERE (trade_date BETWEEN ? AND ?)
               OR (trade_date >= ? AND trade_date < ? AND level = 'CONCEPT')
            """,
            [window_start, max_td, lookback_start, window_start],
        ):
            for td_raw, level_raw, sc_raw, sn_raw, ps_raw, sym_raw, src_raw in sec_chunk:
                td = intern(str(td_raw)[:10])
                level = intern(str(level_raw))
                sym = intern(str(sym_raw).upper())
                row = SectorMemberRow(
                    td,
                    level,
                    intern(str(sc_raw)),
                    intern(str(sn_raw or "")),
                    intern(str(ps_raw)) if ps_raw is not None else None,
                    sym,
                    intern(str(src_raw)) if src_raw is not None else None,
                )
                if td >= window_start:
                    symbol_sectors_by_date.setdefault(td, {}).setdefault(sym, []).append(row)
                if level == "CONCEPT":
                    concept_by_date.setdefault(td, {}).setdefault(sym, []).append(row)
    except Exception:
        return symbol_sectors_by_date

    if not concept_by_date:
        return symbol_sectors_by_date

    if trade_dates is not None:
        target_tds = sorted({d for d in trade_dates if window_start <= d <= max_td} | set(symbol_sectors_by_date))
    else:
        session_tds = {
            d.isoformat()
            for d in confirmed_between(date.fromisoformat(window_start), date.fromisoformat(max_td))
        }
        target_tds = sorted(set(symbol_sectors_by_date) | session_tds)

    concept_dates = sorted(concept_by_date)
    for td in target_tds:
        if td in concept_by_date:
            continue
        cutoff = recent_sessions(td, 6)[0]
        # Strictly backward-only within 5 prior trading sessions (`cutoff <= prev_td < td`).
        prev_td = max((d for d in concept_dates if cutoff <= d < td), default=None)
        if prev_td is None:
            continue
        td_interned = intern(td)
        day_bucket = symbol_sectors_by_date.setdefault(td_interned, {})
        for sym, rows in concept_by_date[prev_td].items():
            sym_bucket = day_bucket.setdefault(sym, [])
            for r in rows:
                sym_bucket.append(
                    SectorMemberRow(
                        td_interned,
                        r.level,
                        r.sector_code,
                        r.sector_name,
                        r.parent_sector_id,
                        r.symbol,
                        r.source,
                    )
                )

    return symbol_sectors_by_date
