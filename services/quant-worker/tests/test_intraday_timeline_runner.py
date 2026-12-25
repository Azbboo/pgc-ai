"""Offline market observations through the worker, including actual DuckDB writes."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from worker import intraday_timeline_runner as runner
from worker import main, strategy_scheduler
from worker.config import WorkerSettings, ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.domains.market.sessions import CN  # noqa: E402
from app.domains.strategy import live_intraday_service as live  # noqa: E402
from app.domains.strategy import query_service  # noqa: E402
from app.domains.strategy.intraday_timeline import is_confirmed_signal  # noqa: E402
from app.domains.strategy.intraday_timeline_store import load_timeline_rows_db  # noqa: E402
from app.domains.strategy.repository import clear_bundle_cache, ensure_default_strategy_versions  # noqa: E402
from app.engines.strategy_arena import LIVE_STRATEGY_IDS  # noqa: E402
from app.infra.redis_client import get_redis_runtime  # noqa: E402
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

TD = "2026-12-08"
A, B, C = "600000.SH", "600001.SH", "600002.SH"
AUCTION, TREND = "r08_weak_to_strong", "trend_core_dip_v2"


def when(at, day=TD):
    return datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=CN)


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    client.execute("INSERT INTO screener_daily_snapshot VALUES ('2026-12-07', ?, '样本',10,10,10,10,10,0,100,2,1)", [A])
    client.execute("INSERT INTO daily_auction (trade_date, symbol, m_price) VALUES (?, ?, 10.2)", [TD, A])
    ensure_default_strategy_versions(client)
    yield client
    clear_bundle_cache()
    client.close()


@pytest.fixture
def feed(monkeypatch):
    state = SimpleNamespace(price=10.4, size=100, sealed=False, auction_picks=[A], evaluated=[])
    state.cfg = Settings(_env_file=None)
    state.raw_daily_fetch = live._fetch_live_daily_cached
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: self is state.cfg)

    def daily(cfg, td, **kwargs):
        assert td == TD and not kwargs["force_refresh"]
        return {
            sym: {"symbol": sym, "trade_date": td, "name": "样本", "open": 10.2, "prev_close": 10,
                  "close": state.price, "high": 11, "low": 8.9, "amount_yi": 2, "pct_chg": 4}
            for sym in (f"{600000 + i}.SH" for i in range(state.size))
        }

    def pool(cfg, td, **kwargs):
        limits = {A: {"symbol": A, "limit_type": "u", "is_break": False}} if state.sealed else {}
        return {"trade_date": td, "limits": limits}

    def evaluate(bundle, sid, params, td, *, limit):
        assert td == TD and limit == 48
        assert params["blocked_stages"] == [] and params["max_market_break_rate"] == 100
        state.evaluated.append(sid)
        if sid == AUCTION:
            assert bundle.auction_by_date[TD][A]["m_price"] == 10.2
            return [{"symbol": sym, "price": 10.2, "score": 87} for sym in state.auction_picks]
        return [{"symbol": C, "score": 82}] if sid == TREND else []

    monkeypatch.setattr(live, "_fetch_live_daily_cached", daily)
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", pool)
    monkeypatch.setattr(query_service, "evaluate_strategy_on_date", evaluate)
    return state


def test_sealed_turnover_first_board_survives_ranking_and_confirms_on_second_tick(db, monkeypatch):
    cfg = Settings(_env_file=None)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: self is cfg)
    bars = {
        sym: dict(symbol=sym, trade_date=TD, name="样本", open=10., low=10., high=10.,
                  close=10., prev_close=10., amount_yi=5., pct_chg=0., vol=1000.)
        for sym in (f"{600000 + i}.SH" for i in range(100))
    }
    bars[A].update(open=10.2, low=10.1, high=11., close=11., pct_chg=10.)
    bars[B].update(open=11., low=11., high=11., close=11., pct_chg=10.)
    limits = {
        sym: dict(symbol=sym, name="样本", limit_type="u", is_break=False, limit_times=1, open_times=0,
                  fd_amount_yi=1.5, amount_yi=5., close=11., pct_chg=10., first_time=at)
        for sym, at in [(A, "10:15"), (B, "09:25")]
    }
    monkeypatch.setattr(live, "_fetch_live_daily_cached", Mock(return_value=bars))
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", Mock(return_value={"trade_date": TD, "limits": limits}))

    for hits, at in enumerate(("10:16", "10:17"), start=1):
        runner.run_intraday_timeline_tick(db, cfg, now_cn=when(at))
        rows = [r for r in load_timeline_rows_db(db, TD) if r["strategy_id"] == "first_board"]
        assert [r["symbol"] for r in rows] == [A]
        row = rows[0]
        assert row["first_score"] == 50. and row["first_grade"] == "B"
        assert row["status"] == "LIMIT_UP" and row["hit_count"] == hits
        assert is_confirmed_signal(row) == (hits == 2)


def test_auction_0925_cutoff_and_continuous_60_second_scan(db, feed, monkeypatch):
    cfg = feed.cfg
    load = Mock(wraps=runner.load_market_history_bundle)
    monkeypatch.setattr(runner, "load_market_history_bundle", load)

    def observe(at):
        feed.evaluated.clear()
        return runner.run_intraday_timeline_tick(db, cfg, now_cn=when(at))

    assert observe("09:24")["skipped"]
    assert observe("09:25")["saved"] == 1
    assert set(feed.evaluated) == {AUCTION}
    first = load_timeline_rows_db(db, TD)[0]
    assert first["first_seen_at"] == "09:25" and first["first_price"] == 10.4
    assert first["peak_price_after"] == 10.4
    feed.price = 10.6
    assert observe("09:30")["saved"] == 2
    assert set(feed.evaluated) == LIVE_STRATEGY_IDS
    assert observe("09:35")["saved"] == 2
    get_redis_runtime(cfg).delete_key(f"pgc:strategy:intraday_timeline:v1:{TD}")
    feed.auction_picks.append(B)
    feed.sealed, feed.price = True, 11
    assert observe("09:36")["saved"] == 2
    assert set(feed.evaluated) == LIVE_STRATEGY_IDS - {AUCTION}
    rows = {r["symbol"]: r for r in load_timeline_rows_db(db, TD)}
    assert B not in rows and rows[A]["first_seen_at"] == "09:25"
    assert rows[A]["latest_price"] == rows[A]["peak_price_after"] == 11
    assert rows[A]["status"] == "LIMIT_UP" and rows[A]["hit_count"] == 3
    assert rows[C]["hit_count"] == 3 and rows[C]["first_seen_at"] == "09:30"
    assert load.call_count == 1
    assert observe("11:31")["saved"] == 2
    assert observe("11:32")["skipped"] and observe("12:59")["skipped"]
    assert observe("13:00")["saved"] == 2
    before = load_timeline_rows_db(db, TD)
    feed.size = 99
    assert observe("13:01")["skipped"] and not feed.evaluated
    assert load_timeline_rows_db(db, TD) == before


def test_auction_open_without_a_candle_or_limit_pool(db, feed, monkeypatch):
    # Exercise the actual raw daily normalizer with a genuine opening price but no close.
    adapter = Mock()
    adapter.query.return_value = [
        {"symbol": f"{600000 + i}.SH", "tradedate": TD, "open": 10.2, "pre_close": 10, "close": 0}
        for i in range(100)
    ]
    monkeypatch.setattr(live, "get_meoz_adapter", lambda cfg: adapter)
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, **kw: None)
    monkeypatch.setattr(live, "_fetch_live_daily_cached", feed.raw_daily_fetch)
    monkeypatch.setattr(live, "_cst_now", lambda: when("09:25:20"))
    result = runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:25:20"))
    assert result["saved"] == 1
    row = load_timeline_rows_db(db, TD)[0]
    assert row["first_seen_at"] == "09:25" and row["first_price"] == 10.2 and row["first_pct_chg"] == 2


def test_broadcast_only_on_first_hit_even_after_cache_loss(db, feed, monkeypatch):
    rt = get_redis_runtime(feed.cfg)
    send = Mock()
    monkeypatch.setattr(rt, "publish_event", send)
    picks = {TREND: [{"symbol": C, "grade": "A", "score": 85, "signal_tag": "趋势低吸"}]}
    monkeypatch.setattr(runner, "_scan_strategies", Mock(return_value=picks))

    run = runner.run_intraday_timeline_tick
    assert run(db, feed.cfg, now_cn=when("09:36"))["signals_published"] == 0
    assert load_timeline_rows_db(db, TD)[0]["events"][0]["type"] == "FIRST_HIT"
    assert run(db, feed.cfg, now_cn=when("09:37"))["signals_published"] == 0
    rt.delete_key(f"pgc:strategy:intraday_timeline:v1:{TD}")
    assert run(db, feed.cfg, now_cn=when("09:38"))["signals_published"] == 1
    rt.delete_key(f"pgc:strategy:intraday_timeline:v1:{TD}")
    assert run(db, feed.cfg, now_cn=when("09:39"))["signals_published"] == 0
    assert load_timeline_rows_db(db, TD)[0]["hit_count"] == 4
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages WHERE stance='SIGNAL'") == 1
    send.assert_called_once()
    assert send.call_args.kwargs["channel"] == BARRAGE_EVENTS_CHANNEL
    event = send.call_args.args[0]
    assert event["type"] == "barrage_new" and event["channel"] == "CN_A"
    assert event["item"]["stance"] == "SIGNAL" and event["item"]["symbol"] == C
    assert event["item"]["mentions"][0]["pct_chg"] == 4


def test_failed_mirror_write_cannot_regress_history_or_downgrade_resonance(db, feed, monkeypatch):
    rt = get_redis_runtime(feed.cfg)
    key = f"pgc:strategy:intraday_timeline:v1:{TD}"
    send = Mock()
    monkeypatch.setattr(rt, "publish_event", send)
    first = {"symbol": C, "grade": "A", "score": 82}
    fresh = {"symbol": A, "grade": "S", "score": 94}
    scan = Mock(side_effect=[
        {TREND: [first]},
        {TREND: [first, fresh], "first_board": [fresh]},
        {TREND: [first, fresh], "first_board": [fresh]},
        {TREND: [first, fresh], "first_board": [fresh]},
        {TREND: [first, fresh]},
    ])
    monkeypatch.setattr(runner, "_scan_strategies", scan)
    run = runner.run_intraday_timeline_tick
    assert run(db, feed.cfg, now_cn=when("09:36"))["signals_published"] == 0
    with monkeypatch.context() as patch:
        patch.setattr(rt, "set_json", Mock(side_effect=RuntimeError("mirror unavailable")))
        feed.price = 10.9
        assert run(db, feed.cfg, now_cn=when("09:37"))["signals_published"] == 0
    assert len(rt.get_json(key)) == 1 and len(load_timeline_rows_db(db, TD)) == 3
    feed.price = 10.5
    assert run(db, feed.cfg, now_cn=when("09:38"))["signals_published"] == 1
    assert run(db, feed.cfg, now_cn=when("09:39"))["signals_published"] == 1
    result = run(db, feed.cfg, now_cn=when("09:40"))
    assert result["saved"] == 3 and result["signals_published"] == 0
    for state in (load_timeline_rows_db(db, TD), rt.get_json(key)):
        rows = {(r["strategy_id"], r["symbol"]): r for r in state}
        assert rows[TREND, C]["hit_count"] == 5 and rows[TREND, C]["peak_price_after"] == 10.9
        assert rows[TREND, A]["first_seen_at"] == "09:37" and rows[TREND, A]["hit_count"] == 4
        assert rows["first_board", A]["status"] == "FADED"
    assert [call.args[0]["item"]["is_resonance"] for call in send.call_args_list] == [False, True]


@pytest.mark.parametrize("at,expected", [
    ("09:25:00", 1), ("11:30:00", 1), ("11:30:01", 0), ("11:31:30", 0),
    ("13:00:00", 1), ("15:00:00", 1), ("15:00:01", 0), ("15:01:30", 0),
])
def test_grace_period_persists_without_broadcast(db, feed, monkeypatch, at, expected):
    sid = AUCTION if at.startswith("09:25") else TREND
    picks = {sid: [{"symbol": A, "grade": "S", "score": 93}]}
    monkeypatch.setattr(runner, "_scan_strategies", Mock(return_value=picks))
    publish = Mock(wraps=runner.publish_intraday_strategy_signals)
    monkeypatch.setattr(runner, "publish_intraday_strategy_signals", publish)
    if sid != AUCTION:
        # Pre-seed 2 prior observations so the boundary tick tests confirmation broadcast gating.
        assert runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:35:00"))["signals_published"] == 0
        assert runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:36:00"))["signals_published"] == 0
        publish.reset_mock()
    result = runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when(at))
    assert result["saved"] == 1 and result["signals_published"] == expected
    assert publish.call_count == expected
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == expected
    expected_first = "09:25" if sid == AUCTION else "09:35"
    assert load_timeline_rows_db(db, TD)[0]["first_seen_at"] == expected_first
    cached = get_redis_runtime(feed.cfg).get_json(f"pgc:strategy:intraday_timeline:v1:{TD}")
    assert cached[0]["first_seen_at"] == expected_first


def test_barrage_failure_leaves_timeline_and_cache_intact(db, feed, monkeypatch, caplog):
    publish = Mock(side_effect=RuntimeError("private details"))
    monkeypatch.setattr(runner, "publish_intraday_strategy_signals", publish)
    result = runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:36"))
    assert not result["skipped"] and result["saved"] == 1 and result["signals_published"] == 0
    assert "Strategy barrage publication failed (RuntimeError)" in caplog.text
    assert "private details" not in caplog.text
    assert publish.call_args.kwargs["prev_rows"] == []
    rows = load_timeline_rows_db(db, TD)
    cached = get_redis_runtime(feed.cfg).get_json(f"pgc:strategy:intraday_timeline:v1:{TD}")
    assert rows[0]["symbol"] == cached[0]["symbol"] == C
    assert runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:37"))["saved"] == 1
    assert publish.call_args.kwargs["prev_rows"][0]["hit_count"] == 1
    assert load_timeline_rows_db(db, TD)[0]["hit_count"] == 2


def test_automatic_settlement_once_per_session_and_failure_isolation(db, feed, monkeypatch):
    cfg = feed.cfg
    run = runner.run_intraday_timeline_tick
    assert run(db, cfg, now_cn=when("09:30", "2026-12-12"))["skipped"]
    assert run(db, cfg, now_cn=when("09:30", "2026-10-01"))["skipped"]
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_scan_strategies", Mock(side_effect=RuntimeError))
        assert run(db, cfg, now_cn=when("15:00"))["reason"] == "capture_error"
    assert run(db, cfg, now_cn=when("15:01"))["saved"] == 1
    settle = Mock(wraps=runner.settle_intraday_timeline_outcomes)
    monkeypatch.setattr(runner, "settle_intraday_timeline_outcomes", settle)
    assert run(db, cfg, now_cn=when("15:02"))["closed"] == 1
    assert run(db, cfg, now_cn=when("16:32"))["skipped"]
    assert settle.call_count == 1
    assert load_timeline_rows_db(db, TD)[0]["close_price"] == feed.price
    run(db, cfg, now_cn=when("15:02", "2026-12-09"))
    assert settle.call_count == 2


def test_run_once_and_verify_call_settlement_once(db, monkeypatch):
    cfg = Settings(_env_file=None)
    ws = WorkerSettings(
        _env_file=None, WORKER_ENABLE_MARKET_INGESTOR=False, WORKER_ENABLE_INTEL_SCHEDULER=False,
        WORKER_ENABLE_STRATEGY_SCHEDULER=False, WORKER_ENABLE_RULE_EVALUATOR=False,
        WORKER_ENABLE_RESEARCH_CHECKS=False, WORKER_ENABLE_RESEARCH_QUEUE=False,
        WORKER_ENABLE_AGENT_SCHEDULER=False, WORKER_ENABLE_KOL_SCHEDULER=False,
    )
    settle = Mock(return_value={"skipped": False})
    monkeypatch.setattr(runner, "settle_intraday_timeline_outcomes", settle)
    monkeypatch.setattr(strategy_scheduler, "sync_and_verify_strategy_arena", Mock(return_value={}))
    monkeypatch.setattr(main, "repair_and_retag_local_lhb_seats", Mock(return_value={}))
    main.run_once(db, cfg, ws)
    assert settle.call_count == 1
    ws.enable_strategy_scheduler = True
    main.run_once(db, cfg, ws)
    assert settle.call_count == 2
    ws.enable_intraday_timeline = False
    main.run_once(db, cfg, ws)
    assert settle.call_count == 2


@pytest.mark.parametrize("enabled", [True, False])
def test_daemon_drives_timeline_once_per_minute_independently(db, monkeypatch, enabled):
    cfg = Settings(_env_file=None)
    ws = WorkerSettings(
        _env_file=None, WORKER_ENABLE_INTRADAY_TIMELINE=enabled, WORKER_MARKET_POLL_SECONDS=300,
        WORKER_ENABLE_RESEARCH_CHECKS=False, WORKER_ENABLE_RESEARCH_QUEUE=False,
        WORKER_ENABLE_AGENT_SCHEDULER=False, WORKER_ENABLE_KOL_SCHEDULER=False,
    )
    assert main._effective_poll_seconds(ws, now_cn=when("09:30")) == 60
    seconds = iter([15, 30, 59, 90, 150])
    done = Mock()
    done.is_set.side_effect = [False] * 5 + [True]
    done.wait.return_value = False
    runtime = Mock()
    runtime.pop_worker_command.return_value = None
    events = []
    monkeypatch.setattr(main, "threading", SimpleNamespace(Event=lambda: done))
    monkeypatch.setattr(main, "signal", Mock())
    monkeypatch.setattr(main, "get_redis_runtime", lambda cfg: runtime)
    monkeypatch.setattr(main, "time", SimpleNamespace(time=lambda: next(seconds), monotonic=lambda: 100))
    monkeypatch.setattr(main, "CallAuctionScheduler", Mock())
    monkeypatch.setattr(main, "repair_and_retag_local_lhb_seats", Mock(return_value={}))
    monkeypatch.setattr(main, "run_market_ingest_once", lambda *a, **kw: events.append("ingest"))
    monkeypatch.setattr(main, "run_intraday_timeline_tick", lambda *a: events.append("tick"))
    main.run_daemon(db, cfg, ws)
    assert events == ["ingest"] + (["tick"] * 3 if enabled else [])


def test_auction_window_requires_an_active_live_version():
    sid = "broken_board_rebound"
    assert not runner.opening_ids({})
    active = {"status": "ACTIVE", "params": {"entry_mode": "AUCTION_OPEN"}}
    assert runner.opening_ids({sid: active, AUCTION: {"status": "SHADOW"}, TREND: active}) == {TREND}
