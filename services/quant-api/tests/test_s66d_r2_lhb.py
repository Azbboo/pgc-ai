"""A1 requires three independently proven sessions, including genuine zero net buys."""

import pytest

from app.connectors.lhb_bundle import parse_lhb_bundle
from app.domains.review.panoramic import briefing, lhb_loader
from app.domains.review.panoramic.focus_ai_ranker import candidates
from app.domains.review.panoramic.metadata import review_metadata
from tests.test_review_briefing_camps import db as db
from tests.test_review_briefing_camps import seat
from tests.test_s66d_rules import GOOD, facts, q

DAY, PRIOR, OLDER = "2026-12-29", "2026-12-28", "2026-12-25"
SYM = "601609.SH"


@pytest.mark.parametrize(
    "case", ["ok", "repeat", "overlap", "split", "different_source", "conflict", "swapped", "wrong_summary"]
)
def test_b2_reports_before_merge_and_direct_read(case):
    summary = dict(symbol=SYM, tradedate=DAY, source="m", reason="A", lhb_buy=5e7, lhb_sell=5e7, net_amount=0)
    seats = [
        dict(
            symbol=SYM,
            tradedate=DAY,
            source="m",
            reason="A",
            side=s,
            seat_idx=i,
            seat_name=f"营业部{s}-{i}",
            buy=1e7 if not s else 0,
            sell=1e7 if s else 0,
            net_buy=-1e7 if s else 1e7,
        )
        for s in (0, 1)
        for i in range(1, 6)
    ]
    if case == "split":
        for r in seats[5:]:
            r["reason"] = "B"
    if case == "different_source":
        for r in seats[5:]:
            r["source"] = "other"
    if case == "wrong_summary":
        summary["reason"] = "B"
    if case == "overlap":
        seats.extend([dict(r, reason="B") for r in seats])
    if case == "conflict":
        seats.append(dict(seats[0], buy=5e6, net_buy=5e6))
    if case == "swapped":
        seats.append(dict(seats[0], seat_name="其他营业部"))
    if case == "repeat":
        seats.append(dict(seats[0]))
    expected = case in ("ok", "overlap", "repeat")
    parsed = parse_lhb_bundle(DAY, [summary], seats, {}, [], [], {})
    assert lhb_loader.paired_batch(*parsed) is expected
    assert (SYM in lhb_loader.verified_feed([summary], seats)) is expected


def complete_archive(db, symbol, days):
    """Pad old single-side test inputs with verified counterlists and matching totals."""
    for day in days:
        found = db.fetchall_dicts(
            """SELECT seat_name,buy_yi,sell_yi FROM intel_lhb_seats
               WHERE trade_date=? AND symbol=? AND side='BUY' ORDER BY seat_idx""",
            [day, symbol],
        )
        db.execute("DELETE FROM intel_lhb_seats WHERE trade_date=? AND symbol=?", [day, symbol])
        buy, sell = sum(r["buy_yi"] for r in found), sum(r["sell_yi"] for r in found)
        db.execute(
            """INSERT OR REPLACE INTO intel_lhb_summary
            (trade_date,symbol,name,buy_yi,sell_yi,net_yi) VALUES(?,?,'样本甲',?,?,?)""",
            [day, symbol, buy, sell, buy - sell],
        )
        for i in range(1, 6):
            row = found[i - 1] if i <= len(found) else dict(seat_name=f"补足营业部{i}", buy_yi=0, sell_yi=0)
            for side in ("BUY", "SELL"):
                seat(
                    db,
                    row["seat_name"],
                    row["buy_yi"],
                    row["sell_yi"],
                    symbol=symbol,
                    day=day,
                    side=side,
                    idx=i,
                )


def session(db, day, net=0):
    db.execute(
        """INSERT INTO intel_lhb_summary (trade_date,symbol,name,buy_yi,sell_yi,net_yi)
        VALUES(?,?,'样本',?,?,?)""",
        [day, SYM, 0.5 + net, 0.5, net],
    )
    for side in ("BUY", "SELL"):
        for i in range(1, 6):
            name = "沪股通专用" if i == 1 else f"营业部{i}"
            seat(db, name, 0.1 + (net if i == 1 else 0), 0.1, symbol=SYM, day=day, side=side, idx=i)


@pytest.mark.parametrize("case", ["partial", "missing", "missing_summary", "wrong_net", "no_aliases", "ok"])
def test_b2_archive_to_qualification(db, monkeypatch, case):
    session(db, DAY)
    for day in (PRIOR, OLDER):
        if case == "partial":
            seat(db, "沪股通专用", 0.2, symbol=SYM, day=day)
        elif case == "missing" and day == PRIOR:
            session(db, "2026-12-24", 0.2)
        else:
            session(db, day, 0.2)
    if case == "missing_summary":
        db.execute("DELETE FROM intel_lhb_summary WHERE trade_date=?", [OLDER])
    if case == "wrong_net":
        db.execute("UPDATE intel_lhb_seats SET net_yi=3 WHERE trade_date=? AND seat_idx=2", [PRIOR])
    meta = review_metadata(db, DAY)
    if case == "no_aliases":
        from dataclasses import replace

        meta = replace(meta, aliases_available=False)
    captured = {}

    def watch(*args, **kwargs):
        captured.update(kwargs["flows"])
        return {}

    monkeypatch.setattr(briefing, "build_focus_watchlist", watch)
    view = briefing.briefing_sections(
        db,
        DAY,
        metadata=meta,
        mainlines=[],
        mem_map={},
        dir_map={},
        snap_by_sym={},
        sealed={},
        stage_key="start",
        space_dragons=[],
        broken_board_watch=[],
        broken_boards=[],
        limit_downs_and_nukes=[],
        deep_retrace_traps=[],
    )
    flow = captured[SYM]
    amounts = flow["institutional_days"]
    f = facts(
        symbol=SYM,
        institutional_days=amounts,
        seats_verified=flow["seats_verified"],
        pct_chg=0,
        is_sealed_1b=False,
        resonance=False,
        raw_total_wan=0,
        lasa_seat_count=0,
        turnover_rate=5,
    )
    assert ("A1" in q.a_sources(f, GOOD)) is (case == "ok")
    camps = view["capital_camps"]
    assert bool(camps["multi_day_accumulations"]) is (case == "ok")
    if case == "ok":
        assert amounts == [0, 2000, 2000]
        assert camps["multi_day_accumulations"][0]["cum_net_yi"] == 0.4
    else:
        assert len(amounts) == 3 and None in amounts
        assert amounts[0] == (None if case == "no_aliases" else 0)
        assert not camps["stock_signals"].get(SYM, {}).get("three_day_buy")
        f["lanes"] = ["B1"]
        assert candidates({SYM: f}, GOOD)[0]["quant_tier"] == "B"
