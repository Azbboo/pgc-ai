"""Local theme history and transparent industry observations for days without themes."""
from __future__ import annotations

from collections import defaultdict
from statistics import fmean
from typing import Any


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
