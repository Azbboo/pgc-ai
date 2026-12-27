"""Tests for GET /api/v1/market/fundamentals/{symbol} O2 checklist, flow_guard sanitization & as_of isolation."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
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


def test_o2_auth_and_symbol_validation(private_client_db) -> None:
    client, db = private_client_db
    # Unauthenticated request rejected with 401 on default private workspace
    r_unauth = client.get("/api/v1/market/fundamentals/600519.SH")
    assert r_unauth.status_code == 401

    headers = _trader_headers(db)
    # Invalid / malicious symbols rejected with 422
    for bad in ("INVALID", "600519';DROP", "AAPL", "12345", "600519.XX"):
        r_bad = client.get(f"/api/v1/market/fundamentals/{bad}", headers=headers)
        assert r_bad.status_code in (400, 422), f"Expected 400/422 for {bad}, got {r_bad.status_code}"

    r_bad_date = client.get(
        "/api/v1/market/fundamentals/600519.SH",
        params={"as_of": "2026-02-30"},
        headers=headers,
    )
    assert r_bad_date.status_code == 422


def test_o2_aggregates_chip_holders_and_5d_capital_flow(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "600519.SH"
    as_of = "2026-12-18"
    next_disc = "2027-01-05"

    db.execute(
        """INSERT INTO stock_fundamental_risk
           (as_of_date, symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
            forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, next_disclosure_date,
            holder_num, holder_num_chg_pct, is_st_official, is_suspended, major_risk_flag, risk_tags_json)
           VALUES (?, ?, '2026Q3', 24.5, 15.2, 18.8, '预增', 20.0, 35.0, ?, 142800, -6.4, FALSE, FALSE, FALSE, '[]')""",
        [as_of, sym, next_disc],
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
    assert body["symbol"] == sym
    assert body["roe"] == pytest.approx(24.5)
    assert body["latest_turnover_yi"] == pytest.approx(31.5)
    assert "flow_5m" in body and "auction_ticks" in body

    chip = body["chip_holders"]
    assert chip is not None
    assert chip["holder_num"] == 142800
    assert chip["holder_num_chg_pct"] == pytest.approx(-6.4)
    assert chip["next_disclosure_date"] == next_disc
    assert chip["disclosure_days_left"] == (date.fromisoformat(next_disc) - date.fromisoformat(as_of)).days
    assert chip["report_period"] == "2026Q3"

    cf = body["capital_flow_5d"]
    assert cf is not None
    assert [d["trade_date"] for d in cf["days"]] == [d[0] for d in days]
    assert cf["main_net_5d_yi"] == pytest.approx(2.10, abs=1e-4)
    assert cf["margin_net_5d_yi"] == pytest.approx(0.80, abs=1e-4)
    assert cf["northbound_chg_5d"] == pytest.approx(0.95, abs=1e-4)
    assert cf["sanitized_days"] == 0
    assert cf["trade_date_latest"] == as_of

    by_key = {item["key"]: item for item in body["risk_items"]}
    assert by_key["st_suspend"]["status"] == "pass"
    assert by_key["earnings_forecast"]["status"] == "pass"
    assert by_key["announcements_30d"]["status"] == "pass"
    assert by_key["chip_holders"]["status"] == "pass"
    assert by_key["capital_flow_5d"]["status"] == "pass"
    assert by_key["disclosure_window"]["status"] == "pass"


def test_o2_flow_guard_sanitizes_dirty_rows_without_mutating_db(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "300750.SZ"

    # Insert 2 valid days + 1 trillion-scale dirty row (like 2026-12-08) + 1 >turnover row
    rows = [
        ("2026-12-07", 0.50, "l2", 10.0),
        ("2026-12-08", 99987.0, "l2", 12.0),  # implausible dirty row
        ("2026-12-09", 25.0, "l2", 8.0),      # exceeds daily turnover 8.0
        ("2026-12-10", -0.20, "l2", 15.0),
    ]
    for td, main_yi, flags, amt in rows:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
               VALUES (?, ?, '宁德时代', 200, 205, 198, 202, 200, 1.0, 5000, ?)""",
            [td, sym, amt],
        )
        db.execute(
            """INSERT INTO stock_capital_flow_daily
               (trade_date, symbol, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct, source_flags)
               VALUES (?, ?, ?, ?, 0.0, 12.5, ?)""",
            [td, sym, main_yi, main_yi, flags],
        )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-10"}, headers=headers)
    assert res.status_code == 200, res.text
    cf = res.json()["capital_flow_5d"]
    assert cf["sanitized_days"] == 2
    by_day = {d["trade_date"]: d for d in cf["days"]}
    assert by_day["2026-12-08"]["main_net_yi"] is None
    assert by_day["2026-12-08"]["main_net_pct"] is None
    assert by_day["2026-12-08"]["sanitized"] is True
    assert by_day["2026-12-09"]["main_net_yi"] is None
    assert by_day["2026-12-09"]["sanitized"] is True
    # Only valid rows (0.50 + -0.20 = 0.30) contribute to 5d aggregate
    assert cf["main_net_5d_yi"] == pytest.approx(0.30, abs=1e-4)
    # No northbound/margin flags -> honest null, never fabricated 0
    assert cf["margin_net_5d_yi"] is None
    assert cf["northbound_chg_5d"] is None

    # Raw historical DuckDB row must remain untouched
    raw_val = db.fetch_scalar(
        "SELECT main_net_yi FROM stock_capital_flow_daily WHERE symbol = ? AND trade_date = '2026-12-08'",
        [sym],
    )
    assert raw_val == pytest.approx(99987.0)


