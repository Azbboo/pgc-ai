"""Tests for GET /api/v1/market/fundamentals/{symbol} O2 checklist, causal as_of isolation & flow_guard."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors import meoz_flagship
from app.connectors.meoz_adapter import MeoZError
from app.domains.market import fundamentals_checklist
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


@pytest.fixture()
def private_client_db(tmp_path: Path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "o2_private.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)
    db.close()


def _trader_headers(db: DuckDBClient, username: str = "o2_trader") -> dict[str, str]:
    uid = f"u-{username}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute("DELETE FROM users WHERE user_id = ? OR username = ?", [uid, username])
    db.execute(
        """INSERT INTO users (user_id, username, display_name, password_hash, role,
                              status, token_version, must_change_password, created_at)
           VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE, ?)""",
        [uid, username, "Trader", hash_password("O2Pass123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name="Trader", role="trader"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return {"Authorization": f"Bearer {tok}"}


def test_o2_auth_symbol_exchange_and_date_range_validation(private_client_db) -> None:
    client, db = private_client_db
    assert client.get("/api/v1/market/fundamentals/600519.SH").status_code == 401

    headers = _trader_headers(db)
    # Invalid, injection, and mismatched exchange suffix symbols must return 422 (P1-6)
    for bad in ("INVALID", "600519';DROP", "AAPL", "12345", "600519.XX", "600519.SZ", "300750.SH", "832566.SH", "000001.SH"):
        r = client.get(f"/api/v1/market/fundamentals/{bad}", headers=headers)
        assert r.status_code == 422, f"Expected 422 for {bad}, got {r.status_code}"

    # Invalid calendar dates and out-of-range dates (prevents timedelta underflow 500, P1-6)
    for bad_dt in ("2026-02-30", "0001-01-01", "1989-12-31"):
        r = client.get("/api/v1/market/fundamentals/600519.SH", params={"as_of": bad_dt}, headers=headers)
        assert r.status_code == 422, f"Expected 422 for as_of={bad_dt}, got {r.status_code}"


def test_o2_aggregates_chip_holders_and_5d_capital_flow(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym, as_of, next_disc = "600519.SH", "2026-12-18", "2027-01-05"

    db.execute(
        """INSERT INTO stock_fundamental_risk
           (as_of_date, symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
            forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, next_disclosure_date,
            holder_num, holder_num_chg_pct, is_st_official, is_suspended, major_risk_flag, risk_tags_json)
           VALUES (?, ?, '2026Q3', 24.5, 15.2, 18.8, '预增', 20.0, 35.0, ?, 142800, -6.4, FALSE, FALSE, FALSE, '[]')""",
        [as_of, sym, next_disc],
    )
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, category, title, content_hash, symbols_json)
           VALUES ('ann-mkt-cov', '2026-12-16', '2026-12-16 09:00:00', 'ANNOUNCEMENT', '年度股东大会决议公告', 'hmkt', '["000001.SZ"]')"""
    )
    days = [
        ("2026-12-14", 0.45, 0.25, 0.20, 4.1, 12.0, 0.15, 80.0, 0.10, "l2,nb,margin", 18.0),
        ("2026-12-15", 0.30, 0.18, 0.12, 2.5, 12.2, 0.20, 80.2, 0.20, "l2,nb,margin", 22.0),
        ("2026-12-16", -0.10, -0.05, -0.05, -0.8, 12.1, -0.10, 80.1, -0.05, "l2,nb,margin", 19.0),
        ("2026-12-17", 0.65, 0.40, 0.25, 5.2, 12.5, 0.40, 80.4, 0.30, "l2,nb,margin", 25.0),
        ("2026-12-18", 0.80, 0.50, 0.30, 6.1, 12.8, 0.30, 80.7, 0.25, "l2,nb,margin", 31.5),
    ]
    for td, m, sl, lg, mpct, nbh, nbn, mgb, mgn, flags, amt in days:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
               VALUES (?, ?, '贵州茅台', 1500, 1520, 1495, 1515, 1500, 1.0, 10000, ?)""",
            [td, sym, amt],
        )
        db.execute(
            """INSERT INTO stock_capital_flow_daily
               (trade_date, symbol, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct,
                northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [td, sym, m, sl, lg, mpct, nbh, nbn, mgb, mgn, flags],
        )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": as_of}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["roe"] == pytest.approx(24.5)
    assert body["latest_turnover_yi"] == pytest.approx(31.5)
    assert body["chip_holders"]["holder_num"] == 142800
    assert body["chip_holders"]["disclosure_days_left"] == (date.fromisoformat(next_disc) - date.fromisoformat(as_of)).days

    cf = body["capital_flow_5d"]
    assert [d["trade_date"] for d in cf["days"]] == [d[0] for d in days]
    assert cf["main_net_5d_yi"] == pytest.approx(2.10, abs=1e-4)
    assert cf["margin_net_5d_yi"] == pytest.approx(0.80, abs=1e-4)
    assert cf["northbound_chg_5d"] == pytest.approx(0.95, abs=1e-4)
    assert cf["sanitized_days"] == 0
    by_key = {item["key"]: item for item in body["risk_items"]}
    assert all(by_key[k]["status"] == "pass" for k in ("st_suspend", "earnings_forecast", "announcements_30d", "chip_holders", "capital_flow_5d", "disclosure_window"))


