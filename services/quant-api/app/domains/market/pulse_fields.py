"""Preserve observed zeros and flag missing values on the legacy numeric pulse contract."""

from __future__ import annotations

import json
import math
from typing import Any

from app.storage.duckdb_client import DuckDBClient

PULSE_KEYS = {
    "shClose": "sh_close", "shPct": "sh_pct", "cyPct": "cy_pct", "kcPct": "kc50_pct",
    "amtYi": "turnover_yi", "zt": "limit_up_cnt", "dt": "limit_down_cnt",
    "ceil": "max_board", "seal": "seal_rate", "consecTotal": "consec_board_total",
    "promRate": "promotion_rate", "temp": "sentiment_temp",
}
INDEX_KEYS = ("shClose", "shPct", "cyPct", "kcPct")


def observed(*values: object, positive: bool = False) -> float | None:
    """Return the first finite observation, including a measured zero."""
    for value in values:
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(number) and (not positive or number > 0):
            return number
    return None


def _legacy_missing(row: dict[str, Any]) -> set[str]:
    """Recognize old placeholder combinations without mutating or reclassifying checked records."""
    missing: set[str] = set()
    pct = (row["sh_pct"], row["cy_pct"], row["kc50_pct"])
    close = row["sh_close"]
    if close in (3300, 3350) and pct == (0, 0, 0):
        missing.update(INDEX_KEYS)
    elif close == 3350 and row.get("up_cnt") is not None and row.get("down_cnt") is not None:
        up, down = row["up_cnt"], row["down_cnt"]
        ratio = up / max(1, up + down) * 100 - 50
        if pct == tuple(round(ratio * scale, 2) for scale in (0.04, 0.07, 0.08)):
            missing.update(INDEX_KEYS)
    defaults = (
        row["limit_up_cnt"], row["limit_down_cnt"], row["seal_rate"],
        row["max_board"], row["consec_board_total"], row["promotion_rate"],
    ) == (80, 10, 72, 4, 15, 35)
    if row["turnover_yi"] == 15000 and (missing or defaults):
        missing.add("amtYi")
    if defaults:
        missing.update(("zt", "dt", "ceil", "seal", "consecTotal", "promRate", "temp"))
    return missing


def local_pulses(db: DuckDBClient, days: int, *, until: str | None = None) -> list[dict[str, Any]]:
    # p.* also supports old read-only snapshots that predate missing_fields_json.
    rows = db.fetchall_dicts(
        """SELECT p.*, e.up_cnt, e.down_cnt FROM market_pulse_daily p
           LEFT JOIN market_emotion_daily e ON p.trade_date = e.trade_date
           WHERE (? IS NULL OR p.trade_date <= ?) ORDER BY p.trade_date DESC LIMIT ?""",
        [until, until, days],
    )
    pulses = []
    for row in reversed(rows):
        raw = row.get("missing_fields_json")
        try:
            masks = json.loads(raw) if raw else None
        except (TypeError, ValueError):
            masks = None
        missing = {key for key in masks if isinstance(key, str)} if isinstance(masks, list) else _legacy_missing(row)
        iso = str(row["trade_date"])
        values = {
            key: None if key in missing else observed(row.get(column), positive=key in ("shClose", "amtYi"))
            for key, column in PULSE_KEYS.items()
        }
        pulses.append({"iso": iso, "checked": isinstance(masks, list), "d": row["mmdd_label"] or iso[5:], "regime": row["regime_label"], **values})
    return pulses
