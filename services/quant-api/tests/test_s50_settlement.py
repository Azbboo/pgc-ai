"""The ledger only knows executions and individual quotes visible by the requested close."""
from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import performance, repository
from app.engines.strategy_arena import backtest_strategy_params, compute_pick_outcome
from app.engines.strategy_arena.outcomes import locked_entry
from app.routes.strategy import router
from app.storage.duckdb_client import DuckDBClient, get_db
from tests.strategy_activation_samples import activate_fixture_versions, seed_retired_fixture
from tests.test_hotmoney_resonance_v2 import BUY, DAYS, SELL, SID, SIGNAL, SYM, P, history

VER = dict(version_id=SID + "@v2.0", version_tag="v2.0", strategy_id=SID, params=P)


@pytest.fixture
def market():
    bundle = history()
    bundle.auction_by_date[BUY][SYM].update(m_price=10.2)
    bundle.bars_by_sym[SYM][BUY].update(open=10.2, qfq_ratio=1, prev_close=10, pct_chg=5)
    bundle.bars_by_sym[SYM][SELL].update(prev_close=10.5, pct_chg=2.86)
    return bundle


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    repository.ensure_default_strategy_versions(store)
    activate_fixture_versions(store)
    seed_retired_fixture(store, SID)
    seed_retired_fixture(store, "auction_hunter")
    yield store
    store.close()


def save(db, bundle):
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',?,?,?,?,?,?,100,10,1)",
                   [(d, SYM, x["open"], x["high"], x["low"], x["close"], x["prev_close"], x["pct_chg"])
                    for d, x in bundle.bars_by_sym[SYM].items()])
    db.execute("INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg) VALUES (?,?,'样本股份',10.2,2)",
               [BUY, SYM])
    repository._persist_version_picks_and_outcomes(db, bundle, VER, force_rescan=True)


def ledger(db, **opts):
    return performance.get_strategy_history_payload(db, strategy_id=SID, days=50, **opts)


def test_http_as_of_is_applied_before_filters_and_statistics(db, market):
    save(db, market)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        for path in ("history", "performance"):
            for invalid in ("2026-02-29", "20261021", "not-a-date"):
                assert client.get("/strategy/" + path, params={"as_of": invalid}).status_code == 422
        for day, price, verified in [(SIGNAL, None, 0), (BUY, 10.2, 0), (SELL, 10.2, 1)]:
            params = dict(strategy_id=SID, as_of=day, days=50)
            result = client.get("/strategy/history", params=params).json()
            item, = result["items"]
            assert item["entry_close"] == price
            assert item["t0_o2c_pct"] == (2.94 if price else None)
            assert item["exit_trade_date"] == (SELL if verified else None)
            assert item["next_close_pct"] == (5.88 if verified else None)
            assert item["t5_close_pct"] is None and result["summary"]["verified"] == verified
            if not verified:
                assert item["outcome_status"] == "PENDING" and item["split_trail_ret_pct"] is None
            for key in ("WIN", "BIG_MEAT"):
                assert client.get("/strategy/history", params=params | {"outcome_filter": key}).json()["total"] == verified
            card = client.get("/strategy/performance", params=params).json()
            assert card["end_date"] == day
            row = next(x for x in card["leaderboard"] if x["strategy_id"] == SID)
            assert row["verified_picks"] == verified and row["avg_close_pct"] == (5.57 if verified else 0)


def test_suspension_does_not_advance_horizons(db, market):
    del market.bars_by_sym[SYM][DAYS[23]]
    market.bars_by_date[DAYS[23]] = []
    save(db, market)
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?,'600008.SH','同业',10,10,10,10,10,0,100,10,1)", [DAYS[23]])
    for n in [3, 5, 10, 20]:
        day = DAYS[21 + n]
        card = performance.get_strategy_performance_payload(db, strategy_id=SID, as_of=day)
        row = next(x for x in card["leaderboard"] if x["strategy_id"] == SID)
        assert row[f"avg_t{n}_pct"] == 0
        item, = ledger(db, as_of=day)["items"]
        assert item[f"t{n}_close_pct"] is None and item[f"t{n}_max_pct"] is None
        assert item["max_dd_20d_pct"] is None
        assert ledger(db, as_of=DAYS[22+n])["items"][0][f"t{n}_close_pct"] is not None


