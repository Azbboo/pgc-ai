"""A-share replay over isolated day snapshots. No external market or account data."""

from datetime import date, datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.settings_store import KEY_ALLOW_GUEST_WORKSPACE, set_setting
from app.domains.market import replay
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, get_db

ENDPOINT = "/api/v1/market/replay"


@pytest.fixture()
def terminal(tmp_path):
    db = DuckDBClient(tmp_path / "replay.duckdb", DEFAULT_SCHEMA_PATH)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    try:
        yield client, db
    finally:
        client.close()
        db.close()


def quote(db, day, code, amount=1, *, close=10, name="样本", opening=10, high=11, low=9, pct=2.5):
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi, vol)
           VALUES (?, ?, ?, ?, ?, ?, ?, 9, ?, ?, 100)""",
        [day, code, name, opening, high, low, close, pct, amount],
    )


def test_access_and_empty_history(terminal):
    client, db = terminal
    assert client.get(ENDPOINT).status_code == 401
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    res = client.get(ENDPOINT)
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    assert res.json() == {"dates": [], "stocks": []}
    assert client.get(ENDPOINT, params={"symbols": "600410"}).json() == {
        "dates": [], "stocks": [{"symbol": "600410.SH", "name": "600410.SH", "bars": []}],
    }
    assert db.fetch_scalar("SELECT count(*) FROM screener_daily_snapshot") == 0
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, False)
    assert client.get(ENDPOINT).status_code == 401


def test_no_development_samples_in_replay(public_workspace, demo_market_data, terminal):
    client, db = terminal
    quote(db, "2025-02-10", "600410.SH")
    assert client.get(ENDPOINT).json() == {"dates": [], "stocks": []}


def test_initial_day_pool_ignores_later_leaders_and_renames(public_workspace, terminal):
    client, db = terminal
    quote(db, "2025-02-07", "000001.SZ", 2000)
    for number in range(12, 0, -1):
        quote(db, "2025-02-10", f"600{number:03}.SH", 10 if number <= 3 else number)
    quote(db, "2025-02-10", "600013.SH", float("nan"))
    quote(db, "2025-02-10", "600014.SH", 100, close=0)
    quote(db, "2025-02-11", "600012.SH", 1, name="更名")
    quote(db, "2025-02-11", "600099.SH", 500)
    quote(db, "2025-02-12", "600012.SH", 5)
    data = client.get(ENDPOINT, params={"days": 2, "as_of": "2025-02-11"}).json()
    assert data["dates"] == ["2025-02-10", "2025-02-11"]
    assert [s["symbol"] for s in data["stocks"]] == [
        f"600{number:03}.SH" for number in [12, 11, 1, 2, 3, 10, 9, 8, 7]
    ]
    assert data["stocks"][0]["name"] == "样本"
    assert data["stocks"][0]["bars"][1]["amount_yi"] == 1
    assert all(s["bars"][1] is None for s in data["stocks"][1:])


def test_user_order_market_calendar_and_unavailable_days(public_workspace, terminal):
    client, db = terminal
    quote(db, "2025-02-10", "600410.SH", 0, pct=0)
    quote(db, "2025-02-11", "600411.SH")
    quote(db, "2025-02-12", "600410.SH", pct=10)
    quote(db, "2025-02-12", "000001.SZ", name="不可提前获知")
    quote(db, "2025-02-13", "600410.SH")
    data = client.get(
        ENDPOINT, params={"as_of": "2025-02-12", "symbols": "920001.bj, 600410.SH,000001"},
    ).json()
    assert data["dates"] == ["2025-02-10", "2025-02-11", "2025-02-12"]
    absent, partial, later = data["stocks"]
    assert absent == {"symbol": "920001.BJ", "name": "920001.BJ", "bars": [None] * 3}
    assert partial["symbol"] == "600410.SH"
    assert partial["bars"] == [
        {"reference_ratio": 10/9, "open": 10, "high": 11, "low": 9, "close": 10, "pct_chg": 0, "amount_yi": 0},
        None,
        {"reference_ratio": 10/9, "open": 10, "high": 11, "low": 9, "close": 10, "pct_chg": 10, "amount_yi": 1},
    ]
    assert later["symbol"] == later["name"] == "000001.SZ"
    assert later["bars"][:2] == [None, None]
    assert later["bars"][2]["close"] == 10


def test_missing_or_impossible_observations(public_workspace, terminal):
    client, db = terminal
    quote(db, "2025-02-10", "600410.SH", -1, opening=0, high=9, low=11, pct=float("nan"))
    quote(db, "2025-02-11", "600410.SH", float("inf"), opening=float("nan"), pct=-100)
    quote(db, "2025-02-12", "600410.SH", close=float("inf"))
    quote(db, "2025-02-13", "600410.SH", close=0)
    data = client.get(ENDPOINT, params={"symbols": "600410.SH"}).json()
    assert data["stocks"][0]["bars"] == [
        {"reference_ratio": 10/9, "open": None, "high": None, "low": None, "close": 10, "pct_chg": None, "amount_yi": None},
        {"reference_ratio": 10/9, "open": None, "high": 11, "low": 9, "close": 10, "pct_chg": None, "amount_yi": None},
        None,
        None,
    ]
    assert client.get(ENDPOINT).json() == {"dates": data["dates"], "stocks": []}


def test_invalid_query_never_substitutes_default_pool(public_workspace, terminal):
    client, db = terminal
    quote(db, "2025-02-10", "600410.SH")
    invalid = [
        {"symbols": ""}, {"symbols": "600410,"}, {"symbols": "600410,600410.sh"},
        {"symbols": ["600410.SH", "600411.SH"]},
        {"symbols": "TSLA"}, {"symbols": "600410.US"}, {"symbols": "600410;000001"},
        {"symbols": ",".join(f"600{n:03}" for n in range(10))},
        {"symbol": "600410.SH"}, {"days": 0}, {"days": 121},
        {"as_of": "2025-02-30"}, {"as_of": "20250210"},
    ]
    for params in invalid:
        assert client.get(ENDPOINT, params=params).status_code == 422, params


def test_closed_days_only_and_never_future(public_workspace, terminal):
    client, db = terminal
    for day in ("2025-02-07", "2025-02-09", "2025-02-10", "2025-02-11"):
        quote(db, day, "600410.SH")
    with patch.object(replay, "datetime") as clock:
        clock.now.return_value = datetime(2025, 2, 10, 14, 59)
        assert client.get(ENDPOINT, params={"as_of": "2025-02-11"}).json()["dates"] == ["2025-02-07"]
        assert clock.now.call_args.args[0].key == "Asia/Shanghai"
        clock.now.return_value = datetime(2025, 2, 10, 15, 0)
        assert client.get(ENDPOINT).json()["dates"] == ["2025-02-07", "2025-02-10"]


def test_read_only_published_snapshot(tmp_path):
    path = tmp_path / "published.duckdb"
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi, vol)
               SELECT day, '600410.SH', '样本', 10, 11, 9, 10, 10, 0, 1, 100
               FROM generate_series(DATE '2024-01-01', DATE '2024-12-31', INTERVAL 1 DAY) AS d(day)"""
        )
    finally:
        db.close()
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        window = replay.replay_window(db, replay.ReplayQuery())
        assert len(window.dates) == len(window.stocks[0].bars) == 60
        assert window.dates[-1] == date(2024, 12, 31)
        assert len(replay.replay_window(db, replay.ReplayQuery(days=120)).dates) == 120
    finally:
        db.close()


def test_known_calendar_has_interior_gaps_and_no_suspended_or_holiday_prints(public_workspace, terminal):
    client, db = terminal
    for day in ["2026-09-30", "2026-10-01", "2026-10-09", "2026-10-12"]:
        quote(db, day, "600410.SH")
    db.execute("UPDATE screener_daily_snapshot SET vol=0 WHERE trade_date='2026-10-09'")
    db.execute("UPDATE screener_daily_snapshot SET prev_close=0 WHERE trade_date='2026-10-12'")
    observed = client.get(ENDPOINT, params={"symbols": "600410.SH"}).json()
    assert observed["dates"] == ["2026-09-30", "2026-10-08", "2026-10-09", "2026-10-12"]
    bars = observed["stocks"][0]["bars"]
    assert bars[0]["reference_ratio"] == 10/9 and bars[1:3] == [None, None]
    assert bars[-1]["reference_ratio"] is None
    assert client.get(ENDPOINT, params={"days": 3}).json()["stocks"] == []
