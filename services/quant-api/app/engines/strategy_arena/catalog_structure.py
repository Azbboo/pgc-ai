"""Daily structures share tradability filters, with separate mutable parameter dictionaries."""

from typing import Any


def _structure(sid: str, name: str, short: str, tagline: str, **thresholds: float) -> dict[str, Any]:
    return {
        "strategy_id": sid,
        "strategy_track": "TREND_ROTATION",
        "name": name, "short_name": short, "tagline": tagline,
        "best_stages": ["start", "ferment", "diverge"],
        "quadrant": {
            "x_label": "距支撑位（%）", "y_label": "回调缩量（%）",
            "sweet_x": [0, 3.5], "sweet_y": [25, 65], "sweet_label": "缩量守稳支撑",
        },
        "default_params": {
            **thresholds,
            "min_amount_yi": 3.0, "min_close_pos": 0.55, "max_gain_10d_pct": 65.0,
            "max_scumbag_rate": 0.15, "max_noodle_20d": 1, "blocked_stages": [], "max_daily_picks": 3,
        },
    }


STRUCTURE_PRESETS = [
    _structure("chan_structure_buy", "缠论中枢二三买", "缠论二三买", "缩量守住中枢上沿或背驰低点，等底分型确认"),
    _structure("breakout_pullback_vcp", "真突破缩量回踩", "突破回踩", "放量突破收敛平台后，等一至五日内缩量回踩颈线", max_box_amp_pct=20.0),
]
