"""Same-day, unadjusted prices from explicitly imported observations only."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.storage.duckdb_client import DuckDBClient


def minute_key(value: str) -> str | None:
    match = re.fullmatch(r"([0-9]{1,2}):([0-5][0-9])(?::00)?", value)
    if not match:
        return None
    hour, minute = map(int, match.groups())
    offset = hour * 60 + minute
    if not (570 <= offset <= 690 or 780 <= offset <= 900):
        return None
    return f"{hour:02}:{minute:02}"


def minute_snapshot(
    db: DuckDBClient, symbol: str, day: str, prev: float | None, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    clock = (now or datetime.now(ZoneInfo("Asia/Shanghai"))).astimezone(ZoneInfo("Asia/Shanghai"))
    if day > clock.date().isoformat() or date.fromisoformat(day).weekday() > 4:
        return []
    # Older, read-only snapshots have no origin field and can contain training examples.
    if not db.fetch_scalar(
        """SELECT COUNT(*) FROM information_schema.columns
           WHERE table_schema = 'main' AND table_name = 'intraday_vwap_bars' AND column_name = 'import_batch'"""
    ):
        return []
    until = clock.strftime("%H:%M") if day == clock.date().isoformat() else "15:00"
    rows = db.fetchall_dicts(
        """SELECT minute_label, price, vwap_price, vol_ratio
           FROM intraday_vwap_bars WHERE trade_date = ? AND symbol = ?
             AND import_batch IS NOT NULL AND import_batch <> '' AND minute_label <= ?
           ORDER BY minute_label""",
        [day, symbol, until],
    )
    results = []
    for row in rows:
        label = minute_key(row["minute_label"])
        price, avg, ratio = row["price"], row["vwap_price"], row["vol_ratio"]
        if not label or not all(v and math.isfinite(v) and v > 0 for v in (price, avg)):
            continue
        change = (price / prev - 1) * 100 if prev and math.isfinite(prev) and prev > 0 else None
        results.append({
            "time": label,
            "price": price,
            "vwap": avg,
            "volRatio": ratio if ratio is not None and math.isfinite(ratio) and ratio >= 0 else None,
            "pct": round(change, 2) if change is not None and math.isfinite(change) else None,
        })
    return results