def test_o2_graceful_degradation_missing_tables_and_expired_disclosure(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "000001.SZ"

    # Case 1: Empty tables -> all items strictly "unknown", never falsely "pass"
    r_empty = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-15"}, headers=headers)
    assert r_empty.status_code == 200
    body_empty = r_empty.json()
    assert body_empty["chip_holders"] is None
    assert body_empty["capital_flow_5d"] is None
    assert all(item["status"] == "unknown" for item in body_empty["risk_items"])

    # Case 2: Expired next_disclosure_date -> null + unknown (never negative countdown!)
    db.execute(
        """INSERT INTO stock_fundamental_risk
           (as_of_date, symbol, report_period, next_disclosure_date, holder_num, holder_num_chg_pct)
           VALUES ('2026-12-10', ?, '2026Q3', '2026-11-01', 50000, 12.5)""",
        [sym],
    )
    r_exp = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-15"}, headers=headers)
    assert r_exp.status_code == 200
    body_exp = r_exp.json()
    assert body_exp["chip_holders"]["next_disclosure_date"] is None
    assert body_exp["chip_holders"]["disclosure_days_left"] is None
    by_key = {item["key"]: item for item in body_exp["risk_items"]}
    assert by_key["disclosure_window"]["status"] == "unknown"
    assert by_key["chip_holders"]["status"] == "danger"

    # Case 3: Dropped OLAP tables -> graceful null without 500
    db.execute("DROP TABLE stock_fundamental_risk")
    db.execute("DROP TABLE stock_capital_flow_daily")
    r_drop = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": "2026-12-15"}, headers=headers)
    assert r_drop.status_code == 200
    body_drop = r_drop.json()
    assert body_drop["chip_holders"] is None
    assert body_drop["capital_flow_5d"] is None
    assert all(item["status"] == "unknown" for item in body_drop["risk_items"])


def test_o2_as_of_cutoff_blocks_future_flow_and_announcements(
    private_client_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "600410.SH"
    as_of = "2026-12-10"
    future_day = "2026-12-15"

    # Past + future capital flow rows
    for td, m_net in (("2026-12-09", 0.40), ("2026-12-10", 0.35), (future_day, -9.90)):
        db.execute(
            """INSERT INTO stock_capital_flow_daily (trade_date, symbol, main_net_yi, source_flags)
               VALUES (?, ?, ?, 'l2')""",
            [td, sym, m_net],
        )

    # Past + future announcements in intel_raw_items
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, category, title, content_hash, symbols_json)
           VALUES ('ann-past', '2026-12-08', 'ANNOUNCEMENT', '关于收到监管问询函的公告', 'h1', ?)""",
        [json.dumps([sym])],
    )
    db.execute(
        """INSERT INTO intel_raw_items (item_id, trade_date, category, title, content_hash, symbols_json)
           VALUES ('ann-future', ?, 'ANNOUNCEMENT', '控股股东拟大额减持暨立案调查公告', 'h2', ?)""",
        [future_day, json.dumps([sym])],
    )

    # Even if flagship returns a future announcement or forecast, as_of filters it out
    monkeypatch.setattr(
        fundamentals_checklist,
        "fetch_stock_risk_and_fundamentals",
        lambda s, td, settings=None: {
            "symbol": s,
            "trade_date": td,
            "is_st": False,
            "is_suspended": False,
            "suspend_reason": "",
            "latest_forecast": {"ann_date": future_day, "type": "首亏", "p_change_min": -90.0},
            "recent_announcements": [
                {"date": future_day, "title": "未来日期高危减持公告"},
                {"date": "2026-12-07", "title": "正常定期报告披露提示"},
            ],
            "risk_alerts": ["公告排雷：未来日期高危减持公告", "业绩预警：首亏"],
            "source": "meoz_flagship",
        },
    )

    res = client.get(f"/api/v1/market/fundamentals/{sym}", params={"as_of": as_of}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    cf = body["capital_flow_5d"]
    assert [d["trade_date"] for d in cf["days"]] == ["2026-12-09", "2026-12-10"]
    assert cf["main_net_5d_yi"] == pytest.approx(0.75, abs=1e-4)

    ann_titles = [a["title"] for a in body["recent_announcements"]]
    assert all("未来日期" not in t and "立案调查" not in t for t in ann_titles)
    assert any("问询函" in t for t in ann_titles)
    assert body["latest_forecast"] is None
    by_key = {item["key"]: item for item in body["risk_items"]}
    assert by_key["announcements_30d"]["status"] == "warn"
    assert by_key["earnings_forecast"]["status"] == "unknown"


def test_o2_disclosure_countdown_near_window_thresholds(private_client_db) -> None:
    client, db = private_client_db
    headers = _trader_headers(db)
    sym = "002594.SZ"
    as_of = "2026-12-10"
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
    assert body["is_st"] is True
    assert body["chip_holders"]["disclosure_days_left"] == 2
    by_key = {item["key"]: item for item in body["risk_items"]}
    assert by_key["st_suspend"]["status"] == "danger"
    assert by_key["earnings_forecast"]["status"] == "danger"
    assert by_key["disclosure_window"]["status"] == "danger"
