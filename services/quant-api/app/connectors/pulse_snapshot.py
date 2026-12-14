"""Normalize observed daily values and preserve missingness through the legacy numeric schema."""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import clamp, safe_float

_COLUMNS = {
    "sh_close": "shClose", "sh_pct": "shPct", "cy_pct": "cyPct", "kc50_pct": "kcPct",
    "turnover_yi": "amtYi", "limit_up_cnt": "zt", "limit_down_cnt": "dt", "seal_rate": "seal",
    "max_board": "ceil", "consec_board_total": "consecTotal", "promotion_rate": "promRate",
    "sentiment_temp": "temp",
}


def _observed(row: dict[str, Any], *aliases: str) -> float | None:
    for key in aliases:
        value = safe_float(row.get(key), math.nan)
        if math.isfinite(value):
            return value
    return None


def daily_observations(indices: list[dict[str, Any]], emotion: dict[str, Any]) -> dict[str, Any]:
    """Only derive the temperature if all four inputs exist, including reported zeros."""
    row: dict[str, Any] = {}
    for item in indices:
        symbol = str(item.get("symbol", "")).upper()
        if symbol in ("000001.SH", "000001", "SH000001"):
            row.update(sh_close=item.get("close"), sh_pct=item.get("pct_chg"))
        elif symbol in ("399006.SZ", "399006", "SZ399006"):
            row["cy_pct"] = item.get("pct_chg")
        elif symbol in ("000688.SH", "000688", "SH000688"):
            row["kc50_pct"] = item.get("pct_chg")
    zt = _observed(emotion, "u5", "limit_up_cnt", "zt_count")
    dt = _observed(emotion, "d3", "limit_down_cnt", "dt_count")
    height = _observed(emotion, "l17", "max_board", "highest_board")
    seal = _observed(emotion, "seal_rate")
    broken = _observed(emotion, "fp108")
    if seal is None and broken is not None and 0 <= broken <= 100:
        seal = round(100 - broken, 1)
    raw = _observed(emotion, "am")
    row.update(
        limit_up_cnt=zt, limit_down_cnt=dt, seal_rate=seal, max_board=height,
        consec_board_total=_observed(emotion, "consec_board_total"),
        promotion_rate=_observed(emotion, "l21", "l2up_rate", "promotion_rate"),
        turnover_yi=round(raw / 1e8, 1) if raw and raw > 1e6 else _observed(emotion, "turnover_yi", "total_amount_yi"),
    )
    if (zt is not None and dt is not None and height is not None and seal is not None
            and min(zt, dt, height, seal) >= 0 and seal <= 100):
        score = 35 + min(35, zt * .14) - min(25, dt * .8) + (seal - 65) * .45 + height * 2.2
        row["sentiment_temp"] = int(clamp(score, 8, 98))
    return row


def store_pulse(db: DuckDBClient, td: str, row: dict[str, Any]) -> bool:
    """No observation must not overwrite a previously observed trading day."""
    missing: list[str] = []
    values: list[int | float] = []
    explicit = row.get("missingFields") or []
    for key, label in _COLUMNS.items():
        n = _observed(row, key)
        if (n is None or label in explicit or (label in ("shClose", "amtYi") and n <= 0)
                or (not label.endswith("Pct") and n < 0) or (label in ("seal", "promRate", "temp") and n > 100)):
            missing.append(label)
            n = 0
        values.append(int(n) if label in ("zt", "dt", "ceil", "consecTotal", "temp") else n)
    if len(missing) == len(_COLUMNS):
        return False
    # Partial refreshes cannot replace a more complete snapshot with placeholders.
    if missing:
        existing = db.fetchall_dicts("SELECT missing_fields_json FROM market_pulse_daily WHERE trade_date = ?", [td])
        if existing:
            known_missing = set(json.loads(existing[0]["missing_fields_json"] or "[]"))
            if not set(missing).issubset(known_missing):
                return False
    regime = "待补齐" if "temp" in missing else str(row.get("regime_label") or "盘后快照")[:128]
    db.execute(
        """
        INSERT OR REPLACE INTO market_pulse_daily
        (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
         limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
         promotion_rate, sentiment_temp, regime_label, missing_fields_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [date.fromisoformat(td), row.get("mmdd_label") or td[5:], *values, regime, json.dumps(missing)],
    )
    return True
