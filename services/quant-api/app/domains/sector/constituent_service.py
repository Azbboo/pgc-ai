"""Sector Constituent & Core-Leader Ranking Service (ADR-007 Phase 2).

Provides:
  - `attach_core_leaders`: attaches top-N active/leading stocks per sector row.
  - `query_sector_constituents`: returns ranked constituent stocks with 5D return,
    5D volume ratio, turnover, boards, and valuation metrics (read-only resilient).
"""

from __future__ import annotations

from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def attach_core_leaders(
    db: DuckDBClient,
    td_iso: str,
    rows: list[dict[str, Any]],
    defs_by_code: dict[str, dict[str, Any]],
    top_n: int = 5,
) -> None:
    """Attach top `top_n` active/leading stocks per sector for one-click K-line linkage."""
    if not rows or not td_iso:
        return
    bar_map = {
        str(r["symbol"]).upper(): r
        for r in db.fetchall_dicts(
            """
            SELECT UPPER(s.symbol) AS symbol, s.name, s.close, s.pct_chg, s.amount_yi,
                   COALESCE(d.industry, '') AS industry,
                   COALESCE(lp.limit_times, 0) AS boards
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            LEFT JOIN limit_pool_history lp
              ON lp.trade_date = s.trade_date AND UPPER(lp.symbol) = UPPER(s.symbol)
             AND lp.limit_type = 'u' AND lp.is_break = FALSE
            WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            """,
            [td_iso],
        )
    }
    for row in rows:
        mems = (defs_by_code.get(str(row["sector_code"])) or {}).get("members") or set()
        candidates = [bar_map[s] for s in mems if s in bar_map]
        candidates.sort(
            key=lambda x: (
                -(1 if int(x.get("boards") or 0) > 0 else 0),
                -int(x.get("boards") or 0),
                -(safe_float(x.get("pct_chg"), 0.0) + min(4.0, safe_float(x.get("amount_yi"), 0.0) * 0.15)),
            )
        )
        row["core_leaders"] = [
            {
                "symbol": str(c["symbol"]),
                "code": str(c["symbol"]).split(".")[0],
                "name": str(c["name"]),
                "industry": str(c.get("industry") or ""),
                "price": round(safe_float(c.get("close")), 2),
                "pct_chg": round(safe_float(c.get("pct_chg")), 2),
                "amount_yi": round(safe_float(c.get("amount_yi")), 2),
                "boards": int(c.get("boards") or 0),
            }
            for c in candidates[:top_n]
        ]


