"""Unit tests for PGC-AI v6.0 Creative Pro-Trader Analytics Engine (K-Line DNA, Seat Dossier, Drill Pack)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from app.config import Settings
from app.services.creative_analytics_service import (
    get_drill_pack,
    get_seat_dossier,
    get_stock_kline_markers,
)
from app.storage.duckdb_client import DuckDBClient


def _make_offline_settings() -> Settings:
    return Settings(
        meoz_api_key="",
        meoz_config_path="/nonexistent/meoz.json",
        llm_api_key="",
        duckdb_path=":memory:",
    )


def _make_seeded_db() -> DuckDBClient:
    schema_path = Path(__file__).resolve().parents[3] / "sql" / "schema.sql"
    db = DuckDBClient(":memory:", schema_path)

    # Seed 90 realistic daily bars for 600410.SH with a limit-up, a broken board, and next-day surge
    start = date(2026, 7, 1)
    price = 10.0
    rows = []
    dates: list[str] = []
    for i in range(95):
        d = start + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        iso = d.isoformat()
        dates.append(iso)
        prev = price
        idx = len(dates) - 1
        if idx == 40:
            # Real 10% limit-up day
            pct = 10.0
            close = round(prev * 1.10, 2)
            high = close
            low = round(prev * 1.01, 2)
            op = round(prev * 1.02, 2)
        elif idx == 41:
            # Next day high open + strong close (next-day premium!)
            op = round(prev * 1.05, 2)
            close = round(prev * 1.07, 2)
            high = round(prev * 1.09, 2)
            low = round(prev * 1.03, 2)
            pct = 7.0
        elif idx == 45:
            # Broken board day (touched +10%, closed +2%)
            op = round(prev * 1.01, 2)
            high = round(prev * 1.10, 2)
            close = round(prev * 1.02, 2)
            low = round(prev * 0.99, 2)
            pct = 2.0
        else:
            delta = 0.015 if idx % 3 == 0 else -0.008
            op = round(prev * (1 + delta * 0.4), 2)
            close = round(prev * (1 + delta), 2)
            high = round(max(op, close) * 1.015, 2)
            low = round(min(op, close) * 0.985, 2)
            pct = round(((close - prev) / prev) * 100.0, 2)
        price = close
        rows.append(("600410.SH", "day", iso, op, high, low, close, prev, pct, 500000.0, 6.5))

    db.executemany(
        """
        INSERT INTO kline_cache (symbol, period, trade_date, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )

    # Seed an LHB summary + high-confidence hot-money buy seat on day 40
    td40 = dates[40]
    db.execute(
        """
        INSERT INTO intel_lhb_summary (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi)
        VALUES (?, '600410.SH', '华胜天成', '涨幅偏离值达7%', ?, 10.0, 1.2, 0.3, 0.9)
        """,
        [td40, rows[40][6]],
    )
    db.execute(
        """
        INSERT INTO intel_lhb_seats
        (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi)
        VALUES (?, '600410.SH', 'BUY', 1, '中信证券西安朱雀大街证券营业部', '方新侠', 'HOT_MONEY', 0.62, 0.0, 0.62)
        """,
        [td40],
    )
    return db


def test_kline_markers_detects_zt_zb_and_lhb() -> None:
    db = _make_seeded_db()
    cfg = _make_offline_settings()
    res = get_stock_kline_markers(db, "600410.SH", "1y", settings=cfg)

    assert res["symbol"] == "600410.SH"
    assert res["board_limit_pct"] == 10.0
    assert res["summary"]["zt_count"] >= 1
    assert res["summary"]["zb_count"] >= 1
    assert res["summary"]["lhb_count"] >= 1

    kinds = {m["kind"] for m in res["markers"]}
    assert "lhb_buy" in kinds
    assert "zb" in kinds
    lhb_marker = next(m for m in res["markers"] if m["kind"] == "lhb_buy")
    assert lhb_marker["top_seat"] == "方新侠"
    assert len(lhb_marker["seats"]) == 1


def test_seat_dossier_computes_real_next_day_premium() -> None:
    db = _make_seeded_db()
    cfg = _make_offline_settings()
    res = get_seat_dossier(db, "方新侠", settings=cfg)

    assert res["trader_name"] == "方新侠"
    assert res["stats"]["total_appearances"] == 1
    assert res["stats"]["buy_appearances"] == 1
    assert res["stats"]["high_conf_count"] == 1
    assert res["stats"]["tracked_next_count"] == 1
    assert res["stats"]["next_open_avg_pct"] is not None
    assert res["stats"]["next_open_avg_pct"] > 4.0
    assert res["stats"]["next_close_avg_pct"] is not None
    assert res["stats"]["next_close_avg_pct"] > 6.0
    assert res["stats"]["next_win_rate_pct"] == 100.0
    assert res["style_tag"] == "高溢价格局强席"


def test_drill_pack_returns_valid_window() -> None:
    db = _make_seeded_db()
    cfg = _make_offline_settings()
    res = get_drill_pack(db, symbol="600410.SH", mode="target", settings=cfg)

    assert res["symbol"] == "600410.SH"
    assert res["board_limit_pct"] == 10.0
    assert res["total_bars"] >= 40
    assert 0 < res["start_idx"] < res["total_bars"]
    assert res["drill_bars_count"] == res["total_bars"] - res["start_idx"]
    assert isinstance(res["actual_buy_hold_pct"], float)
