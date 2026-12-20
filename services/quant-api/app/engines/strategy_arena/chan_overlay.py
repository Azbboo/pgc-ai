"""Causal Chan annotations. Compute against the entire dated history before clipping."""

from bisect import bisect_right
from collections.abc import Sequence
from math import isclose, isfinite
from operator import gt, lt
from typing import Any

from .chan_structure import build_strict_strokes, compute_macd_series, detect_fractals, merge_klines

Row = dict[str, Any]
SHORT = "当前周期K线数量不足，暂未形成完整缠论笔结构"
WATCH = "右侧结构仍在延伸中，未确认前不标注买卖点"
LABELS = {"buy1": "一买", "buy2": "二买", "buy3": "三买", "sell1": "顶背驰", "sell2": "二卖", "sell3": "三卖"}


def _valid(bars: Sequence[Row]) -> list[Row]:
    by_date = {}
    for i, b in enumerate(bars):
        try:
            h, low, c = (float(b[key]) for key in ("high", "low", "close"))
            o = float(b.get("open", c))
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        day = str(b.get("iso") or b.get("trade_date") or "")[:10]
        if len(day) == 10 and all(map(isfinite, (h, low, c, o))) and h >= low > 0 and c > 0 and o > 0:
            by_date[day] = dict(high=h, low=low, close=c, open=o, source=i, date=day)
    return [by_date[d] for d in sorted(by_date)]


def _strokes(bars: list[Row], merged: list[Row], turns: list[Row]) -> list[Row]:
    strict = build_strict_strokes(merged, turns)
    if not strict:
        return []
    hist = compute_macd_series([b["close"] for b in bars])
    by_raw = {p["raw_idx"]: p["index"] for p in turns}
    indices = [p["index"] for p in turns]
    result = []

    def append(a: int, b: int, start: float, end: float, lock: int | None, draft: bool = False):
        direction = 1 if end > start else -1
        area = sum((max(0.0, direction * v) for v in hist[a : b + 1]), 0.0)
        result.append(
            dict(
                valid_start_index=a,
                valid_end_index=b,
                start_idx=bars[a]["source"],
                end_idx=bars[b]["source"],
                start_date=bars[a]["date"],
                end_date=bars[b]["date"],
                direction="up" if direction > 0 else "down",
                start_price=start,
                end_price=end,
                high=max(start, end),
                low=min(start, end),
                macd_area=area if isfinite(area) else 0.0,
                is_developing=draft,
                is_confirmed=lock is not None,
                confirmed_index=bars[lock]["source"] if lock is not None else None,
                confirmed_date=bars[lock]["date"] if lock is not None else None,
            )
        )

    for k, s in enumerate(strict):
        up = s["direction"] == "up"
        end = s["high" if up else "low"]
        j = by_raw[s["end_idx"]]
        lock = None
        if k + 1 < len(strict):
            # The final reverse endpoint may have replaced an earlier qualifying turn.
            # Recover the first accepted opposite turn, never the time of its last extension.
            for t in range(bisect_right(indices, j + 3), len(turns)):
                p = turns[t]
                if p["index"] + 2 >= len(merged):
                    break
                if (
                    (p["kind"] == "bottom" and p["price"] < end)
                    if up
                    else (p["kind"] == "top" and p["price"] > end)
                ):
                    lock = merged[p["index"] + 2]["start_idx"]
                    break
        append(s["start_idx"], s["end_idx"], s["low" if up else "high"], end, lock)

    a = strict[-1]["end_idx"]
    if a + 1 < len(bars):
        down = strict[-1]["direction"] == "up"
        field = "low" if down else "high"
        b = (min if down else max)(range(a + 1, len(bars)), key=lambda i: bars[i][field])
        start, end = result[-1]["end_price"], bars[b][field]
        if (down and end < start) or (not down and end > start):
            append(a, b, start, end, None, True)
    return result


