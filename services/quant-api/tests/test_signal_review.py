"""Signal review only has the facts present in a sealed, contemporaneous archive."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market import sessions
from app.domains.strategy import signal_review as sr
from app.domains.strategy import tracking
from app.routes.strategy_lab import router
from app.storage.duckdb_client import DuckDBClient, get_db

A, B, C, D, E, F = [f"6000{i:02d}.SH" for i in range(1, 7)]
SID = "vol_breakout"
ALT = "first_board"
LONG = "sector_resonance_trend"
START = date(2026, 11, 2)
END = date(2026, 11, 3)
NOW = datetime(2026, 11, 30, 16, tzinfo=sessions.CN)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield store
    store.close()


def archive(db, day, *, factors=None, legacy=False, hour=8, blocked=False):
    factors = factors or {A: 1.05, B: 1, C: 0.97, D: 1.12, E: 1.01, F: 1.06}
    versions = {
        sid: dict(version_id="old", version_tag="v1.0", stage_blocked=blocked, guard={"level": "normal"})
        for sid in [SID, ALT, LONG]
    }
    signals = {SID: [A, B, C], ALT: [B, E], LONG: [D], "shadow": [D]}
    if blocked:
        signals = {sid: [] for sid in signals}
    data = dict(
        stage="start", temp=60, versions=versions, signals=signals, changes=factors, shadows={"shadow": SID}
    )
    picks = {SID: [dict(symbol=A, name="甲", reason_brief="当日量能")]}
    if not legacy:
        picks[tracking.COMPARISON] = {sym: [sym[:6] + "样本", ratio] for sym, ratio in factors.items()}
    at = datetime(day.year, day.month, day.day, hour)
    db.execute(
        "INSERT INTO strategy_close_archive(trade_date,picks,ruleset,payload,published_at) VALUES (?,?,?,?,?)",
        [day, json.dumps(picks, ensure_ascii=False), tracking.RULESET, json.dumps(data), at],
    )


def test_as_of_latest_without_future_and_individual_trader_records(db):
    archive(db, START)
    archive(db, END)
    archive(db, date(2026, 11, 4), factors={A: 2.0})
    current = sr.review(db, START, mode="new")
    assert current.selected == 4 and current.hit is None and current.missed is None
    assert all(row.change_pct is None and row.verdict == "new" for row in current.rows)
    result = sr.review(db, END)
    assert result.state == "ready" and result.signal_day == START
    assert result.published_at == datetime(2026, 11, 2, 8, tzinfo=UTC)
    assert result.selected == 4 and result.total == 4 and result.missing == 0
    assert result.hit == 2 and result.below == 2 and result.mean_pct == 0.75
    assert result.universe == 6 and result.comparable == 6 and result.missed == 2
    assert result.market_mean_pct == 3.5
    assert result.selected_bands == [0, 0, 1, 0, 1, 1, 0, 1, 0]
    assert result.market_bands == [0, 0, 1, 0, 1, 1, 0, 2, 1]
    assert sr.review(db, END, band=0).rows[0].symbol == B
    assert sr.review(db, END, band=-2).rows[0].symbol == C
    assert sr.review(db, END, band=4).total == 0
    assert result.rows[0].symbol == A and result.rows[0].change_pct == 5
    assert "当日量能" in result.rows[0].reasons[0]
    assert len(next(r for r in result.rows if r.symbol == B).sources) == 2
    assert not any(s.key in {LONG, "shadow"} for s in result.strategies)
    assert [row.symbol for row in sr.review(db, END, group="missed").rows] == [D, F]
    one = sr.review(db, END, group="missed", limit=1, offset=1)
    assert one.total == 2 and [row.symbol for row in one.rows] == [F]
    model = sr.review(db, END, strategy=SID, target="five")
    assert model.hit == 1 and model.selected == 3 and model.missed == 2
    assert sr.review(db, END, target="three").hit == 1
    assert sr.review(db, END, strategy=LONG).state == "inactive"
    assert tracking.COMPARISON not in tracking.observations(db, str(END))[-1]["picks"]


def test_missing_and_invalid_changes_are_never_zeroed(db):
    archive(db, START)
    archive(db, END, factors={A: 1.02, B: 0, C: None, D: False, E: -1})
    result = sr.review(db, END, group="missing")
    assert result.universe == 6 and result.comparable == 1
    assert result.missing == 3 and result.hit == 1 and result.below == 0 and result.mean_pct == 2
    assert {r.symbol for r in result.rows} == {B, C, E}
    assert all(r.missing_day == END and r.change_pct is None for r in result.rows)
    assert sr.review(db, END, strategy=ALT).mean_pct is None


def test_missing_calendar_archives_and_legacy_set(db, monkeypatch):
    assert sr.review(db, date(2026, 10, 1)).state == "rest"
    assert sr.review(db, date(2024, 10, 10)).state == "calendar"
    assert sr.review(db, START).state == "absent"
    archive(db, START, legacy=True)
    assert sr.review(db, END).state == "gap"
    archive(db, END, legacy=True)
    legacy = sr.review(db, END)
    assert legacy.hit == 2 and legacy.missed is None and legacy.comparable is None
    assert legacy.market_mean_pct is None and not legacy.market_bands and sum(legacy.selected_bands) == 4
    assert legacy.rows[0].name == "甲"
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 11, 3, 15, 4, tzinfo=sessions.CN))
    assert sr.review(db, END).state == "pending"
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 11, 3, 15, 30, tzinfo=sessions.CN))
    assert sr.review(db, END).state == "gap" and sr.review(db, END).missing == 4
    assert sr.review(db, END, mode="new").prior == START
    assert tracking.observations(db, str(END))[-1]["day"] == str(START)


def test_early_merged_and_protected_are_not_rated(db):
    archive(db, START, hour=6)
    archive(db, END, blocked=True)
    archive(db, date(2026, 11, 4))
    assert sr.review(db, END).state == "absent"
    assert sr.review(db, date(2026, 11, 4)).state == "blocked"
    assert sr.review(db, date(2026, 11, 4)).missed is None


def test_ten_adjacent_sessions_or_explicit_hole(db):
    days = [START + timedelta(days=i) for i in range(15) if i % 7 < 5]
    for i, d in enumerate(days):
        if i != 5:
            archive(db, d, factors={D: 1.01, E: 1.01})
    gap = sr.review(db, days[-1], horizon=10)
    assert gap.state == "gap" and gap.gap_days == [days[5]]
    assert gap.selected == 1 and gap.missing == 1 and gap.missed is None
    archive(db, days[5], factors={D: 1.01, E: 1.01})
    result = sr.review(db, days[-1], horizon=10)
    assert result.signal_day == days[0] and result.rows[0].change_pct == pytest.approx(
        (1.01**10 - 1) * 100, abs=0.00001
    )
    assert result.rows[0].symbol == D and result.missed == 1


def test_query_scope_and_contract(db):
    archive(db, START)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        path = f"/lab/signals?day={START}"
        assert client.get(path + "&mode=new").json()["selected"] == 4
        for wrong in ("horizon=7", "offset=-1", "limit=999", "mode=new&group=missing", "target=custom"):
            assert client.get(path + "&" + wrong).status_code == 422
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 0
    assert db.fetch_scalar("SELECT COUNT(*) FROM strategy_close_archive") == 1


def test_research_markers_require_the_same_valid_close_and_active_rule_as_scorecard(db):
    from app.domains.account.research_events import _signals

    archive(db, START, hour=7)
    start = datetime(2026, 11, 2, 7)
    end = datetime(2026, 11, 3, 7)
    assert not _signals(db, A, start, end)
    db.execute("UPDATE strategy_close_archive SET published_at = '2026-11-02 07:05:00'")
    assert not _signals(db, A, start, start + timedelta(minutes=4))
    assert len(_signals(db, A, start, end)) == 1
    assert len(_signals(db, D, start, end)) == 1  # a parallel observation isn't a second active strategy
    db.execute("UPDATE strategy_close_archive SET ruleset = 'simulation'")
    assert not _signals(db, A, start, end)
    db.execute("UPDATE strategy_close_archive SET ruleset=?, published_at=?", [tracking.RULESET, end])
    assert not _signals(db, A, start, end)
