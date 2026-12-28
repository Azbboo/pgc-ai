"""The settlement basis and frozen quotations belong to the original observations."""

import json
from datetime import timedelta

import pytest

from app.domains.auction import calibration_service as cal
from app.domains.auction import query_service, stage_runner
from app.domains.review.auction_plans import opening_book
from app.domains.screener.daily_batch import daily_batch, save_batch
from tests.test_plan_versions import PLAN, TERMS
from tests.test_s66b_auction_freeze_settle import DAY, SYM
from tests.test_s66b_auction_freeze_settle import auction_desk as auction_desk
from tests.test_s66b_r1_auction import _due
from tests.test_s66b_r2_auction import verdict


def outcome(db):
    return db.fetchone_dict("SELECT * FROM auction_ai_outcomes")


def returns(db):
    return db.fetchall_tuples(
        "SELECT t1_open_pct,t1_high_pct,t1_close_pct,is_big_meat FROM auction_ai_outcomes"
    )


@pytest.mark.parametrize("missing", ["open", "high", "close"])
def test_basis_revision_requires_one_consistent_observation(auction_desk, missing):
    db, clock = _due(auction_desk)

    def update(base, gap=None):
        observation = dict(
            symbol=SYM,
            tradedate=DAY,
            name="样本股",
            open=9.09,
            high=9.72,
            low=9.01,
            close=9.18,
            pre_close=base,
            pct_chg=round(100 * (9.18 / base - 1), 2),
            vol=30000,
            amount=1.5e8,
        )
        if gap:
            observation[gap] = None
        if gap == "close":
            db.execute(
                "UPDATE screener_daily_snapshot SET open=9.09, high=9.72, close=0, prev_close=? WHERE trade_date=?",
                [base, DAY],
            )
        else:
            batch = daily_batch(DAY, [observation])
            save_batch(db, batch, started=1798012345.25, received=1798012345.6, is_close=True)
        clock.at += timedelta(minutes=1)
        return cal.settle_auction_outcomes(db)

    update(10)
    original = outcome(db)
    assert returns(db) == [(-9.1, -2.8, -8.2, False)]
    result = update(9, missing)
    assert outcome(db) == original and result["settled"] == 0
    assert update(9)["complete"]
    assert returns(db) == [(1, 8, 2, True)]
    assert sum(x["sample_count"] for x in cal.recompute_calibration_bands(db)) == 1
    revised = outcome(db)
    update(9, missing)
    assert outcome(db) == revised


@pytest.mark.parametrize("legacy", [True, False])
def test_smaller_basis_change_cannot_blend_even_when_high_still_covers_close(auction_desk, legacy):
    db, clock = _due(auction_desk)
    cal.settle_auction_outcomes(db)
    if legacy:
        db.execute("UPDATE auction_ai_outcomes SET feature_vector_json='{}'")
    original = outcome(db)
    db.execute("UPDATE screener_daily_snapshot SET prev_close=9.9, high=0 WHERE trade_date=?", [DAY])
    clock.at += timedelta(minutes=1)
    cal.settle_auction_outcomes(db)
    assert outcome(db) == original
    db.execute("UPDATE screener_daily_snapshot SET high=10.9 WHERE trade_date=?", [DAY])
    assert cal.settle_auction_outcomes(db)["complete"]
    db.execute("UPDATE screener_daily_snapshot SET close=0,high=11 WHERE trade_date=?", [DAY])
    cal.settle_auction_outcomes(db)
    assert returns(db) == [(2.02, 11.11, 3.03, True)]


def test_partial_then_new_denominator_cannot_complete_with_stale_high(auction_desk):
    db, _ = _due(auction_desk)
    db.execute("UPDATE screener_daily_snapshot SET open=0 WHERE trade_date=?", [DAY])
    assert not cal.settle_auction_outcomes(db)["complete"]
    db.execute("UPDATE screener_daily_snapshot SET prev_close=9.9,open=10.1,high=0 WHERE trade_date=?", [DAY])
    result = cal.settle_auction_outcomes(db)
    assert not result["complete"] and result["t1_missing_bars"] == 1
    assert not cal.recompute_calibration_bands(db)
    db.execute("UPDATE screener_daily_snapshot SET high=10.9 WHERE trade_date=?", [DAY])
    assert cal.settle_auction_outcomes(db)["complete"]
    assert returns(db) == [(2.02, 10.1, 3.03, True)]


@pytest.mark.parametrize("bad", ["raw", "merge", "historical"])
def test_high_below_open_or_close_is_never_a_calibration_sample(auction_desk, bad):
    db, _ = _due(auction_desk)
    if bad == "historical":
        cal.settle_auction_outcomes(db)
        db.execute("UPDATE auction_ai_outcomes SET t1_high_pct=1.5")
    else:
        if bad == "merge":
            db.execute("UPDATE screener_daily_snapshot SET high=0 WHERE trade_date=?", [DAY])
            cal.settle_auction_outcomes(db)
            db.execute("UPDATE screener_daily_snapshot SET close=0 WHERE trade_date=?", [DAY])
        db.execute("UPDATE screener_daily_snapshot SET high=10.15 WHERE trade_date=?", [DAY])
        result = cal.settle_auction_outcomes(db)
        assert not result["complete"] and result["t1_missing_bars"] == 1
        assert not db.fetch_scalar("SELECT count(*) FROM auction_ai_outcomes WHERE t1_high_pct<t1_close_pct")
    assert not cal.recompute_calibration_bands(db)


