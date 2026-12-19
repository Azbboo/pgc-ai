"""Tests for LHB Sell-Side Parser Fix, Backfill Sell-Date Refill & Hot-Money Holdings Engine."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.intel_sources import MeoZIntelFetcher
from app.domains.review.seat_history_sync import backfill_lhb_seat_history
from app.domains.review.seat_holdings_service import (
    get_single_stock_hotmoney_holdings,
    get_single_trader_hotmoney_holdings,
    get_stock_hotmoney_holdings_ranking,
    get_trader_hotmoney_holdings_ranking,
)
from app.domains.review.seat_registry import ensure_seed_seat_aliases
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def holdings_client(public_workspace, tmp_path: Path):
    db = DuckDBClient(tmp_path / "seat_holdings.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    ensure_seed_seat_aliases(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


class _DummyMeoZAdapter:
    def query(self, endpoint: str, params=None, **_kwargs):
        if endpoint == "longhubang_hot_money":
            return []
        if endpoint == "longhubang_stock":
            return [
                {
                    "symbol": "000409",
                    "name": "云鼎科技",
                    "reason": "涨幅偏离",
                    "close": 12.5,
                    "pct_chg": 10.0,
                    "buy": 50000000,
                    "sell": 30000000,
                    "net_buy": 20000000,
                }
            ]
        if endpoint == "longhubang_seat":
            return [
                {
                    "symbol": "000409",
                    "side": 0,
                    "seat_name": "中国银河证券股份有限公司大连黄河路证券营业部",
                    "buy": 38000000,
                    "sell": 0,
                    "net_buy": 38000000,
                },
                {
                    "symbol": "000409",
                    "side": 1,
                    "seat_name": "华泰证券股份有限公司南京大光路证券营业部",
                    "buy": 1000000,
                    "sell": 26000000,
                    "net_buy": -25000000,
                },
            ]
        return []

    def close(self) -> None:
        return None


def test_fetch_lhb_bundle_parses_numeric_side_1_as_sell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MEOZ_API_KEY", "dummy-test-key")
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        "app.connectors.intel_sources.get_meoz_adapter",
        lambda _cfg: _DummyMeoZAdapter(),
    )

    fetcher = MeoZIntelFetcher(settings=get_settings())
    summaries, seats = fetcher.fetch_lhb_bundle("2026-12-08")
    assert len(summaries) == 1
    assert len(seats) == 2
    sides = {s["seat_name"]: s["side"] for s in seats}
    assert sides["中国银河证券股份有限公司大连黄河路证券营业部"] == "BUY"
    assert sides["华泰证券股份有限公司南京大光路证券营业部"] == "SELL"
    get_settings.cache_clear()


def test_backfill_refills_dates_missing_sell_side(
    holdings_client: tuple[TestClient, DuckDBClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client, db = holdings_client
    # Seed a date with ONLY BUY rows -> should be refilled automatically
    db.execute("DELETE FROM intel_lhb_seats")
    db.execute(
        """
        INSERT INTO intel_lhb_seats (
            trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi
        ) VALUES ('2026-12-08', '000409.SZ', 'BUY', 1, '中国银河大连黄河路', '陈小群', 'HOT_MONEY', 0.38, 0.0, 0.38)
        """
    )

    monkeypatch.setenv("MEOZ_API_KEY", "dummy-test-key")
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        "app.domains.review.seat_history_sync.get_recent_real_trade_dates",
        lambda **_kw: ["2026-12-08"],
    )

    class _FakeFetcher:
        def __init__(self, settings=None):
            self.settings = settings

        def fetch_lhb_bundle(self, td_iso: str, *, alias_rows):
            assert alias_rows is not None
            return (
                [{"symbol": "000409.SZ", "name": "云鼎科技", "reason": "涨停", "close": 12.5, "pct_chg": 10.0, "buy_yi": 0.5, "sell_yi": 0.3, "net_yi": 0.2}],
                [
                    {"symbol": "000409.SZ", "side": "BUY", "seat_idx": 1, "seat_name": "中国银河证券股份有限公司大连黄河路证券营业部", "hot_money_tag": "陈小群", "seat_category": "HOT_MONEY", "buy_yi": 0.38, "sell_yi": 0.0, "net_yi": 0.38},
                    {"symbol": "000409.SZ", "side": "SELL", "seat_idx": 1, "seat_name": "华泰证券股份有限公司南京大光路证券营业部", "hot_money_tag": "", "seat_category": "NORMAL", "buy_yi": 0.0, "sell_yi": 0.25, "net_yi": -0.25},
                ],
            )

    monkeypatch.setattr("app.domains.review.seat_history_sync.MeoZIntelFetcher", _FakeFetcher)
    res = backfill_lhb_seat_history(db, target_days=10, refill_missing_sell_dates=True)
    assert res["fetched_days"] == 1
    sell_cnt = db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_seats WHERE side = 'SELL'")
    assert int(sell_cnt or 0) == 1
    get_settings.cache_clear()


def test_holdings_simulation_dedup_mtm_exit_and_routes(
    holdings_client: tuple[TestClient, DuckDBClient],
) -> None:
    client, db = holdings_client
    db.execute("DELETE FROM intel_lhb_seats")
    db.execute("DELETE FROM intel_lhb_summary")
    db.execute("DELETE FROM screener_daily_snapshot")

    # Stock directory names
    db.execute(
        """
        INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market) VALUES
        ('300059.SZ', '300059', '东方财富', '互联金融', 'SZ'),
        ('600089.SH', '600089', '特变电工', '特高压', 'SH'),
        ('002213.SZ', '002213', '大为股份', '半导体', 'SZ')
        """
    )

    # Trading dates across 10 sessions (last_td = 2026-12-08)
    tds = [
        "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01",
        "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08",
    ]
    for idx, td in enumerate(tds):
        # 300059 rises +10% after Chen Xiaoqun buys on 12-07 -> close 10.0 on 12-07 -> 11.0 on 12-08
        c_300059 = 11.0 if td == "2026-12-08" else 10.0
        # 600089 drops -15% after Zhang Mengzhu buys on 11-25 -> SUSPECTED_EXIT (>7d & <-10%)
        c_600089 = 10.0 if idx == 0 else 8.5
        db.execute(
            "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100000, ?)",
            [td, "300059.SZ", "东方财富", c_300059, c_300059, c_300059, c_300059, 10.0, 10.0 if td == "2026-12-08" else 0.0, 12.0],
        )
        db.execute(
            "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100000, ?)",
            [td, "600089.SH", "特变电工", c_600089, c_600089, c_600089, c_600089, 10.0, 0.0, 8.0],
        )
        db.execute(
            "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100000, ?)",
            [td, "002213.SZ", "大为股份", 20.0, 20.0, 20.0, 20.0, 20.0, 0.0, 5.0],
        )

    # 1. 陈小群 buys 0.50亿 300059.SZ on 12-07 (appears on BOTH BUY & SELL rows with same figures -> MUST dedup, NOT 1.00亿!)
    #    Then on 12-08 300059 rises +10%, so calibrated holding = 0.50 * 1.10 = 0.55亿 (+10.0%)!
    #    Also 陈小群 sells 0.20亿 partial on 12-08 -> remaining = 0.55 - 0.20 = 0.35亿!
    db.execute(
        """
        INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) VALUES
        ('2026-12-07', '300059.SZ', 'BUY', 1, '中国银河证券股份有限公司大连黄河路证券营业部', '陈小群', 'HOT_MONEY', 0.55, 0.05, 0.50),
        ('2026-12-07', '300059.SZ', 'SELL', 1, '中国银河证券股份有限公司大连黄河路证券营业部', '陈小群', 'HOT_MONEY', 0.55, 0.05, 0.50),
        ('2026-12-08', '300059.SZ', 'SELL', 2, '中国银河证券股份有限公司大连黄河路证券营业部', '陈小群', 'HOT_MONEY', 0.00, 0.20, -0.20),
        -- Institution buys 0.60亿 on 12-08 (excluded in hotmoney, included in hotmoney_inst)
        ('2026-12-08', '300059.SZ', 'BUY', 2, '机构专用', '机构专用', 'INSTITUTION', 0.60, 0.00, 0.60),
        -- Lasa retail seat (MUST always be excluded even in all_active)
        ('2026-12-08', '300059.SZ', 'BUY', 3, '东方财富证券股份有限公司拉萨东环路第二证券营业部', '拉萨天团', 'RETAIL_QUANT', 0.45, 0.00, 0.45),
        -- Old entry from 11-25 on 600089.SH (dropped -15% -> SUSPECTED_EXIT)
        ('2026-11-25', '600089.SH', 'BUY', 1, '国泰海通证券股份有限公司上海长宁区江苏路证券营业部', '章盟主', 'HOT_MONEY', 0.80, 0.00, 0.80),
        -- Full exit case on 002213.SZ: bought 0.40 on 12-04, sold 0.50 on 12-08 -> cleared to 0
        ('2026-12-04', '002213.SZ', 'BUY', 1, '华泰证券股份有限公司深圳彩田路证券营业部', '彩田路', 'HOT_MONEY', 0.40, 0.00, 0.40),
        ('2026-12-08', '002213.SZ', 'SELL', 1, '华泰证券股份有限公司深圳彩田路证券营业部', '彩田路', 'HOT_MONEY', 0.00, 0.50, -0.50)
        """
    )

    # Default ranking (hotmoney, calibrated, exclude suspected exit)
    res_cal = get_stock_hotmoney_holdings_ranking(db, days=20, scope="hotmoney", mode="calibrated", include_suspected_exit=False)
    assert len(res_cal["items"]) == 1
    top = res_cal["items"][0]
    assert top["symbol"] == "300059.SZ"
    assert top["est_holding_yi"] == pytest.approx(0.35, abs=0.005)
    assert top["overall_status"] == "ACTIVE"
    assert len(top["holders"]) == 1
    assert top["holders"][0]["holder_name"] == "陈小群"
    assert top["holders"][0]["unrealized_pct"] == pytest.approx(10.0, abs=0.2)

    # Raw net mode: 0.50 - 0.20 = 0.30亿 (not double-counted as 1.00 - 0.20!)
    res_raw = get_stock_hotmoney_holdings_ranking(db, days=20, scope="hotmoney", mode="raw_net", include_suspected_exit=False)
    assert res_raw["items"][0]["est_holding_yi"] == pytest.approx(0.30, abs=0.005)

    # Include suspected exit surfaces 600089.SH with SUSPECTED_EXIT status, while 002213.SZ stays 0 (cleared)
    res_all = get_stock_hotmoney_holdings_ranking(db, days=20, scope="hotmoney", mode="calibrated", include_suspected_exit=True)
    syms = {x["symbol"]: x for x in res_all["items"]}
    assert "600089.SH" in syms
    assert syms["600089.SH"]["overall_status"] == "SUSPECTED_EXIT"
    assert "002213.SZ" not in syms

    # Scope=hotmoney_inst includes 机构专用
    res_inst = get_stock_hotmoney_holdings_ranking(db, days=20, scope="hotmoney_inst", mode="calibrated", include_suspected_exit=False)
    holders_300059 = {h["holder_name"] for h in res_inst["items"][0]["holders"]}
    assert holders_300059 == {"陈小群", "机构专用"}

    # All-active still excludes Lasa retail seats
    res_active = get_stock_hotmoney_holdings_ranking(db, days=20, scope="all_active", mode="calibrated", include_suspected_exit=True)
    all_names = {h["holder_name"] for it in res_active["items"] for h in it["holders"]}
    assert "拉萨天团" not in all_names

    # Trader holdings ranking & single lookups
    traders = get_trader_hotmoney_holdings_ranking(db, days=20, scope="hotmoney", mode="calibrated", include_suspected_exit=False)
    assert len(traders["items"]) == 1
    assert traders["items"][0]["holder_name"] == "陈小群"
    assert traders["items"][0]["positions"][0]["symbol"] == "300059.SZ"

    s_stock = get_single_stock_hotmoney_holdings(db, symbol="300059.SZ", days=20, scope="hotmoney")
    assert s_stock["est_holding_yi"] == pytest.approx(0.35, abs=0.005)
    s_trader = get_single_trader_hotmoney_holdings(db, trader_name="陈小群", days=20)
    assert s_trader["active_stock_count"] == 1

    # Verify HTTP routes
    r1 = client.get("/api/v1/review/holdings/stocks?days=20")
    r2 = client.get("/api/v1/review/holdings/traders?days=20")
    r3 = client.get("/api/v1/review/holdings/stock/300059.SZ?days=20")
    r4 = client.get("/api/v1/review/holdings/trader?trader=陈小群&days=20")
    assert r1.status_code == 200 and r1.json()["items"][0]["symbol"] == "300059.SZ"
    assert r2.status_code == 200 and r2.json()["items"][0]["holder_name"] == "陈小群"
    assert r3.status_code == 200 and len(r3.json()["positions"]) >= 1
    assert r4.status_code == 200 and r4.json()["stock_count"] == 1
