"""An absent session is never replaced by a later, easier-to-score observation."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.auction.calibration_service import recompute_calibration_bands, settle_auction_outcomes
from app.domains.auction.sector_members_helper import load_prev_context_map
from app.domains.market import sessions
from app.domains.trading_agent.ledger_memory_service import (
    get_ledger_scorecard,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
from app.domains.trading_agent.opening import evaluate_auction_verdicts
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
SYMBOL = "600410.SH"


@pytest.fixture
def sample(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    clock = SimpleNamespace(at=datetime(2026, 12, 9, 15, 6, tzinfo=sessions.CN))
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    yield db, clock
    db.close()


def quote(db, day, px=10, prev=10):
    db.execute(
        """INSERT OR REPLACE INTO screener_daily_snapshot
      (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
      VALUES (?,?,'样本',?,?,?, ?,?,0,100,2)""",
        [day, SYMBOL, px, px, px, px, prev],
    )


def test_pending_result_requires_a_closed_next_session_and_no_missing_factor(sample):
    db, clock = sample
    quote(db, DAY)
    for d in ["2026-12-05", "2026-12-08", "2026-12-09", "2026-12-10"]:
        quote(db, d, price_for_day(d), 5)
    record_decision_ledger_entry(
        db, run_id="run", trade_date=DAY, symbol=SYMBOL, name="样本", action_verdict="BUY_PLAN", ref_price=10
    )
    assert not settle_pending_ledger_entries(db)["settled_t1"]
    card = get_ledger_scorecard(db)
    assert card["attack_win_rate_pct"] is None and card["avg_t3_return_pct"] is None
    quote(db, "2026-12-07", 5.1, 5)
    clock.at = clock.at.replace(day=7, minute=4)
    assert not settle_pending_ledger_entries(db)["settled_t1"]
    clock.at = clock.at.replace(minute=5)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert not settle_pending_ledger_entries(db)["settled_t1"]
    card = get_ledger_scorecard(db)
    assert card["avg_t1_return_pct"] == 2 and card["attack_win_rate_pct"] == 100
    assert card["veto_avoidance_rate_pct"] is None
    quote(db, "2026-12-08", 5.1, 0)
    clock.at = clock.at.replace(day=9)
    assert not settle_pending_ledger_entries(db)["settled_t3"]
    quote(db, "2026-12-08", 5, 5.1)
    assert settle_pending_ledger_entries(db) == {"checked": 1, "settled_t1": 0, "settled_t3": 1}
    assert get_ledger_scorecard(db)["avg_t3_return_pct"] == -2
    assert not settle_pending_ledger_entries(db)["checked"]


def price_for_day(day):
    return 4.9 if day == "2026-12-09" else 18


def test_one_missing_day_breaks_prior_window_and_weekend_board_is_not_counted(sample):
    db, _ = sample
    for d in (1, 2, 3, 4, 5, 6, 8):
        quote(db, f"2026-12-{d:02d}", d)
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break,limit_times)
          VALUES ('2026-12-05',?,'样本','u',FALSE,1)""",
        [SYMBOL],
    )
    _, items = load_prev_context_map(db, "2026-12-09")
    assert items[SYMBOL]["ret_5d"] is None
    assert items[SYMBOL]["zt_count_20d"] == 0
    quote(db, "2026-12-07", 7)
    _, items = load_prev_context_map(db, "2026-12-09")
    assert items[SYMBOL]["ret_5d"] == 700


def test_late_freeze_cannot_calibrate_or_write_a_forward_decision(sample):
    db, clock = sample
    quote(db, DAY)
    quote(db, "2026-12-07")
    db.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,updated_at,verdict_tier)
       VALUES ('a',?,?,'测试',TRUE,'2026-12-04 01:31:00','CORE_MEAT')""",
        [DAY, SYMBOL],
    )
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg)
       VALUES (?,?,'测试',10.1,200,2000,1)""",
        [DAY, SYMBOL],
    )
    assert settle_auction_outcomes(db)["settled"] == 0
    assert recompute_calibration_bands(db) == []
    args = dict(run_id="early", trade_date=DAY, market_gate={"allow_new_buy": True})
    assert not evaluate_auction_verdicts(db, **args)["confirmed"]
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break,limit_times)
          VALUES ('2026-12-03',?,'样本','u',FALSE,1)""",
        [SYMBOL],
    )
    review = evaluate_auction_verdicts(db, **args)
    assert review["confirmed"][0]["auc_pct"] == 1 and not review["recorded"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM agent_decision_ledger") == 0
    clock.at = clock.at.replace(day=4, hour=9, minute=24)
    assert not evaluate_auction_verdicts(db, **args)["confirmed"]
    clock.at = clock.at.replace(minute=26)
    assert evaluate_auction_verdicts(db, **args)["recorded"]
    assert db.fetch_scalar("SELECT ref_price FROM agent_decision_ledger") == 10.1
    db.execute("UPDATE daily_auction SET auc_amt=0")
    assert not evaluate_auction_verdicts(db, **args)["confirmed"]
