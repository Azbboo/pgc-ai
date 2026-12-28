"""Compare actual on-disk receipts to the worker's one shared, batch-scoped message."""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import marks, sessions
from app.domains.overview import freshness
from app.domains.screener import daily_batch
from app.domains.screener import snapshot_service as svc
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot

DAY = "2026-12-17"
NOW = datetime(2026, 12, 17, 10, 30, tzinfo=sessions.CN)
A, B = "600001.SH", "600002.SH"
KEY = f"pgc:screener:last_sync:{DAY}"
MARKET = "pgc:market:snapshot:latest"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    db = DuckDBClient(tmp_path / "source", DEFAULT_SCHEMA_PATH)
    cfg = Settings(_env_file=None, meoz_api_key="offline-fixture")
    rt = svc.get_redis_runtime(cfg)
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    monkeypatch.setattr(svc, "_last_today_sync_meta", {})
    monkeypatch.setattr(svc, "_cst_now", lambda: NOW)
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: [DAY])
    monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *args: (True, False))
    monkeypatch.setattr(svc, "time", Mock(time=Mock(return_value=NOW.timestamp())))
    for name in ("hydrate_unified_emotion_daily", "hydrate_daily_valuation", "hydrate_daily_auction",
                 "hydrate_theme_daily_flow", "hydrate_theme_kpl_members", "hydrate_dual_engine_wide_tables"):
        monkeypatch.setattr(svc, name, Mock(return_value={}))
    adapter = Mock()
    monkeypatch.setattr(svc, "get_meoz_adapter", lambda _: adapter)

    def batch(symbols, price=10):
        rows = [dict(symbol=s, tradedate=DAY, close=price, vol=100) for s in symbols]
        adapter.query.side_effect = lambda name, **kw: rows if name == "daily" else []
        return svc.ensure_screener_window(db, settings=cfg)

    yield db, cfg, rt, batch
    db.close()


@pytest.mark.parametrize("case", ["null", "future", "wrong", "settled", "settled_legacy", "future_pool", "backfill"])
def test_no_auxiliary_upgrade(desk, case):
    db, cfg, rt, _ = desk
    os.utime(db.db_path, (NOW.timestamp(), NOW.timestamp()))
    meta = dict(trade_date=DAY, updated_at=NOW.isoformat(), synced=True, daily_days_fetched=1, quotes_observed_at=None)
    if case == "future":
        meta["quotes_observed_at"] = (NOW + timedelta(seconds=1)).isoformat()
    if case == "wrong":
        meta["quotes_observed_at"] = (NOW - timedelta(days=1)).isoformat()
    if case == "backfill":
        meta.update(trade_date="2026-12-16", quotes_observed_at=NOW.isoformat())
    if case == "future_pool":
        os.utime(db.db_path, (1, 1))
        rt.set_json(f"pgc:strategy:live_limit_pool:v2:{DAY}", {"fetched_at": "10:30:01"})
    elif case.startswith("settled"):
        if case == "settled":
            rt.set_json(MARKET, {**meta, "synced": False})
        rt.set_json(KEY, dict(trade_date=DAY, ts=NOW.timestamp(), is_settled_final=True))
    else:
        rt.set_json(MARKET, meta)
    assert freshness.intraday_freshness(db, cfg).status == "stale"


def test_same_second_and_partial_batch_even_across_reader_reload(desk, monkeypatch, tmp_path):
    db, _, rt, batch = desk
    target = tmp_path / "reader"
    ids = iter(["z", "a", "b"])
    monkeypatch.setattr(daily_batch, "uuid4", lambda: next(ids))
    batch([A, B])
    first = rt.get_json(KEY)
    assert publish_duckdb_snapshot(db, target)
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert set(marks.verified_marks(reader, [A, B], NOW)) == {A, B}
        batch([B], 20)
        second = rt.get_json(KEY)
        assert not marks.verified_marks(reader, [A, B], NOW)
        assert second["receipt_count"] == 2 and second["verified_symbols"] == [B]
        assert publish_duckdb_snapshot(db, target)
        reader.check_published_snapshot(force=True)
        verified = marks.verified_marks(reader, [A, B], NOW)
        assert list(verified) == [B] and verified[B]["price"] == 20
        assert not marks.verified_marks(reader, [B], NOW + timedelta(seconds=181))
        for invalid in (first, {**second, "receipt_id": "missing"}, {**second, "ts": NOW.timestamp() - 1},
                        {**second, "verified_symbols": [A]}, {**second, "receipt_id": None},
                        {**second, "quotes_observed_at": None}, {**second, "is_closed_final": True}):
            rt.set_json(KEY, invalid)
            assert not marks.verified_marks(reader, [A, B], NOW)
        result = batch([])
        assert result["receipt_id"] == "b" and result["accepted"] == 0 and result["latest_requested"]
        assert publish_duckdb_snapshot(db, target)
        reader.check_published_snapshot(force=True)
        rt.set_json(KEY, second)
        assert not marks.verified_marks(reader, [A, B], NOW)
    finally:
        reader.close()


def test_request_response_and_missing_receipt(desk, monkeypatch):
    db, cfg, rt, batch = desk
    later = NOW + timedelta(seconds=600)
    monkeypatch.setattr(svc, "time", Mock(time=Mock(side_effect=[NOW.timestamp(), later.timestamp()])))
    result = batch([A])
    meta = rt.get_json(KEY)
    assert meta["ts"] == NOW.timestamp()
    assert result["quotes_observed_at"] == later.astimezone(UTC).isoformat()
    assert not marks.verified_marks(db, [A], NOW)
    assert not marks.verified_marks(db, [A], later)
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    db.execute("DELETE FROM market_feed_receipts")
    rt.set_json(KEY, {**meta, "quotes_observed_at": NOW.isoformat()})
    assert not marks.verified_marks(db, [A], NOW)
    rt.set_json(KEY, dict(ts=NOW.timestamp(), trade_date=DAY, verified_symbols=[A], is_closed_final=False))
    assert marks.verified_marks(db, [A], NOW)[A]["price"] == 10


def test_late_older_receipt_and_new_failure_barrier(desk):
    db, cfg, rt, batch = desk
    batch([A])
    valid = rt.get_json(KEY)
    old = NOW.timestamp() - 90
    daily_batch.save_batch(db, daily_batch.daily_batch(DAY, []), started=old, received=old + 2, is_close=False)
    assert not marks.verified_marks(db, [A], NOW)
    rt.set_json(MARKET, dict(synced=False, latest_requested=True, accepted=0, trade_date=DAY,
                             quotes_observed_at=None, updated_at=NOW.isoformat()))
    rt.set_json(KEY, valid)
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    # Publication of a new, valid batch restores evidence even with a later physical file timestamp.
    batch([B], 20)
    rt.delete_key(MARKET)
    assert set(marks.verified_marks(db, [A, B], NOW)) == {B}
    assert freshness.intraday_freshness(db, cfg).status == "live"


def test_history_only_does_not_refresh_latest(desk, monkeypatch):
    db, _, rt, batch = desk
    batch([A])
    before = rt.get_json(KEY)
    monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *args: (False, False))
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: ["2026-12-16", DAY])
    result = batch([A], 22)
    assert result.get("latest_requested") is False
    assert result["reason"] == "history_only" and result["quotes_observed_at"] is None
    assert rt.get_json(KEY) == before
    assert db.fetch_scalar("SELECT count(*) FROM market_feed_receipts WHERE trade_date=?", [DAY]) == 1
