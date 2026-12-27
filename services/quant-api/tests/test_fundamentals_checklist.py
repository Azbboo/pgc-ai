"""Tests for GET /api/v1/market/fundamentals/{symbol} O2 checklist, causal UTC->CN isolation & flow_guard."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors import meoz_flagship
from app.connectors.meoz_adapter import MeoZError
from app.domains.market import fundamentals_checklist
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


@pytest.fixture()
def private_client_db(tmp_path: Path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "o2_private.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db, app
    app.dependency_overrides.clear()
    reset_db_singleton(None)
    db.close()


def _insert_daily_quote(db: DuckDBClient, sym: str, td: str, turnover_yi: float, name: str = "测试股") -> None:
    db.execute(
        """INSERT INTO daily_quotes
           (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg,
            turnover_yi, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low)
           VALUES (?, ?, ?, 100.0, 102.0, 99.0, 101.0, 100.0, 1.0, ?, 1.2, 100.0, 99.0, 98.0, 105.0, 95.0)""",
        [td, sym, name, turnover_yi],
    )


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
    client, db, _ = private_client_db
    assert client.get("/api/v1/market/fundamentals/600519.SH").status_code == 401
    headers = _trader_headers(db)
    for bad in ("INVALID", "600519';DROP", "AAPL", "12345", "600519.XX", "600519.SZ", "300750.SH", "832566.SH", "000001.SH"):
        assert client.get(f"/api/v1/market/fundamentals/{bad}", headers=headers).status_code == 422
    for bad_dt in ("2026-02-30", "0001-01-01", "1989-12-31"):
        assert client.get("/api/v1/market/fundamentals/600519.SH", params={"as_of": bad_dt}, headers=headers).status_code == 422


def test_o2_aggregates_chip_holders_and_5d_capital_flow(private_client_db) -> None:
    client, db, _ = private_client_db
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
    # Visible benign announcement belonging to target stock itself (P1-1a)
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('ann-own-ok', '2026-12-16', '2026-12-16 01:00:00', '2026-12-16 01:00:00', 'ANNOUNCEMENT',
                   '年度股东大会决议公告', 'hown', '["600519.SH"]')"""
    )
    for td, m, sl, lg, mpct, nbh, nbn, mgb, mgn, flags, amt in [
        ("2026-12-14", 0.45, 0.25, 0.20, 4.1, 12.0, 0.15, 80.0, 0.10, "l2,nb,margin", 18.0),
        ("2026-12-15", 0.30, 0.18, 0.12, 2.5, 12.2, 0.20, 80.2, 0.20, "l2,nb,margin", 22.0),
        ("2026-12-16", -0.10, -0.05, -0.05, -0.8, 12.1, -0.10, 80.1, -0.05, "l2,nb,margin", 19.0),
        ("2026-12-17", 0.65, 0.40, 0.25, 5.2, 12.5, 0.40, 80.4, 0.30, "l2,nb,margin", 25.0),
        ("2026-12-18", 0.80, 0.50, 0.30, 6.1, 12.8, 0.30, 80.7, 0.25, "l2,nb,margin", 31.5),
    ]:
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
    assert res.status_code == 200
    body = res.json()
    assert body["chip_holders"]["holder_num"] == 142800
    assert body["chip_holders"]["disclosure_days_left"] == 18
    assert body["latest_turnover_yi"] == pytest.approx(31.5, abs=1e-4)
    assert body["latest_turnover_date"] == "2026-12-18"
    assert body["capital_flow_5d"]["main_net_5d_yi"] == pytest.approx(2.10, abs=1e-4)
    assert body["capital_flow_5d"]["margin_net_5d_yi"] == pytest.approx(0.80, abs=1e-4)
    assert body["capital_flow_5d"]["northbound_chg_5d"] == pytest.approx(0.95, abs=1e-4)
    by_key = {item["key"]: item for item in body["risk_items"]}
    # Historical mode without explicit ST verification must remain unknown (P1-1b)
    assert by_key["st_suspend"]["status"] == "unknown"
    assert by_key["earnings_forecast"]["status"] == "pass"
    assert by_key["announcements_30d"]["status"] == "pass"
    assert by_key["chip_holders"]["status"] == "pass"
    assert by_key["capital_flow_5d"]["status"] == "pass"
    assert by_key["disclosure_window"]["status"] == "pass"