@pytest.mark.parametrize("suspended", [False, True])
def test_resumed_exit_independent_of_fixed_quote(db, market, suspended):
    if suspended:
        del market.bars_by_sym[SYM][SELL]
        market.bars_by_date[SELL] = []
    else:
        market.bars_by_sym[SYM][SELL].update(open=9.45, high=9.45, low=9.45, close=9.45, pct_chg=-10)
        market.bars_by_sym[SYM][DAYS[23]].update(open=9.7, low=9.5, high=10.1, close=10, pct_chg=5.82, prev_close=9.45)
    save(db, market)
    days = DAYS[:23]
    cut = replace(market, dates=days, date_to_idx={d: i for i, d in enumerate(days)})
    repository._persist_version_picks_and_outcomes(db, cut, VER, force_rescan=True)
    assert ledger(db)["summary"]["verified"] == 0
    assert not ledger(db, outcome_filter="NOODLE")["total"]
    for force in (True, False, False):
        saved = repository._persist_version_picks_and_outcomes(db, market, VER, force_rescan=force)
        assert saved["metrics"]["verified_picks"] == 1
        result = ledger(db)
        item, = result["items"]
        assert item["exit_trade_date"] == DAYS[23] and item["outcome_status"] == "COMPLETE"
        assert result["summary"]["verified"] == 1
        assert item["split_trail_ret_pct"] == result["summary"]["avg_primary_pct"] == -2.25
        assert item["next_close_pct"] == (None if suspended else -7.35)
        assert not ledger(db, outcome_filter="NOODLE")["total"]
        assert result["summary"]["noodles"] == 0
        assert backtest_strategy_params(market, SID, P)[1]["verified_picks"] == 1
        out = compute_pick_outcome(market, SYM, SIGNAL, 10, entry_mode="NEXT_OPEN")
        assert out["outcome_status"] != "PENDING"


@pytest.mark.parametrize("symbol,limit,near", [("600001.SH", 11, 10.98), ("300001.SZ", 12, 11.96),
                                                 ("920001.BJ", 13, 12.96), ("600001.SH", 11.06, 11.05)])
@pytest.mark.parametrize("auction", [True, False])
def test_exact_opening_limit_in_raw_cents(market, symbol, limit, near, auction):
    prior = 10.05 if limit == 11.06 else 10
    for price in (near, limit):
        market.bars_by_sym[symbol] = {BUY: dict(open=price / 2, high=price / 2, low=5, close=5,
                                                prev_close=prior / 2, qfq_ratio=.5)}
        market.auction_by_date[BUY] = {symbol: dict(m_price=price, auc_pct_chg=(price/prior-1)*100)} if auction else {}
        assert locked_entry(market, symbol, BUY, True) == (price == limit)


@pytest.mark.parametrize("sid,mode", [("auction_hunter", "AUCTION_OPEN"), ("first_board", "CLOSE")])
def test_first_sellable_day_for_same_day_entries(db, market, monkeypatch, sid, mode):
    version = next(v for v in repository.list_strategy_versions(db)
                   if v["strategy_id"] == sid and v["status"] in ("ACTIVE", "RETIRED"))
    market.bars_by_sym[SYM][BUY].update(open=9, high=9, low=9, close=9, prev_close=10, pct_chg=-10, qfq_ratio=1)
    market.bars_by_sym[SYM][SELL].update(open=9.4, high=9.8, low=9.3, close=9.7, prev_close=9, pct_chg=7.78)
    market.auction_by_date[SIGNAL] = {SYM: {"m_price": 10, "auc_pct_chg": 0}}
    market.bars_by_sym[SYM][SIGNAL].update(open=10, high=10.1, low=9.8, close=10, prev_close=10)
    row = dict(symbol=SYM, name="样本股份", industry="银行", grade="A", score=75, price=10, pct_chg=0, amount_yi=10,
               emotion_stage="start", factors={"entry_mode": mode}, reason_brief="样本")
    monkeypatch.setattr(repository, "evaluate_strategy_on_date", lambda b, s, p, d, **kw: [row] if d == SIGNAL else [])
    save(db, market)
    for last, count in [(BUY, 0), (SELL, 1)]:
        days = DAYS[:DAYS.index(last)+1]
        cut = replace(market, dates=days, date_to_idx={d: i for i, d in enumerate(days)})
        saved = repository._persist_version_picks_and_outcomes(db, cut, version, force_rescan=True)
        assert saved["metrics"]["verified_picks"] == count
        for cutoff in (None, last):
            report = performance.get_strategy_history_payload(db, strategy_id=sid, days=50, as_of=cutoff)
            assert report["summary"]["verified"] == count
            item, = report["items"]
            assert item["exit_trade_date"] == (SELL if count else None)
            assert item["next_close_pct"] == -10
            assert item["primary_pct"] == (-3.29 if count else None)
