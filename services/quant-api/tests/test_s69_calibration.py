import json
from datetime import timedelta

import pytest
from test_auction_fast_loop import DAY
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market
from test_s69_freeze import freeze
from test_s69_settlement import bars

from app.domains.auction import calibration_service as cal
from app.domains.auction.case_evidence import checked_inputs
from app.domains.auction.time_rules import utc_stamp
from app.domains.auction.v6_calibration import adjustments, calibration_snapshot
from app.engines.call_auction.case_selector import retrieve_similar_cases


def test_bands_use_raw_probability_and_20_qualified_samples():
    rows = [dict(ai_prob=85, fv={"dual_ai_raw": 61}, is_big_meat=True) for _ in range(20)]
    assert adjustments(rows[:-1]) == {}
    assert adjustments(rows) == {"60_70": 3}
    for row in rows[:8]:
        row["is_big_meat"] = False
    assert adjustments(rows) == {"60_70": -5}
    assert adjustments(rows + rows[:10]) == {"60_70": -18}


def test_deny_unverified_before_quota_and_strict_audit_cutoff(market, monkeypatch):
    db, _, clock, *_ = market
    freeze(market)
    bars(db, clock, monkeypatch)
    cal.settle_auction_outcomes(db)
    opening = "2026-12-08"
    cutoff = utc_stamp(opening, 9, 15)
    db.execute(
        """INSERT INTO auction_ai_outcomes(outcome_id,trade_date,symbol,audited_at)
                  SELECT 'a2_!missing'||i,?,'missing'||i,? FROM range(2100) t(i)""",
        [DAY, cutoff - timedelta(seconds=1)],
    )
    assert calibration_snapshot(db, "2026-12-07")[0]["count"] == 0
    snap, rows = calibration_snapshot(db, opening)
    assert snap["count"] == 5 and snap["adjustments"] == {}
    cases = retrieve_similar_cases(db, {}, prev_trade_date="2026-12-07", opening_day=opening, v6_rows=rows)
    assert len(cases) == 3 and checked_inputs(opening, [r["outcome_id"] for r in cases], cases) == cases
    assert all(r["settlement_base_version"] == "auc_v2" and "t1_open_pct" not in r for r in cases)
    assert not retrieve_similar_cases(db, {}, prev_trade_date="2026-12-07", opening_day=opening)
    db.execute("UPDATE auction_ai_outcomes SET audited_at=?", [cutoff])
    assert not calibration_snapshot(db, opening)[1]


@pytest.mark.parametrize(
    "field", ["batch_id", "dual_ai_raw", "t1_high_from_auc_pct", "main_pool_rank", "scorer_version"]
)
def test_untrusted_features_excluded(market, monkeypatch, field):
    db, _, clock, *_ = market
    freeze(market)
    bars(db, clock, monkeypatch)
    cal.settle_auction_outcomes(db)
    sample = db.fetchone_dict("SELECT * FROM auction_ai_outcomes LIMIT 1")
    fv = json.loads(sample["feature_vector_json"])
    fv[field] = None
    db.execute(
        "UPDATE auction_ai_outcomes SET feature_vector_json=? WHERE outcome_id=?",
        [json.dumps(fv), sample["outcome_id"]],
    )
    assert calibration_snapshot(db, "2026-12-08")[0]["count"] == 4
