"""A personal observation never substitutes a different condition or a future quote."""

from datetime import date, datetime

import pytest

from app.domains.market import completed, sessions
from app.domains.trading_agent.slot_effects import current_close, during_session
from app.engines.v3_buy_lifecycle import evaluate_v3_pool_state


def observe(**change):
    state = dict(
        current_stage="WATCHING",
        entry_mode="RIGHT_DIP",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=2,
        bar={"open": 10.05, "high": 10.4, "low": 10.0, "close": 10.35, "pct_chg": 3.5},
        ma5=10.2,
        ma10=10.0,
        ma20=9.7,
        vol_mult=1.05,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=3.8,
    )
    return evaluate_v3_pool_state(**{**state, **change})


@pytest.mark.parametrize(
    "missing",
    [
        {"ma20": 0},
        {"ma10": 0},
        {"market_above_ma10": None},
        {"theme_above_ma10": None, "theme_mf_net_yi": None},
        {"vol_mult": None},
        {"entry_mode": "AUC_CONFIRM"},
        {"entry_mode": "AUC_CONFIRM", "auc_pct": 2.2},
        {"entry_mode": "BREAKOUT_RETEST"},
        {"entry_mode": "BREAKOUT_RETEST", "prev_bar": {"open": 10, "close": 10.1}},
    ],
)
def test_missing_evidence_cannot_trigger_a_different_entry(missing):
    assert observe()["lifecycle_stage"] == "TRIGGERED"
    row = observe(**missing)
    assert row["lifecycle_stage"] == "WATCHING"
    assert not row["exit_reason"]
    assert any(not check["ok"] for check in row["v3_gate"]["checks"])


def test_today_high_cannot_change_the_stop_retroactively():
    example = dict(
        current_stage="HOLDING",
        entry_price=10,
        high_since_entry=11.1,
        bar={"open": 10.1, "high": 11.1, "low": 9.99, "close": 11, "pct_chg": 10},
    )
    today = observe(**example, prior_high_since_entry=10.25)
    assert today["tp1_hit"]
    assert today["lifecycle_stage"] == "HOLDING"
    before = observe(**example, prior_high_since_entry=11.02)
    assert before["lifecycle_stage"] == "EXITED" and "保本" in before["exit_reason"]
    high_stop = observe(**example, prior_high_since_entry=10.25, prior_defense=10.29)
    assert high_stop["trailing_stop"] >= 10.29


def test_historical_replay_does_not_sync_or_broadcast(monkeypatch):
    def clock(day, hour, minute=0):
        frozen = datetime(2026, 12, day, hour, minute, tzinfo=sessions.CN)
        monkeypatch.setattr(sessions, "now_cn", lambda: frozen)

    friday = "2026-12-04"
    monkeypatch.setattr(completed, "quote_source", lambda *_: (date.fromisoformat(friday), True))
    clock(4, 11)
    assert during_session(friday)
    assert not during_session("2026-12-03")
    assert not current_close(None, friday)
    clock(4, 12)
    assert not during_session(friday)
    clock(4, 17, 30)
    assert current_close(None, friday)
    assert not current_close(None, "2026-12-03")
    assert not during_session(friday)
    clock(5, 10)
    assert not during_session("2026-12-05")
    assert current_close(None, friday)
    clock(7, 17, 30)
    assert not current_close(None, friday)
    assert not current_close(None, "2026-12-07")
