"""Left-to-right daily Chan structures. All indices refer to the supplied prefix."""

from __future__ import annotations

from collections.abc import Sequence
from math import isclose, isfinite
from typing import Any

Bar = dict[str, Any]


def _number(value: Any) -> float:
    try:
        x = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return x if isfinite(x) else 0.0


def merge_klines(bars: Sequence[Bar]) -> list[Bar]:
    """Only the unfinished right edge can merge. Keep the source indices of both extrema."""
    merged: list[Bar] = []
    upward = True
    for i, bar in enumerate(bars):
        high, low = _number(bar.get("high")), _number(bar.get("low"))
        if high < low or low <= 0:
            return []
        if merged:
            last = merged[-1]
            dh, dl = high - last["high"], low - last["low"]
            if (dh >= 0 >= dl) or (dh <= 0 <= dl):
                for key, price in (("high", high), ("low", low)):
                    if (price > last[key]) if upward else (price < last[key]):
                        last[key] = price
                        last[key + "_idx"] = i
                last["end_idx"] = i
                continue
            upward = dh > 0
        else:
            upward = _number(bar.get("close")) >= _number(bar.get("open"))
        merged.append(dict(high=high, low=low, start_idx=i, end_idx=i, high_idx=i, low_idx=i))
    return merged


def detect_fractals(merged: Sequence[Bar]) -> list[Bar]:
    """The third independent candle confirms a turn at its first close, even if later enlarged."""
    turns = []
    for j in range(1, len(merged) - 1):
        left, mid, right = merged[j - 1:j + 2]
        if left["high"] < mid["high"] > right["high"] and left["low"] < mid["low"] > right["low"]:
            kind, key = "top", "high"
        elif left["low"] > mid["low"] < right["low"] and left["high"] > mid["high"] < right["high"]:
            kind, key = "bottom", "low"
        else:
            continue
        turns.append(dict(kind=kind, index=j, raw_idx=mid[key + "_idx"], price=mid[key],
                          confirmed_idx=right["start_idx"]))
    return turns


def build_strict_strokes(merged: Sequence[Bar], fractals: Sequence[Bar]) -> list[Bar]:
    """Five independent candles inclusive. Only the open endpoint can extend."""
    points: list[Bar] = []
    for turn in fractals:
        if turn["index"] + 1 >= len(merged):
            continue
        if not points:
            points.append(turn)
            continue
        prior = points[-1]
        direction = 1 if turn["kind"] == "top" else -1
        if direction * (turn["price"] - prior["price"]) <= 0:
            continue
        if turn["kind"] == prior["kind"]:
            points[-1] = turn
        elif turn["index"] - prior["index"] >= 4:
            points.append(turn)
    return [
        dict(direction="up" if end["kind"] == "top" else "down",
             start_idx=start["raw_idx"], end_idx=end["raw_idx"], confirmed_idx=end["confirmed_idx"],
             high=max(start["price"], end["price"]), low=min(start["price"], end["price"]))
        for start, end in zip(points, points[1:], strict=False)
    ]


def detect_pivots(strokes: Sequence[Bar], *, include_confirmation: bool = False) -> list[Bar]:
    """An overlap ending on the open stroke can still move until another stroke follows."""
    pivots = []
    for i in range(2, len(strokes)):
        run = strokes[i - 2:i + 1]
        zd, zg = max(s["low"] for s in run), min(s["high"] for s in run)
        if zd < zg:
            pivot = dict(zd=zd, zg=zg, end_stroke=i)
            if include_confirmation:
                pivot["is_confirmed"] = i < len(strokes) - 1
            pivots.append(pivot)
    return pivots


def compute_macd_series(closes: Sequence[float]) -> list[float]:
    if not closes:
        return []
    fast = slow = _number(closes[0])
    dea = 0.0
    result = []
    for price in closes:
        c = _number(price)
        fast += (c - fast) * 2 / 13
        slow += (c - slow) * 2 / 27
        dif = fast - slow
        dea += (dif - dea) * 2 / 10
        result.append(_number(2 * (dif - dea)))
    return result


def stroke_macd_area(macd_hist: Sequence[float], start_idx: int, end_idx: int) -> float:
    """Absolute area of negative histogram bars on a downward stroke, both ends included."""
    if end_idx < max(start_idx, 0):
        return 0.0
    return _number(sum(max(0.0, -_number(x)) for x in macd_hist[max(0, start_idx):end_idx + 1]))


def _divergence(bars: Sequence[Bar], strokes: Sequence[Bar]) -> bool:
    first, lower = strokes[-5], strokes[-3]
    if lower["low"] >= min(s["low"] for s in strokes[:-3]) or strokes[-1]["low"] <= lower["low"]:
        return False
    hist = compute_macd_series([b["close"] for b in bars])
    earlier = stroke_macd_area(hist, first["start_idx"], first["end_idx"])
    recent = stroke_macd_area(hist, lower["start_idx"], lower["end_idx"])
    return 0 < recent < earlier


def evaluate_chan_buy_signal(bars_up_to_t: Sequence[Bar]) -> Bar | None:
    """Emit a fresh signal only on the actual confirmation session. No retrospective labels."""
    bars = bars_up_to_t
    if len(bars) < 23:
        return None
    last = bars[-1]
    o, h, low, c = (_number(last.get(k)) for k in ("open", "high", "low", "close"))
    if not 0 < low <= o < c <= h or c - low < 0.55 * (h - low):
        return None
    if any(_number(b.get("close")) <= 0 for b in bars):
        return None
    merged = merge_klines(bars)
    turns = detect_fractals(merged)
    if not turns or turns[-1]["kind"] != "bottom" or turns[-1]["confirmed_idx"] != len(bars) - 1:
        return None
    strokes = build_strict_strokes(merged, turns)
    if len(strokes) < 5 or strokes[-1]["confirmed_idx"] != len(bars) - 1:
        return None
    leave, pullback = strokes[-2:]
    if leave["direction"] != "up" or pullback["direction"] != "down":
        return None

    def volume(stroke: Bar) -> float:
        # Count the turning candle once, on the incoming stroke.
        vols = [_number(b.get("vol")) for b in bars[stroke["start_idx"] + 1:stroke["end_idx"] + 1]]
        return _number(sum(vols) / len(vols)) if vols and min(vols) > 0 else 0.0

    push, retrace = volume(leave), volume(pullback)
    if not 0 < retrace < push * 0.85:
        return None
    pivots = detect_pivots(strokes[-5:-2])
    pivot = pivots[-1] if pivots else {}
    zg = pivot.get("zg")
    if zg and leave["low"] <= zg < leave["high"] and zg < pullback["low"] <= zg * 1.08 and not isclose(pullback["low"], zg):
        kind, support, label = "buy3", zg, "日线三买确认，回踩不破中枢上沿"
    elif _divergence(bars, strokes):
        kind, support, label = "buy2", strokes[-3]["low"], "背驰二买确认，回踩守住一买低点"
    else:
        return None
    shrink = round(100 * (1 - retrace / push), 1)
    return dict(signal_type=kind, buy_type=kind, pivot_zd=pivot.get("zd"), pivot_zg=zg,
                support_price=support, shrink_ratio_pct=shrink, stroke_count=len(strokes),
                summary_cn=f"{label} {support:.2f} 元，回调缩量 {shrink:g}%，今日收阳。")