def test_o2_p0_1_historical_as_of_never_calls_live_meoz_via_call_counter(private_client_db, monkeypatch) -> None:
    client, db, app = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    db.execute("INSERT INTO stock_fundamental_risk (as_of_date, symbol, roe_pct, is_st_official, is_suspended) VALUES ('2026-12-10', ?, 10.0, FALSE, FALSE)", [sym])
    db.execute("INSERT INTO stock_fundamental_risk (as_of_date, symbol, roe_pct, is_st_official, is_suspended) VALUES ('2026-12-15', ?, 77.0, TRUE, TRUE)", [sym])

    # Call-counter recording instead of swallowed AssertionError (P1-T)
    live_calls: list[str] = []
    app.dependency_overrides[get_settings] = lambda: Settings(meoz_api_key="test-key-hist")
    monkeypatch.setattr(fundamentals_checklist, "fetch_stock_risk_and_fundamentals", lambda *a, **kw: live_calls.append("risk") or {"roe": 77.0, "is_st": True})
    monkeypatch.setattr(meoz_flagship, "fetch_intraday_5m_fund_flow", lambda *a, **kw: live_calls.append("flow5m") or [])
    monkeypatch.setattr(meoz_flagship, "fetch_auction_tick_evolution", lambda *a, **kw: live_calls.append("auction") or [])

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200
    assert live_calls == []
    body = res.json()
    assert body["roe"] == pytest.approx(10.0, abs=1e-4)
    assert body["is_st"] is False
    assert body["is_suspended"] is False


