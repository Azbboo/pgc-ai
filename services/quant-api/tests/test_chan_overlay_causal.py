"""Prefix replay, including the two S54 right-edge counterexamples."""

import json
import random
from datetime import date, timedelta

import pytest

from app.engines.strategy_arena.chan_overlay import SHORT, WATCH, analyze_chan_overlay
from app.engines.strategy_arena.chan_structure import compute_macd_series


def candles(prices):
    return [
        dict(
            iso=(date(2025, 1, 1) + timedelta(days=i)).isoformat(), open=p, close=p, high=p + 0.1, low=p - 0.1
        )
        for i, p in enumerate(prices)
    ]


def waves(mirror=False, tail=(14, 9, 15, 12, 17, 13, 19)):
    levels = [30, 15, 21, 16, 20, 12, *tail]
    prices = (
        [29]
        + [a + (b - a) * i / 6 for a, b in zip(levels, levels[1:], strict=False) for i in range(6)]
        + [levels[-1]]
    )
    return candles([40 - p if mirror else p for p in prices])


def noisy(seed):
    rng = random.Random(seed)
    price = 35
    bars = []
    for bar in candles([price] * 320):
        close = price + rng.uniform(-1, 1)
        bar.update(
            open=price,
            close=close,
            low=min(price, close) - rng.random(),
            high=max(price, close) + rng.random(),
            vol=rng.randint(1, 1000),
        )
        bars.append(bar)
        price = close
    return bars


def replay(bars):
    final = analyze_chan_overlay(bars)
    counts = [0, 0, 0]
    for t in range(1, len(bars) + 1):
        d = analyze_chan_overlay(bars[:t])
        locked = [s for s in d["strokes"] if s["is_confirmed"]]
        closed = [p for p in d["pivots"] if p["is_confirmed"] and not p["is_extending"]]
        ready = {s["end_idx"] for s in locked}
        assert locked == [s for s in final["strokes"] if s["is_confirmed"] and s["confirmed_index"] < t]
        assert all(p in final["pivots"] for p in closed)
        assert d["signals"] == [s for s in final["signals"] if s["confirmed_index"] < t]
        assert all(s["anchor_index"] in ready for s in d["signals"])
        assert all(s in final["divergence_pairs"] for s in d["divergence_pairs"])
        assert all(s["confirmed_date"] == bars[s["confirmed_index"]]["iso"] for s in locked)
        counts[0] += len(locked)
        counts[1] += len(closed)
        counts[2] += len(d["signals"])
    return counts


@pytest.mark.parametrize("seed", range(5))
def test_noisy_inclusive_bars(seed):
    replay(noisy(seed))


@pytest.mark.parametrize("mirror", [False, True])
def test_all_six_signals_and_signed_areas_without_volume(mirror):
    bars = waves(mirror)
    assert all(replay(bars))
    data = analyze_chan_overlay(bars)
    assert data["watch_note_cn"] == WATCH and 0 < len(data["anchors"]) <= 4
    classic, third, first, second = data["signals"]
    assert classic["kind"] == first["kind"]
    assert [third["kind"], first["kind"], second["kind"]] == (
        ["buy3", "sell1", "sell2"] if mirror else ["sell3", "buy1", "buy2"]
    )
    pivot = data["pivots"][0]
    assert pivot["stroke_count"] == 5 and pivot["closed_by_stroke"] == 5
    assert third["invalidation_price"] == pivot["zg" if mirror else "zd"]
    assert first["price"] == first["invalidation_price"] == second["invalidation_price"]
    assert second["pivot_id"] == first["pivot_id"] != data["pivots"][1]["pivot_id"]
    early, pair = data["divergence_pairs"]
    assert early["signal_id"] == classic["signal_id"]
    assert pair["kind"] == ("bearish" if mirror else "bullish")
    assert pair["signal_id"] == first["signal_id"] and pair["pair_id"] == first["divergence_pair_id"]
    assert 0 < pair["second_area"] < 0.95 * pair["first_area"] and first["area_shrink_pct"] > 5
    hist = compute_macd_series([b["close"] for b in bars])
    for s in data["strokes"]:
        sign = 1 if s["direction"] == "up" else -1
        assert s["macd_area"] == sum(max(0, sign * v) for v in hist[s["start_idx"] : s["end_idx"] + 1])


def test_permanent_lock_survives_a_more_extreme_reverse_endpoint():
    bars = candles([11, 10, 11, 12, 13, 14, 13, 12, 11, 10, 11, 12, 9, 10, 11])
    replay(bars)
    assert not analyze_chan_overlay(bars[:11])["strokes"][0]["is_confirmed"]
    for n in (12, 14, 15):
        s = analyze_chan_overlay(bars[:n])["strokes"][0]
        assert s["is_confirmed"] and s["confirmed_index"] == 11


