"""Exercise both directions through the original settlement and sample interfaces."""

import json
from datetime import datetime, timedelta

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market
from test_s69_freeze import freeze
from test_s69_settlement import DUE, traded

from app.domains.auction import calibration_service as cal
from app.domains.auction.v6_calibration import calibration_snapshot
from app.domains.auction.v6_settlement import observe
from app.domains.market.marks import receipt_binding
from app.domains.market.sessions import CN
from app.domains.screener.daily_batch import daily_batch, save_batch


def batch(market, day, symbols, *, final=True, price=10, pct=0, prev=10, high=11, opening=10):
    db, _, clock, _, rt = market
    start = datetime.fromisoformat(day).replace(hour=15 if final else 14, minute=30, tzinfo=CN)
    data = daily_batch(
        day,
        [
            dict(
                symbol=s,
                tradedate=day,
                open=opening,
                high=high,
                low=9,
                close=price,
                pre_close=prev,
                pct_chg=pct,
                vol=100,
                amount=1e8,
            )
            for s in symbols
        ],
    )
    rid = save_batch(db, data, started=start.timestamp(), received=start.timestamp() + 1, is_close=final)
    meta = dict(
        trade_date=day,
        is_closed_final=final,
        receipt_id=rid,
        accepted=len(symbols),
        verified_symbols=sorted(symbols),
        ts=start.timestamp(),
        quotes_observed_at=(start + timedelta(seconds=1)).isoformat(),
        receipt_count=db.fetch_scalar("SELECT count(*) FROM market_feed_receipts WHERE trade_date=?", [day]),
    )
    meta["receipt_binding"] = receipt_binding(meta)
    rt.set_json(f"pgc:screener:last_sync:{day}", meta)
    return meta


def setup(market, monkeypatch, match=10):
    db, _, clock, adapter, _ = market
    adapter.fetch_daily_auc.return_value[0].update(m_price=match, auc_pct_chg=3)
    freeze(market)
    clock.at = datetime(2026, 12, 7, 15, 35, tzinfo=CN)
    monkeypatch.setattr(cal, "now_cn", lambda: clock.at)
    return db, clock


def settle(db):
    cal.settle_auction_outcomes(db)
    row = db.fetchone_dict("SELECT * FROM auction_ai_outcomes WHERE symbol=?", [SYM])
    return json.loads(row["feature_vector_json"]), row["audited_at"]


def samples(db):
    return {r["symbol"] for r in calibration_snapshot(db, "2026-12-08")[1]}


@pytest.mark.parametrize(
    "day,mode",
    [
        (DAY, "partial"),
        (DUE, "partial"),
        (DUE, "failure"),
        (DUE, "no_meta"),
        (DUE, "stale"),
        (DUE, "no_receipts"),
        (DUE, "tampered"),
    ],
)
def test_closed_quote_requires_membership_and_late_retry(market, monkeypatch, day, mode):
    db, clock = setup(market, monkeypatch)
    other = DAY if day == DUE else DUE
    batch(market, other, SYMS)
    first = batch(market, day, SYMS, final=False, price=10.30, pct=3, high=10.60)
    if mode == "no_receipts":
        db.execute("DELETE FROM market_feed_receipts WHERE trade_date=?", [day])
    else:
        meta = batch(market, day, [] if mode == "failure" else SYMS[1:])
        key = f"pgc:screener:last_sync:{day}"
        if mode == "stale":
            market[-1].set_json(key, first)
        if mode == "no_meta":
            market[-1].delete_key(key)
        if mode == "tampered":
            market[-1].set_json(key, dict(meta, verified_symbols=SYMS[:-1]))
    fv, audit = settle(db)
    assert fv["status"] == "unconfirmed_close" and not fv["is_big_meat"]
    assert SYM not in samples(db)
    if mode == "partial":
        assert samples(db) == set(SYMS[1:])
    clock.at += timedelta(minutes=1)
    assert settle(db) == (fv, audit)
    batch(market, day, SYMS, price=9.90, pct=-1, high=10.6)
    real, stamp = settle(db)
    assert real["status"] == "complete" and not real["is_big_meat"] and stamp > audit
    assert samples(db) == set(SYMS)
    if day == DUE:
        assert real["t1_close_from_auc_pct"] == -1
    clock.at += timedelta(minutes=1)
    assert settle(db) == (real, stamp)


def test_decimal_equality_after_exchange_split_matches_reader(market, monkeypatch):
    db, clock = setup(market, monkeypatch, 10.02)
    batch(market, DAY, SYMS, price=10.02, pct=0.2)
    batch(market, DUE, SYMS, price=10.2, pct=2, high=10.5)
    fv, _ = settle(db)
    assert fv["is_big_meat"] and fv["buy_base"] == 10 and SYM in samples(db)
    assert fv["t1_high_from_auc_pct"] == 5 and fv["t1_close_from_auc_pct"] == 2
    for high, close in ((10.4999, 10.2), (10.5, 10.1999)):
        assert not observe(
            10.02, traded(DAY, close=10.02), traded(DUE, open=10, high=high, close=close, prev_close=10, pct_chg=2)
        )["is_big_meat"]


@pytest.mark.parametrize("left,right", [(None, 1.01), (1.01, None), (1, 1), (1, 1.01)])
def test_factor_sources_per_side_and_reader(market, monkeypatch, left, right):
    db, _ = setup(market, monkeypatch)
    batch(market, DAY, SYMS)
    batch(market, DUE, SYMS, prev=0, price=10.1, pct=1, high=10.4)
    for day, value in [(DAY, left), (DUE, right)]:
        if value is not None:
            db.execute("INSERT INTO stock_adj_factors VALUES (?,?,?)", [day, SYM, value])
    fv, _ = settle(db)
    if None in (left, right):
        assert fv["status"] == "unverified_ratio" and not fv["is_big_meat"] and SYM not in samples(db)
        return
    proof = fv.get("basis", {})
    assert proof.get("observed0") is True and proof.get("observed1") is True
    assert fv["is_big_meat"] is (left != right) and SYM in samples(db)
    proof["observed1"] = False
    db.execute("UPDATE auction_ai_outcomes SET feature_vector_json=? WHERE symbol=?", [json.dumps(fv), SYM])
    assert SYM not in samples(db)


def test_sparse_conflict_then_compatible_fragment_is_readable(market, monkeypatch):
    db, clock = setup(market, monkeypatch)
    batch(market, DAY, SYMS)
    batch(market, DUE, SYMS, opening=0, price=10.2, pct=2)
    first, _ = settle(db)
    assert first["status"] == "partial"
    db.execute(
        "UPDATE screener_daily_snapshot SET open=10,close=0,high=0,pct_chg=-8 WHERE trade_date=?", [DUE]
    )
    clock.at += timedelta(seconds=1)
    bad, audit = settle(db)
    assert bad["status"] == "conflicting_basis" and bad["t1_bar"] == first["t1_bar"]
    assert not samples(db)
    clock.at += timedelta(seconds=1)
    assert settle(db) == (bad, audit)
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=2 WHERE trade_date=?", [DUE])
    good, stamp = settle(db)
    assert stamp > audit and good["status"] == "complete" and good["is_big_meat"]
    assert samples(db) == set(SYMS)
    clock.at += timedelta(seconds=1)
    assert settle(db) == (good, stamp)
