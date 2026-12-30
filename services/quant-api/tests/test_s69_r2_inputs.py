"""A shared row is display data until an unrounded same-stock proof is verified."""

from datetime import timedelta

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market

from app.config import Settings
from app.domains.auction import pipeline_service, query_service
from app.domains.auction.scorer_version import short_key

PROOF = short_key("original_inputs", DAY)


def write(market, rows):
    db, cfg, clock, adapter, rt = market
    clock.at = clock.at.replace(minute=max(27, clock.at.minute))
    adapter.fetch_daily_auc.return_value = rows
    return pipeline_service.run_matrix_computation(db, cfg, DAY, is_frozen=True, run_dual_ai=False, samples=1)


def local(market, monkeypatch):
    db, cfg, *_ = market
    with monkeypatch.context() as mp:
        mp.setattr(Settings, "has_meoz_api_key", lambda _: False)
        return query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=DAY)


def seed(m, symbol=SYM):
    return dict(
        m[3].fetch_daily_auc.return_value[0],
        symbol=symbol,
        m_price=10.3,
        auc_pct_chg=3,
        auc_vol_ratio=3,
        auc_to_pre_vol_pct=3,
        open_bid_pct=0.5,
    )


@pytest.mark.parametrize("source", ["vr", "bool", "venue", "pv", "obp", "valid"])
@pytest.mark.parametrize("fault", ["expired", "digest", "fingerprint", "missing", "aged"])
def test_unattested_history_never_importable(market, monkeypatch, source, fault):
    db, _, clock, _, rt = market
    row = seed(market)
    if source == "vr":
        row["auc_vol_ratio"] = 0.9996
    if source == "bool":
        row["auc_vol_ratio"] = True
    if source == "pv":
        row.pop("auc_to_pre_vol_pct")
    if source == "obp":
        row.pop("open_bid_pct")
    inputs = [row, dict(row, symbol="SZ600001")] if source == "venue" else [row]
    if source == "pv" or fault == "aged":
        inputs.append(seed(market, SYMS[1]))
    first = write(market, inputs)
    assert any(r["symbol"] == SYM for r in first["candidates"]) is (source in ("valid", "obp"))
    if fault == "expired":
        rt.delete_key(PROOF)
    if fault == "fingerprint":
        db.execute("UPDATE daily_auction SET name='新名称'")
    if fault in ("digest", "missing"):
        proof = rt.get_json(PROOF)
        if fault == "digest":
            proof["digest"] = "mismatch"
        else:
            proof["inputs"].clear()
        rt.set_json(PROOF, proof)
    if fault == "aged" or fault == "expired":
        clock.at += timedelta(days=3)
    if fault not in ("aged", "expired"):
        clock.at += timedelta(days=1)
    payload = local(market, monkeypatch)
    assert payload["candidates"] == [] and not payload["recoverable_original"]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("old_proof", [True, False])
def test_partial_refresh_is_per_symbol(market, monkeypatch, reverse, old_proof):
    db, _, clock, _, rt = market
    db.execute("UPDATE screener_daily_snapshot SET high=10.1")
    old = seed(market, SYMS[1])
    new = dict(seed(market), auc_to_pre_vol_pct=0, open_bid_pct=0)
    stale = dict(seed(market, SYMS[2]), auc_vol_ratio=0.9996)
    pair = [old, stale]
    write(market, pair[::-1] if reverse else pair)
    if not old_proof:
        rt.delete_key(PROOF)
    clock.at += timedelta(seconds=1)
    write(market, [new])
    assert db.fetch_scalar("SELECT COUNT(*) FROM daily_auction") == 3
    rows = {r["symbol"]: r for r in local(market, monkeypatch)["candidates"]}
    assert set(rows) == ({SYM, SYMS[1]} if old_proof else {SYM})
    assert rows[SYM]["hunter_score"] == 80 and rows[SYM]["open_bid_pct"] == 0
    db.execute("UPDATE daily_auction SET name='改名' WHERE symbol=?", [SYMS[1]])
    assert [r["symbol"] for r in local(market, monkeypatch)["candidates"]] == [SYM]


@pytest.mark.parametrize("order", ["conflict_first", "conflict_last"])
def test_partial_refresh_cannot_launder_venue(market, monkeypatch, order):
    a = seed(market)
    conflict = [a, dict(a, symbol="SZ600001")]
    if order == "conflict_first":
        write(market, conflict)
        last = write(market, [a])
    else:
        write(market, [a])
        last = write(market, [dict(a, symbol="SZ600001"), seed(market, SYMS[1])])
    assert SYM not in [r["symbol"] for r in last["candidates"]]
    market[2].at += timedelta(days=1)
    assert SYM not in [r["symbol"] for r in local(market, monkeypatch)["candidates"]]


def test_cached_local_cannot_outlive_proof(market, monkeypatch):
    write(market, [seed(market)])
    assert local(market, monkeypatch)["candidates"]
    market[-1].delete_key(PROOF)
    assert not local(market, monkeypatch)["candidates"]


@pytest.mark.parametrize("defect", ["missing", "altered", "expired"])
def test_unrelated_missing_record_does_not_clear_verified_zero(market, monkeypatch, defect):
    db, _, clock, _, rt = market
    db.execute("UPDATE screener_daily_snapshot SET high=10.1")
    new = dict(seed(market), auc_to_pre_vol_pct=0, open_bid_pct=0)
    write(market, [seed(market, SYMS[1])])
    clock.at += timedelta(minutes=2)
    write(market, [new])
    proof = rt.get_json(PROOF)
    if defect == "missing":
        proof["inputs"].pop(SYMS[1], None)
    elif defect == "altered":
        proof["inputs"][SYMS[1]] = {"values": [1, 0]}
    else:
        clock.at += timedelta(hours=36) - timedelta(minutes=1)
    rt.set_json(PROOF, proof)
    data = local(market, monkeypatch)
    assert [(r["symbol"], r["hunter_score"]) for r in data["candidates"]] == [(SYM, 80)]
