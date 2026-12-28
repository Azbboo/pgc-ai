"""Announcement visibility on the actual split router, single-store fallback and offline R3 replay."""

from __future__ import annotations

from datetime import date, datetime

import httpx
import pytest
from psycopg.errors import InsufficientPrivilege, UndefinedTable
from sqlalchemy import create_engine
from sqlalchemy.exc import ProgrammingError

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market import directory_service, sessions
from app.domains.market.fundamentals_checklist import get_stock_fundamentals_checklist
from app.domains.market.fundamentals_queries import query_capital_flow_5d, query_local_announcements
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient
from tests import test_fundamentals_checklist_r3 as r3
from tests.test_fundamentals_checklist_r3 import r3_client_db as r3_client_db

SYMBOL = "600519.SH"
CUTOFF = date(2026, 12, 10)
END = datetime(2026, 12, 10, 23, 59, 59, 999999, tzinfo=sessions.CN)
CLOCKS = ("published_at", "released_at", "first_seen", "first_seen_at", "created_at")


def _local(db):
    return query_local_announcements(db, SYMBOL, CUTOFF, END)


def _seed_tables(store, *, category=True):
    clocks = ", ".join(f"{name} TIMESTAMP" for name in CLOCKS)
    store.execute(
        f"""CREATE TABLE intel_raw_items (
               item_id VARCHAR, content_hash VARCHAR, trade_date DATE, title VARCHAR,
               symbols_json VARCHAR, {"category VARCHAR," if category else ""} {clocks}
           )"""
    )
    store.execute(f"CREATE TABLE intel_release_times (item_id VARCHAR, content_hash VARCHAR, {clocks})")


def _add(store, name="可见公告", category="ANNOUNCEMENT"):
    store.execute(
        """INSERT INTO intel_raw_items
           (item_id, content_hash, trade_date, title, symbols_json, category, published_at)
           VALUES (?, 'h', '2026-12-09', ?, '["600519.SH"]', ?, '2026-12-09 01:00:00')""",
        [name, name, category],
    )
    store.execute(
        """INSERT INTO intel_release_times (item_id, content_hash, released_at)
           VALUES (?, 'h', '2026-12-09 10:00:00')""",
        [name],
    )


@pytest.fixture()
def single():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        db.execute("DROP TABLE intel_release_times")
        db.execute("DROP TABLE intel_raw_items")
        _seed_tables(db)
        yield db
    finally:
        db.close()


@pytest.fixture()
def split(single):
    # A stale OLAP copy has neither the category nor the release table.
    olap = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    olap.execute("DROP TABLE intel_release_times")
    olap.execute("DROP TABLE intel_raw_items")
    olap.execute("CREATE TABLE intel_raw_items (trade_date DATE, title VARCHAR, published_at TIMESTAMP, symbols_json VARCHAR)")
    try:
        yield DualLayerStorageClient(olap, single)
    finally:
        olap.close()


@pytest.mark.parametrize("table", ["intel_raw_items", "intel_release_times"])
@pytest.mark.parametrize("clock", CLOCKS)
def test_split_all_clocks_filter_future_and_keep_visible(split, table, clock):
    _add(split.oltp)
    _add(split.oltp, "控股股东减持")
    _add(split.oltp, "普通快讯", "FLASH")
    split.oltp.execute(f"UPDATE {table} SET {clock}='2026-12-15 01:00:00' WHERE item_id='控股股东减持'")
    assert _local(split) == ([{"date": "2026-12-09", "title": "可见公告", "summary": ""}], True)


def test_split_sqlalchemy_empty_then_extended_release_clock(split):
    # Exercise the real SQL translator and row mappings without provisioning an external PostgreSQL.
    store = PostgresOLTPStore("", engine=create_engine("sqlite+pysqlite:///:memory:"))
    db = DualLayerStorageClient(split.olap, store)
    try:
        _seed_tables(store)
        assert _local(db) == ([], False)
        _add(store, "减持")
        _add(store, "快讯", "FLASH")
        store.execute("UPDATE intel_release_times SET created_at='2026-12-15 10:00:00'")
        assert _local(db) == ([], False)
        store.execute("UPDATE intel_release_times SET created_at=NULL")
        assert _local(db) == ([{"date": "2026-12-09", "title": "减持", "summary": ""}], True)
    finally:
        store.close()


def test_split_flash_and_future_first_seen_never_verify_history(split, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 18, 16, tzinfo=sessions.CN))
    _add(split.oltp, "普通快讯", "FLASH")
    _add(split.oltp, "减持公告")
    split.oltp.execute("UPDATE intel_release_times SET first_seen='2026-12-15' WHERE item_id='减持公告'")
    r3._insert_quote(split.olap, SYMBOL, "2026-12-09", 8.0)
    body = get_stock_fundamentals_checklist(split, SYMBOL, as_of=CUTOFF.isoformat())
    assert body.latest_turnover_yi == 8.0
    assert body.recent_announcements == []
    assert next(i for i in body.risk_items if i.key == "announcements_30d").status == "unknown"


def test_split_flash_alone_cannot_verify_announcements(split):
    _add(split.oltp, "普通快讯", "FLASH")
    assert _local(split) == ([], False)


