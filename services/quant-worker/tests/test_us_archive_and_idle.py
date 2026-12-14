"""Batch A US Worker Tests: real OHLC, IV/GEX daily history tables, multi-expiry & CLOSED idle."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import worker.us_main as us_main
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.us_main import run_us_daemon, run_us_once
from worker.us_session import get_us_market_session

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.connectors.us_market.base import (  # noqa: E402
    UsBar,
    UsExpirationMeta,
    USMarketAdapter,
    UsOptionChainSnapshot,
    UsOptionContract,
    UsQuoteSnapshot,
)
from app.domains.us_options.universe_service import ensure_us_universe_seeded  # noqa: E402
from app.infra.redis_client import RedisRuntime, us_chain_key  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.us_duckdb_client import UsDuckDBClient  # noqa: E402

NY_TZ = ZoneInfo("America/New_York")


class _RichUsAdapter(USMarketAdapter):
    def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
        return UsQuoteSnapshot(
            symbol=symbol,
            price=152.0,
            prev_close=148.0,
            change=4.0,
            pct_chg=2.7,
            volume=2_500_000,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
        )

    def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
        return [
            UsBar(timestamp=f"2026-11-{10 + i:02d}", open=140.0 + i, high=142.0 + i, low=139.0 + i, close=141.0 + i, volume=1000000, vwap=140.5 + i, transactions=5000)
            for i in range(6)
        ] + [
            UsBar(timestamp="2026-12-01", open=149.2, high=154.8, low=147.9, close=152.0, volume=3_100_000, vwap=151.4, transactions=42_000)
        ]

    def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
        return [
            UsExpirationMeta(expiration="2026-12-04", dte=3, is_weekly=True, contract_count=2),
            UsExpirationMeta(expiration="2026-12-11", dte=10, is_weekly=True, contract_count=2),
            UsExpirationMeta(expiration="2026-12-18", dte=17, is_monthly=True, contract_count=2),
            UsExpirationMeta(expiration="2026-12-24", dte=23, is_weekly=True, contract_count=2),
        ]

    def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
        return UsOptionChainSnapshot(
            underlying=underlying,
            expiration=expiration,
            spot_price=152.0,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
            calls=[
                UsOptionContract(
                    occ_symbol=f"O:{underlying}{expiration.replace('-', '')[2:]}C00150000",
                    underlying=underlying,
                    expiration=expiration,
                    contract_type="call",
                    strike=150.0,
                    bid=5.0,
                    ask=5.2,
                    mid=5.1,
                    last=5.1,
                    volume=800,
                    open_interest=3500,
                    implied_volatility=0.44,
                    delta=0.55,
                    gamma=0.035,
                    theta=-0.12,
                    vega=0.14,
                )
            ],
            puts=[
                UsOptionContract(
                    occ_symbol=f"O:{underlying}{expiration.replace('-', '')[2:]}P00150000",
                    underlying=underlying,
                    expiration=expiration,
                    contract_type="put",
                    strike=150.0,
                    bid=3.0,
                    ask=3.2,
                    mid=3.1,
                    last=3.1,
                    volume=600,
                    open_interest=2400,
                    implied_volatility=0.48,
                    delta=-0.45,
                    gamma=0.032,
                    theta=-0.11,
                    vega=0.14,
                )
            ],
        )

    async def stream_live_events(self, symbols, *, stop_event=None):
        if False:
            yield


def test_us_archive_writes_real_ohlc_iv_gex_and_3_expirations(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "cn_oltp.duckdb", DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(tmp_path / "us_olap.duckdb", tmp_path / "us_pq")
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_oltp.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us_olap.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_pq"),
    )
    ensure_us_universe_seeded(db)
    db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol != 'NVDA'")

    rt = RedisRuntime("")
    eod_utc = datetime(2026, 12, 1, 16, 35, tzinfo=NY_TZ).astimezone(UTC)
    summary = run_us_once(
        db,
        us_db,
        api_cfg,
        WorkerSettings(),
        adapter=_RichUsAdapter(),
        redis_runtime=rt,
        now_utc=eod_utc,
    )
    assert summary["chains_updated"] == 3
    assert rt.get_json(us_chain_key("NVDA", "2026-12-04")) is not None
    assert rt.get_json(us_chain_key("NVDA", "2026-12-11")) is not None
    assert rt.get_json(us_chain_key("NVDA", "2026-12-18")) is not None
    assert rt.get_json(us_chain_key("NVDA", "2026-12-24")) is None

    daily = us_db.fetchone_dict("SELECT * FROM us_underlying_daily WHERE symbol = 'NVDA'")
    assert daily is not None
    assert daily["open"] == 149.2
    assert daily["high"] == 154.8
    assert daily["low"] == 147.9
    assert daily["transactions"] == 42_000

    iv_row = us_db.fetchone_dict("SELECT * FROM us_iv_history_daily WHERE underlying = 'NVDA'")
    assert iv_row is not None
    assert abs(float(iv_row["atm_iv_30d"]) - 0.46) < 0.001
    assert iv_row["hv_20d"] is not None and float(iv_row["hv_20d"]) > 0

    gex_row = us_db.fetchone_dict("SELECT * FROM us_gex_history_daily WHERE underlying = 'NVDA'")
    assert gex_row is not None
    assert int(gex_row["total_call_oi"]) == 3500
    assert int(gex_row["total_put_oi"]) == 2400

    us_db.close()
    db.close()


def test_us_daemon_throttles_when_market_closed(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "cn_closed.duckdb", DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(tmp_path / "us_closed.duckdb", tmp_path / "us_closed_pq")
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_closed.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us_closed.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_closed_pq"),
    )
    sat_utc = datetime(2026, 12, 5, 11, 0, tzinfo=NY_TZ).astimezone(UTC)
    closed_session = get_us_market_session(sat_utc)
    assert closed_session.session == "CLOSED"

    wait_calls = 0
    poll_calls = 0

    class _FakeStopEvent:
        def wait(self, timeout: float = 0.0) -> bool:
            nonlocal wait_calls
            wait_calls += 1
            return wait_calls >= 3

    monkeypatch.setattr(us_main.threading, "Event", _FakeStopEvent)
    monkeypatch.setattr(us_main.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(us_main, "get_us_market_session", lambda _now=None: closed_session)

    def _spy_run_once(*_args, **_kwargs):
        nonlocal poll_calls
        poll_calls += 1
        return {"skipped": False, "trade_date": closed_session.trade_date, "eod_archived": False}

    monkeypatch.setattr(us_main, "run_us_once", _spy_run_once)
    run_us_daemon(db, us_db, api_cfg, WorkerSettings(), poll_seconds=30)

    # Warmed cache once on startup, then skipped redundant CLOSED polls on cycles 2 & 3
    assert poll_calls == 1
    assert wait_calls == 3
    us_db.close()
    db.close()

def test_partial_option_outage_keeps_confirmed_stock_checks_and_other_expiries(monkeypatch):
    """Never lose a stock check or reuse another expiry's walls after a partial read."""
    from app.connectors.us_market import MassiveError, MassiveUnauthorizedError

    now = datetime(2026, 12, 1, 10, 34, 25, 765400, tzinfo=NY_TZ)
    monkeypatch.setattr(us_main, "ensure_us_universe_seeded", lambda _db: None)
    monkeypatch.setattr(
        us_main, "list_us_universe",
        lambda *_a, **_k: [{"symbol": symbol} for symbol in ["SPY", "NVDA", "AAPL", "QQQ", "TLT"]],
    )
    visited = []
    checked = []

    class Faults(_RichUsAdapter):
        def get_option_expirations(self, underlying):
            if underlying == "SPY":
                raise MassiveError("test fault", status_code=503)
            if underlying == "QQQ":
                raise MassiveUnauthorizedError("test fault", status_code=401)
            return super().get_option_expirations(underlying)

        def get_option_chain(self, underlying, expiration):
            if (underlying, expiration) in [("NVDA", "2026-12-04"), ("AAPL", "2026-12-11")]:
                raise TimeoutError("test fault")
            return super().get_option_chain(underlying, expiration)

    def see(chain, session):
        assert session.observed_at == now
        visited.append((chain.underlying, chain.expiration))
        return {"expiration": chain.expiration}

    def check(quote, front, walls, session):
        assert session.observed_at == now
        checked.append((quote.symbol, front and front.expiration, walls and walls["expiration"]))
        return 1

    result = run_us_once(
        None, None, Settings(), WorkerSettings(), adapter=Faults(), redis_runtime=RedisRuntime(""),
        hooks=us_main.UsWorkerHooks(on_chain_snapshot=see, on_evaluate_rules=check), now_utc=now,
    )
    assert result["quotes_updated"] == result["rules_triggered"] == 4
    assert len(result["errors"]) == 4 and "test fault" not in str(result["errors"])
    assert checked == [
        ("SPY", None, None), ("NVDA", None, None),
        ("AAPL", "2026-12-04", "2026-12-04"), ("QQQ", None, None),
    ]
    assert visited == [
        ("NVDA", "2026-12-11"), ("NVDA", "2026-12-18"),
        ("AAPL", "2026-12-04"), ("AAPL", "2026-12-18"),
    ]


def test_poll_rechecks_session_when_chain_response_crosses_the_close(monkeypatch):
    from datetime import timedelta

    opened = datetime(2026, 12, 1, 15, 59, 59, tzinfo=NY_TZ)
    checks = []
    clock = opened

    class Slow(_RichUsAdapter):
        def get_option_expirations(self, underlying):
            nonlocal clock
            clock = opened + timedelta(seconds=3)
            return []

    monkeypatch.setattr(us_main, "get_us_market_session", lambda *_args: get_us_market_session(clock))
    monkeypatch.setattr(us_main, "ensure_us_universe_seeded", lambda _db: None)
    monkeypatch.setattr(us_main, "list_us_universe", lambda *_a, **_k: [{"symbol": "NVDA"}])
    config = Settings()
    rt = RedisRuntime("")
    hooks = us_main.build_default_us_hooks(None, config, rt)
    monkeypatch.setattr(us_main, "evaluate_us_monitor_rules", lambda *a, **kw: checks.append(kw["at"]) or [])
    report = run_us_once(None, None, config, WorkerSettings(), adapter=Slow(), hooks=hooks, redis_runtime=rt)
    assert report["session"] == "REGULAR" and report["quotes_updated"] == 1
    assert checks == [] and report["errors"] == []
