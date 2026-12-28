"""Point-in-time evidence, pre-open commits and settlement denominators."""

import json
from datetime import datetime

import pytest

from app.domains.auction import archive, query_service, stage_runner, time_rules
from app.domains.market import sessions
from app.domains.review.auction_plans import _prices
from app.domains.trading_agent.opening import evaluate_auction_verdicts
from tests.test_s66b_auction_freeze_settle import DAY, SYM
from tests.test_s66b_auction_freeze_settle import auction_desk as auction_desk
from tests.test_s66b_r1_auction import _due, cal


def verdict(db, cutoff):
    return evaluate_auction_verdicts(
        db, run_id="check", trade_date=DAY, market_gate={"allow_new_buy": True}, cutoff_cn=cutoff
    )


def core(db):
    db.execute(
        "UPDATE auction_candidates_daily SET verdict_tier='CORE_MEAT',dual_veto=FALSE WHERE symbol=?", [SYM]
    )


@pytest.mark.parametrize("phase", ["remote", "write"])
def test_on_time_start_can_commit_after_brief_without_backdating(auction_desk, monkeypatch, phase):
    db, cfg, clock, ad, rt = auction_desk
    start = clock.at = clock.at.replace(second=0)
    cutoff = start.replace(minute=26, second=0)
    done = start.replace(minute=26, second=12 if phase == "write" else 7)
    if phase == "remote":
        rows = ad.fetch_daily_auc.return_value

        def slow(*a, **kw):
            clock.at = done
            return rows

        ad.fetch_daily_auc.side_effect = slow
    else:
        original = stage_runner.write_candidates

        def late_write(*args):
            original(*args)
            clock.at = done

        monkeypatch.setattr(stage_runner, "write_candidates", late_write)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    core(db)
    assert len(archive.frozen_rows(db, DAY, done)) == 5
    assert not archive.frozen_rows(db, DAY, cutoff)
    assert verdict(db, cutoff)["source"] == "unavailable"
    assert not db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger")
    for t in (start.replace(minute=26, second=1), start.replace(minute=27, second=0)):
        db.execute("DELETE FROM auction_candidates_daily")
        rt.clear_local_state()
        clock.at = t
        res = stage_runner.run_0925_quant_freeze(db, cfg)
        assert not res["is_frozen"] and res["outcome_state"] == "recomputed"
        assert not db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily WHERE is_frozen")


@pytest.mark.parametrize(
    "day,stamp", [("2026-12-18", "09:27:14"), ("2026-12-28", "09:29:59"), ("2026-12-29", "09:27:29")]
)
def test_archived_creation_policy_matches_review_sql(auction_desk, day, stamp):
    db = auction_desk[0]
    at = datetime.fromisoformat(day + "T" + stamp).replace(tzinfo=sessions.CN)
    start = time_rules.utc_stamp(day)
    now = at.astimezone(time_rules.UTC).replace(tzinfo=None)
    db.execute(
        "INSERT INTO daily_auction(trade_date,symbol,m_price,auc_amt,auc_vol,auc_pct_chg) VALUES (?,?,10,1000,100,1)",
        [day, SYM],
    )
    db.execute(
        "INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,is_frozen,created_at,updated_at) VALUES ('old',?,?,TRUE,?,?)",
        [day, SYM, now, now],
    )
    assert _prices(db, at.date(), [SYM], start, now)[SYM] == ("frozen", 10)
    assert time_rules.frozen_row_at_call(day, now, now, at)
    assert not time_rules.frozen_row_at_call(day, now, now, at.replace(minute=26, second=0))
    end = now.replace(minute=30, second=0) if day <= "2026-12-28" else now.replace(minute=27, second=30)
    assert not time_rules.created_at_call(day, end, end)
    db.execute("UPDATE auction_candidates_daily SET created_at=?,updated_at=?", [end, end])
    assert _prices(db, at.date(), [SYM], start, end)[SYM][0] == "unverified"


