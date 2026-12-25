"""Live scores can read earlier closes but cannot publish a closing distribution."""

import pytest

from app.engines.strategy_arena.scoring import Samples, score_day
from tests.test_strategy_dna_v2 import PREV, TD
from tests.test_wave3_r2_decisions import copies


def candidates(bundle, sid):
    return {sid: [dict(symbol=sym, score=i * 10.) for i, sym in enumerate(sorted(bundle.bars_by_sym))]}


@pytest.mark.parametrize("sid", ["first_board", "vol_breakout"])
def test_intraday_reads_previous_closes_but_keeps_intraday_clock(sid):
    b = copies(4)
    b.intraday_day = PREV
    days = b.dates[-27:-2]
    assert len(days) == 25
    history = {d: {sid: Samples([.1], "CLOSE")} for d in days}
    history[b.dates[-28]] = {sid: Samples([1.] * 100, "CLOSE")}
    picks = candidates(b, sid)
    score_day(b, PREV, picks, history)

    assert [(p["score"], p["grade"]) for p in picks[sid]] == [(95, "S"), (85, "A"), (75, "A"), (65, "B")]
    raw = [p["factors"]["s_raw"] for p in picks[sid]]
    assert raw == sorted(raw, reverse=True)
    assert all(p["factors"]["score_clock"] == "INTRADAY" for p in picks[sid])
    assert history[PREV][sid].phase == "INTRADAY"
    assert all(history[d][sid].phase == "CLOSE" and history[d][sid] == [.1] for d in days)

    # A later closing scan must ignore the provisional distribution even inside its window.
    b.intraday_day = ""
    closing = candidates(b, sid)
    score_day(b, TD, closing, {PREV: history[PREV]})
    assert all((p["score"], p["grade"]) == (50., "B") for p in closing[sid])


def test_intraday_mixed_history_uses_only_matching_strategy_close_at_t_minus_25():
    b = copies(4)
    b.intraday_day = TD
    sid = "first_board"
    history = {
        b.dates[-26]: {sid: {"CLOSE": [.1], "INTRADAY": [.9], "AUCTION_OPEN": [.9], "NEXT_OPEN": [.9]}},
        b.dates[-2]: {"vol_breakout": Samples([.9] * 50, "CLOSE")},
        TD: {sid: Samples([.9] * 50, "CLOSE")},
    }
    picks = candidates(b, sid)
    score_day(b, TD, picks, history)
    assert [p["score"] for p in picks[sid]] == [95., 85., 75., 65.]
    assert history[TD][sid].phase == "INTRADAY"


@pytest.mark.parametrize(("sid", "phase"), [("auction_hunter", "AUCTION_OPEN"), ("hotmoney_resonance", "NEXT_OPEN")])
def test_other_clocks_ignore_closing_samples_and_cold_start_stays_neutral(sid, phase):
    b = copies(4)
    b.intraday_day = TD
    for previous in (Samples([.9], "CLOSE"), {phase: [.1], "CLOSE": [.9]}):
        history = {b.dates[-2]: {sid: previous}}
        picks = candidates(b, sid)
        score_day(b, TD, picks, history)
        expected = [95., 85., 75., 65.] if isinstance(previous, dict) else [50.] * 4
        assert [p["score"] for p in picks[sid]] == expected
        assert history[TD][sid].phase == phase
        assert all(p["factors"]["score_clock"] == phase for p in picks[sid])
    for strategy in (sid, "first_board"):
        picks = candidates(b, strategy)
        score_day(b, TD, picks, {})
        assert all((p["score"], p["grade"]) == (50., "B") for p in picks[strategy])
