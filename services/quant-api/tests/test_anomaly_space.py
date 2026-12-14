"""Unit & route tests for the 10-day severe anomaly safety space engine & service."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.engines.anomaly_space_engine import (
    calc_limit_down,
    calc_limit_up,
    compute_safety_space,
    detect_board_spec,
    next_cn_trading_dates,
)
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_bars(
    closes: list[float], bench_pcts: list[float] | None = None, start_iso: str = "2026-10-12"
) -> list[dict]:
    cur = date.fromisoformat(start_iso)
    bars: list[dict] = []
    idx = 0
    while len(bars) < len(closes):
        if cur.weekday() < 5:
            bp = bench_pcts[idx] if bench_pcts and idx < len(bench_pcts) else 0.0
            bars.append({"trade_date": cur.isoformat(), "close": closes[idx], "bench_pct": bp})
            idx += 1
        cur = cur + timedelta(days=1)
    return bars


def test_board_spec_and_cent_rounding() -> None:
    assert detect_board_spec("000034.SZ", "神州数码").limit_ratio == 0.10
    assert detect_board_spec("300502.SZ", "新易盛").limit_ratio == 0.20
    assert detect_board_spec("688256.SH", "寒武纪").limit_ratio == 0.20
    assert detect_board_spec("920781.SH", "瑞奇智造").limit_ratio == 0.30
    assert detect_board_spec("832566.BJ", "梓橦宫").limit_ratio == 0.30
    assert detect_board_spec("600001.SH", "*ST样例").limit_ratio == 0.05

    # Exact A-share HALF_UP rounding on 0.005 boundary
    assert calc_limit_up(10.05, 0.10) == 11.06  # 10.05 * 1.1 = 11.055 -> 11.06
    assert calc_limit_up(10.00, 0.20) == 12.00
    assert calc_limit_up(10.00, 0.30) == 13.00
    assert calc_limit_up(10.00, 0.05) == 10.50
    assert calc_limit_down(10.05, 0.10) == 9.05  # 10.05 * 0.9 = 9.045 -> 9.05


def test_trading_dates_skip_weekends_and_holidays() -> None:
    dates = next_cn_trading_dates("2026-09-30", 10)
    assert len(dates) == 10
    # Oct 1-7 2026 are National Day holidays -> first trading day after 2026-09-30 is 2026-10-08
    assert dates[0]["iso"] == "2026-10-08"
    assert all(date.fromisoformat(d["iso"]).weekday() < 5 for d in dates)


def test_rolling_10d_constraint_and_window_release() -> None:
    # Build 20 flat days at 10.0, then a 4-day rally: 11.0, 12.1, 13.31, 14.64, 16.10, 17.71, 19.48 (+94.8% from 10.0)
    # Followed by 19.48 for 2 days? Actually let's build a precise surge where T+1..T+2 hits 10d +100% cap,
    # then older low prices roll out later to re-open limit-up room!
    # 15 flat days at 10.0, then 6 days rising to 18.80 (+88% from 10.0, so T+1 can only rise < +6.38%, T+2..T+4 constrained,
    # and once the 10.0 base rolls out and 12.10/13.31 become the base, space re-opens!).
    closes = [10.0] * 14 + [11.0, 12.10, 13.31, 14.64, 16.10, 17.71, 18.80]
    bars = _make_bars(closes)
    res = compute_safety_space(symbol="000034.SZ", name="神州数码", history_bars=bars, mode="SIMPLE")

    assert res["dev_10d_pct"] == pytest.approx(88.0, abs=0.2)
    assert res["t1_status"] == "PARTIAL"
    assert res["t1_safe_cap_price"] < 20.00
    # Verify compound cum_10d_pct matches end close / start close
    end_close = res["days"][-1]["sim_close"]
    expected_cum = round(((end_close - 18.80) / 18.80) * 100.0, 2)
    assert res["cum_10d_pct"] == expected_cum
    # After the 10.0 base rolls out of the 10-day window, later days regain LIMIT_UP room
    assert any(d["window_released"] or d["status"] == "LIMIT_UP" for d in res["days"][2:])


def test_30d_200_percent_constraint() -> None:
    # 25 days rising smoothly so 10d dev is modest (~40%), while 30d dev is near 190%
    closes = [10.0] * 5 + [10.0 + i * 0.7 for i in range(1, 28)]  # last = 28.9 (+189% vs 10.0)
    bars = _make_bars(closes)
    res = compute_safety_space(symbol="600839.SH", name="四川长虹", history_bars=bars, mode="SIMPLE")
    assert res["dev_30d_pct"] > 180.0
    assert res["t1_bottleneck"] == "30D_200"
    assert res["t1_status"] in ("PARTIAL", "NO_ROOM")


def test_exact_vs_simple_mode_and_assumed_index() -> None:
    closes = [10.0] * 15 + [11.0, 12.1, 13.31, 14.64, 16.10, 18.50]
    bench = [0.0] * 15 + [1.5, 1.5, 1.5, 1.5, 1.5, 1.5]
    bars = _make_bars(closes, bench_pcts=bench)

    res_simple = compute_safety_space(symbol="000536.SZ", name="华映科技", history_bars=bars, mode="SIMPLE")
    res_exact_flat = compute_safety_space(
        symbol="000536.SZ", name="华映科技", history_bars=bars, mode="EXACT", assumed_index_pct=0.0
    )
    res_exact_bull = compute_safety_space(
        symbol="000536.SZ", name="华映科技", history_bars=bars, mode="EXACT", assumed_index_pct=1.0
    )

    assert res_exact_flat["dev_10d_pct"] < res_simple["dev_10d_pct"]
    assert res_exact_bull["cum_10d_pct"] >= res_exact_flat["cum_10d_pct"]


def test_ordinary_anomaly_count_and_custom_overrides() -> None:
    # Trigger two 3-day >=20% swings in trailing 10 days, and reach ~87% 10d dev so T+1 +10% triggers 100%
    closes = [10.0] * 10 + [11.0, 12.10, 12.20, 12.30, 13.53, 14.88, 15.00, 16.50, 18.15, 20.60]
    bars = _make_bars(closes)
    res = compute_safety_space(symbol="000034.SZ", name="神州数码", history_bars=bars, mode="SIMPLE")
    assert res["ord_anomaly_count_10d"] >= 2

    # Override T+1 with +10% to force trigger (20.60 * 1.1 = 22.66 vs 11.0 = +106%), verify status == TRIGGERED
    ov_trigger = compute_safety_space(
        symbol="000034.SZ",
        name="神州数码",
        history_bars=bars,
        mode="SIMPLE",
        custom_overrides={1: 10.0},
    )
    assert ov_trigger["days"][0]["is_overridden"] is True
    assert ov_trigger["days"][0]["would_trigger"] is True
    assert ov_trigger["days"][0]["status"] == "TRIGGERED"

    # Override T+1 with -3.0% pullback
    ov_pullback = compute_safety_space(
        symbol="000034.SZ",
        name="神州数码",
        history_bars=bars,
        mode="SIMPLE",
        custom_overrides={1: -3.0},
    )
    assert ov_pullback["days"][0]["pct_chg"] == pytest.approx(-3.0, abs=0.1)


def test_empty_and_zero_defensive_boundaries() -> None:
    res_empty = compute_safety_space(symbol="000001.SZ", name="平安银行", history_bars=[])
    assert len(res_empty["days"]) == 10
    assert not math.isnan(res_empty["cum_10d_pct"])
    assert res_empty["close"] == 0.0

    res_bad = compute_safety_space(
        symbol="000001.SZ",
        name="平安银行",
        history_bars=[{"trade_date": "2026-12-01", "close": 0.0, "bench_pct": 0.0}],
    )
    assert res_bad["t1_status"] == "NO_ROOM"
    assert not math.isnan(res_bad["room_to_trigger_pct"])


@pytest.fixture()
def safety_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "safety_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)

    # Seed 31 days of deterministic quotes into screener_daily_snapshot + limit_pool_history
    cur = date(2026, 10, 23)
    td_list: list[str] = []
    while len(td_list) < 31:
        if cur.weekday() < 5:
            td_list.append(cur.isoformat())
        cur += timedelta(days=1)

    for idx, td in enumerate(td_list):
        px_a = 10.0 * (1.04**idx)
        prev_a = 10.0 * (1.04 ** max(0, idx - 1))
        pct_a = 10.0 if idx == len(td_list) - 1 else (4.0 if idx > 0 else 0.0)
        if idx == len(td_list) - 1:
            px_a = round(prev_a * 1.10, 2)
        db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, '000034.SZ', '神州数码', ?, ?, ?, ?, ?, ?, 100000, 12.5)
            """,
            [td, prev_a, px_a, prev_a, round(px_a, 2), round(prev_a, 2), pct_a],
        )
        db.execute(
            """
            INSERT OR REPLACE INTO market_pulse_daily
            (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
             limit_up_cnt, limit_down_cnt, seal_rate, max_board, sentiment_temp, regime_label)
            VALUES (?, ?, 3600.0, 0.2, 0.4, 0.5, 12000.0, 60, 3, 75.0, 4, 65, '主线发酵')
            """,
            [td, td[5:]],
        )

    latest_td = td_list[-1]
    db.execute(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, '000034.SZ', '神州数码', 'u', FALSE, 3, 1.85, '093215', 0, 25.0, 10.0, 12.5)
        """,
        [latest_td],
    )

    app = create_app()
    with TestClient(app) as client:
        yield client, db, latest_td
    reset_db_singleton(None)


def test_safety_space_routes_and_dossier_enrichment(safety_client) -> None:
    client, db, latest_td = safety_client

    # 1. Matrix endpoint
    res = client.get(
        "/api/v1/echelon/safety-space",
        params={"trade_date": latest_td, "pool": "limit_10", "mode": "EXACT"},
    )
    assert res.status_code == 200
    payload = res.json()
    assert payload["trade_date"] == latest_td
    assert len(payload["future_dates"]) == 10
    assert any(r["symbol"] == "000034.SZ" for r in payload["rows"])
    row0 = next(r for r in payload["rows"] if r["symbol"] == "000034.SZ")
    assert row0["dev_10d_pct"] > 0
    assert len(row0["days"]) == 10

    # 2. Guest isolation on watchlist pool
    wl_res = client.get("/api/v1/echelon/safety-space", params={"pool": "watchlist"})
    assert wl_res.status_code == 200
    wl_data = wl_res.json()
    assert wl_data["requires_login"] is True
    assert wl_data["rows"] == []

    # 3. Interactive simulate endpoint
    sim_res = client.post(
        "/api/v1/echelon/safety-space/simulate",
        json={
            "symbol": "000034.SZ",
            "trade_date": latest_td,
            "mode": "EXACT",
            "assumed_index_pct": 0.0,
            "custom_overrides": {"1": -3.0},
        },
    )
    assert sim_res.status_code == 200
    sim_data = sim_res.json()
    assert sim_data["row"]["days"][0]["is_overridden"] is True
    assert "delta_cum_10d_pct" in sim_data

    # 4. Dossier enrichment computes real non-zero dev_10d_pct and mini_days
    dossier = get_stock_intel_dossier(db, "000034.SZ")
    anom = dossier["anomaly"]
    assert anom["dev_10d_pct"] > 0.0
    assert anom["t1_safe_cap_price"] > 0.0
    assert len(anom["mini_days"]) == 5


def test_snapshot_and_index_require_exact_sessions_and_correct_independent_mode(safety_client):
    client, db, td = safety_client
    path = "/api/v1/echelon/safety-space"
    symbol = "000034.SZ"

    def load(day=td, mode="EXACT", pool="limit_10"):
        return client.get(path, params={"trade_date": day, "mode": mode, "pool": pool}).json()

    assert load("2025-01-02")["rows"] == []
    assert load("2028-01-04")["trade_date"] == ""
    assert load()["rows"][0]["as_of_date"] == td
    assert load(pool="hot_10d")["rows"][0]["symbol"] == symbol
    db.execute("DELETE FROM market_pulse_daily WHERE trade_date='2026-11-13'")
    data = load()
    assert data["missing"]["index"] == [symbol]
    assert not data["rows"] and data["summary"]["avg_cum_10d_pct"] is None
    assert load(mode="SIMPLE")["rows"][0]["symbol"] == symbol
    assert client.post(path + "/simulate", json={"symbol": symbol, "trade_date": td}).status_code == 422
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date='2026-11-30' AND symbol=?", [symbol])
    data = load(mode="SIMPLE")
    assert data["missing"]["history"] == [symbol] and not data["rows"]
    db.execute("UPDATE limit_pool_history SET is_break=TRUE WHERE symbol=?", [symbol])
    assert load(mode="SIMPLE")["missing"]["history"] == []


def test_unpublished_schedule_has_no_invented_calendar_dates():
    from app.engines.cn_schedule import simulation_dates

    upcoming = simulation_dates("2027-12-30")
    assert upcoming[0]["iso"] == "2027-12-31"
    assert len(upcoming) == 10 and upcoming[-1]["label"] == "T+10"
    assert all(not r["iso"] and r["mmdd"] == "待定" for r in upcoming[1:])
    assert next_cn_trading_dates("2027-12-31") == []