def test_o2_p0_2a_and_2b_utc_naive_first_seen_created_at_and_no_timeless_tags(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    # Timeless risk_tags_json on snapshot MUST NOT pollute announcements_30d (P0-2b)
    db.execute(
        """INSERT INTO stock_fundamental_risk (as_of_date, symbol, risk_tags_json)
           VALUES ('2026-12-10', ?, '["公告风险(减持)"]')""",
        [sym],
    )
    # Case 1 (P0-2a): naive UTC 2026-12-10 16:30:00 == Shanghai 2026-12-11 00:30:00 -> MUST be filtered at as_of=2026-12-10!
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('utc-nextday', '2026-12-10', '2026-12-10 16:30:00', '2026-12-10 16:30:00', 'ANNOUNCEMENT',
                   '控股股东拟减持股份公告', 'hutc', '["600519.SH"]')"""
    )
    # Case 2 (P0-2a): published 12-09 UTC, but first_seen / created_at is 12-15 -> MUST be filtered at as_of=2026-12-10!
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('late-first-seen', '2026-12-09', '2026-12-09 02:00:00', '2026-12-09 02:00:00', 'ANNOUNCEMENT',
                   '收到证监会立案调查通知书', 'hfs', '["600519.SH"]')"""
    )
    db.execute(
        """INSERT INTO intel_release_times (item_id, content_hash, released_at, first_seen)
           VALUES ('late-first-seen', 'hfs', '2026-12-09 02:00:00', '2026-12-15 01:00:00')"""
    )
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('late-created', '2026-12-09', '2026-12-09 02:00:00', '2026-12-15 01:00:00', 'ANNOUNCEMENT',
                   '大股东股份解禁提示公告', 'hcr', '["600519.SH"]')"""
    )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["recent_announcements"] == []
    by_key = {i["key"]: i for i in body["risk_items"]}
    assert by_key["announcements_30d"]["status"] == "unknown"


def test_o2_p1_1a_fail_closed_corrupt_other_stock_and_unreleased(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"

    # Anti-case 1: Only other stock announcement -> unknown (never pass)
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('other-1', '2026-12-08', '2026-12-08 02:00:00', '2026-12-08 02:00:00', 'ANNOUNCEMENT',
                   '其他公司股东大会公告', 'hoth', '["000001.SZ"]')"""
    )
    r1 = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert {i["key"]: i for i in r1.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"

    # Anti-case 2: Only future unreleased announcement for target -> unknown (never pass)
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('future-own', '2026-12-10', '2026-12-12 01:00:00', '2026-12-12 01:00:00', 'ANNOUNCEMENT',
                   '未来才释放的常规公告', 'hfut', '["600519.SH"]')"""
    )
    r2 = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert {i["key"]: i for i in r2.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"

    # Anti-case 3: Corrupted symbols_json mentioning target alongside a benign row -> Fail-Closed unknown!
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('own-benign', '2026-12-08', '2026-12-08 02:00:00', '2026-12-08 02:00:00', 'ANNOUNCEMENT',
                   '董事会决议公告', 'hben', '["600519.SH"]')"""
    )
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('corrupt-own', '2026-12-09', '2026-12-09 02:00:00', '2026-12-09 02:00:00', 'ANNOUNCEMENT',
                   '疑似损毁公告', 'hcor', '["600519.SH",]')"""
    )
    r3 = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert {i["key"]: i for i in r3.json()["risk_items"]}["announcements_30d"]["status"] == "unknown"


def test_o2_p1_1b_upstream_503_with_roe_snapshot_never_false_pass(private_client_db, monkeypatch) -> None:
    client, db, app = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    # Snapshot has ROE + default is_st_official=FALSE, is_suspended=FALSE (hydrator default when ST feed missing)
    db.execute(
        """INSERT INTO stock_fundamental_risk (as_of_date, symbol, roe_pct, is_st_official, is_suspended)
           VALUES ('2026-12-18', ?, 24.5, FALSE, FALSE)""",
        [sym],
    )
    # Real FastAPI DI override + adapter call counter proves MeoZ was truly invoked and failed with 503 (P1-T)
    adapter_calls: list[str] = []
    app.dependency_overrides[get_settings] = lambda: Settings(meoz_api_key="live-key-503")

    class _FailingAdapter:
        def query(self, apiname: str, **kwargs):
            adapter_calls.append(apiname)
            raise MeoZError("upstream 503", status_code=503)

        def close(self) -> None:
            return None

    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda *a, **kw: _FailingAdapter())
    res = client.get(f"/api/v1/market/fundamentals/{sym}", headers=headers)
    assert res.status_code == 200
    assert len(adapter_calls) >= 5
    by_key = {i["key"]: i for i in res.json()["risk_items"]}
    assert by_key["st_suspend"]["status"] == "unknown"
    assert by_key["announcements_30d"]["status"] == "unknown"


def test_o2_p1_2_no_tail5_slice_and_keyword_after_140_chars(private_client_db, monkeypatch) -> None:
    client, db, app = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"

    # Live MeoZ returns 1 older danger announcement + 10 newer benign announcements AND keyword after char 140
    long_prefix = "关于公司及子公司日常经营业务进展及内部治理事项的阶段性说明" * 6  # > 160 chars
    assert len(long_prefix) > 140
    live_anns = [{"ann_date": "20261205", "title": f"{long_prefix}，公司收到证监会立案调查通知书"}] + [
        {"ann_date": f"202612{10 + i:02d}", "title": f"常规董事会决议公告第{i}号"} for i in range(10)
    ]
    app.dependency_overrides[get_settings] = lambda: Settings(meoz_api_key="live-key-ann")

    class _AnnAdapter:
        def query(self, apiname: str, **kwargs):
            return live_anns if apiname == "finance_announcement" else []

        def close(self) -> None:
            return None

    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda *a, **kw: _AnnAdapter())
    res = client.get(f"/api/v1/market/fundamentals/{sym}", headers=headers)
    assert res.status_code == 200
    body = res.json()
    by_key = {i["key"]: i for i in body["risk_items"]}
    assert by_key["announcements_30d"]["status"] == "danger"
    assert "立案" in body["recent_announcements"][0]["title"]


def test_o2_p1_3_decoupled_daily_quotes_without_screener_snapshot(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    # Drop screener_daily_snapshot completely; keep ONLY daily_quotes (8亿 turnover, 1.2亿 main net)
    db.execute("DROP TABLE IF EXISTS screener_daily_snapshot")
    _insert_daily_quote(db, sym, "2026-12-18", 8.0, "贵州茅台")
    db.execute(
        "INSERT INTO stock_capital_flow_daily (trade_date, symbol, main_net_yi, source_flags) VALUES ('2026-12-18', ?, 1.2, 'l2')",
        [sym],
    )
    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-18"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["latest_turnover_yi"] == pytest.approx(8.0, abs=1e-4)
    assert body["latest_turnover_date"] == "2026-12-18"
    assert body["capital_flow_5d"]["sanitized_days"] == 0
    assert body["capital_flow_5d"]["main_net_5d_yi"] == pytest.approx(1.2, abs=1e-4)


def test_o2_p1_4_balance_delta_physical_bounds_and_p1_7_newest_turnover_date(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "300750.SZ"

    # P1-7: daily_quotes has older 12-17 (6.0亿), screener_daily_snapshot has newer 12-18 (0.0亿) -> 12-18 0.0 must win!
    _insert_daily_quote(db, sym, "2026-12-17", 6.0, "宁德时代")
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
           VALUES ('2026-12-18', ?, '宁德时代', 242, 242, 242, 242, 242, 0.0, 0, 0.0)""",
        [sym],
    )
    # P1-4: margin balance 28 -> 99987亿 violates physical bounds -> MUST sanitize to None with sanitized_days >= 1!
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date, symbol, margin_balance_yi, margin_net_buy_yi, source_flags)
           VALUES ('2026-12-17', ?, 28.0, 0.0, 'margin'), ('2026-12-18', ?, 99987.0, 0.0, 'margin')""",
        [sym, sym],
    )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-18"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["latest_turnover_date"] == "2026-12-18"
    assert body["latest_turnover_yi"] == pytest.approx(0.0, abs=1e-6)
    assert body["capital_flow_5d"]["margin_net_5d_yi"] is None
    assert body["capital_flow_5d"]["sanitized_days"] >= 1
    assert {i["key"]: i for i in body["risk_items"]}["capital_flow_5d"]["status"] != "pass"


def test_o2_p1_5_missing_tables_and_null_symbols_json_zero_500(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "000001.SZ"
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, published_at, created_at, category, title, content_hash, symbols_json)
           VALUES ('bad-sym', '2026-12-10', '2026-12-10 01:00:00', '2026-12-10 01:00:00', 'ANNOUNCEMENT', '空标的公告', 'hbad', 'null')"""
    )
    for tbl in ("stock_fundamental_risk", "stock_capital_flow_daily", "screener_daily_snapshot", "daily_quotes", "market_pulse_daily"):
        db.execute(f"DROP TABLE IF EXISTS {tbl}")
    r_drop = client.get(f"/api/v1/market/fundamentals/{sym}", headers=headers)
    assert r_drop.status_code == 200
    body_drop = r_drop.json()
    assert body_drop["chip_holders"] is None
    assert body_drop["capital_flow_5d"] is None
    assert all(item["status"] == "unknown" for item in body_drop["risk_items"])