def test_o2_flow_guard_fail_closed_and_balance_delta_honesty(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "300750.SZ"

    # P1-3: missing turnover & 0-turnover rows must FAIL-CLOSED (never pass 25亿 with fake 500亿 cap)
    rows = [
        ("2026-12-06", 25.0, "l2", None),      # no quote row -> fail closed!
        ("2026-12-07", 0.50, "l2", 10.0),      # valid
        ("2026-12-08", 99987.0, "l2", 12.0),   # trillion dirty row -> sanitized
        ("2026-12-09", 25.0, "l2", 0.0),       # zero turnover -> fail closed!
        ("2026-12-10", -0.20, "l2", 15.0),     # valid
    ]
    for td, main_yi, flags, amt in rows:
        if amt is not None:
            db.execute(
                """INSERT INTO daily_quotes
                   (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, turnover_yi, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low)
                   VALUES (?, ?, '宁德时代', 200, 205, 198, 202, 200, 1.0, ?, 1.0, 200, 200, 200, 210, 190)""",
                [td, sym, amt],
            )
        db.execute(
            """INSERT INTO stock_capital_flow_daily
               (trade_date, symbol, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct, source_flags)
               VALUES (?, ?, ?, ?, 0.0, 12.5, ?)""",
            [td, sym, main_yi, main_yi, flags],
        )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200
    cf = res.json()["capital_flow_5d"]
    assert cf["sanitized_days"] == 3
    by_day = {d["trade_date"]: d for d in cf["days"]}
    for dirty_day in ("2026-12-06", "2026-12-08", "2026-12-09"):
        assert by_day[dirty_day]["main_net_yi"] is None
        assert by_day[dirty_day]["sanitized"] is True
    assert cf["main_net_5d_yi"] == pytest.approx(0.30, abs=1e-4)
    assert cf["margin_net_5d_yi"] is None
    assert cf["northbound_chg_5d"] is None
    # Raw historical DuckDB row untouched
    assert db.fetch_scalar("SELECT main_net_yi FROM stock_capital_flow_daily WHERE symbol=? AND trade_date='2026-12-08'", [sym]) == pytest.approx(99987.0)

    # P1-4: placeholder 0.0 net columns with changing holding/balance (18->22, 28->32) compute exact +4.0 delta
    sym2 = "600036.SH"
    for td, nbh, mgb in (("2026-12-09", 18.0, 28.0), ("2026-12-10", 22.0, 32.0)):
        db.execute(
            """INSERT INTO stock_capital_flow_daily
               (trade_date, symbol, main_net_yi, northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags)
               VALUES (?, ?, NULL, ?, 0.0, ?, 0.0, 'nb,margin')""",
            [td, sym2, nbh, mgb],
        )
    r2 = client.get(f"/api/v1/market/fundamentals/{sym2}", params={"as_of": "2026-12-10"}, headers=headers)
    assert r2.status_code == 200
    cf2 = r2.json()["capital_flow_5d"]
    assert cf2["northbound_chg_5d"] == pytest.approx(4.0, abs=1e-4)
    assert cf2["margin_net_5d_yi"] == pytest.approx(4.0, abs=1e-4)


def test_o2_p0_historical_as_of_blocks_live_meoz_and_future_published_at(
    private_client_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym, as_of = "600410.SH", "2026-12-10"

    # P0-1: historical as_of MUST NEVER invoke live MeoZ flagship (no ROE=77 or live ST bleed!)
    def _forbid_live(*_a, **_kw):
        raise AssertionError("live flagship must never be called in historical as_of mode")

    monkeypatch.setattr(fundamentals_checklist, "fetch_stock_risk_and_fundamentals", _forbid_live)
    monkeypatch.setattr(meoz_flagship, "fetch_intraday_5m_fund_flow", _forbid_live)
    monkeypatch.setattr(meoz_flagship, "fetch_auction_tick_evolution", _forbid_live)

    db.execute(
        """INSERT INTO stock_fundamental_risk (as_of_date, symbol, roe_pct, is_st_official, is_suspended)
           VALUES ('2026-12-10', ?, 10.0, FALSE, FALSE), ('2026-12-15', ?, 77.0, TRUE, TRUE)""",
        [sym, sym],
    )
    # P0-2: trade_date=12-09 but published_at=12-15 MUST be excluded for as_of=12-10!
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, category, title, content_hash, symbols_json)
           VALUES ('ann-vis', '2026-12-08', '2026-12-08 08:30:00', 'ANNOUNCEMENT', '收到监管问询函公告', 'h1', ?),
                  ('ann-backdated', '2026-12-09', '2026-12-15 09:00:00', 'ANNOUNCEMENT', '控股股东拟减持公告', 'h2', ?)""",
        [json.dumps([sym]), json.dumps([sym])],
    )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": as_of}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["roe"] == pytest.approx(10.0)
    assert body["is_st"] is False
    titles = [a["title"] for a in body["recent_announcements"]]
    assert "收到监管问询函公告" in titles
    assert all("减持" not in t for t in titles)
    by_key = {item["key"]: item for item in body["risk_items"]}
    assert by_key["announcements_30d"]["status"] == "warn"


def test_o2_p1_no_false_pass_on_upstream_failure_or_holder_only_and_11th_ann_caught(
    private_client_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)

    # P1-1a: Upstream configured (MEOZ_API_KEY set) but all endpoints fail -> ST & announcements strictly unknown!
    class _FailAdapter:
        def query(self, *_a, **_kw):
            raise MeoZError("upstream timeout", status_code=503)
        def close(self):
            return None

    monkeypatch.setattr(meoz_flagship, "get_redis_runtime", lambda _cfg=None: RedisRuntime(redis_url=""))
    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda _cfg=None: _FailAdapter())
    monkeypatch.setattr(
        fundamentals_checklist, "get_settings",
        lambda: Settings(meoz_api_key="dummy-key-fail-test"),  # type: ignore[arg-type]
    )
    r_fail = client.get("/api/v1/market/fundamentals/000001.SZ", headers=headers)
    assert r_fail.status_code == 200
    by_key_fail = {i["key"]: i for i in r_fail.json()["risk_items"]}
    assert by_key_fail["st_suspend"]["status"] == "unknown"
    assert by_key_fail["announcements_30d"]["status"] == "unknown"

    # P1-1b: Holder-only sparse snapshot row must NOT mark ST or announcements pass!
    db.execute("INSERT INTO stock_fundamental_risk (as_of_date, symbol, holder_num, holder_num_chg_pct) VALUES ('2026-12-10', '000002.SZ', 68000, -3.2)")
    r_sparse = client.get("/api/v1/market/fundamentals/000002.SZ", params={"as_of": "2026-12-10"}, headers=headers)
    assert r_sparse.status_code == 200
    by_key_sparse = {i["key"]: i for i in r_sparse.json()["risk_items"]}
    assert by_key_sparse["chip_holders"]["status"] == "pass"
    assert by_key_sparse["st_suspend"]["status"] == "unknown"
    assert by_key_sparse["announcements_30d"]["status"] == "unknown"

    # P1-2: 210 unrelated announcements + 10 benign target notices + 11th older 立案调查 -> must be danger & first!
    sym_ann = "600000.SH"
    other_rows = [(f"other-{i}", "2026-12-10", "2026-12-10 10:00:00", "ANNOUNCEMENT", f"其他公司日常公告{i}", f"ho{i}", '["000999.SZ"]') for i in range(210)]
    benign_rows = [(f"benign-{i}", "2026-12-10", f"2026-12-10 09:{i:02d}:00", "ANNOUNCEMENT", f"公司董事会常规决议公告{i}", f"hb{i}", json.dumps([sym_ann])) for i in range(10)]
    mine_row = [("mine-11", "2026-12-01", "2026-12-01 08:00:00", "ANNOUNCEMENT", "关于收到证监会立案调查通知书的公告", "hm11", json.dumps([sym_ann]))]
    db.executemany(
        "INSERT INTO intel_raw_items (item_id, trade_date, published_at, category, title, content_hash, symbols_json) VALUES (?,?,?,?,?,?,?)",
        other_rows + benign_rows + mine_row,
    )
    r_ann = client.get(f"/api/v1/market/fundamentals/{sym_ann}", params={"as_of": "2026-12-10"}, headers=headers)
    assert r_ann.status_code == 200
    body_ann = r_ann.json()
    assert {i["key"]: i for i in body_ann["risk_items"]}["announcements_30d"]["status"] == "danger"
    assert "立案调查" in body_ann["recent_announcements"][0]["title"]


def test_o2_p1_5_missing_tables_and_null_symbols_json_zero_500(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "000001.SZ"

    # symbols_json = "null" must not crash (P1-5)
    db.execute(
        "INSERT INTO intel_raw_items (item_id, trade_date, published_at, category, title, content_hash, symbols_json) "
        "VALUES ('bad-sym', '2026-12-10', '2026-12-10 08:00:00', 'ANNOUNCEMENT', '空标的公告', 'hbad', 'null')"
    )
    # Expired disclosure date -> null + unknown
    db.execute("INSERT INTO stock_fundamental_risk (as_of_date, symbol, report_period, next_disclosure_date, holder_num, holder_num_chg_pct) VALUES ('2026-12-10', ?, '2026Q3', '2026-11-01', 50000, 12.5)", [sym])
    r_exp = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-15"}, headers=headers)
    assert r_exp.status_code == 200
    assert r_exp.json()["chip_holders"]["next_disclosure_date"] is None
    assert {i["key"]: i for i in r_exp.json()["risk_items"]}["disclosure_window"]["status"] == "unknown"

    # Drop ALL OLAP market tables -> still HTTP 200 (zero 500, P1-5)
    for tbl in ("stock_fundamental_risk", "stock_capital_flow_daily", "screener_daily_snapshot", "daily_quotes", "market_pulse_daily"):
        db.execute(f"DROP TABLE IF EXISTS {tbl}")
    r_drop = client.get(f"/api/v1/market/fundamentals/{sym}", headers=headers)
    assert r_drop.status_code == 200
    body_drop = r_drop.json()
    assert body_drop["chip_holders"] is None
    assert body_drop["capital_flow_5d"] is None
    assert all(item["status"] == "unknown" for item in body_drop["risk_items"])


def test_o2_disclosure_countdown_near_window_thresholds(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym, as_of = "002594.SZ", "2026-12-10"
    near_2d = (date.fromisoformat(as_of) + timedelta(days=2)).isoformat()
    db.execute(
        """INSERT INTO stock_fundamental_risk
           (as_of_date, symbol, next_disclosure_date, is_st_official, is_suspended, forecast_type, forecast_profit_min_pct)
           VALUES (?, ?, ?, TRUE, FALSE, '首亏', -120.0)""",
        [as_of, sym, near_2d],
    )
    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": as_of}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["chip_holders"]["disclosure_days_left"] == 2
    by_key = {item["key"]: item for item in body["risk_items"]}
    assert by_key["st_suspend"]["status"] == "danger"
    assert by_key["earnings_forecast"]["status"] == "danger"
    assert by_key["disclosure_window"]["status"] == "danger"
