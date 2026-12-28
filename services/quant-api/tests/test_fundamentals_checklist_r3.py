"""PGC-S64 O2 R3 pure-assertion regression tests covering Codex R2 1 P0 + 6 P1 findings."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors import meoz_flagship
from app.domains.market import directory_service, sessions
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


@pytest.fixture()
def r3_client_db(tmp_path: Path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "o2_r3.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db, app
    app.dependency_overrides.clear()
    reset_db_singleton(None)
    db.close()


def _trader_headers(db: DuckDBClient, username: str = "o2_r3_trader") -> dict[str, str]:
    uid = f"u-{username}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute("DELETE FROM users WHERE user_id = ? OR username = ?", [uid, username])
    db.execute(
        """INSERT INTO users (user_id, username, display_name, password_hash, role,
                              status, token_version, must_change_password, created_at)
           VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE, ?)""",
        [uid, username, "R3Trader", hash_password("O2Pass123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name="R3Trader", role="trader"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return {"Authorization": f"Bearer {tok}"}


def _insert_quote(db: DuckDBClient, sym: str, td: str, turnover_yi: float) -> None:
    db.execute(
        """INSERT INTO daily_quotes
           (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg,
            turnover_yi, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low)
           VALUES (?, ?, '测试股', 100, 102, 99, 101, 100, 1.0, ?, 1.2, 100, 99, 98, 105, 95)""",
        [td, sym, turnover_yi],
    )


def test_r3_p0_2a_first_seen_at_missing_summary_and_broken_release_table(r3_client_db) -> None:
    client, db, _ = r3_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"

    # Case 1: intel_raw_items has `first_seen_at` (future 12-15) and NO `summary` column (still has created_at=12-15)
    db.execute("DROP TABLE intel_raw_items")
    db.execute(
        """CREATE TABLE intel_raw_items (
               item_id VARCHAR PRIMARY KEY,
               trade_date DATE NOT NULL,
               category VARCHAR DEFAULT 'ANNOUNCEMENT',
               title VARCHAR NOT NULL,
               content_hash VARCHAR NOT NULL,
               published_at TIMESTAMP,
               first_seen_at TIMESTAMP,
               created_at TIMESTAMP,
               symbols_json VARCHAR
           )"""
    )
    db.execute(
        """INSERT INTO intel_raw_items VALUES
           ('fs-at', '2026-12-09', 'ANNOUNCEMENT', '控股股东拟减持公告', 'h1',
            '2026-12-09 01:00:00', '2026-12-15 01:00:00', '2026-12-09 01:00:00', '["600519.SH"]'),
           ('cr-nosum', '2026-12-09', 'ANNOUNCEMENT', '证监会立案调查公告', 'h2',
            '2026-12-09 01:00:00', NULL, '2026-12-15 01:00:00', '["600519.SH"]')"""
    )
    res1 = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res1.status_code == 200
    assert res1.json()["recent_announcements"] == []
    assert {i["key"]: i for i in res1.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"

    # Case 2: intel_release_times exists but is malformed (missing content_hash join col) -> Fail-Closed!
    db.execute(
        """INSERT INTO intel_raw_items VALUES
           ('join-fail', '2026-12-09', 'ANNOUNCEMENT', '限售股解禁提示公告', 'h3',
            '2026-12-09 01:00:00', NULL, '2026-12-09 01:00:00', '["600519.SH"]')"""
    )
    db.execute("DROP TABLE intel_release_times")
    db.execute("CREATE TABLE intel_release_times (broken_col VARCHAR)")
    res2 = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res2.status_code == 200
    assert res2.json()["recent_announcements"] == []
    assert {i["key"]: i for i in res2.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"


def test_r3_p1_extreme_timestamps_zero_500(r3_client_db) -> None:
    client, db, _ = r3_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"

    # 9999-12-31 23:59:59 (+8h overflows Python datetime.max) AND DuckDB TIMESTAMP 'infinity'
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('max-ts', '2026-12-09', TIMESTAMP '9999-12-31 23:59:59', TIMESTAMP '2026-12-09 01:00:00',
                   'ANNOUNCEMENT', '极端时间减持公告', 'hmax', '["600519.SH"]'),
                  ('inf-ts', '2026-12-09', TIMESTAMP '2026-12-09 01:00:00', TIMESTAMP '2026-12-09 01:00:00',
                   'ANNOUNCEMENT', '无穷时间立案公告', 'hinf', '["600519.SH"]')"""
    )
    db.execute(
        """INSERT INTO intel_release_times (item_id, content_hash, released_at, first_seen)
           VALUES ('inf-ts', 'hinf', TIMESTAMP '2026-12-09 01:00:00', TIMESTAMP 'infinity')"""
    )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200
    assert res.json()["recent_announcements"] == []
    assert {i["key"]: i for i in res.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"


def test_r3_p1_2_same_day_same_title_dedupe_keeps_highest_severity(r3_client_db, monkeypatch) -> None:
    client, db, app = r3_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    # Local DB has same day & exact same title as live feed, but with danger keyword in summary
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, summary, content_hash, symbols_json)
           VALUES ('dup-danger', '2026-12-18', '2026-12-18 01:00:00', '2026-12-18 01:00:00',
                   'ANNOUNCEMENT', '公司重大事项进展公告', '公司收到证监会立案调查通知书', 'hdup', '["600519.SH"]')"""
    )
    app.dependency_overrides[get_settings] = lambda: Settings(meoz_api_key="live-key-dedupe")

    now = datetime(2026, 12, 18, 16, tzinfo=sessions.CN)
    calls = []

    class _FixedDate(date):
        @classmethod
        def today(cls):
            return now.date()

    class _DupAdapter:
        def query(self, apiname: str, **kwargs):
            calls.append(apiname)
            if apiname == "tradecal":
                return [{"cal_date": "20261218", "is_open": 1}]
            if apiname == "finance_announcement":
                return [{"ann_date": "20261218", "title": "公司重大事项进展公告", "summary": "常规事项说明"}]
            return []

        def close(self) -> None:
            return None

    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(meoz_flagship, "date", _FixedDate)
    monkeypatch.setattr(directory_service, "_latest_real_td_cache", None)
    monkeypatch.setattr(directory_service, "get_meoz_adapter", lambda *a, **kw: _DupAdapter())
    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda *a, **kw: _DupAdapter())
    res = client.get(f"/api/v1/market/fundamentals/{sym}", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["trade_date"] == "2026-12-18"
    assert "tradecal" in calls and "finance_announcement" in calls
    assert len(body["recent_announcements"]) == 1
    assert {i["key"]: i for i in body["risk_items"]}["announcements_30d"]["status"] == "danger"
    assert "立案" in body["recent_announcements"][0]["title"]


def test_r3_p1_4a_strip_invalid_net_before_channel_selection(r3_client_db) -> None:
    client, db, _ = r3_client_db
    headers = _trader_headers(db)

    # Case A: balances 28->32, net [0.0, 25.0], NO turnover both days -> Fail-Closed None (not 0.0 / warn)
    sym_a = "600519.SH"
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date, symbol, margin_balance_yi, margin_net_buy_yi, source_flags)
           VALUES ('2026-12-17', ?, 28.0, 0.0, 'margin'), ('2026-12-18', ?, 32.0, 25.0, 'margin')""",
        [sym_a, sym_a],
    )
    r_a = client.get(f"/api/v1/market/fundamentals/{sym_a}", params={"as_of": "2026-12-18"}, headers=headers)
    assert r_a.status_code == 200
    cf_a = r_a.json()["capital_flow_5d"]
    assert cf_a["margin_net_5d_yi"] is None
    assert cf_a["sanitized_days"] >= 1
    assert {i["key"]: i for i in r_a.json()["risk_items"]}["capital_flow_5d"]["status"] == "unknown"

    # Case B: turnover 20亿 both days, balances 28->32, net [0.0, 25.0 (>21)] -> strips 25.0, falls back to +4.0!
    sym_b = "300750.SZ"
    _insert_quote(db, sym_b, "2026-12-17", 20.0)
    _insert_quote(db, sym_b, "2026-12-18", 20.0)
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date, symbol, margin_balance_yi, margin_net_buy_yi, source_flags)
           VALUES ('2026-12-17', ?, 28.0, 0.0, 'margin'), ('2026-12-18', ?, 32.0, 25.0, 'margin')""",
        [sym_b, sym_b],
    )
    r_b = client.get(f"/api/v1/market/fundamentals/{sym_b}", params={"as_of": "2026-12-18"}, headers=headers)
    assert r_b.status_code == 200
    cf_b = r_b.json()["capital_flow_5d"]
    assert cf_b["margin_net_5d_yi"] == pytest.approx(4.0, abs=1e-4)
    assert cf_b["sanitized_days"] >= 1


def test_r3_p1_trillion_immutability_missing_turnover_and_500yi_absolute_cap(r3_client_db) -> None:
    client, db, _ = r3_client_db
    headers = _trader_headers(db)

    # Restored R1 regression: 2026-12-08 trillion dirty main_net_yi sanitized without mutating DuckDB + missing turnover Fail-Closed
    sym = "600519.SH"
    _insert_quote(db, sym, "2026-12-08", 12.0)
    _insert_quote(db, sym, "2026-12-09", 15.0)
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date, symbol, main_net_yi, source_flags)
           VALUES ('2026-12-08', ?, 123456.0, 'l2'),
                  ('2026-12-09', ?, 1.5, 'l2'),
                  ('2026-12-10', ?, 25.0, 'l2')""",
        [sym, sym, sym],
    )
    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200
    cf = res.json()["capital_flow_5d"]
    assert cf["sanitized_days"] == 2
    assert cf["main_net_5d_yi"] == pytest.approx(1.5, abs=1e-4)
    # Original DuckDB row MUST remain untouched (read-only guarantee)
    raw_row = db.fetchone_dict("SELECT main_net_yi FROM stock_capital_flow_daily WHERE symbol=? AND trade_date='2026-12-08'", [sym])
    assert raw_row is not None and raw_row["main_net_yi"] == pytest.approx(123456.0, abs=1e-4)

    # High-turnover (600亿) counterexample: balance 28 -> 529 (+501亿 <= 600*1.05, exceeds 500亿 absolute cap!)
    sym_hi = "300750.SZ"
    _insert_quote(db, sym_hi, "2026-12-17", 600.0)
    _insert_quote(db, sym_hi, "2026-12-18", 600.0)
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date, symbol, margin_balance_yi, margin_net_buy_yi, source_flags)
           VALUES ('2026-12-17', ?, 28.0, 0.0, 'margin'), ('2026-12-18', ?, 529.0, 0.0, 'margin')""",
        [sym_hi, sym_hi],
    )
    r_hi = client.get(f"/api/v1/market/fundamentals/{sym_hi}", params={"as_of": "2026-12-18"}, headers=headers)
    assert r_hi.status_code == 200
    cf_hi = r_hi.json()["capital_flow_5d"]
    assert cf_hi["margin_net_5d_yi"] is None
    assert cf_hi["sanitized_days"] >= 1
    assert {i["key"]: i for i in r_hi.json()["risk_items"]}["capital_flow_5d"]["status"] != "pass"