def query_sector_constituents(
    db: DuckDBClient,
    *,
    td_iso: str,
    level: str,
    sector_code: str,
    sector_name: str,
    members: list[str],
    limit: int = 40,
) -> dict[str, Any]:
    """Return ranked constituent stocks for a SUPER / INDUSTRY / CONCEPT sector."""
    if not members or not td_iso:
        return {
            "trade_date": td_iso,
            "level": level,
            "sector_code": sector_code,
            "sector_name": sector_name,
            "member_count": len(members),
            "items": [],
        }

    ph = ",".join(["?"] * len(members))
    params: list[Any] = [td_iso, *members, td_iso, max(1, min(100, int(limit)))]

    full_sql = f"""
        WITH ranked AS (
            SELECT s.trade_date, UPPER(s.symbol) AS symbol, s.name, s.close, s.pct_chg, s.vol, s.amount_yi,
                   ROW_NUMBER() OVER (PARTITION BY UPPER(s.symbol) ORDER BY s.trade_date DESC) AS rn
            FROM screener_daily_snapshot s
            WHERE s.trade_date <= ? AND UPPER(s.symbol) IN ({ph})
        ),
        cur AS (SELECT * FROM ranked WHERE rn = 1 AND trade_date = ?),
        p5 AS (
            SELECT symbol, AVG(vol) AS avg_vol5, MIN(CASE WHEN rn = 6 THEN close END) AS close_5d
            FROM ranked WHERE rn BETWEEN 2 AND 6 GROUP BY symbol
        )
        SELECT c.symbol, c.name, c.close, c.pct_chg, c.amount_yi,
               COALESCE(d.industry, '') AS industry,
               COALESCE(lp.limit_times, 0) AS boards,
               CASE WHEN p.avg_vol5 > 0 THEN ROUND(c.vol / p.avg_vol5, 2) ELSE 1.0 END AS vol_ratio_5d,
               CASE WHEN p.close_5d > 0 THEN ROUND(((c.close / p.close_5d) - 1.0) * 100.0, 2) ELSE c.pct_chg END AS ret_5d_pct,
               COALESCE(v.circ_mv_yi, 0.0) AS circ_mv_yi,
               COALESCE(v.pe_ttm, 0.0) AS pe_ttm,
               COALESCE(v.dv_ratio, 0.0) AS dv_ratio
        FROM cur c
        LEFT JOIN p5 p ON p.symbol = c.symbol
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = c.symbol
        LEFT JOIN daily_valuation v ON v.trade_date = c.trade_date AND UPPER(v.symbol) = c.symbol
        LEFT JOIN limit_pool_history lp
          ON lp.trade_date = c.trade_date AND UPPER(lp.symbol) = c.symbol
         AND lp.limit_type = 'u' AND lp.is_break = FALSE
        WHERE UPPER(c.name) NOT LIKE '%ST%' AND c.name NOT LIKE '%退%'
        ORDER BY boards DESC, (c.pct_chg + CASE WHEN c.amount_yi >= 5 THEN 2.5 ELSE 0 END) DESC, c.amount_yi DESC
        LIMIT ?
    """
    fallback_sql = f"""
        WITH ranked AS (
            SELECT s.trade_date, UPPER(s.symbol) AS symbol, s.name, s.close, s.pct_chg, s.vol, s.amount_yi,
                   ROW_NUMBER() OVER (PARTITION BY UPPER(s.symbol) ORDER BY s.trade_date DESC) AS rn
            FROM screener_daily_snapshot s
            WHERE s.trade_date <= ? AND UPPER(s.symbol) IN ({ph})
        ),
        cur AS (SELECT * FROM ranked WHERE rn = 1 AND trade_date = ?),
        p5 AS (
            SELECT symbol, AVG(vol) AS avg_vol5, MIN(CASE WHEN rn = 6 THEN close END) AS close_5d
            FROM ranked WHERE rn BETWEEN 2 AND 6 GROUP BY symbol
        )
        SELECT c.symbol, c.name, c.close, c.pct_chg, c.amount_yi,
               COALESCE(d.industry, '') AS industry,
               COALESCE(lp.limit_times, 0) AS boards,
               CASE WHEN p.avg_vol5 > 0 THEN ROUND(c.vol / p.avg_vol5, 2) ELSE 1.0 END AS vol_ratio_5d,
               CASE WHEN p.close_5d > 0 THEN ROUND(((c.close / p.close_5d) - 1.0) * 100.0, 2) ELSE c.pct_chg END AS ret_5d_pct,
               0.0 AS circ_mv_yi, 0.0 AS pe_ttm, 0.0 AS dv_ratio
        FROM cur c
        LEFT JOIN p5 p ON p.symbol = c.symbol
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = c.symbol
        LEFT JOIN limit_pool_history lp
          ON lp.trade_date = c.trade_date AND UPPER(lp.symbol) = c.symbol
         AND lp.limit_type = 'u' AND lp.is_break = FALSE
        WHERE UPPER(c.name) NOT LIKE '%ST%' AND c.name NOT LIKE '%退%'
        ORDER BY boards DESC, (c.pct_chg + CASE WHEN c.amount_yi >= 5 THEN 2.5 ELSE 0 END) DESC, c.amount_yi DESC
        LIMIT ?
    """
    try:
        rows = db.fetchall_dicts(full_sql, params)
    except Exception:
        rows = db.fetchall_dicts(fallback_sql, params)

    items = [
        {
            "symbol": str(r["symbol"]),
            "code": str(r["symbol"]).split(".")[0],
            "name": str(r["name"]),
            "industry": str(r.get("industry") or ""),
            "price": round(safe_float(r.get("close")), 2),
            "pct_chg": round(safe_float(r.get("pct_chg")), 2),
            "ret_5d_pct": round(safe_float(r.get("ret_5d_pct")), 2),
            "vol_ratio_5d": round(safe_float(r.get("vol_ratio_5d"), 1.0), 2),
            "amount_yi": round(safe_float(r.get("amount_yi")), 2),
            "boards": int(r.get("boards") or 0),
            "circ_mv_yi": round(safe_float(r.get("circ_mv_yi")), 1),
            "pe_ttm": round(safe_float(r.get("pe_ttm")), 1),
            "dv_ratio": round(safe_float(r.get("dv_ratio")), 2),
        }
        for r in rows
    ]
    return {
        "trade_date": td_iso,
        "level": level,
        "sector_code": sector_code,
        "sector_name": sector_name,
        "member_count": len(members),
        "items": items,
    }
