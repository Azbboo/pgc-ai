"""Local theme history and transparent industry observations for days without themes."""
from __future__ import annotations

from collections import defaultdict
from statistics import fmean
from typing import Any

from app.storage.duckdb_client import DuckDBClient


def industry_sample(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    industries: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        name = row.get("industry")
        if name and name not in ("核心板块", "A股", "其他") and row["close"] > 0 and row["prev_close"] > 0:
            industries[name].append(row)
    summary = []
    for name, pool in industries.items():
        if len(pool) < 5:
            continue
        ranked = sorted(pool, key=lambda r: (-r["pct_chg"], -r["amount_yi"], r["symbol"]))
        summary.append({
            "name": name, "total": len(pool), "rise": sum(r["pct_chg"] > 0 for r in pool),
            "change": round(fmean(r["pct_chg"] for r in pool), 2),
            "leaders": [{k: r[k] for k in ("symbol", "name", "pct_chg")} for r in ranked[:6]],
        })
    return sorted(summary, key=lambda row: (-row["change"], -row["total"], row["name"]))[:4]


def theme_window(db: DuckDBClient, target: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows = db.fetchall_dicts(
        """WITH dates AS (SELECT DISTINCT trade_date FROM theme_rotation_daily
                          WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 5)
           SELECT theme_id, max(theme_name) FILTER (WHERE trade_date = ?) AS theme_name,
             max(sector_gain_pct) FILTER (WHERE trade_date = ?) AS pct_chg,
             max(net_inflow_yi) FILTER (WHERE trade_date = ?) AS net, sum(sector_gain_pct) AS gain
           FROM theme_rotation_daily JOIN dates USING (trade_date)
           GROUP BY theme_id HAVING count(sector_gain_pct) = 5 AND count(net_inflow_yi) = 5""",
        [target] * 4,
    )
    themes, history = [], {}
    for row in rows:
        if not row["theme_name"]:
            continue
        code = str(row["theme_id"])
        themes.append({"theme_symbol": code, "theme_name": row["theme_name"],
                       "pct_chg": row["pct_chg"], "main_net_amount": row["net"] * 1e8})
        history[code] = {"cum_5d_pct": row["gain"]}
    return themes, history
