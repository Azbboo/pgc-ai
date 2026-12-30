import math

import pytest

from app.domains.auction.scorer_version import scorer_version
from app.engines.call_auction.v6_scorer import (
    dna_ok,
    emotion_score,
    gap_score,
    grade,
    momentum,
    normal_name,
    order,
    price_score,
    raw_inputs,
    volume_score,
)
from app.engines.call_auction.v6_sector import best_sector, causal_sectors


@pytest.mark.parametrize("value", ["", "V5", "v7", "v6 ", " v6"])
def test_invalid_setting(monkeypatch, value):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", value)
    with pytest.raises(ValueError):
        scorer_version()


@pytest.mark.parametrize(
    "norm,expected",
    [
        (-0.001, 0),
        (0, 20),
        (0.4999, 20),
        (0.5, 25),
        (1.999, 25),
        (2, 30),
        (4.5, 30),
        (4.5001, 22),
        (5, 22),
        (5.5, 22),
        (5.5001, 8),
        (6.5, 8),
        (6.5001, 0),
    ],
)
def test_price(norm, expected):
    assert price_score(norm, "start") == expected
    for stage in ("diverge", "climax"):
        assert price_score(norm, stage) == (expected if norm <= 5 else 0)


@pytest.mark.parametrize(
    "vr,points", [(1, 16), (1.999, 16), (2, 22), (8, 22), (8.001, 18), (15, 18), (15.001, 12)]
)
@pytest.mark.parametrize(
    "pv,delta", [(0, 2), (1.499, 2), (1.5, 6), (4.499, 6), (4.5, 1), (6, -4), (10, -8), (11.999, -8)]
)
def test_volume(vr, points, pv, delta):
    assert volume_score(vr, pv) == points + delta


@pytest.mark.parametrize("bad", [None, False, True, math.nan, math.inf, -1, ""])
def test_absent(bad):
    assert volume_score(bad, 3) == volume_score(3, bad) == volume_score(3, 12) == 0
    if bad != -1:
        assert not raw_inputs(dict(open_bid_pct=bad))["obp_present"]
        assert not raw_inputs(dict(auc_to_pre_vol_pct=bad))["pv_present"]


@pytest.mark.parametrize(
    "obp,lo,hi",
    [
        (None, 0, 0),
        (0, 0, 0),
        (0.01, 6, 6),
        (1.2, 6, 6),
        (1.21, 3, 3),
        (-0.49, -2, -2),
        (-0.5, -6, -10),
        (-1.199, -6, -10),
        (-1.2, -10, -14),
    ],
)
def test_bid(obp, lo, hi):
    assert (momentum(4, obp), momentum(4.001, obp)) == (lo, hi)


@pytest.mark.parametrize("name", ["", "  ", " S 公司", "PT公司", "退市", "*st公司", "600001.SH", None])
def test_names(name):
    assert not normal_name(name, "600001.SH")


def test_dna_and_exclusive_gap():
    assert not dna_ok({}) and dna_ok({"dna": {"depth": 4}})
    dna = dict(depth=5, scumbag_rate_20d=0.2, noodle_cnt_20d_auction=1, noodle_cnt_20d=3)
    assert dna_ok(dict(dna=dna))
    for k in ("depth", "scumbag_rate_20d", "noodle_cnt_20d_auction"):
        assert not dna_ok(dict(dna={key: v for key, v in dna.items() if k != key}))
        assert not dna_ok(dict(dna=dict(dna, **{k: math.inf})))
    assert not dna_ok(dict(dna=dict(dna, noodle_cnt_20d_auction=2)))
    assert not dna_ok(dict(dna=dict(dna, scumbag_rate_20d=0.2001)))
    ctx = dict(prev_boards=3, prev_is_broken=True, prev_open_times=1, prev_amount_yi=15, prev_pct_chg=5)
    assert gap_score(ctx, 5.01, None) == -12 and gap_score(ctx, 5, 0) == 0
    assert gap_score(ctx, 0.5, -0.2) == gap_score(ctx, 4.5, -0.2) == 10
    assert gap_score(ctx, 1, None) == gap_score(ctx, 1, -0.21) == 0
    ctx.update(prev_is_broken=False)
    assert gap_score(ctx, 4.5, 0) == 6
    ctx.update(prev_boards=1)
    assert gap_score(ctx, 5.01, 0) == -8 and gap_score(ctx, 3, -0.2) == 7
    ctx.update(prev_boards=0)
    assert gap_score(ctx, 4, 0) == 5 and gap_score(ctx, 4.01, 0) == 0


def test_emotion_grade_and_order():
    assert [
        emotion_score(s, 4, 0.01) for s in ("ice", "ebb", "diverge", "climax", "start", "ferment", "")
    ] == [2, 2, -4, -8, 0, 0, 0]
    assert emotion_score("ice", 4.01, 1) == emotion_score("ebb", 1, None) == emotion_score("ebb", 1, 0) == 0
    for s, top, good in (("start", 88, 74), ("diverge", 92, 78), ("climax", 92, 78)):
        assert grade(top, s, 4.5, 15, 0, False) == "S"
        for n, v, b in [(4.51, 15, 0), (4.5, 15.01, 1), (4.5, 15, None), (4.5, 15, -0.1)]:
            assert grade(top, s, n, v, b, False) == "A"
        assert grade(good, s, 2, 4, 1, False) == "A"
        assert grade(good - 1, s, 2, 4, 1, False) == grade(100, s, 2, 4, 1, True) == "B"
    keys = [
        (True, 99, 4, 20, "A"),
        (False, 80, 4, 10, "B"),
        (False, 80, 4, 10, "A"),
        (False, 80, 3, 40, "A"),
        (False, 80, 4, 11, "X"),
    ]
    rows = [
        dict(tail_hard_block=h, v6_score=s, sector_bonus_v6=b, auc_amt=a, symbol=y) for h, s, b, a, y in keys
    ]
    assert sorted(rows, key=order) == [rows[i] for i in (4, 2, 1, 3, 0)]


def test_sector_position_not_fraction_and_ties():
    names = [f"{600000 + i}.SH" for i in range(252)]
    result = causal_sectors(
        [dict(symbol=s, auc_pct_chg=5) for s in names],
        [dict(symbol=s, theme_code="C", theme_name="甲") for s in reversed(names)],
    )
    info = result["theme_scores"]["C"]
    info["sector_score"] = 20
    assert [best_sector(names[i], result)["sector_score"] for i in (2, 3, 5, 6)] == [13, 10, 10, 12]
    info.update(stock_count=250)
    assert [best_sector(names[i], result)["sector_score"] for i in (2, 3, 5, 6)] == [20, 16, 16, 12]
    info.update(stock_count=15, strong_cnt=2)
    assert best_sector(names[0], result)["peer_rank"] == 99
    info.update(stock_count=29, strong_cnt=3)
    assert best_sector(names[0], result)["sector_bonus_v6"] == 4
    result["sym_themes"][names[0]].append(("B", "乙"))
    result["theme_scores"]["B"] = info.copy()
    result["theme_peer_ranks"]["B"] = {names[0]: 1}
    assert best_sector(names[0], result)["_theme_code"] == "B"
