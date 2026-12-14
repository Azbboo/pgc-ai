"""M1 Tests: quant-worker-us NY DST Session State Machine & One-Shot Worker Pipeline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

import worker.us_main as us_main
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.us_main import UsWorkerHooks, run_us_daemon, run_us_once
from worker.us_session import get_us_market_session, is_us_market_holiday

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
from app.infra.redis_client import US_TICK_CHANNEL, RedisRuntime, us_chain_key, us_quote_key, us_structure_key  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.us_duckdb_client import UsDuckDBClient  # noqa: E402

NY_TZ = ZoneInfo("America/New_York")


def test_ny_session_dst_and_session_transitions() -> None:
    # Summer EDT (UTC-4): 2026-07-15 (Wednesday)
    pre_edt = datetime(2026, 7, 15, 8, 30, tzinfo=NY_TZ).astimezone(UTC)
    s_pre = get_us_market_session(pre_edt)
    assert s_pre.session == "PRE_MARKET"
    assert s_pre.is_dst is True
    assert s_pre.timezone_abbr == "EDT"
    assert s_pre.is_eod_archive_window is False

    reg_edt = datetime(2026, 7, 15, 10, 0, tzinfo=NY_TZ).astimezone(UTC)
    s_reg = get_us_market_session(reg_edt)
    assert s_reg.session == "REGULAR"
    assert s_reg.is_market_open is True

    # 16:00 - 16:15 ET Index Extended
    ext_edt = datetime(2026, 7, 15, 16, 10, tzinfo=NY_TZ).astimezone(UTC)
    s_ext = get_us_market_session(ext_edt)
    assert s_ext.session == "INDEX_EXTENDED"
    assert s_ext.is_market_open is True
    assert s_ext.is_eod_archive_window is False

    # 16:35 ET After Hours + EOD Archive Window
    ah_edt = datetime(2026, 7, 15, 16, 35, tzinfo=NY_TZ).astimezone(UTC)
    s_ah = get_us_market_session(ah_edt)
    assert s_ah.session == "AFTER_HOURS"
    assert s_ah.is_extended_hours is True
    assert s_ah.is_eod_archive_window is True
    assert "EDT" in s_ah.et_time_str
    assert "BJT" in s_ah.bjt_time_str

    # Winter EST (UTC-5): 2026-12-01 (Tuesday)
    reg_est = datetime(2026, 12, 1, 10, 0, tzinfo=NY_TZ).astimezone(UTC)
    s_est = get_us_market_session(reg_est)
    assert s_est.session == "REGULAR"
    assert s_est.is_dst is False
    assert s_est.timezone_abbr == "EST"
    assert s_est.trade_date == "2026-12-01"

    # Weekend & Holidays
    sat_est = datetime(2026, 12, 5, 11, 0, tzinfo=NY_TZ).astimezone(UTC)
    assert get_us_market_session(sat_est).session == "CLOSED"

    assert is_us_market_holiday(date(2026, 1, 1)) is True
    assert is_us_market_holiday(date(2026, 4, 3)) is True  # Good Friday 2026
    assert is_us_market_holiday(date(2026, 11, 26)) is True  # Thanksgiving 2026
    assert is_us_market_holiday(date(2026, 12, 25)) is True
    xmas = datetime(2026, 12, 25, 11, 0, tzinfo=NY_TZ).astimezone(UTC)
    assert get_us_market_session(xmas).session == "CLOSED"


class _FakeUsAdapter(USMarketAdapter):
    def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
        return UsQuoteSnapshot(
            symbol=symbol,
            price=150.0,
            prev_close=145.0,
            change=5.0,
            pct_chg=3.45,
            volume=1000000,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
        )

    def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
        return []

    def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
        return [UsExpirationMeta(expiration="2026-12-18", dte=17, is_monthly=True, contract_count=1)]

    def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
        return UsOptionChainSnapshot(
            underlying=underlying,
            expiration=expiration,
            spot_price=150.0,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
            calls=[
                UsOptionContract(
                    occ_symbol=f"O:{underlying}261218C00150000",
                    underlying=underlying,
                    expiration=expiration,
                    contract_type="call",
                    strike=150.0,
                    bid=4.5,
                    ask=4.7,
                    mid=4.6,
                    last=4.6,
                    volume=500,
                    open_interest=2000,
                    implied_volatility=0.45,
                    delta=0.52,
                    gamma=0.03,
                    theta=-0.12,
                    vega=0.11,
                )
            ],
            puts=[],
        )

    async def stream_live_events(self, symbols, *, stop_event=None):
        if False:
            yield


def test_us_worker_skips_when_key_unset_and_archives_with_adapter(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "cn_oltp.duckdb", DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(tmp_path / "us_olap.duckdb", tmp_path / "us_parquet")
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_oltp.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us_olap.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_parquet"),
    )
    worker_cfg = WorkerSettings()

    # 1. Unset MASSIVE_API_KEY skips safely without fabricating ticks
    skipped = run_us_once(db, us_db, api_cfg, worker_cfg)
    assert skipped["skipped"] is True
    assert skipped["reason"] == "MASSIVE_API_KEY_UNSET"
    assert skipped["quotes_updated"] == 0

    # Restrict universe to 2 symbols for fast test
    db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol NOT IN ('SPY', 'NVDA')")

    # 2. With adapter + EOD archive window (16:35 ET on 2026-12-01)
    rt = RedisRuntime("")
    published: list[dict] = []
    # Spy publish_event
    orig_pub = rt.publish_event

    def _spy_pub(payload: dict, *, channel: str = US_TICK_CHANNEL) -> int:
        published.append({"channel": channel, "payload": payload})
        return orig_pub(payload, channel=channel)

    rt.publish_event = _spy_pub  # type: ignore[method-assign]

    hooks = UsWorkerHooks(
        on_chain_snapshot=lambda ch, _s: {"underlying": ch.underlying, "call_wall": 150.0},
        on_evaluate_rules=lambda _q, _c, _st, _checked_at: 1,
    )
    eod_utc = datetime(2026, 12, 1, 16, 35, tzinfo=NY_TZ).astimezone(UTC)
    summary = run_us_once(
        db,
        us_db,
        api_cfg,
        worker_cfg,
        adapter=_FakeUsAdapter(),
        redis_runtime=rt,
        hooks=hooks,
        now_utc=eod_utc,
    )

    assert summary["skipped"] is False
    assert summary["quotes_updated"] == 2
    assert summary["chains_updated"] == 2
    assert summary["rules_triggered"] == 2
    assert summary["eod_archived"] is True
    assert summary["eod_counts"] == {"daily_rows": 2, "chain_rows": 2}

    assert rt.get_json(us_quote_key("NVDA"))["price"] == 150.0
    assert rt.get_json(us_chain_key("NVDA", "2026-12-18"))["spot_price"] == 150.0
    assert rt.get_json(us_structure_key("NVDA"))["call_wall"] == 150.0
    assert len(published) == 2 and published[0]["channel"] == US_TICK_CHANNEL

    # Parquet files archived cleanly
    pq_daily = us_db.read_parquet_table("us_underlying_daily", month_ym="2026-12")
    pq_chain = us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-12")
    assert len(pq_daily) == 2
    assert len(pq_chain) == 2

    us_db.close()
    db.close()


def test_us_worker_eod_archive_deduplication_and_daemon(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "cn_oltp_dedup.duckdb", DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(tmp_path / "us_olap_dedup.duckdb", tmp_path / "us_parquet_dedup")
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_oltp_dedup.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us_olap_dedup.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_parquet_dedup"),
    )
    worker_cfg = WorkerSettings()
    ensure_us_universe_seeded(db)
    db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol != 'SPY'")
    eod_utc = datetime(2026, 12, 1, 16, 35, tzinfo=NY_TZ).astimezone(UTC)

    # 1. Explicit force_eod_archive=False suppresses re-archiving even during 16:35 ET window
    res_suppressed = run_us_once(
        db,
        us_db,
        api_cfg,
        worker_cfg,
        adapter=_FakeUsAdapter(),
        redis_runtime=RedisRuntime(""),
        now_utc=eod_utc,
        force_eod_archive=False,
    )
    assert res_suppressed["eod_archived"] is False
    assert res_suppressed["eod_counts"] == {"daily_rows": 0, "chain_rows": 0}

    # 2. run_us_daemon archives at most once per trade_date across repeated 16:35 ET poll cycles
    eod_session = get_us_market_session(eod_utc)
    archive_flags_seen: list[bool | None] = []
    archive_count = 0
    tick_count = 0

    class _FakeStopEvent:
        def __init__(self) -> None:
            self._stopped = False

        def set(self) -> None:
            self._stopped = True

        def wait(self, timeout: float = 0.0) -> bool:
            return self._stopped or tick_count >= 3

    fake_stop = _FakeStopEvent()
    monkeypatch.setattr(us_main.threading, "Event", lambda: fake_stop)
    monkeypatch.setattr(us_main.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(us_main, "get_us_market_session", lambda _now=None: eod_session)

    def _fake_run_once(
        _db,
        _us_db,
        _api_cfg,
        _worker_cfg,
        *,
        hooks=None,
        force_eod_archive=None,
    ):
        nonlocal tick_count, archive_count
        tick_count += 1
        archive_flags_seen.append(force_eod_archive)
        did_archive = bool(force_eod_archive)
        if did_archive:
            archive_count += 1
        return {
            "skipped": False,
            "trade_date": eod_session.trade_date,
            "eod_archived": did_archive,
        }

    monkeypatch.setattr(us_main, "run_us_once", _fake_run_once)
    run_us_daemon(db, us_db, api_cfg, worker_cfg, poll_seconds=5)

    assert tick_count == 3
    assert archive_flags_seen == [True, False, False]
    assert archive_count == 1

    us_db.close()
    db.close()


def test_us_worker_lazy_eod_duckdb_no_persistent_lock(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "cn_oltp_lazy.duckdb", DEFAULT_SCHEMA_PATH)
    us_db_path = tmp_path / "us_olap_lazy.duckdb"
    us_pq_dir = tmp_path / "us_parquet_lazy"
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_oltp_lazy.duckdb"),
        US_DUCKDB_PATH=str(us_db_path),
        US_PARQUET_DIR=str(us_pq_dir),
    )
    worker_cfg = WorkerSettings()
    ensure_us_universe_seeded(db)
    db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol != 'SPY'")

    # 1. Regular hours (10:00 ET) with us_db=None: must NOT open or create a DuckDB lock
    reg_utc = datetime(2026, 12, 1, 10, 0, tzinfo=NY_TZ).astimezone(UTC)
    res_reg = run_us_once(
        db,
        None,
        api_cfg,
        worker_cfg,
        adapter=_FakeUsAdapter(),
        redis_runtime=RedisRuntime(""),
        now_utc=reg_utc,
    )
    assert res_reg["skipped"] is False
    assert res_reg["eod_archived"] is False
    assert not us_db_path.exists()

    # 2. EOD window (16:35 ET) with us_db=None: opens lazily, archives, exports Parquet, and closes cleanly
    eod_utc = datetime(2026, 12, 1, 16, 35, tzinfo=NY_TZ).astimezone(UTC)
    res_eod = run_us_once(
        db,
        None,
        api_cfg,
        worker_cfg,
        adapter=_FakeUsAdapter(),
        redis_runtime=RedisRuntime(""),
        now_utc=eod_utc,
    )
    assert res_eod["eod_archived"] is True
    assert res_eod["eod_counts"] == {"daily_rows": 1, "chain_rows": 1}
    assert us_db_path.is_file()

    # 3. Subsequent RW and RO processes can immediately open us_db_path with zero lock conflict
    quant_api_root = Path(__file__).resolve().parents[2] / "quant-api"
    probe_rw = (
        "from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"db = UsDuckDBClient({str(us_db_path)!r}, {str(us_pq_dir)!r}, read_only=False); "
        "rows = db.fetchall_dicts('SELECT symbol, close FROM us_underlying_daily'); "
        "assert rows == [{'symbol': 'SPY', 'close': 150.0}], rows; "
        "db.close()"
    )
    subprocess.run([sys.executable, "-c", probe_rw], cwd=str(quant_api_root), check=True)

    ro_db = UsDuckDBClient(us_db_path, us_pq_dir, read_only=True)
    assert ro_db.fetchall_dicts("SELECT symbol, close FROM us_underlying_daily") == [
        {"symbol": "SPY", "close": 150.0}
    ]
    ro_db.close()
    db.close()


def test_us_worker_archive_25x100_eod_fast_and_concurrent_ro_never_zero(tmp_path) -> None:
    us_db_path = tmp_path / "us_eod_25x100.duckdb"
    us_pq_dir = tmp_path / "us_eod_25x100_pq"
    api_cfg = Settings(
        US_DUCKDB_PATH=str(us_db_path),
        US_PARQUET_DIR=str(us_pq_dir),
    )

    # Pre-seed Day 1 so existing rows are present before Day 2 EOD archive
    seed_db = UsDuckDBClient(us_db_path, us_pq_dir, read_only=False)
    seed_db.bulk_upsert_rows(
        "us_underlying_daily",
        (
            "trade_date",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "prev_close",
            "pct_chg",
            "volume",
            "vwap",
            "transactions",
        ),
        [
            ("2026-11-30", f"SYM{i:02d}", 100.0, 101.0, 99.0, 100.5, 100.0, 0.5, 1000, 100.2, 10)
            for i in range(25)
        ],
    )
    seed_db.close()

    quant_api_root = Path(__file__).resolve().parents[2] / "quant-api"
    quant_worker_root = Path(__file__).resolve().parents[1]

    # Subprocess A polls RO count continuously while Subprocess B runs 25x100 EOD archive
    reader_code = (
        "import json, time; "
        "from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"ro = UsDuckDBClient({str(us_db_path)!r}, {str(us_pq_dir)!r}, read_only=True); "
        "counts = []; errs = []; deadline = time.perf_counter() + 3.0; "
        "exec('while time.perf_counter() < deadline:\\n"
        "  try:\\n"
        "    counts.append(ro.fetch_scalar(\"SELECT COUNT(*) FROM us_underlying_daily\"))\\n"
        "  except Exception as e:\\n"
        "    errs.append(type(e).__name__)\\n"
        "  time.sleep(0.05)'); "
        "ro.close(); "
        "print(json.dumps({'counts': counts, 'errs': errs}))"
    )
    writer_code = (
        "import json, time; "
        "from app.config import Settings; "
        "from app.connectors.us_market.base import UsOptionChainSnapshot, UsOptionContract, UsQuoteSnapshot; "
        "from worker.us_main import _archive_eod_snapshot; "
        f"cfg = Settings(US_DUCKDB_PATH={str(us_db_path)!r}, US_PARQUET_DIR={str(us_pq_dir)!r}); "
        "quotes = [UsQuoteSnapshot(symbol=f'SYM{i:02d}', price=150.0, prev_close=145.0, change=5.0, pct_chg=3.45, volume=1000, is_delayed=True, delay_minutes=15, source_mode='starter_delayed') for i in range(25)]; "
        "chains = [UsOptionChainSnapshot(underlying=f'SYM{i:02d}', expiration='2026-12-18', spot_price=150.0, is_delayed=True, delay_minutes=15, source_mode='starter_delayed', "
        "calls=[UsOptionContract(occ_symbol=f'O:SYM{i:02d}261218C{100+k:05d}000', underlying=f'SYM{i:02d}', expiration='2026-12-18', contract_type='call', strike=float(100+k), bid=1.0, ask=1.2, mid=1.1, last=1.1, volume=10, open_interest=50) for k in range(50)], "
        "puts=[UsOptionContract(occ_symbol=f'O:SYM{i:02d}261218P{100+k:05d}000', underlying=f'SYM{i:02d}', expiration='2026-12-18', contract_type='put', strike=float(100+k), bid=1.0, ask=1.2, mid=1.1, last=1.1, volume=10, open_interest=50) for k in range(50)]) for i in range(25)]; "
        "t0 = time.perf_counter(); "
        "res = _archive_eod_snapshot(None, '2026-12-01', quotes, chains, api_settings=cfg); "
        "dt = time.perf_counter() - t0; "
        "print(json.dumps({'dt': dt, 'res': res}))"
    )

    env = {**os.environ, "PYTHONPATH": f"{quant_api_root}:{quant_worker_root}"}
    reader_proc = subprocess.Popen(
        [sys.executable, "-c", reader_code],
        cwd=str(quant_api_root),
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.15)
    t_start = time.perf_counter()
    writer_res = subprocess.run(
        [sys.executable, "-c", writer_code],
        cwd=str(quant_api_root),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    writer_wall = time.perf_counter() - t_start
    reader_out, _ = reader_proc.communicate(timeout=10)
    assert reader_proc.returncode == 0

    writer_payload = json.loads(writer_res.stdout.strip())
    reader_payload = json.loads(reader_out.strip())
    assert writer_payload["res"] == {"daily_rows": 25, "chain_rows": 2500}
    assert writer_payload["dt"] < 2.0
    assert writer_wall < 5.0
    assert reader_payload["errs"] == []
    assert len(reader_payload["counts"]) > 0
    assert min(reader_payload["counts"]) >= 25
    assert max(reader_payload["counts"]) == 50

    ro_check = UsDuckDBClient(api_cfg.resolved_us_duckdb_path(), api_cfg.resolved_us_parquet_dir(), read_only=True)
    assert ro_check.fetch_scalar("SELECT COUNT(*) FROM us_option_chain_eod") == 2500
    ro_check.close()


def test_us_worker_daemon_retries_after_transient_eod_lock_error(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "cn_oltp_retry.duckdb", DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(tmp_path / "us_olap_retry.duckdb", tmp_path / "us_pq_retry")
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "cn_oltp_retry.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us_olap_retry.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_pq_retry"),
    )
    worker_cfg = WorkerSettings()
    eod_utc = datetime(2026, 12, 1, 16, 35, tzinfo=NY_TZ).astimezone(UTC)
    eod_session = get_us_market_session(eod_utc)

    tick_count = 0
    archive_flags_seen: list[bool | None] = []

    class _FakeStopEvent:
        def wait(self, timeout: float = 0.0) -> bool:
            return tick_count >= 3

    monkeypatch.setattr(us_main.threading, "Event", _FakeStopEvent)
    monkeypatch.setattr(us_main.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(us_main, "get_us_market_session", lambda _now=None: eod_session)

    def _flaky_run_once(
        _db,
        _us_db,
        _api_cfg,
        _worker_cfg,
        *,
        hooks=None,
        force_eod_archive=None,
    ):
        nonlocal tick_count
        tick_count += 1
        archive_flags_seen.append(force_eod_archive)
        if tick_count == 1:
            raise duckdb.IOException("IO Error: Could not set lock on file")
        return {
            "skipped": False,
            "trade_date": eod_session.trade_date,
            "eod_archived": bool(force_eod_archive),
        }

    monkeypatch.setattr(us_main, "run_us_once", _flaky_run_once)
    run_us_daemon(db, us_db, api_cfg, worker_cfg, poll_seconds=5)

    assert tick_count == 3
    # Tick 1 failed transiently -> archived_trade_date remained unset -> Tick 2 retried -> Tick 3 deduplicated
    assert archive_flags_seen == [True, True, False]

    us_db.close()
    db.close()