def _pivots(strokes: list[Row]) -> list[Row]:
    result = []
    active = None
    origin = 0
    for i, s in enumerate(strokes):
        if active is not None:
            if s["low"] <= active["zg"] and s["high"] >= active["zd"]:
                active.update(
                    end_stroke=i,
                    valid_end_index=s["valid_end_index"],
                    end_index=s["end_idx"],
                    end_date=s["end_date"],
                    dd=min(active["dd"], s["low"]),
                    gg=max(active["gg"], s["high"]),
                    stroke_count=active["stroke_count"] + 1,
                )
                continue
            if not s["is_confirmed"]:
                break  # A provisional departure can still retrace into this same box.
            active.update(closed_by_stroke=i, is_extending=False)
            active, origin = None, i
        if i < origin + 2:
            continue
        a = strokes[i - 2]
        run = strokes[i - 2 : i + 1]
        zd, zg = max(r["low"] for r in run), min(r["high"] for r in run)
        if zd < zg:
            active = dict(
                pivot_id=f"p-{a['start_date'] or a['start_idx']}",
                start_stroke=i - 2,
                end_stroke=i,
                valid_start_index=a["valid_start_index"],
                valid_end_index=s["valid_end_index"],
                start_index=a["start_idx"],
                end_index=s["end_idx"],
                start_date=a["start_date"],
                end_date=s["end_date"],
                zd=zd,
                zg=zg,
                dd=min(r["low"] for r in run),
                gg=max(r["high"] for r in run),
                is_confirmed=all(r["is_confirmed"] for r in run),
                stroke_count=3,
                closed_by_stroke=None,
                is_extending=True,
            )
            result.append(active)
    return result


def _volume_note(bars: Sequence[Row], leave: Row, test: Row) -> str:
    def average(stroke: Row) -> float:
        try:
            values = [float(b.get("vol")) for b in bars[stroke["start_idx"] + 1 : stroke["end_idx"] + 1]]
        except (TypeError, ValueError, OverflowError):
            return 0
        return sum(values) / len(values) if values and all(isfinite(v) and v > 0 for v in values) else 0

    push, pullback = average(leave), average(test)
    if isfinite(push) and 0 < pullback < push:
        return f"，缩量 {100 * (1 - pullback / push):.1f}%"
    return ""


def _signals(strokes: list[Row], pivots: list[Row], bars: Sequence[Row]) -> tuple[list[Row], list[Row]]:
    signals, pairs = [], []

    def emit(
        s: Row, side: str, n: int, stop: float, reason: str, pivot_id: str, shrink: float | None = None
    ) -> Row:
        price = s["end_price"]
        verb = "跌破" if side == "buy" else "突破"
        kind = side + str(n)
        sid = f"{kind}-{s['end_date'] or s['end_idx']}"
        item = dict(
            signal_id=sid,
            kind=kind,
            side=side,
            label_cn=LABELS[kind],
            anchor_date=s["end_date"],
            anchor_index=s["end_idx"],
            confirmed_date=s["confirmed_date"],
            confirmed_index=s["confirmed_index"],
            price=price,
            invalidation_price=stop,
            reason_cn=reason,
            invalidation_cn=f"{verb} {stop:.2f} 元失效",
            pivot_id=pivot_id,
            divergence_pair_id=f"d-{sid}" if shrink is not None else None,
            area_shrink_pct=shrink,
        )
        signals.append(item)
        return item

    first = {}
    # Activate at the first stroke after the initial three. The final box extrema
    # include later extensions, possibly even the very move we are evaluating.
    ready = {p["start_stroke"] + 3: p for p in pivots if p["is_confirmed"]}
    pivot = None
    for k, s in enumerate(strokes):
        if not s["is_confirmed"]:
            break
        if k < 3:
            continue
        prev = strokes[k - 1]
        if k in ready:
            pivot = ready[k]
            initial = strokes[k - 3 : k]
            causal_dd = min(r["low"] for r in initial)
            causal_gg = max(r["high"] for r in initial)
        elif pivot is None:
            continue
        elif k - 1 <= pivot["end_stroke"]:
            causal_dd = min(causal_dd, prev["low"])
            causal_gg = max(causal_gg, prev["high"])
        buy = s["direction"] == "down"
        side, edge = ("buy", "low") if buy else ("sell", "high")
        price = s[edge]

        beyond = lt if buy else gt
        # Compare the move entering this box with the same-direction move outside it.
        a = pivot["start_stroke"]
        if strokes[a]["direction"] != s["direction"]:
            a = a - 1 if a else a + 1
        enter = strokes[a]
        ref = causal_dd if buy else causal_gg
        if (
            beyond(price, ref)
            and beyond(price, enter[edge])
            and 0 < s["macd_area"] < enter["macd_area"] * 0.95
        ):
            shrink = round(100 * (1 - s["macd_area"] / enter["macd_area"]), 1)
            note = "底背驰，跌破前低，绿柱" if buy else "顶背驰，突破前高，红柱"
            first[k] = item = emit(
                s, side, 1, price, f"{note}面积萎缩 {shrink:g}%", pivot["pivot_id"], shrink
            )
            pairs.append(
                dict(
                    pair_id=item["divergence_pair_id"],
                    signal_id=item["signal_id"],
                    kind="bullish" if buy else "bearish",
                    area_shrink_pct=shrink,
                    start_date=enter["start_date"],
                    first_end_date=enter["end_date"],
                    second_start_date=s["start_date"],
                    end_date=s["end_date"],
                    first_area=enter["macd_area"],
                    second_area=s["macd_area"],
                )
            )
        # A retest belongs to its first signal even if the rebound formed another box.
        prior = first.get(k - 2)
        if prior and beyond(prior["price"], price):
            emit(s, side, 2, prior["price"], "回踩守住一买低点" if buy else "反弹未过前高", prior["pivot_id"])
        if pivot["closed_by_stroke"] != k:
            continue
        level = pivot["zg" if buy else "zd"]
        crossed = prev["low"] <= level < prev["high"] if buy else prev["low"] < level <= prev["high"]
        if crossed and beyond(level, price) and not isclose(level, price):
            emit(
                s,
                side,
                3,
                level,
                ("突破后回踩守住中枢上沿" if buy else "跌破后反弹受阻于中枢下沿")
                + _volume_note(bars, prev, s),
                pivot["pivot_id"],
            )
    return signals, pairs