def test_unconfirmed_departure_does_not_close_then_reopen():
    bars = candles(
        [
            11,
            10,
            11,
            12,
            13,
            14,
            13,
            12,
            11,
            10,
            11,
            12,
            13,
            14,
            13,
            12,
            11,
            10,
            12,
            14,
            16,
            18,
            17,
            16,
            15,
            14,
        ]
    )
    replay(bars)
    for n in (24, 26):
        d = analyze_chan_overlay(bars[:n])
        p = d["pivots"][0]
        assert p["is_confirmed"] and p["is_extending"] and p["closed_by_stroke"] is None
        assert p["zg"] == 14.1 and d["strokes"][-1]["is_developing"] and not d["signals"]


def test_clip_preserves_prices_and_left_spans():
    bars = waves()
    start = bars[10]["iso"]
    full = analyze_chan_overlay(bars)
    d = analyze_chan_overlay(bars, visible_start_date=start)
    for key in ("strokes", "pivots", "divergence_pairs"):
        assert d[key][0]["clipped_left"]
        assert d[key] == [
            dict(x, clipped_left=x["start_date"] < start) for x in full[key] if x["end_date"] >= start
        ]
    assert all(item["anchor_date"] >= start for key in ("signals", "fractals") for item in d[key])


def test_invalid_and_suspended():
    invalid = [
        dict(close=1, high=h, low=low) for h, low in [(0, 1), (1, 0), (float("inf"), 1), (float("nan"), 2)]
    ]
    invalid += [dict(high=2, low=1, close=c) for c in (0, None, float("nan"), float("inf"))]
    for bars in ([], waves()[:3], invalid):
        d = analyze_chan_overlay(bars)
        assert d["summary_cn"] == SHORT and not any(v for v in d.values() if isinstance(v, list))
    assert not analyze_chan_overlay(candles([10] * 80))["strokes"]
    bars = invalid + waves()
    d = analyze_chan_overlay(bars)
    json.dumps(d, allow_nan=False)
    assert [s["anchor_index"] for s in d["signals"]] == [len(invalid) + i for i in (31, 37, 43, 55)]


def test_volume_only_qualifies_the_reason_without_changing_structural_confirmation():
    bars = waves(True)
    for i, bar in enumerate(bars):
        bar["vol"] = 60 if 31 < i <= 37 else 100
    text = analyze_chan_overlay(bars)["signals"][1]["reason_cn"]
    assert "缩量 40.0%" in text
    for missing in (0, None, float("nan"), float("inf")):
        bars[35]["vol"] = missing
        third = analyze_chan_overlay(bars)["signals"][1]
        assert third["kind"] == "buy3" and "缩量" not in third["reason_cn"]


CLASSIC = (18, 14, 20, 15, 21)
RECROSS = (14, 9, 17, 11, 14, 8, 13, 9, 16, 12, 18, 14, 22, 16, 23, 17, 22)


@pytest.mark.parametrize("mirror", [False, True])
def test_three_stroke_box_divergence_before_closure_and_retest(mirror):
    bars = waves(mirror, CLASSIC)
    replay(bars)
    d = analyze_chan_overlay(bars)
    (pivot,) = d["pivots"]
    first, second = d["signals"]
    enter, a, b, c, leave, _, retest = d["strokes"][:7]
    assert pivot["is_confirmed"] and pivot["is_extending"]
    assert max(s["low"] for s in (a, b, c)) <= leave["start_price"] <= min(s["high"] for s in (a, b, c))
    assert leave["end_price"] == pivot["gg" if mirror else "dd"]
    assert 0 < leave["macd_area"] < enter["macd_area"] * 0.95
    assert [first["kind"], second["kind"]] == (["sell1", "sell2"] if mirror else ["buy1", "buy2"])
    assert first["anchor_index"] == leave["end_idx"] and second["anchor_index"] == retest["end_idx"]
    assert second["invalidation_price"] == first["price"]
    assert d["divergence_pairs"][0]["signal_id"] == first["signal_id"]


@pytest.mark.parametrize("mirror", [False, True])
def test_new_reference_replaces_old_and_each_box_closes_once(mirror):
    bars = waves(mirror, RECROSS)
    replay(bars)
    d = analyze_chan_overlay(bars)
    p, q = d["pivots"][:2]
    by_end = {s["end_idx"]: i for i, s in enumerate(d["strokes"])}
    thirds = []
    for signal in d["signals"]:
        k = by_end[signal["anchor_index"]]
        if signal["kind"].endswith("2"):
            prior = next(
                x for x in d["signals"] if x["kind"].endswith("1") and by_end[x["anchor_index"]] == k - 2
            )
            assert signal["pivot_id"] == prior["pivot_id"]
            continue
        ref = next(x for x in reversed(d["pivots"]) if x["is_confirmed"] and x["start_stroke"] + 2 < k)
        assert signal["pivot_id"] == ref["pivot_id"]
        if signal["kind"].endswith("3"):
            assert k == ref["closed_by_stroke"]
            thirds.append((ref["pivot_id"], signal["kind"]))
    assert thirds == [
        (p["pivot_id"], "buy3" if mirror else "sell3"),
        (q["pivot_id"], "sell3" if mirror else "buy3"),
    ]
    # The old box is crossed again at stroke 9, while Q has formed but has not closed.
    assert q["start_stroke"] + 2 < 9 < q["closed_by_stroke"]
    assert not any(by_end[s["anchor_index"]] == 9 for s in d["signals"])