@pytest.mark.parametrize("remove", [True, False])
def test_locked_limit_recovers_original_quote_without_settling_or_trading(auction_desk, monkeypatch, remove):
    db, cfg, clock, ad, rt = auction_desk
    monkeypatch.setattr(query_service, "_cst_now", lambda: clock.at)
    ad.fetch_daily_auc.return_value[0].update(m_price=11, auc_pct_chg=10)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["settleable_candidate_count"] == 4
    cutoff = clock.at.replace(minute=26, second=0)
    clock.at = clock.at.replace(minute=27)
    db.execute(
        "DELETE FROM daily_auction" if remove else "UPDATE daily_auction SET m_price=10.42,auc_pct_chg=4.2"
    )

    def check():
        result = query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=DAY)
        assert result["is_frozen"] and len(result["candidates"]) == 4
        assert [
            (b["symbol"], b["m_price"], b["auc_pct_chg"], b["verdict_tier"])
            for b in result["locked_limit_bellwethers"]
        ] == [(SYM, 11, 10, "LOCKED_LIMIT")]

        assert all(b["engine_mode"] == "一字封单风向标" for b in result["locked_limit_bellwethers"])
        assert query_service.get_auction_trace_detail(db, SYM, trade_date=DAY) is None

    check()
    rt.clear_local_state()
    check()
    replay = stage_runner.run_0925_quant_freeze(db, cfg)
    assert replay["settleable_candidate_count"] == 4 and replay["bellwether_count"] == 1
    check()
    verdict(db, cutoff)
    assert not db.fetch_scalar("SELECT COUNT(*) FROM agent_decision_ledger WHERE symbol=?", [SYM])
    clock.at = clock.at.replace(hour=15, minute=40)
    assert cal.settle_auction_outcomes(db)["t0_excluded"] == 1
    assert not db.fetch_scalar("SELECT COUNT(*) FROM auction_ai_outcomes WHERE symbol=?", [SYM])


@pytest.mark.parametrize("condition", ["changed", "removed", "wrong_revision", "conflict"])
def test_delayed_frozen_plan_and_independent_open_check(auction_desk, condition):
    db, cfg, clock, ad, _ = auction_desk
    terms = dict(
        TERMS, symbol=SYM, scenarios=[dict(TERMS["scenarios"][0], high=10.35), TERMS["scenarios"][1]]
    )
    db.execute(
        """INSERT INTO user_plan_versions(user_id,plan_id,revision,symbol,action,payload,recorded_at)
                  VALUES ('offline',?,1,?,'save',?,?)""",
        [PLAN, SYM, json.dumps(dict(name="样本股", terms=terms)), DAY + " 01:11:00"],
    )

    def delayed(*a, **kw):
        clock.at = clock.at.replace(minute=26, second=12)
        return ad.fetch_daily_auc.return_value

    def plan(minute):
        at = clock.at.replace(minute=minute, second=0)
        item = opening_book(db, "offline", at.date(), at).items[0]
        return item.source, item.price, item.position

    ad.fetch_daily_auc.side_effect = delayed
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    assert plan(26) == ("unverified", None, "waiting")
    assert plan(27) == ("frozen", 10.3, "inside")
    if condition == "wrong_revision":
        db.execute("UPDATE auction_ai_score_traces SET created_at=? WHERE symbol=?", [DAY + " 01:25:01", SYM])
    elif condition == "conflict":
        db.execute(
            "UPDATE auction_ai_score_traces SET briefs_json=? WHERE symbol=?",
            [json.dumps({"auction_metrics": {"auc_pct_chg": 2.9}}), SYM],
        )
    elif condition == "removed":
        db.execute("DELETE FROM daily_auction WHERE symbol=?", [SYM])
    else:
        db.execute("UPDATE daily_auction SET m_price=10.42,auc_pct_chg=4.2 WHERE symbol=?", [SYM])
    if condition in ("wrong_revision", "conflict"):
        assert plan(27) == ("unverified", None, "waiting")
        return
    assert plan(27) == ("frozen", 10.3, "inside")
    db.execute(
        "INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg) VALUES (?,?,'样本股',10.42,10.5,10,10.4,10,4)",
        [DAY, SYM],
    )
    assert plan(30) == ("mismatch", None, "waiting")
    db.execute("UPDATE screener_daily_snapshot SET open=10.30 WHERE trade_date=?", [DAY])
    assert plan(30) == ("matched", 10.3, "inside")


def test_legacy_provenance_upgrade_is_not_a_new_audit(auction_desk):
    db, clock = _due(auction_desk)
    cal.settle_auction_outcomes(db)
    original = outcome(db)
    features = json.loads(original["feature_vector_json"])
    features.pop("t1_bar", None)
    db.execute("UPDATE auction_ai_outcomes SET feature_vector_json=?", [json.dumps(features)])
    clock.at += timedelta(minutes=1)
    result = cal.settle_auction_outcomes(db)
    row = outcome(db)
    assert row["audited_at"] == original["audited_at"] and result["settled"] == 0
    assert json.loads(row["feature_vector_json"]).get("t1_bar") == dict(
        trade_date=DAY, prev_close=10, open=10.1, high=10.8, close=10.2
    )