def _describe(data: Row) -> None:
    anchors, notes = [], []

    def add(kind, label, a, b, low, high, signal=None):
        anchors.append(
            dict(
                kind=kind,
                label_cn=label,
                start_date=a,
                end_date=b,
                price_low=low,
                price_high=high,
                signal_id=signal,
            )
        )

    if data["pivots"]:
        p = data["pivots"][-1]
        label = f"中枢 {p['zd']:.2f}–{p['zg']:.2f}"
        notes.append(label + ("（延伸中）" if p["is_extending"] else ""))
        add("pivot", label, p["start_date"], p["end_date"], p["zd"], p["zg"])
    for side in ("buy", "sell"):
        s = next((s for s in reversed(data["signals"]) if s["side"] == side), None)
        if s:
            label = f"{s['label_cn']} {s['anchor_date'][5:]}"
            notes.append(f"{s['confirmed_date']} 确认{s['label_cn']}，失效位 {s['invalidation_price']:.2f}")
            add("signal", label, s["anchor_date"], s["anchor_date"], s["price"], s["price"], s["signal_id"])
    if data["strokes"] and not data["strokes"][-1]["is_confirmed"]:
        last = data["strokes"][-1]
        label = ("上升笔" if last["direction"] == "up" else "下降笔") + "延伸中"
        notes.append(label)
        add("stroke", label, last["start_date"], last["end_date"], last["low"], last["high"])
        data["watch_note_cn"] = WATCH
    data.update(anchors=anchors, summary_cn="；".join(notes) or "当前周期暂未形成完整缠论笔结构")


def analyze_chan_overlay(
    bars: Sequence[dict[str, Any]], *, visible_start_date: str | None = None
) -> dict[str, Any]:
    rows = _valid(bars)
    data: Row = dict(
        strokes=[],
        pivots=[],
        fractals=[],
        signals=[],
        divergence_pairs=[],
        anchors=[],
        summary_cn=SHORT,
        watch_note_cn="",
    )
    if len(rows) < 5:
        return data
    merged = merge_klines(rows)
    turns = detect_fractals(merged)
    strokes = _strokes(rows, merged, turns)
    pivots = _pivots(strokes)
    signals, pairs = _signals(strokes, pivots, bars)
    cutoff = visible_start_date or ""
    for key, items in (("strokes", strokes), ("pivots", pivots), ("divergence_pairs", pairs)):
        data[key] = [dict(r, clipped_left=r["start_date"] < cutoff) for r in items if r["end_date"] >= cutoff]
    data["signals"] = [s for s in signals if s["anchor_date"] >= cutoff]
    data["fractals"] = [
        dict(
            kind=t["kind"],
            price=t["price"],
            anchor_index=b["source"],
            anchor_date=b["date"],
            is_confirmed=t["index"] <= len(merged) - 3,
        )
        for t in turns
        if (b := rows[t["raw_idx"]])["date"] >= cutoff
    ]
    _describe(data)
    return data
