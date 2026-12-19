"""Every confirmed turn is timestamped by the third independent close."""

import json
from copy import deepcopy
from random import Random

import pytest

from app.engines.strategy_arena.chan_structure import (
    build_strict_strokes,
    compute_macd_series,
    detect_fractals,
    detect_pivots,
    evaluate_chan_buy_signal,
    merge_klines,
    stroke_macd_area,
)


def candles(points=(14, 10, 13, 11, 17, 14)):
    prices = [points[0] - 1, points[0]]
    for a, b in zip(points, points[1:], strict=False):
        prices.extend(a + (b - a) * step / 4 for step in range(1, 5))
    prices.append(points[-1] + 0.5)
    return [dict(trade_date=str(i), open=x - .1, high=x + .1, low=x - .2, close=x,
                 vol=100 if i <= 17 else 55, amount_yi=6) for i, x in enumerate(prices)]


def test_inclusion_follows_direction_and_right_confirmation_does_not_move():
    bars = candles()
    bars.insert(2, dict(bars[1], low=13.9, high=14.05))
    bars.insert(4, dict(bars[3], low=12.95, high=13.05))
    merged = merge_klines(bars)
    assert len(merged) == 23
    assert merged[1]["low"] == 13.9 and merged[2]["high"] == 13.05
    assert not detect_fractals(merge_klines(bars[:3]))
    assert detect_fractals(merged)[0] == detect_fractals(merge_klines(bars[:4]))[0]
    assert detect_fractals(merged)[0]["confirmed_idx"] == 3


def test_strict_strokes_and_positive_overlap():
    merged = merge_klines(candles())
    turns = detect_fractals(merged)
    strokes = build_strict_strokes(merged, turns)
    assert [s["direction"] for s in strokes] == ["down", "up", "down", "up", "down"]
    assert all(s["end_idx"] - s["start_idx"] >= 4 for s in strokes)
    assert not build_strict_strokes(merged, [turns[0], dict(turns[1], index=4)])
    assert not build_strict_strokes(merged, [turns[0], dict(turns[1], price=15)])
    extended = build_strict_strokes(merged, turns[:2] + [dict(turns[3], price=8)])
    assert len(extended) == 1 and extended[0]["low"] == 8
    assert detect_pivots(strokes[:3]) == [dict(zd=10.8, zg=13.1, end_stroke=2)]
    assert not detect_pivots([dict(low=1, high=2), dict(low=1, high=3), dict(low=2, high=4)])


@pytest.mark.parametrize(("points", "kind", "floor"), [
    ((14, 10, 13, 11, 17, 14), "buy3", 13.1),
    ((17, 10, 16, 9.9, 14, 11), "buy2", 9.7),
])
def test_buy_only_on_confirmation(points, kind, floor):
    bars = candles(points)
    assert evaluate_chan_buy_signal(bars[:-1]) is None
    s = evaluate_chan_buy_signal(bars)
    assert s["signal_type"] == kind and s["support_price"] == pytest.approx(floor)
    assert s["shrink_ratio_pct"] == 45
    assert not evaluate_chan_buy_signal(bars + [dict(bars[-1])])
    assert not evaluate_chan_buy_signal([dict(b, vol=85) if i > 17 else b for i, b in enumerate(bars)])
    bars[-1]["open"] = bars[-1]["close"]
    assert not evaluate_chan_buy_signal(bars)


def test_macd_first_step_and_divergence_are_strict():
    assert compute_macd_series([]) == []
    assert compute_macd_series([10, 11]) == pytest.approx([0, 2 * .8 * (2 / 13 - 2 / 27)])
    assert stroke_macd_area([-1, -2, 3, -4], 1, 3) == 6
    bars = candles((17, 10, 16, 9.9, 14, 11))
    hist = compute_macd_series([b["close"] for b in bars])
    assert 0 < stroke_macd_area(hist, 9, 13) < stroke_macd_area(hist, 1, 5)
    assert not evaluate_chan_buy_signal(candles((18, 10, 14, 9.5, 15, 11)))
    assert not evaluate_chan_buy_signal(candles((14, 10, 13, 11, 17, 13.3)))
    assert not evaluate_chan_buy_signal(candles((17, 10, 16, 9.9, 14, 9.9)))


@pytest.mark.parametrize("seed", [3, 17, 42])
def test_every_prefix_matches_frozen_online_readings_and_future_truncation(seed):
    bars = candles()
    rng = Random(seed)
    for i in range(23, 130):
        x = bars[-1]["close"] * rng.uniform(.96, 1.04)
        bars.append(dict(trade_date=str(i), open=x * .993, high=x * 1.01, low=x * .985,
                         close=x, vol=rng.randint(30, 180), amount_yi=9))
    frozen = deepcopy(bars)
    online = []
    stream = []
    full_turns = detect_fractals(merge_klines(bars))
    for t in range(100):
        stream.append(bars[t])
        online.append(deepcopy(evaluate_chan_buy_signal(stream)))
        assert detect_fractals(merge_klines(stream)) == [f for f in full_turns if f["confirmed_idx"] <= t]
    assert online[22]["signal_type"] == "buy3"
    for t in range(100):
        future = frozen[:t + 31]
        assert online[t] == evaluate_chan_buy_signal(future[:t + 1])
        assert online[t] == evaluate_chan_buy_signal(frozen[:t + 1])
    assert bars == frozen
    json.dumps(online, allow_nan=False)


def test_invalid_or_missing_prices_and_zero_volume_never_emit():
    assert not evaluate_chan_buy_signal([])
    for field, value in (("low", 0), ("high", float("nan")), ("close", float("inf")), ("vol", 0)):
        bars = candles()
        bars[18][field] = value
        assert not evaluate_chan_buy_signal(bars)