def test_missing_category_cannot_verify_flash(single):
    single.execute("DROP TABLE intel_raw_items")
    single.execute("DROP TABLE intel_release_times")
    _seed_tables(single, category=False)
    single.execute(
        """INSERT INTO intel_raw_items (trade_date, title, published_at, symbols_json)
           VALUES ('2026-12-09', '普通快讯', '2026-12-09 03:00:00', '["600519.SH"]')"""
    )
    assert _local(single) == ([], False)


@pytest.mark.parametrize("table", ["intel_raw_items", "intel_release_times"])
@pytest.mark.parametrize("failure", ["empty", "exception"])
def test_split_indeterminate_metadata_fails_closed(split, monkeypatch, table, failure):
    _add(split.oltp)
    original = split.oltp.fetchall_dicts

    def faulty(sql, params=None):
        if table in sql and not params:
            if failure == "empty":
                return []
            raise RuntimeError("metadata read unavailable")
        return original(sql, params)

    monkeypatch.setattr(split.oltp, "fetchall_dicts", faulty)
    assert _local(split) == ([], False)


@pytest.mark.parametrize("failure", ["key", "join"])
def test_split_broken_join_never_retries_without_release(split, monkeypatch, failure):
    _add(split.oltp)
    if failure == "key":
        split.oltp.execute("ALTER TABLE intel_release_times DROP COLUMN content_hash")
    else:
        original = split.oltp.fetchall_dicts

        def faulty(sql, params=None):
            if "intel_release_times" in sql and "intel_raw_items" in sql:
                raise RuntimeError("join unavailable")
            return original(sql, params)

        monkeypatch.setattr(split.oltp, "fetchall_dicts", faulty)
    assert _local(split) == ([], False)


def test_single_confirmed_absent_release_keeps_legacy_announcements(single):
    _add(single)
    single.execute("DROP TABLE intel_release_times")
    assert _local(single) == ([{"date": "2026-12-09", "title": "可见公告", "summary": ""}], True)


@pytest.mark.parametrize("error", [InsufficientPrivilege, UndefinedTable])
def test_postgres_release_probe_only_skips_confirmed_missing_table(split, monkeypatch, error):
    _add(split.oltp)
    split.oltp.execute("DROP TABLE intel_release_times")
    original = split.oltp.fetchall_dicts

    def pg_probe(sql, params=None):
        if "intel_release_times" in sql:
            raise ProgrammingError(sql, params, error())
        return original(sql, params)

    monkeypatch.setattr(split.oltp, "fetchall_dicts", pg_probe)
    if error is UndefinedTable:
        assert _local(split) == ([{"date": "2026-12-09", "title": "可见公告", "summary": ""}], True)
    else:
        assert _local(split) == ([], False)


def test_single_year_10000_cannot_hide_behind_early_release(single):
    _add(single, "未来减持")
    single.execute("UPDATE intel_raw_items SET published_at=TIMESTAMP '10000-01-01'")
    assert _local(single) == ([], False)


@pytest.mark.parametrize("bad", [
    "+infinity", "-infinity", "10000-01-01", "bad", "2026-12-09junk",
    "2026-12-09X01:00:00", "2026-12-09 01:00:00+01:99",
])
def test_invalid_nonempty_publication_cannot_hide_behind_release(single, bad):
    single.execute("ALTER TABLE intel_raw_items ALTER COLUMN published_at TYPE VARCHAR")
    _add(single)
    single.execute("UPDATE intel_raw_items SET published_at=?", [bad])
    assert _local(single) == ([], False)
    for missing in (None, ""):
        single.execute("UPDATE intel_raw_items SET published_at=?", [missing])
        assert _local(single) == ([{"date": "2026-12-09", "title": "可见公告", "summary": ""}], True)


def test_only_super_large_sanitized_does_not_erase_other_channels(single):
    r3._insert_quote(single, SYMBOL, "2026-12-09", 8.0)
    single.execute(
        """INSERT INTO stock_capital_flow_daily
           (trade_date, symbol, main_net_yi, super_large_net_yi, margin_net_buy_yi, northbound_net_yi, source_flags)
           VALUES ('2026-12-09', ?, 1.2, 90, 0.5, 0.5, 'l2,nb,margin')""",
        [SYMBOL],
    )
    flow = query_capital_flow_5d(single, SYMBOL, CUTOFF.isoformat())
    assert flow is not None and flow.sanitized_days == 1
    day = flow.days[0]
    assert day.sanitized and day.super_large_net_yi is None
    assert (day.main_net_yi, day.margin_net_buy_yi, day.northbound_net_yi) == (1.2, 0.5, 0.5)


def test_r3_dedupe_replays_offline_after_window_expires(r3_client_db, monkeypatch):
    # Replay the original regression itself against an adversarial ambient date and no external HTTP.
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2027, 1, 18, 16, tzinfo=sessions.CN))
    monkeypatch.setattr(directory_service, "_latest_real_td_cache", None)
    attempts = []

    def block_http(*args, **kwargs):
        attempts.append("external HTTP")
        raise RuntimeError("HTTP disabled")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", block_http)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", block_http)
    r3.test_r3_p1_2_same_day_same_title_dedupe_keeps_highest_severity(r3_client_db, monkeypatch)
    assert not attempts
