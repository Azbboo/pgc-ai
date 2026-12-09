"""Single-source-of-truth Market Emotion & Dual-Index Regime Reader (ADR-006)."""

from __future__ import annotations

from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_STAGE_TO_LABEL = {
    "ice": "冰点",
    "start": "启动",
    "ferment": "发酵",
    "climax": "高潮",
    "diverge": "分歧",
    "ebb": "退潮",
}


def normalize_stage_from_temp_or_regime(temp: int, regime_label: str = "") -> str:
    txt = str(regime_label or "")
    if "冰点" in txt or "退潮" in txt:
        return "ebb" if temp <= 28 else "ice"
    if "高潮" in txt:
        return "climax"
    if "发酵" in txt or "主升" in txt:
        return "ferment"
    if "启动" in txt or "回暖" in txt:
        return "start"
    if "分歧" in txt or "震荡" in txt:
        return "diverge"
    if temp >= 80:
        return "climax"
    if temp >= 64:
        return "ferment"
    if temp >= 48:
        return "start"
    if temp >= 36:
        return "diverge"
    return "ebb" if temp <= 24 else "ice"


def get_latest_market_emotion(
    db: DuckDBClient,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Read authoritative emotion cycle & dual-index regime from `market_emotion_daily` (with `market_pulse_daily` fallback)."""
    row: dict[str, Any] | None = None
    if trade_date:
        row = db.fetchone_dict(
            "SELECT * FROM market_emotion_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            [trade_date[:10]],
        )
    else:
        row = db.fetchone_dict("SELECT * FROM market_emotion_daily ORDER BY trade_date DESC LIMIT 1")

    if row:
        stage = str(row.get("emotion_stage") or "ferment")
        return {
            "trade_date": str(row["trade_date"]),
            "zt_cnt": int(row.get("zt_cnt") or 0),
            "dt_cnt": int(row.get("dt_cnt") or 0),
            "broken_cnt": int(row.get("broken_cnt") or 0),
            "up_cnt": int(row.get("up_cnt") or 0),
            "down_cnt": int(row.get("down_cnt") or 0),
            "seal_rate": round(safe_float(row.get("seal_rate"), 70.0), 1),
            "break_rate": round(safe_float(row.get("break_rate"), 30.0), 1),
            "promotion_rate": round(safe_float(row.get("promotion_rate"), 25.0), 1),
            "max_board": int(row.get("max_board") or 1),
            "deep_retrace_cnt": int(row.get("deep_retrace_cnt") or 0),
            "market_amount_yi": round(safe_float(row.get("market_amount_yi"), 15000.0), 1),
            "emotion_score": int(row.get("emotion_score") or 50),
            "emotion_stage": stage,
            "stage_label": str(row.get("stage_label") or _STAGE_TO_LABEL.get(stage, "发酵")),
            "sh_above_ma10": bool(row.get("sh_above_ma10", True)),
            "sh_above_ma20": bool(row.get("sh_above_ma20", True)),
            "cy_above_ma10": bool(row.get("cy_above_ma10", True)),
            "cy_above_ma20": bool(row.get("cy_above_ma20", True)),
            "index_regime": str(row.get("index_regime") or "NEUTRAL"),
            "source_mode": str(row.get("source_mode") or "emoindic_daily"),
        }

    # Offline/seed fallback from market_pulse_daily using identical stage normalization
    if trade_date:
        pulse = db.fetchone_dict(
            "SELECT * FROM market_pulse_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            [trade_date[:10]],
        )
    else:
        pulse = db.fetchone_dict("SELECT * FROM market_pulse_daily ORDER BY trade_date DESC LIMIT 1")

    if pulse:
        temp = int(pulse.get("sentiment_temp") or 50)
        stage = normalize_stage_from_temp_or_regime(temp, str(pulse.get("regime_label") or ""))
        sh_pct = safe_float(pulse.get("sh_pct"), 0.0)
        cy_pct = safe_float(pulse.get("cy_pct"), 0.0)
        idx_regime = "BULL" if (sh_pct >= 0 and cy_pct >= 0 and temp >= 52) else ("BEAR" if temp <= 32 else "NEUTRAL")
        seal_r = round(safe_float(pulse.get("seal_rate"), 70.0), 1)
        return {
            "trade_date": str(pulse["trade_date"]),
            "zt_cnt": int(pulse.get("limit_up_cnt") or 0),
            "dt_cnt": int(pulse.get("limit_down_cnt") or 0),
            "broken_cnt": 0,
            "up_cnt": 0,
            "down_cnt": 0,
            "seal_rate": seal_r,
            "break_rate": round(max(0.0, 100.0 - seal_r), 1),
            "promotion_rate": round(safe_float(pulse.get("promotion_rate"), 25.0), 1),
            "max_board": int(pulse.get("max_board") or 1),
            "deep_retrace_cnt": 0,
            "market_amount_yi": round(safe_float(pulse.get("turnover_yi"), 15000.0), 1),
            "emotion_score": temp,
            "emotion_stage": stage,
            "stage_label": _STAGE_TO_LABEL.get(stage, "分歧"),
            "sh_above_ma10": idx_regime != "BEAR",
            "sh_above_ma20": idx_regime != "BEAR",
            "cy_above_ma10": idx_regime != "BEAR",
            "cy_above_ma20": idx_regime != "BEAR",
            "index_regime": idx_regime,
            "source_mode": "market_pulse_fallback",
        }

    return {
        "trade_date": trade_date or "",
        "zt_cnt": 0,
        "dt_cnt": 0,
        "broken_cnt": 0,
        "up_cnt": 0,
        "down_cnt": 0,
        "seal_rate": 70.0,
        "break_rate": 30.0,
        "promotion_rate": 25.0,
        "max_board": 1,
        "deep_retrace_cnt": 0,
        "market_amount_yi": 15000.0,
        "emotion_score": 50,
        "emotion_stage": "ferment",
        "stage_label": "发酵",
        "sh_above_ma10": True,
        "sh_above_ma20": True,
        "cy_above_ma10": True,
        "cy_above_ma20": True,
        "index_regime": "NEUTRAL",
        "source_mode": "default",
    }


def get_rolling_market_emotion(db: DuckDBClient, *, days: int = 20) -> dict[str, dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT * FROM (
            SELECT * FROM market_emotion_daily ORDER BY trade_date DESC LIMIT ?
        ) sub
        ORDER BY trade_date ASC
        """,
        [max(1, int(days))],
    )
    return {str(r["trade_date"]): r for r in rows}
