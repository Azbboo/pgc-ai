"""Date-aligned index returns for portfolio and benchmark-only curves."""

from collections.abc import Iterable, Iterator
from typing import Any

from app.engines.strategy_arena.models import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
)
from app.utils.math_safe import clamp, safe_float


def benchmark_days(bundle: MarketHistoryBundle, timeline: Iterable[str]) -> Iterator[tuple[str, float, float]]:
    """Compound each session's own returns independently of the strategy entry time."""
    sh_eq = cy_eq = 100.0
    for td in timeline:
        pulse = bundle.pulse_by_date.get(td) or {}
        sh_eq *= clamp(1.0 + safe_float(pulse.get("sh_pct")) / 100.0, 0.5, 1.5)
        cy_eq *= clamp(1.0 + safe_float(pulse.get("cy_pct")) / 100.0, 0.5, 1.5)
        yield td, round(sh_eq - 100.0, 2), round(cy_eq - 100.0, 2)


def build_benchmark_curve(
    bundle: MarketHistoryBundle, equity_series: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Cover all strategy dates without borrowing holdings or signals from any strategy."""
    curves = [s["points"] for s in equity_series if s["points"]]
    if not curves:
        return []
    start = min(points[0]["trade_date"] for points in curves)
    end = max(points[-1]["trade_date"] for points in curves)
    timeline = (d for d in bundle.dates if start <= d <= end)
    curve = []
    for td, sh_ret, cy_ret in benchmark_days(bundle, timeline):
        i = bundle.date_to_idx[td]
        prior = bundle.pulse_by_date.get(bundle.dates[i - 1]) if i else None
        stage, temp = derive_emotion_stage_from_pulse(bundle.pulse_by_date.get(td), prior)
        curve.append({
            "trade_date": td,
            "mmdd": td[5:],
            "stage_key": stage,
            "stage_label": EMOTION_LABEL_MAP.get(stage, "待补"),
            "temp": temp,
            "pos_cap_pct": EMOTION_CAP_MAP.get(stage, 0),
            "picks_count": 0,
            "day_signal_pct": 0.0,
            "disc_return_pct": 0.0,
            "disc_equity_wan": 100.0,
            "raw_return_pct": 0.0,
            "sh_return_pct": sh_ret,
            "cy_return_pct": cy_ret,
        })
    return curve
