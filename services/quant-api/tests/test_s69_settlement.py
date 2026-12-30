import json
from datetime import date, datetime, timedelta

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market
from test_s69_freeze import freeze

from app.domains.auction import calibration_service as cal
from app.domains.auction import outcomes
from app.domains.auction.v6_calibration import calibration_snapshot
from app.domains.auction.v6_settlement import observe, proven_ratio
from app.domains.market.sessions import CN
from app.engines.strategy_arena import load_evolution_feedback_context

DUE = "2026-12-07"


def traded(day, **prices):
    receipt = dict(day=day, symbol="600001.SH", receipt_id=day, source="full_batch")
    return dict(prices, vol=100, is_suspended=False, amount_yi=1, close_proof=receipt)


def bars(db, clock, monkeypatch):
    clock.at = datetime(2026, 12, 7, 16, tzinfo=CN)
    monkeypatch.setattr(cal, "now_cn", lambda: clock.at)
    monkeypatch.setattr(outcomes, "now_cn", lambda: clock.at)
    for day in (DAY, DUE):
        stamp = datetime.fromisoformat(day).replace(hour=15, minute=10, tzinfo=CN)
        db.execute("""INSERT INTO market_feed_receipts VALUES
            (?,?,?, ?,TRUE,5,5,0,0,0,'[]')""", [day, day, stamp, stamp])
    for sym in SYMS:
        db.execute(
            "INSERT INTO screener_daily_snapshot VALUES (?,?, '原价',9,10,9,10,10,0,100,10,1)", [DAY, sym]
        )
        db.execute(
            "INSERT INTO screener_daily_snapshot VALUES (?,?, '次日',5,5.6,5,5.4,5,8,100,10,2)", [DUE, sym]
        )
        db.execute(
            "INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt) VALUES (?,?,5,100,1e8)",
            [DUE, sym],
        )


def test_cold_first_legacy_isolation_idempotence(market, monkeypatch):
    db, cfg, clock, _, _ = market
    freeze(market)
    bars(db, clock, monkeypatch)
    db.execute("UPDATE daily_auction SET m_price=1")
    db.execute("""INSERT INTO auction_calibration_bands(calib_id,as_of_date,band_key,sample_count,band_adjust)
                  VALUES ('legacy','2026-12-01','60_70',100,-15)""")
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    legacy = load_evolution_feedback_context(db)
    assert cal.backfill_cold_start_outcomes(db) == 0
    assert not db.fetch_scalar("SELECT COUNT(*) FROM auction_ai_outcomes")
    assert not cal.settle_auction_outcomes(db, trade_date=DAY)["settled"]
    result = cal.settle_auction_outcomes(db)
    assert result["v6"]["settled"] == 5 and not result["calibration_needed"]
    assert load_evolution_feedback_context(db) == legacy
    assert cal.recompute_calibration_bands(db) == []
    rows = db.fetchall_dicts("SELECT * FROM auction_ai_outcomes ORDER BY symbol")
    for row in rows:
        assert row["outcome_id"].startswith("a2_")
        assert all(row[k] is None for k in ("t1_high_pct", "t1_close_pct", "t1_open_pct"))
        fv = json.loads(row["feature_vector_json"])
        assert fv["settlement_base_version"] == "auc_v2" and fv["ratio"] == 0.5
        assert fv["buy_base"] in (5.15, 5.25) and fv["status"] == "complete"
        assert fv["t1_high_from_auc_pct"] == pytest.approx((5.6 / fv["buy_base"] - 1) * 100)
    assert outcomes.get_auction_outcomes_summary(db, until=date.fromisoformat(DAY))["total"] == 0
    summary = outcomes.get_auction_outcomes_summary(db)
    assert summary["total"] == 0 and summary["v6"]["total"] == 5
    snap, examples = calibration_snapshot(db, "2026-12-08")
    assert len(examples) == 5 and not snap["adjustments"]
    clock.at += timedelta(days=1)
    db.execute("UPDATE screener_daily_snapshot SET high=1 WHERE trade_date=?", [DUE])
    assert cal.settle_auction_outcomes(db)["unchanged"] == 5
    assert rows == db.fetchall_dicts("SELECT * FROM auction_ai_outcomes ORDER BY symbol")


@pytest.mark.parametrize(
    "high,close,expected", [(10.5, 10.2, True), (10.4999999, 10.2, False), (10.5, 10.199999, False)]
)
def test_exact_thresholds(high, close, expected):
    obs = observe(10, traded(DAY, close=10), traded(DUE, open=10, high=high, close=close, prev_close=10, pct_chg=2))
    assert obs["is_big_meat"] is expected


def test_basis_conflicts_and_sparse():
    prev = traded(DAY, close=10, adj_factor=1, factor_observed=True)
    bar = traded(DUE, open=10, high=11, close=10.2, prev_close=10, pct_chg=2)
    assert proven_ratio(prev, dict(bar, prev_close=None, adj_factor=1)) is None
    assert proven_ratio(prev, dict(bar, prev_close=0, adj_factor=2, factor_observed=True, close=5.1)) == (0.5, "adjustment")
    assert proven_ratio(prev, dict(bar, pct_chg=0, close=15)) is None
    assert observe(10, prev, dict(bar, high=9))["status"] == "invalid_high"
    assert observe(10, prev, dict(bar, vol=0))["status"] == "no_trade"
    sparse = observe(10, prev, dict(bar, open=None))
    assert sparse["status"] == "partial" and not sparse["is_big_meat"]
    assert observe(10, prev, dict(bar, high=None), sparse)["is_big_meat"]
    assert (
        observe(10, prev, dict(bar, high=None, prev_close=5, close=5.1), sparse)["status"]
        == "conflicting_basis"
    )


@pytest.mark.parametrize("edit", ["prior", "batch", "match", "duplicate"])
def test_version_conflicts_roll_back_day(market, monkeypatch, edit):
    db, _, clock, _, _ = market
    freeze(market)
    bars(db, clock, monkeypatch)
    if edit == "prior":
        db.execute(
            "INSERT INTO auction_ai_outcomes(outcome_id,trade_date,symbol) VALUES ('cs_old',?,?)", [DAY, SYM]
        )
    elif edit == "duplicate":
        db.execute(
            "INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol) VALUES ('extra',?,?)", [DAY, SYM]
        )
    else:
        routing = json.loads(
            db.fetch_scalar("SELECT model_routing_json FROM auction_ai_score_traces WHERE symbol=?", [SYM])
        )
        if edit == "batch":
            routing["batch_id"] = "wrong"
        else:
            routing["frozen_match"]["m_price"] = 0
        db.execute(
            "UPDATE auction_ai_score_traces SET model_routing_json=? WHERE symbol=?",
            [json.dumps(routing), SYM],
        )
    result = cal.settle_auction_outcomes(db)
    assert result["v6"]["conflicts"] and not result["complete"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_ai_outcomes") == int(edit == "prior")
