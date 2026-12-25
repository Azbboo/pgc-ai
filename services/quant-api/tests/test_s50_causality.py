"""Boundary tests for split-adjusted signal prices, lookback windows and seat aliases."""
from datetime import date, timedelta
from inspect import signature

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import lifecycle_service, repository, verification_service
from app.domains.strategy.history_loader import _load_market_history_bundle_unlocked as load
from app.engines.strategy_arena import STRATEGY_BY_ID, MarketHistoryBundle, evaluate_strategy_on_date
from app.engines.strategy_arena.chan_structure import detect_pivots
from app.engines.strategy_arena.stock_dna import compute_stock_dna
from app.storage.duckdb_client import DuckDBClient
from tests.test_hotmoney_resonance_v2 import (
    BRANCH,
    SID,
    SYM,
    TD,
    Archive,
    joint,
    load_seat_profiles,
    market,
    normalize_seat_pattern,
    picks,
)
from tests.test_structure_strategies_v3 import BREAK, platform

DAYS = [str(date(2026, 1, 1) + timedelta(days=i)) for i in range(185)]


@pytest.mark.parametrize("sid", ["auction_hunter", BREAK])
def test_future_one_cent_dividend_cannot_change_signal(sid):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        if sid == BREAK:
            rows = platform()
            rows[20].update(open=9.95, high=10.12, low=9.91, close=10.10)
            for i, row in enumerate(rows):
                row["prev_close"] = rows[i-1]["close"] if i else row["close"]
        else:
            rows = [dict(open=12.02, high=12.45 if 15 <= i < 19 else 12.38 if i == 19 else 12.13,
                         low=11.98, close=12.02, prev_close=12.02, vol=100) for i in range(20)]
            rows.append(dict(open=12.38, high=12.4, low=12.1, close=12.17, prev_close=12.02, vol=100))
            db.execute("""INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,
                       auc_vol,auc_vol_ratio,auc_to_pre_vol_pct,open_bid_pct) VALUES (?,?,'样本股份',12.38,3,15e7,12116316,3,5,.5)""",
                       [DAYS[20], SYM])
        signal = DAYS[len(rows)-1]
        x = rows[-1]["close"] - .01
        rows.append(dict(open=x, high=x+.1, low=x-.1, close=x, prev_close=x, vol=100))
        db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',?,?,?,?,?,?,?,10,1)",
                       [(DAYS[i], SYM, r["open"], r["high"], r["low"], r["close"], r["prev_close"],
                         round((r["close"]/r["prev_close"]-1)*100, 2), r["vol"]) for i, r in enumerate(rows)])

        def replay(day):
            bundle = load(db, as_of=day, max_days=185)
            ps = evaluate_strategy_on_date(bundle, sid, STRATEGY_BY_ID[sid]["default_params"], signal)
            return ps, compute_stock_dna(bundle, SYM, bundle.date_to_idx[signal])

        expected = replay(signal)
        assert bool(expected[0]) == (sid == BREAK)
        assert replay(DAYS[len(rows)-1]) == expected
    finally:
        db.close()


@pytest.mark.parametrize("active,created,updated,tagged,expected", [
    (False, "2025-01-01", "2027-01-01", True, 1),
    (False, "2025-01-01", TD, True, 0),
    (True, "2027-01-01", "2027-01-01", False, 0),
    (True, "2025-01-01", "2027-01-01", False, 0),
    (True, TD, TD, False, 1),
])
def test_alias_revision_cutoff(active, created, updated, tagged, expected):
    alias = dict(created_at=created, updated_at=updated, is_active=active,
                 normalized_pattern=normalize_seat_pattern(BRANCH), trader_name="陈小群")
    b = market()
    rows = joint() if tagged else [dict(r, hot_money_tag=None) for r in joint()]
    b.seat_profiles_by_date = load_seat_profiles(Archive(rows, [alias]), b)
    assert b.seat_profiles_by_date[TD][SYM]["high_hot_cnt"] == expected
    assert len(picks(b, SID)) == expected


@pytest.mark.parametrize("sid,expected", [("trend_core_dip_v2", 120), ("vol_breakout", 60)])
def test_sync_and_queue_score_same_window_without_narrowing_cache(monkeypatch, sid, expected):
    shared = MarketHistoryBundle(DAYS, {}, {}, {}, {}, {}, {}, {}, {})
    v = dict(strategy_id=sid, version_id="ver", status="ACTIVE", params=STRATEGY_BY_ID[sid]["default_params"])
    seen = []

    def save(db, bundle, version, **kw):
        seen.append(len(bundle.evaluation_dates))
        return dict(picks=[], metrics={})

    def read(db, max_days=60, **kwargs):
        assert max_days >= expected + 65 and kwargs["eval_days"] == expected
        if expected == 120:
            assert "auction" in (kwargs.get("skip_tables") or ())
        else:
            assert "auction" not in (kwargs.get("skip_tables") or ())
        return shared

    for mod in [verification_service, lifecycle_service]:
        monkeypatch.setattr(mod, "load_market_history_bundle", read)
        monkeypatch.setattr(mod, "list_strategy_versions", lambda db: [v])
        monkeypatch.setattr(mod, "_persist_version_picks_and_outcomes", save)
    verification_service.rescan_single_strategy_version(object(), "ver")
    lifecycle_service._rescan_or_enqueue_version(object(), "ver", force_rescan=True)
    assert seen == [expected] * 2 and shared.evaluation_days is None


def test_scan_warmup():
    assert signature(repository.load_market_history_bundle).parameters["max_days"].default >= 70
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        # Only the first two bars establish the bottom of the 60-session platform.
        bars = [(9.8, 10, 9.4 if i < 2 else 9.75, 9.9, 120 if i < 30 else 80) for i in range(60)]
        bars += [(10, 10.4, 9.99, 10.35, 200), (10, 10.25, 9.9, 10.2, 100)]
        db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'测试股份',?,?,?,?,?,0.1,?,8,1)",
                       [(DAYS[i], SYM, o, h, low, close, bars[i-1][3] if i else o, vol)
                        for i, (o, h, low, close, vol) in enumerate(bars)])
        history = repository.load_market_history_bundle(db, initialize=False, use_cache=False)
        picks = evaluate_strategy_on_date(history, BREAK, STRATEGY_BY_ID[BREAK]["default_params"], DAYS[61])
        assert len(history.dates) == 62 and [p["symbol"] for p in picks] == [SYM]
    finally:
        db.close()


def test_pivot_confirmation_is_opt_in():
    strokes = [dict(low=1, high=2)] * 4
    assert [p["is_confirmed"] for p in detect_pivots(strokes, include_confirmation=True)] == [True, False]
    assert "is_confirmed" not in detect_pivots(strokes)[0]
