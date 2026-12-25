"""板幅只调整波动相关门槛。金额、量比、涨停次数及原始观测值保持不变。"""

from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any, Literal

from app.engines.call_auction.seal_state_machine import board_limit_pct
from app.utils.math_safe import safe_float

ScaleMode = Literal["daily", "auction"]


def board_scale_for_symbol(symbol: str) -> float:
    return board_limit_pct(symbol) / 10.0


def daily_scale(symbol: str) -> float:
    return 1.0 + 0.5 * (board_scale_for_symbol(symbol) - 1.0)


def auction_scale(symbol: str) -> float:
    return 1.0 + 0.25 * (board_scale_for_symbol(symbol) - 1.0)


_VOLATILITY_KEYS = frozenset({
    "max_pct", "max_pre_10d_pct", "max_trend_5d_pct", "max_ret_20d", "max_gain_10d_pct",
    "max_atr_pct", "max_box_amp_pct", "max_prev_pct", "max_open_pct",
    "min_pct_chg", "max_pct_chg", "min_pullback_pct", "max_pullback_pct", "max_lower_shadow_pct",
    "max_pre_fb_10d_pct",
    *(f"{side}_ma{days}_dev_pct" for side in ("min", "max") for days in (5, 10, 20, 60, 120)),
})


def scale_params_for_symbol(
    params: dict[str, Any], symbol: str, *, scale_mode: ScaleMode = "daily",
) -> dict[str, Any]:
    """Do not compound scales across symbols or rescale already normalized DNA gates."""
    scale = auction_scale(symbol) if scale_mode == "auction" else daily_scale(symbol)
    return _scaled(deepcopy(params), scale)


class _Limits(Mapping):
    """Keep scalar reads cheap and detach mutable settings only when requested."""

    def __init__(self, values):
        self._values = values

    def __getitem__(self, key):
        value = self._values[key]
        return deepcopy(value) if isinstance(value, (list, dict, set, tuple)) else value

    def get(self, key, default=None):
        return self[key] if key in self._values else default

    def copy(self):
        return deepcopy(self._values)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


def daily_limits(params: dict[str, Any]) -> Callable[[str], Mapping[str, Any]]:
    """One evaluator invocation owns its three board scales, including the unscaled case."""
    snapshot = deepcopy(params)
    by_scale = {1.: _Limits(snapshot)}

    def limits(symbol: str) -> Mapping[str, Any]:
        nonlocal snapshot
        if params != snapshot:
            snapshot = deepcopy(params)
            by_scale.clear()
        scale = daily_scale(symbol)
        if scale not in by_scale:
            by_scale[scale] = _Limits(_scaled(snapshot, scale))
        return by_scale[scale]

    return limits


def _scaled(params: dict[str, Any], scale: float) -> dict[str, Any]:
    if scale == 1:
        return params
    scaled = params.copy()
    keys = _VOLATILITY_KEYS.intersection(params)
    if safe_float(params.get("min_pct")) < 0:
        keys = keys | {"min_pct"}
    for key in keys:
        if params[key] is not None:
            scaled[key] = round(safe_float(params[key]) * scale, 10)
    return scaled
