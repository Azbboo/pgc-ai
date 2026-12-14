"""v4.0 Contract & Engine Tests: Full-Market Screeners, AI Research Pool Grading, Multi-Range K-Lines, Index History & Theme Radar."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from tests._us_test_helpers import seed_test_ashare_daily_history


@pytest.fixture()
def v4_client(public_workspace, tmp_path, monkeypatch):
    from datetime import datetime

    from app.domains.market import sessions

    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 11, 25, 16, tzinfo=sessions.CN))
    db = DuckDBClient(tmp_path / "v4_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)

    # Seed realistic 8-day full-market snapshots + limit_pool_history + theme_members_cache for deterministic testing
    base_dates = [date(2026, 11, 18) + timedelta(days=i) for i in range(8)]
    snap_rows = []
    # 1) 600410.SH: mild volume breakout (2.2x vol, +5.2%, close > open)
    for i, d in enumerate(base_dates):
        is_last = i == len(base_dates) - 1
        vol = 220000.0 if is_last else 100000.0
        amt = 12.5 if is_last else 5.4
        o = 11.4 if is_last else 11.0
        c = 12.1 if is_last else 11.5
        snap_rows.append((d, "600410.SH", "华胜天成", o, c * 1.01, o * 0.99, c, 11.5, 5.22 if is_last else 0.5, vol, amt))

    # 2) 002242.SZ: realistic 42.15 price, hit first board 3 days ago, now shrinking to 58% volume & holding MA5
    for i, d in enumerate(base_dates):
        if i == 4:  # First board day
            snap_rows.append((d, "002242.SZ", "九阳股份", 39.0, 42.68, 38.8, 42.68, 38.8, 10.0, 300000.0, 12.8))
        elif i > 4:  # Shrinking pullback holding above MA5 & first-board half-body (40.84)
            snap_rows.append((d, "002242.SZ", "九阳股份", 42.2, 42.5, 41.6, 42.15, 42.2, -0.12, 174000.0, 7.3))
        else:
            snap_rows.append((d, "002242.SZ", "九阳股份", 38.2, 38.9, 37.9, 38.6, 38.5, 0.26, 120000.0, 4.6))

    # 3) 688256.SH: today's early zero-break first board (testing 688 is NEVER metaphysics!)
    for i, d in enumerate(base_dates):
        is_last = i == len(base_dates) - 1
        snap_rows.append(
            (d, "688256.SH", "寒武纪", 520.0, 624.0 if is_last else 525.0, 515.0, 624.0 if is_last else 520.0, 520.0, 20.0 if is_last else 0.2, 240000.0 if is_last else 100000.0, 35.0 if is_last else 14.0)
        )

    # Extra stocks in 芯片半导体 so sectorZtCount >= 3
    for sym, nm in [("688981.SH", "中芯国际"), ("300502.SZ", "新易盛")]:
        for i, d in enumerate(base_dates):
            is_last = i == len(base_dates) - 1
            snap_rows.append((d, sym, nm, 95.0, 105.0, 94.0, 104.5 if is_last else 95.0, 95.0, 10.0 if is_last else 0.1, 180000.0, 18.0))

    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        snap_rows,
    )

    latest_d = base_dates[-1]
    fb_d = base_dates[4]
    db.executemany(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (latest_d, "688256.SH", "寒武纪", "u", False, 1, 4.8, "09:42", 0, 624.0, 20.0, 35.0),
            (latest_d, "688981.SH", "中芯国际", "u", False, 2, 3.2, "10:05", 0, 104.5, 10.0, 18.0),
            (latest_d, "300502.SZ", "新易盛", "u", False, 1, 2.5, "10:12", 0, 104.5, 10.0, 18.0),
            (fb_d, "002242.SZ", "九阳股份", "u", False, 1, 1.9, "09:58", 0, 42.68, 10.0, 12.8),
        ],
    )
    db.execute(
        "INSERT OR REPLACE INTO theme_members_cache (trade_date, theme_symbol, symbols_json) VALUES (?, ?, ?)",
        [latest_d, "THM_SEMI", json.dumps(["688256.SH", "688981.SH", "300502.SZ"])],
    )
    seed_test_ashare_daily_history(db, symbol="600519.SH", name="贵州茅台", trading_days=260, base_price=1520.0)

    app = create_app()
    with TestClient(app) as c:
        yield c, db
    reset_db_singleton(None)


def test_v4_three_screeners_and_ai_research_pool_grading(v4_client) -> None:
    client, _db = v4_client

    # 1. Mild-volume breakout screener
    r_vol = client.get("/api/v1/screener/volume", params={"min_vol_mult": 1.5, "max_vol_mult": 3.5, "min_pct": 2.0})
    assert r_vol.status_code == 200
    vdata = r_vol.json()
    assert vdata["matched"] >= 1
    assert any(x["symbol"] == "600410.SH" for x in vdata["items"])

    # 2. Today's first-board screener
    r_fb = client.get("/api/v1/screener/first-boards", params={"before_time": "11:30", "zero_break_only": True})
    assert r_fb.status_code == 200
    fbdata = r_fb.json()
    assert any(x["symbol"] == "688256.SH" and x["firstTime"] == "09:42" for x in fbdata["items"])

    # 3. Recent first-board pullback screener (002242 九阳股份 shrinking to ~58% above MA5/MA10)
    r_pb = client.get("/api/v1/screener/first-board-pullback", params={"lookback_days": 8, "max_shrink_ratio": 0.85})
    assert r_pb.status_code == 200
    pbdata = r_pb.json()
    assert any(x["symbol"] == "002242.SZ" and x["price"] == 42.15 for x in pbdata["items"])

    # 4. Batch add to Research Pool + AI Auto-Grading (verify auth required & pure-Chinese explanations)
    reg = client.post("/api/v1/auth/register", json={"username": "pool_trader", "password": "password123"})
    assert reg.status_code == 200
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    add_res = client.post(
        "/api/v1/research-pool/add",
        headers=hdr,
        json={"symbols": ["688256.SH", "002242.SZ", "600410.SH"], "source_tag": "近期首板后调整"},
    )
    assert add_res.status_code == 200
    pool = add_res.json()
    assert len(pool) == 3

    hwj = next(x for x in pool if x["symbol"] == "688256.SH")
    assert hwj["ai_grade"] in ("S", "A")
    # Strict redline: 688 MUST NOT trigger metaphysics penalty, and NO technical jargon
    summary_str = json.dumps(hwj["ai_summary"], ensure_ascii=False)
    assert "VWAP" not in summary_str and "DuckDB" not in summary_str and "JSON" not in summary_str
    assert "688" not in summary_str

    # Reanalyze & delete one item
    re_res = client.post("/api/v1/research-pool/reanalyze", headers=hdr)
    assert re_res.status_code == 200
    assert len(re_res.json()) == 3

    del_res = client.delete(f"/api/v1/research-pool/{hwj['pool_id']}", headers=hdr)
    assert del_res.status_code == 200
    assert len(del_res.json()) == 2


def test_v4_multi_range_kline_index_history_and_theme_radar(v4_client) -> None:
    client, _db = v4_client

    for r_key in ("6m", "1y", "3y", "all"):
        res = client.get("/api/v1/market/kline/600519.SH", params={"period": "day", "range": r_key})
        assert res.status_code == 200
        d = res.json()
        assert d["range"] == r_key
        assert d["bar_count"] >= 20

    ih = client.get("/api/v1/market/index-history", params={"days": 60})
    assert ih.status_code == 200
    assert len(ih.json()) >= 10

    # Real-data echelon board ladder powered by limit_pool_history
    ech = client.get("/api/v1/echelon/board-ladder", params={"trade_date": "2026-11-25"})
    assert ech.status_code == 200
    ed = ech.json()
    assert len(ed["ladder_tiers"]) >= 1
    assert any(s["symbol"] == "688256.SH" for t in ed["ladder_tiers"] for s in t["stocks"])

    # Theme radar board & detail
    tb = client.get("/api/v1/theme-radar/board", params={"sort_by": "strength"})
    assert tb.status_code == 200
    assert "market_summary" in tb.json()
    assert "themes" in tb.json()

    td = client.get("/api/v1/theme-radar/THM_SEMI/detail")
    assert td.status_code == 200
    tdd = td.json()
    assert tdd["trade_date"] == "2026-11-25"
    assert any(c["symbol"] == "688256.SH" for c in tdd["constituents"])

    # Daily review summary bundle for redesigned post-market review workstation
    rev = client.get("/api/v1/review/daily-summary", params={"trade_date": "2026-11-25"})
    assert rev.status_code == 200
    rv = rev.json()
    assert rv["trade_date"] == "2026-11-25"
    assert isinstance(rv["top_themes"], list) and len(rv["top_themes"]) >= 1
    assert isinstance(rv["my_stocks"], list)
