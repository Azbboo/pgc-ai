"""A settlement marker can arrive before the API's read-only price file."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market import marks, sessions
from app.domains.review import today_desk_quotes as quotes
from app.domains.screener import snapshot_service as snapshot
from app.domains.screener.daily_batch import daily_batch, save_batch
from app.infra.oltp_store import DualLayerStorageClient
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.snapshot_publisher import publish_duckdb_snapshot
from tests.test_today_plan_desk import DAY, A, B, add
from tests.test_today_plan_desk import desk as desk
from tests.test_today_plan_guards import item

KEY = f"pgc:screener:last_sync:{DAY}"


def _prepare_ingestor(monkeypatch, clock, runtime, feed):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "quant-worker"))
    from worker import market_ingestor

    for module in (marks, snapshot, market_ingestor):
        monkeypatch.setattr(module, "get_redis_runtime", lambda *_: runtime)
    monkeypatch.setattr(market_ingestor, "ensure_starter_directory", lambda *_: None)
    monkeypatch.setattr(market_ingestor, "sync_directory_if_stale", lambda *a, **kw: {"synced": True})
    monkeypatch.setattr(snapshot, "_last_today_sync_meta", {})
    monkeypatch.setattr(snapshot, "_cst_now", lambda: clock.at)
    monkeypatch.setattr(snapshot, "time", SimpleNamespace(time=lambda: clock.at.timestamp()))
    monkeypatch.setattr(snapshot, "get_recent_real_trade_dates", lambda **kw: [DAY])
    for name in (
        "hydrate_unified_emotion_daily",
        "hydrate_daily_valuation",
        "hydrate_daily_auction",
        "hydrate_theme_daily_flow",
        "hydrate_theme_kpl_members",
        "hydrate_dual_engine_wide_tables",
    ):
        monkeypatch.setattr(snapshot, name, lambda *a, **kw: {})

    def query(name, **kwargs):
        if name != "daily":
            return []
        return [
            dict(
                tradedate=DAY,
                symbol=feed.symbol,
                name="样本",
                open=10,
                high=11,
                low=9,
                close=feed.price,
                pre_close=10,
                vol=10000,
                amount=1e8,
            )
        ]

    adapter = SimpleNamespace(query=query, close=lambda: None)
    monkeypatch.setattr(snapshot, "get_meoz_adapter", lambda *_: adapter)
    return market_ingestor.run_market_ingest_once


@pytest.fixture
def publication(desk, tmp_path, monkeypatch):
    client, _, _, _, clock = desk
    assert add(client, A, low=10, high=10.2, stop=9.8, target=10.4).status_code == 200
    feed = SimpleNamespace(symbol=A, price=9.31)
    config = SimpleNamespace(has_meoz_api_key=lambda: True)
    path = tmp_path / "api.duckdb"
    with (
        closing(RedisRuntime("")) as runtime,
        closing(DuckDBClient(tmp_path / "worker.duckdb", DEFAULT_SCHEMA_PATH)) as writer,
    ):
        run = _prepare_ingestor(monkeypatch, clock, runtime, feed)

        def ingest(symbol, price, *, publish=True, publisher=None, force=False):
            feed.symbol, feed.price = symbol, price
            result = run(
                writer,
                config,
                publish_path=str(path),
                publish_duckdb=publish,
                publisher=publisher,
                force=force,
            )
            assert result["window"]["synced"] and result["duckdb_published"] is publish
            return runtime.get_json(KEY)

        yield client, clock, writer, path, ingest, runtime


@pytest.mark.parametrize("scenario", ["throttle", "immediate", "retry", "same_second", "daily_quotes"])
def test_unpublished_close_cannot_certify_intraday_file(publication, scenario):
    client, clock, writer, path, ingest, runtime = publication
    if scenario == "daily_quotes":
        writer.execute(
            """INSERT INTO daily_quotes(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
                                        turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
               VALUES (?,?,'样本',10,11,9,10.3,10,3,1,1,10,10,10,11,9)""",
            [DAY, A],
        )
    clock.at = clock.at.replace(hour=14, minute=59)
    ingest(A, 9.31, publish=scenario != "throttle")
    if scenario == "throttle":
        clock.at = clock.at.replace(hour=15, minute=2)
        assert publish_duckdb_snapshot(writer, path)
    clock.at = clock.at.replace(hour=15, minute=5)
    retry = scenario in ("retry", "same_second")
    if retry:
        prior = ingest(B, 10.3)
        assert prior["verified_symbols"] == [B]
        if scenario == "retry":
            clock.at = clock.at.replace(minute=6)

    with closing(DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)) as reader:
        private = client.app.dependency_overrides[get_db]().oltp
        published = DualLayerStorageClient(reader, private)
        client.app.dependency_overrides[get_db] = lambda: published
        before = item(client)
        assert before["cur_price"] == (10.3 if scenario == "daily_quotes" else None)
        observed = []

        def before_replace(db, target):
            meta = runtime.get_json(KEY)
            assert meta["is_closed_final"] and meta["verified_symbols"] == [A]
            sql = "SELECT close FROM screener_daily_snapshot WHERE trade_date=? AND symbol=?"
            assert writer.fetch_scalar(sql, [DAY, A]) == 10.15
            assert reader.fetch_scalar(sql, [DAY, A]) == 9.31
            observed.append(item(client))
            if scenario == "throttle":
                clock.at = clock.at.replace(minute=7)
            return publish_duckdb_snapshot(db, target)

        if scenario == "throttle":
            latest = ingest(A, 10.15, publish=False)
            assert before_replace(writer, path)
        else:
            latest = ingest(A, 10.15, publisher=before_replace, force=retry)
        lag = observed[0]
        if scenario == "daily_quotes":
            assert lag["cur_price"] == 10.3 and lag["trigger_label"] == "高于买区"
        else:
            assert lag["cur_price"] is None and lag["dist_to_trigger_pct"] is None
            assert lag["trigger_label"] == "待出价"
        if scenario == "same_second":
            assert prior["ts"] == latest["ts"] and prior["receipt_id"] != latest["receipt_id"]
        final = item(client)
        assert final["cur_price"] == 10.15 and final["trigger_label"] == "落入买区"
        assert final["dist_to_trigger_pct"] == 0
        assert (
            reader.fetch_scalar(
                "SELECT accepted FROM market_feed_receipts WHERE receipt_id=? AND trade_date=? AND is_close",
                [latest["receipt_id"], DAY],
            )
            == 1
        )


def test_receipt_must_match_date_close_count_and_each_available_identifier(desk, monkeypatch):
    client, _, market, _, clock = desk
    assert add(client, A).status_code == 200
    clock.at = clock.at.replace(hour=15, minute=5)
    ts = clock.at.timestamp()
    batch = daily_batch(DAY, [dict(tradedate=DAY, symbol=A, close=10.15)])
    intraday = save_batch(market, batch, started=ts, received=ts + 2, is_close=False)
    rid = save_batch(market, batch, started=ts, received=ts + 2, is_close=True)
    other = "2026-12-03"
    old = daily_batch(other, [dict(tradedate=other, symbol=A, close=10.0)])
    wrong_day = save_batch(market, old, started=ts, received=ts + 2, is_close=True)
    proof = dict(trade_date=DAY, is_closed_final=True, verified_symbols=[A])
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=lambda _: proof))

    for attrs in (
        {},
        {"ts": float("nan")},
        {"ts": ts + 2},
        {"receipt_id": intraday, "ts": ts},
        {"receipt_id": wrong_day, "ts": ts},
        {"receipt_id": rid, "ts": ts + 0.002},
        {"receipt_id": rid, "verified_symbols": [A, B]},
        {"receipt_id": rid, "verified_symbols": []},
    ):
        proof = dict(trade_date=DAY, is_closed_final=True, verified_symbols=[A]) | attrs
        row = item(client)
        assert row["cur_price"] is None and row["trigger_label"] == "待出价", attrs
    for attrs in ({"ts": ts + 0.0009}, {"receipt_id": rid}, {"receipt_id": rid, "ts": ts}):
        proof = (
            dict(trade_date=DAY, is_closed_final=True, verified_symbols=[A, A.lower(), "", " ", None]) | attrs
        )
        assert item(client)["cur_price"] == 10.15, attrs


@pytest.mark.parametrize("as_text", [True, False])
def test_legacy_request_timestamp_uses_utc_for_naive_times(as_text):
    now = datetime(2026, 12, 4, 15, 5, 1, 123456, tzinfo=sessions.CN)
    db = Mock()
    marker = {"ts": now.timestamp()}
    for stamp in (now, now.astimezone(UTC).replace(tzinfo=None)):
        db.fetchall_tuples.return_value = [
            ("other", "bad date"),
            ("receipt", stamp.isoformat() if as_text else stamp),
        ]
        assert quotes._receipt_matches(db, DAY, marker, 1)
