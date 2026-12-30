"""Both closes need their own positive trade evidence, including after late corrections."""

import json
from datetime import timedelta

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market
from test_s69_r1_settlement import batch, samples, settle, setup
from test_s69_settlement import DUE


def paired(market, monkeypatch):
    db, clock = setup(market, monkeypatch)
    batch(market, DAY, [SYM], price=10.2, high=10.2, pct=2)
    batch(market, DUE, [SYM], price=10.1, high=10.4, pct=1)
    return db, clock


@pytest.mark.parametrize("day", [DAY, DUE])
@pytest.mark.parametrize("fault", ["suspended", "zero", "both", "amount", "negative", "nan", "missing"])
def test_trade_proof_before_ratio_and_after_retry(market, monkeypatch, day, fault):
    db, clock = paired(market, monkeypatch)
    if fault in ("suspended", "both"):
        db.execute(
            "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_suspended) VALUES (?,?,TRUE)", [day, SYM]
        )
    if fault != "suspended":
        update = {
            "amount": "amount_yi=0",
            "negative": "amount_yi=-1",
            "nan": "vol='NaN'",
            "missing": "vol=NULL",
        }.get(fault, "vol=0")
        db.execute(f"UPDATE screener_daily_snapshot SET {update} WHERE trade_date=?", [day])
    first, audit = settle(db)
    assert first["status"] != "complete" and not first["is_big_meat"] and "ratio" not in first
    assert not samples(db)
    clock.at += timedelta(seconds=1)
    assert settle(db) == (first, audit)
    db.execute("DELETE FROM stock_fundamental_risk WHERE as_of_date=?", [day])
    batch(market, DAY, [SYM])
    batch(market, DUE, [SYM], price=10.1, high=10.4, pct=1)
    good, stamp = settle(db)
    assert stamp > audit and good["status"] == "complete" and not good["is_big_meat"]
    assert (good["t1_high_from_auc_pct"], good["t1_close_from_auc_pct"]) == (4, 1)
    assert samples(db) == {SYM}
    for proof in good["closing"]:
        assert proof.get("vol") == 100 and proof.get("amount_yi") == 1
        assert "is_suspended" in proof and proof["is_suspended"] is not True
    clock.at += timedelta(minutes=1)
    assert settle(db) == (good, stamp)


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize(
    "field,value", [("vol", 0), ("vol", True), ("amount_yi", 0), ("is_suspended", True), ("close", 9)]
)
def test_unproven_sample_excluded(market, monkeypatch, side, field, value):
    db, _ = paired(market, monkeypatch)
    fv, _ = settle(db)
    assert samples(db) == {SYM}
    fv["closing"][side][field] = value
    db.execute("UPDATE auction_ai_outcomes SET feature_vector_json=? WHERE symbol=?", [json.dumps(fv), SYM])
    assert not samples(db)
