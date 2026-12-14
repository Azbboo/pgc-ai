"""One candidate per A-share, with independent, dated evidence for each market signal."""

from __future__ import annotations

from collections import Counter
from typing import Any

import duckdb

from app.domains.market.industry_history import industries_at
from app.domains.sector.membership import SECTOR_CODE_SQL
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]


def _rows(db: DuckDBClient, sql: str, params: list[Any]) -> list[Row]:
    try:
        return db.fetchall_dicts(sql, params)
    except duckdb.CatalogException:
        # An optional feed may not be installed in a reduced local snapshot.
        return []


def build_market_candidates(db: DuckDBClient, trade_date: str, catalysts: list[Row]) -> list[Row]:
    """Rank each feed independently, then merge tags without counting a ticker twice."""
    candidates: dict[str, Row] = {}

    def add(raw: str, tag: str = "", **fields: Any) -> None:
        sym = normalize_symbol(raw)
        if not sym or sym.startswith(("200", "900")):
            return
        ctx = candidates.setdefault(
            sym,
            {
                "symbol": sym,
                "market_sources": [],
                "boards": 0,
                "resonance_sector": "",
                "is_market_strong": False,
                "concepts": [],
                "strategy_hit": False,
                "lhb_positive": False,
            },
        )
        if tag and tag not in ctx["market_sources"]:
            ctx["market_sources"].append(tag)
            ctx["is_market_strong"] = True
        ctx.update(fields)

    ladder = _rows(
        db,
        """
        SELECT upper(symbol) AS symbol, greatest(limit_times,1) AS boards
        FROM limit_pool_history
        WHERE trade_date=? AND limit_type='u' AND is_break=FALSE
          AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
        QUALIFY row_number() OVER (PARTITION BY upper(symbol) ORDER BY limit_times DESC, fd_amount_yi DESC)=1
        ORDER BY limit_times DESC, fd_amount_yi DESC, symbol""",
        [trade_date],
    )
    for row in ladder[:14]:
        add(row["symbol"], f"涨停梯队·{row['boards']}板", boards=row["boards"])

    leaders = _rows(
        db,
        f"""
        WITH sectors AS (
            SELECT level, {SECTOR_CODE_SQL} AS code, sector_name, resonance_score
            FROM sector_universe_daily
            WHERE trade_date=? AND level IN ('CONCEPT','INDUSTRY')
              AND lifecycle_stage IN ('EMERGING','FERMENTING') AND trim(sector_name)<>''
            ORDER BY resonance_score DESC, level, code LIMIT 10
        ), members AS (
            SELECT level, {SECTOR_CODE_SQL} AS code, upper(symbol) AS sym
            FROM sector_member_map WHERE trade_date=? AND level IN ('CONCEPT','INDUSTRY')
        )
        SELECT m.sym, s.sector_name FROM sectors s JOIN members m USING (level,code)
        JOIN screener_daily_snapshot q ON upper(q.symbol)=m.sym AND q.trade_date=?
        WHERE q.pct_chg>=2.5 AND isfinite(q.pct_chg) AND q.close>0
          AND q.amount_yi>=1 AND isfinite(q.amount_yi)
          AND upper(q.name) NOT LIKE '%ST%' AND q.name NOT LIKE '%退%'
        QUALIFY row_number() OVER (PARTITION BY m.sym ORDER BY s.resonance_score DESC, s.code)=1
        ORDER BY s.resonance_score DESC, q.pct_chg DESC, q.amount_yi DESC, m.sym LIMIT 14""",
        [trade_date] * 3,
    )
    for row in leaders:
        add(row["sym"], f"主线共振·{row['sector_name']}", resonance_sector=row["sector_name"])

    # Only the original ranked picks are known on this day. Outcomes are settled later.
    for row in _rows(
        db,
        """
        SELECT upper(symbol) AS sym, industry FROM strategy_daily_picks
        WHERE trade_date=? AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
          AND grade <> 'AVOID'
        QUALIFY row_number() OVER (PARTITION BY upper(symbol) ORDER BY rank_idx, score DESC)=1
        ORDER BY rank_idx, score DESC, sym LIMIT 10""",
        [trade_date],
    ):
        add(row["sym"], "策略雷达", strategy_hit=True, industry=row["industry"])

    for row in _rows(
        db,
        """
        SELECT symbol, net_yi, seat_profile FROM intel_lhb_summary
        WHERE trade_date=? AND net_yi>0 AND isfinite(net_yi)
          AND coalesce(seat_profile,'') NOT LIKE '%拉萨%'
          AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
        ORDER BY net_yi DESC, symbol LIMIT 8""",
        [trade_date],
    ):
        add(
            row["symbol"],
            "龙虎榜净买",
            lhb_positive=True,
            lhb_net_yi=row["net_yi"],
            lhb_profile=row["seat_profile"],
        )

    for cat in catalysts:
        for symbol in cat.get("candidate_symbols") or []:
            add(symbol)
    if not candidates:
        return []

    try:
        industries = industries_at(db, trade_date)
    except duckdb.CatalogException:
        industries = {}
    # Include other same-day industry members when counting limit-up peers.
    universe = sorted(set(candidates) | {r["symbol"] for r in ladder})
    for row in _rows(
        db,
        """
        SELECT DISTINCT upper(symbol) AS sym, level, sector_name FROM sector_member_map
        WHERE trade_date=? AND level IN ('CONCEPT','INDUSTRY')
          AND upper(symbol) IN (SELECT unnest(?::VARCHAR[])) AND trim(sector_name)<>''
        ORDER BY sym, sector_name""",
        [trade_date, universe],
    ):
        sym = row["sym"]
        if row["level"] == "INDUSTRY":
            industries[sym] = row["sector_name"]
        elif sym in candidates:
            candidates[sym]["concepts"].append(row["sector_name"])

    counts = Counter(industries.get(row["symbol"]) for row in ladder)
    for sym, ctx in candidates.items():
        ctx["industry"] = industries.get(sym) or ctx.get("industry") or ""
        ctx["sec_zt"] = counts[ctx["industry"]] if ctx["industry"] and ladder else None
    return list(candidates.values())
