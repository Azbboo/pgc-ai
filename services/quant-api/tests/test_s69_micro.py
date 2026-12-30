import pytest

from app.engines.call_auction.v6_micro import seal_frames, seal_score, tail_evidence


def ticks(start, end, peak=None):
    points = [("09:24:00", start), ("09:25:00", end)]
    if peak is not None:
        points.insert(0, ("09:23:00", peak))
    return [dict(time=t, auc_pct_chg=p) for t, p in points]


@pytest.mark.parametrize(
    "start,end,peak,pattern,adj",
    [
        (3, 1, None, "SEVERE_DUMP", -18),
        (1, 3, 6.5, "SEVERE_DUMP", -18),
        (7, 8.5, 10, "SEVERE_DUMP", -18),
        (3, 2.2, None, "MILD_FADE", -8),
        (1, 3, 4.5, "MILD_FADE", -8),
        (1, 1.6, None, "TAIL_SURGE", 5),
        (1, 2.499, None, "TAIL_SURGE", 5),
        (1, 2, 2.8, "STEADY", 0),
        (1, 2.5, None, "STEADY", 0),
        (1, 2.799, None, "STEADY", 0),
        (1, 2.8, None, "TAIL_AMBUSH", 0),
    ],
)
def test_tail(start, end, peak, pattern, adj):
    r = tail_evidence("600001.SH", ticks(start, end, peak))
    assert (r["tail_pattern"], r["tail_v6"], r["tail_hard_block"]) == (pattern, adj, adj == -18)
    assert r["_micro"].get("shadow_ambush_adj") == (-6 if pattern == "TAIL_AMBUSH" else None)


@pytest.mark.parametrize("when", ["09:23:59", "09:24:59", "09:25:01", ""])
def test_missing_is_not_safe(when):
    rows = ticks(1, 3)
    rows[0]["time"] = when
    r = tail_evidence("600001.SH", rows, {"tail_pattern": "SEVERE_DUMP"})
    assert r["tail_pattern"] == "DATA_MISSING" and r["tail_v6"] == 0 and r["tail_hard_block"]
    assert tail_evidence("600001.SH", ticks(1, 2), in_pool=False)["tail_pattern"] == "DATA_MISSING"


def test_seal():
    for row in [
        dict(fa_0919=2e7, fa_0925=0),
        dict(fa_0920=2e7, ztwme=0),
        dict(fa_0920=2e7, fa_0925=None),
        dict(fa_0920=2e7, fa_0925=False),
    ]:
        assert seal_score(seal_frames(row), 6, 10) == ("none", 0)
    frame = seal_frames(dict(fa_0920f=2e7, fa_0925l=0))
    assert seal_score(frame, 5.5, 10) == ("gone", -15)
    assert seal_score(frame, 5.499, 10) == ("gone", 0)
    for v in (1e7, 2e7, 4e7):
        assert seal_score(seal_frames(dict(fa_0920=2e7, fa_0925=v)), 6, 10)[1] == 0


def test_thirty_daily_shadow_reports_are_private_and_non_scoring():
    from app.domains.auction.query_service import _public
    from app.domains.auction.v6_pipeline import coverage
    from app.domains.market.sessions import recent_sessions

    sym = "600001.SH"
    days = recent_sessions("2026-12-29", 30)
    assert len(days) == 30
    for i, day in enumerate(days):
        events = ticks(1, 3) if i % 2 == 0 else []
        tail = tail_evidence(sym, events)
        row = dict(symbol=sym, **tail)
        report = coverage([sym], {sym: tail} if events else {}, {sym: tail}, [row], [row])
        assert report["shadow_ambush"] == ({sym: -6} if events else {}), day
        assert report["main_top30"]["rate"] == int(bool(events))
        assert tail["tail_v6"] == 0 and not tail["tail_hard_block"]
        payload = _public(dict(_coverage=report, candidates=[row]))
        assert "_coverage" not in payload and "_micro" not in payload["candidates"][0]