def test_o2_normal_balance_delta_and_fail_closed_zero_turnover(private_client_db) -> None:
    client, db, _ = private_client_db
    headers = _trader_headers(db)
    sym = "300750.SZ"
    # Valid turnover (20亿) allows physically valid balance deltas: nb 18->22 (+4.0), margin 28->32 (+4.0)
    for td in ("2026-12-17", "2026-12-18"):
        _insert_daily_quote(db, sym, td, 20.0, "宁德时代")
    db.execute(
        """INSERT INTO stock_capital_flow_daily
           (trade_date, symbol, northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags)
           VALUES ('2026-12-17', ?, 18.0, 0.0, 28.0, 0.0, 'nb,margin'),
                  ('2026-12-18', ?, 22.0, 0.0, 32.0, 0.0, 'nb,margin')""",
        [sym, sym],
    )
    r_ok = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-18"}, headers=headers)
    assert r_ok.status_code == 200
    cf = r_ok.json()["capital_flow_5d"]
    assert cf["northbound_chg_5d"] == pytest.approx(4.0, abs=1e-4)
    assert cf["margin_net_5d_yi"] == pytest.approx(4.0, abs=1e-4)
    assert cf["sanitized_days"] == 0

    # Zero turnover day with 25亿 main_net_yi must Fail-Closed
    sym2 = "000001.SZ"
    _insert_daily_quote(db, sym2, "2026-12-18", 0.0, "平安银行")
    db.execute(
        "INSERT INTO stock_capital_flow_daily (trade_date, symbol, main_net_yi, source_flags) VALUES ('2026-12-18', ?, 25.0, 'l2')",
        [sym2],
    )
    r_zero = client.get(f"/api/v1/market/fundamentals/{sym2}", params={"as_of": "2026-12-18"}, headers=headers)
    assert r_zero.status_code == 200
    assert r_zero.json()["capital_flow_5d"]["main_net_5d_yi"] is None
    assert r_zero.json()["capital_flow_5d"]["sanitized_days"] == 1