@pytest.mark.parametrize("missing", ["conflict", "same_pct", "no_trace", "wrong_stamp", "invalid_copy"])
def test_no_cutoff_confirmation_from_uncorroborated_daily_prices(auction_desk, missing):
    db, cfg, clock, _, _ = auction_desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    core(db)
    cutoff = clock.at.replace(minute=26, second=0)
    clock.at = clock.at.replace(minute=27)
    if missing == "no_trace":
        db.execute("DELETE FROM auction_ai_score_traces")
    elif missing == "wrong_stamp":
        db.execute("UPDATE auction_ai_score_traces SET created_at='2026-12-04 01:25:01'")
    elif missing == "invalid_copy":
        db.execute(
            "UPDATE auction_ai_score_traces SET model_routing_json=?",
            [
                json.dumps(
                    {"frozen_match": {"m_price": 10.29, "auc_pct_chg": 2.9, "auc_amt": 10000, "auc_vol": 100}}
                )
            ],
        )
    else:
        db.execute("UPDATE auction_ai_score_traces SET model_routing_json='{}'")
    db.execute("UPDATE daily_auction SET m_price=10.29,auc_pct_chg=?", [3 if missing == "same_pct" else 2.9])
    out = verdict(db, cutoff)
    assert out == dict(confirmed=[], aborted=[], source="unavailable", recorded=False)
    assert not db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger")
    assert any(p["symbol"] == SYM for p in verdict(db, None)["confirmed"])


@pytest.mark.parametrize("change", ["replace", "remove", "truncate"])
def test_cold_matrix_and_republish_use_point_in_time_copies(auction_desk, monkeypatch, change):
    db, cfg, clock, _, rt = auction_desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    core(db)
    cutoff = clock.at.replace(minute=26, second=0)
    clock.at = clock.at.replace(minute=27)
    monkeypatch.setattr(query_service, "_cst_now", lambda: clock.at)

    def read():
        matrix = query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=DAY)
        return matrix["is_frozen"], {
            r["symbol"]: (r["m_price"], r["auc_pct_chg"]) for r in matrix["candidates"]
        }

    hot = read()
    assert hot[0] and len(hot[1]) == 5 and hot[1][SYM] == (10.30, 3.0)
    if change == "replace":
        db.execute("UPDATE daily_auction SET m_price=10.42,auc_pct_chg=4.2")
    elif change == "remove":
        db.execute("DELETE FROM daily_auction WHERE symbol=?", [SYM])
    else:
        db.execute("DELETE FROM daily_auction")
    rt.clear_local_state()
    assert read() == hot
    restored = stage_runner.run_0925_quant_freeze(db, cfg)
    assert restored["is_frozen"] and restored["settleable_candidate_count"] == 5 and read() == hot
    assert any(row["symbol"] == SYM and row["auc_pct"] == 3 for row in verdict(db, cutoff)["confirmed"])
    assert db.fetch_scalar("SELECT ref_price FROM agent_decision_ledger WHERE symbol=?", [SYM]) == 10.3


@pytest.mark.parametrize("first_gap", [True, False])
def test_pre_close_gap_does_not_replace_ex_rights_denominator(auction_desk, first_gap):
    db, clock = _due(auction_desk)
    db.execute(
        "UPDATE screener_daily_snapshot SET open=9.09,high=9.72,close=9.18,prev_close=? WHERE trade_date=?",
        [0 if first_gap else 9, DAY],
    )
    if first_gap:
        result = cal.settle_auction_outcomes(db)
        assert not result["complete"] and result["t1_missing_bars"] == 1
        assert not cal.recompute_calibration_bands(db)
        db.execute("UPDATE screener_daily_snapshot SET prev_close=9 WHERE trade_date=?", [DAY])
    assert cal.settle_auction_outcomes(db)["complete"]
    original = db.fetchone_dict("SELECT * FROM auction_ai_outcomes")
    assert [original[k] for k in ("t1_open_pct", "t1_high_pct", "t1_close_pct", "is_big_meat")] == [
        1,
        8,
        2,
        True,
    ]
    clock.at = clock.at.replace(minute=41)
    db.execute("UPDATE screener_daily_snapshot SET prev_close=0 WHERE trade_date=?", [DAY])
    result = cal.settle_auction_outcomes(db)
    assert result["complete"] and result["settled"] == 0
    assert db.fetchone_dict("SELECT * FROM auction_ai_outcomes") == original
    assert sum(b["sample_count"] for b in cal.recompute_calibration_bands(db)) == 1
