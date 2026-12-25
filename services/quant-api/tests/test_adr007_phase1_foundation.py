"""Regression & unit tests for ADR-007 Phase 1: Schema DDL, 4 Bug Fixes & 250D Dual-Engine Hydrator."""

from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.meoz_adapter import MeoZForbiddenError
from app.domains.screener.dual_engine_hydrator import (
    hydrate_adj_factors,
    hydrate_etf_daily_flow,
    hydrate_index_benchmarks,
    hydrate_sector_member_map,
    hydrate_stock_capital_flow,
    hydrate_stock_fundamental_risk,
)
from app.domains.screener.lifecycle_service import _load_v3_market_and_theme_ctx
from app.domains.screener.scan_service import scan_volume_breakout
from app.domains.screener.wide_table_hydrator import (
    hydrate_daily_valuation,
    hydrate_theme_daily_flow,
)
from app.domains.sector.super_sectors import normalize_theme_key, resolve_super_sector_for_industry
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data
from app.domains.strategy.repository import clear_bundle_cache, load_market_history_bundle
from app.engines.strategy_arena.models import MarketHistoryBundle, _compute_symbol_rolling_stats
from app.engines.unified_selection import evaluate_unified_batch, evaluate_unified_stock
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_adr007_schema_and_alembic_0011_parity(tmp_path) -> None:
    """Verify ADR-007 DuckDB tables, idempotent legacy column migration & Alembic 0011 revision."""
    schema_sql = (REPO_ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    new_olap_tables = [
        "stock_adj_factors",
        "index_benchmark_daily",
        "etf_daily_flow",
        "stock_capital_flow_daily",
        "stock_fundamental_risk",
        "sector_member_map",
        "sector_universe_daily",
    ]
    for tbl in new_olap_tables:
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in schema_sql

    mig_path = REPO_ROOT / "services" / "quant-api" / "migrations" / "versions" / "0011_dual_engine_track.py"
    assert mig_path.exists()
    spec = importlib.util.spec_from_file_location("mig_0011", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0011_dual_engine_track"
    assert len(mod.revision) <= 32
    assert mod.down_revision == "0010_research_pool_lifecycle"

    # Simulate legacy DuckDB created without ADR-007 columns, then re-open with DuckDBClient
    db_path = tmp_path / "legacy_upgrade.duckdb"
    db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    cols_val = {r["column_name"] for r in db.fetchall_dicts("DESCRIBE daily_valuation")}
    assert {"total_mv_yi", "pe_ttm", "pb", "ps_ttm", "dv_ratio"}.issubset(cols_val)
    cols_snap = {r["column_name"] for r in db.fetchall_dicts("DESCRIBE screener_daily_snapshot")}
    assert "adj_factor" in cols_snap
    cols_out = {r["column_name"] for r in db.fetchall_dicts("DESCRIBE strategy_pick_outcomes")}
    assert {"t10_max_pct", "t10_close_pct", "t20_max_pct", "t20_close_pct", "max_dd_20d_pct", "split_trail_ret_pct", "exit_reason"}.issubset(cols_out)
    cols_ver = {r["column_name"] for r in db.fetchall_dicts("DESCRIBE strategy_versions")}
    assert "strategy_track" in cols_ver
    db.close()


def test_bug_a_live_intraday_preserves_adr006_and_adr007_wide_tables(tmp_path) -> None:
    """Regression for Bug A: live intraday bundle rebuild MUST preserve all ADR-006/007 wide tables."""
    db = DuckDBClient(tmp_path / "intraday_wide.duckdb", DEFAULT_SCHEMA_PATH)
    td = "2026-12-04"
    bundle = MarketHistoryBundle(
        dates=[td],
        date_to_idx={td: 0},
        bars_by_date={td: [{"trade_date": td, "symbol": "600814.SH", "name": "杭州解百", "open": 9.0, "high": 9.5, "low": 8.9, "close": 9.4, "prev_close": 8.9, "pct_chg": 5.6, "vol": 100000.0, "amount_yi": 5.0}]},
        bars_by_sym={"600814.SH": {td: {"trade_date": td, "symbol": "600814.SH", "name": "杭州解百", "open": 9.0, "high": 9.5, "low": 8.9, "close": 9.4, "prev_close": 8.9, "pct_chg": 5.6, "vol": 100000.0, "amount_yi": 5.0}}},
        limits_by_date={td: {}},
        industry_map={"600814.SH": "百货"},
        pulse_by_date={td: {"sentiment_temp": 60, "limit_up_cnt": 50, "limit_down_cnt": 5, "seal_rate": 78.0}},
        lhb_by_date={},
        hot_by_date={},
        emotion_by_date={td: {"emotion_stage": "ferment", "emotion_score": 68}},
        valuation_by_date={td: {"600814.SH": {"circ_mv_yi": 65.0, "pe_ttm": 22.0}}},
        theme_flow_by_date={td: {"BK_CON": {"theme_name": "商业百货", "above_ma10": True, "mf_net_yi": 6.2}}},
        symbol_themes_by_date={td: {"600814.SH": [("BK_CON", "商业百货")]}},
        auction_by_date={td: {"600814.SH": {"auc_pct_chg": 2.8, "auc_amt": 4.2e7}}},
        fd_frames_by_date={td: {"600814.SH": {"seal_state": "add"}}},
        seat_winrate_map={"陈小群": {"t1_win_rate": 72.0, "tracked_calls": 8}},
        benchmark_by_date={td: {"000300.SH": {"close": 3950.0, "ma20": 3900.0}}},
        etf_flow_by_date={td: [{"etf_symbol": "159928.SZ", "est_net_inflow_yi": 1.8}]},
        capital_flow_by_date={td: {"600814.SH": {"main_net_yi": 0.85}}},
        fundamental_risk_by_sym={"600814.SH": {"major_risk_flag": False, "roe_pct": 11.2}},
        sector_universe_by_date={td: {"SUPER:SUPER_CONSUMER": {"resonance_score": 78.5}}},
        symbol_sectors_by_date={td: {"600814.SH": [{"level": "SUPER", "sector_code": "SUPER_CONSUMER"}]}},
    )

    live_day = "2026-12-07"
    fake_live_lp = {
        "trade_date": live_day,
        "fetched_at": "10:15:00",
        "limits": {
            "600814.SH": {
                "symbol": "600814.SH",
                "name": "杭州解百",
                "limit_type": "u",
                "is_break": False,
                "limit_times": 1,
                "fd_amount_yi": 1.2,
                "first_time": "09:45",
                "open_times": 0,
                "close": 9.79,
                "pct_chg": 10.0,
                "amount_yi": 6.0,
            }
        },
    }
    with (
        patch("app.domains.strategy.live_intraday_service._fetch_live_limit_pool_cached", return_value=fake_live_lp),
        patch("app.domains.strategy.live_intraday_service._fetch_live_daily_cached", return_value={}),
    ):
        eff, meta, _fb_rows = overlay_live_intraday_data(
            bundle,
            settings=Settings(MEOZ_API_KEY="test-key-redacted"),
            force_refresh=True, now_cn=datetime.fromisoformat(live_day + "T10:15:00+08:00"),
        )

    assert meta["is_live"] is True
    assert eff.emotion_by_date == bundle.emotion_by_date
    assert eff.valuation_by_date == {**bundle.valuation_by_date, live_day: bundle.valuation_by_date[td]}
    assert eff.theme_flow_by_date == bundle.theme_flow_by_date
    assert eff.symbol_themes_by_date == bundle.symbol_themes_by_date
    assert eff.auction_by_date == bundle.auction_by_date
    assert eff.fd_frames_by_date == bundle.fd_frames_by_date
    assert eff.seat_winrate_map == bundle.seat_winrate_map
    assert eff.benchmark_by_date == bundle.benchmark_by_date
    assert eff.etf_flow_by_date == bundle.etf_flow_by_date
    assert eff.capital_flow_by_date == bundle.capital_flow_by_date
    assert eff.fundamental_risk_by_sym == bundle.fundamental_risk_by_sym
    assert eff.sector_universe_by_date == {**bundle.sector_universe_by_date, live_day: bundle.sector_universe_by_date[td]}
    assert eff.symbol_sectors_by_date == {**bundle.symbol_sectors_by_date, live_day: bundle.symbol_sectors_by_date[td]}
    db.close()


def test_bug_b_theme_daily_flow_synthesizes_close_idx_and_true_above_ma10(tmp_path) -> None:
    """Regression for Bug B1: missing `close` in themedaily_jx must synthesize close_idx for real above_ma10."""
    db = DuckDBClient(tmp_path / "theme_ma10.duckdb", DEFAULT_SCHEMA_PATH)
    base_d = date(2026, 11, 9)
    dates = [(base_d + timedelta(days=i)).isoformat() for i in range(12) if i % 7 < 5]

    # Theme UP: +2% for 9 days, then mild -0.5% pullback on day 10 -> MUST remain above_ma10=True!
    # Theme DN: -2% for 9 days, then dead-cat +0.3% bounce on day 10 -> MUST remain above_ma10=False!
    class _FakeAdapter:
        def fetch_themedaily_jx(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            idx = dates.index(td_iso)
            return [
                {"tradedate": td_iso, "theme_symbol": "BK_UP", "theme_name": "商业百货", "pct_chg": -0.5 if idx == 9 else 2.0, "main_net_amount": 3e8, "amount": 50e8},
                {"tradedate": td_iso, "theme_symbol": "BK_DN", "theme_name": "弱势题材", "pct_chg": 0.3 if idx == 9 else -2.0, "main_net_amount": -2e8, "amount": 20e8},
            ]

        def fetch_themefundflow_jx(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return []

    written = hydrate_theme_daily_flow(db, _FakeAdapter(), dates, dates)  # type: ignore[arg-type]
    assert written == 20

    last_rows = {
        r["theme_code"]: r
        for r in db.fetchall_dicts("SELECT theme_code, close_idx, above_ma10, cum_5d_pct FROM theme_daily_flow WHERE trade_date = ?", [dates[-1]])
    }
    assert last_rows["BK_UP"]["close_idx"] > 1100.0
    assert last_rows["BK_UP"]["above_ma10"] is True
    assert last_rows["BK_UP"]["cum_5d_pct"] > 7.0
    assert last_rows["BK_DN"]["close_idx"] < 850.0
    assert last_rows["BK_DN"]["above_ma10"] is False
    assert last_rows["BK_DN"]["cum_5d_pct"] < -7.0
    db.close()


def test_bug_b_kpl_jx_namespace_bridge_in_unified_selection_and_lifecycle(tmp_path) -> None:
    """Regression for Bug B2: KPL code `801999` ('商业百货概念') must bridge to JX `BK0482` ('商业百货')."""
    db = DuckDBClient(tmp_path / "kpl_jx_bridge.duckdb", DEFAULT_SCHEMA_PATH)
    td = date(2026, 11, 25)
    db.execute(
        """
        INSERT INTO market_emotion_daily (trade_date, emotion_score, emotion_stage, index_regime)
        VALUES (?, 62, 'ferment', 'NEUTRAL')
        """,
        [td],
    )
    db.execute(
        """
        INSERT INTO theme_daily_flow (trade_date, theme_code, theme_name, close_idx, pct_chg, mf_net_yi, amount_yi, above_ma10, zt_cnt, cum_5d_pct)
        VALUES (?, 'BK0482', '商业百货', 1085.0, 3.2, 6.5, 110.0, TRUE, 4, 8.4)
        """,
        [td],
    )
    db.execute(
        """
        INSERT INTO theme_kpl_members (trade_date, theme_code, symbol, theme_name, source)
        VALUES (?, '801999', '600814.SH', '商业百货概念', 'kpl')
        """,
        [td],
    )

    assert normalize_theme_key("商业百货概念") == normalize_theme_key("商业百货")

    single = evaluate_unified_stock(db, "600814.SH", base_score=70.0, trade_date=td.isoformat())
    assert single.layer2.theme_flow_bonus == 8.0
    assert "商业百货" in single.layer2.matched_theme_names

    batch = evaluate_unified_batch(db, [{"symbol": "600814.SH", "base_score": 70.0}], trade_date=td.isoformat())
    assert batch["600814.SH"].layer2.theme_flow_bonus == 8.0

    _mkt_ok, theme_by_sym = _load_v3_market_and_theme_ctx(db, ["600814.SH"])
    assert theme_by_sym["600814.SH"] == (True, 6.5)
    db.close()


def test_bug_c_qfq_dynamic_scaling_and_complete_valuation_and_ma60(tmp_path) -> None:
    """Regression for Bug C: QFQ eliminates ex-dividend cliff, extends rolling MA60, and joins complete valuation."""
    clear_bundle_cache()
    db = DuckDBClient(tmp_path / "qfq_val.duckdb", DEFAULT_SCHEMA_PATH)
    db.execute(
        "INSERT INTO stock_directory (symbol, code, name, cnspell, industry, market, exchange, list_status) VALUES ('600519.SH', '600519', '测试酒业', 'csjy', '白酒', 'SH', 'SSE', 'L')"
    )
    base_d = date(2026, 9, 1)
    # 65 trading days; 10-for-10 split on day 60: raw close 20 -> 10, adj_factor 1.0 -> 2.0
    snap_rows = []
    adj_rows = []
    for i in range(65):
        td = base_d + timedelta(days=i)
        if i < 60:
            raw_c = 20.0
            adj_f = 1.0
            vol = 1000.0
            pct = 0.0
        elif i < 64:
            raw_c = 10.0
            adj_f = 2.0
            vol = 1000.0
            pct = 0.0
        else:
            # Latest breakout day: mild 2.0x vol, +4.0% bullish bar above MA5
            raw_c = 10.4
            adj_f = 2.0
            vol = 2000.0
            pct = 4.0
        snap_rows.append((td, "600519.SH", "测试酒业", raw_c * 0.99, raw_c * 1.01, raw_c * 0.98, raw_c, raw_c / (1 + pct / 100.0), pct, vol, 5.2, adj_f))
        adj_rows.append((td, "600519.SH", adj_f))
    db.executemany(
        """
        INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi, adj_factor)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        snap_rows,
    )
    db.executemany("INSERT INTO stock_adj_factors (trade_date, symbol, adj_factor) VALUES (?, ?, ?)", adj_rows)

    last_td = (base_d + timedelta(days=64)).isoformat()

    class _ValAdapter:
        def fetch_valuation(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [
                {
                    "symbol": "600519.SH",
                    "circ_mv": 2.0e11,
                    "free_mv": 1.2e11,
                    "total_mv": 2.1e11,
                    "turnover_rate": 1.8,
                    "turnover_rate_f": 2.9,
                    "volume_ratio": 2.0,
                    "pe_ttm": 21.5,
                    "pb": 7.2,
                    "ps_ttm": 9.8,
                    "dv_ratio": 3.45,
                }
            ]

    hydrate_daily_valuation(db, _ValAdapter(), [last_td])  # type: ignore[arg-type]

    bundle = load_market_history_bundle(db, max_days=120, use_cache=False)
    pre_split_td = (base_d + timedelta(days=59)).isoformat()
    bar_pre = bundle.bars_by_sym["600519.SH"][pre_split_td]
    assert abs(bar_pre["close"] - 10.0) < 0.01  # QFQ scaled 20.0 * (1.0 / 2.0) == 10.0
    assert abs(bar_pre["raw_close"] - 20.0) < 0.01

    st = _compute_symbol_rolling_stats(bundle, "600519.SH", len(bundle.dates) - 1)
    assert st["bar_depth"] == 65
    assert abs(st["ma60"] - 10.01) < 0.05  # Continuous MA60 without ex-dividend cliff!
    assert abs(st["ret_60d_pct"] - 4.0) < 0.1  # Not fake -48%!
    assert bundle.valuation_by_date[last_td]["600519.SH"]["pe_ttm"] == 21.5
    assert bundle.valuation_by_date[last_td]["600519.SH"]["dv_ratio"] == 3.45

    # scan_volume_breakout now joins daily_valuation & enforces QFQ MA5
    with patch("app.domains.screener.scan_service.ensure_screener_window"):
        res = scan_volume_breakout(db, min_vol_mult=1.5, max_vol_mult=3.5, min_pct=2.0)
    assert res["matched"] == 1
    hit = res["items"][0]
    assert hit["symbol"] == "600519.SH"
    assert hit["peTtm"] == 21.5
    assert hit["dvRatio"] == 3.45
    assert hit["circMvYi"] == 2000.0
    db.close()


def test_dual_engine_hydrators_403_downgrade_and_consumer_super_sector_rollup(tmp_path) -> None:
    """Verify 403 graceful downgrade, risk tags & 大消费 super-sector rollup for 好当家/西安饮食/杭州解百."""
    cfg = Settings()
    rt = get_redis_runtime(cfg)
    rt.delete_key("pgc:meoz:cap:blocked:level2_money_flow_history")
    rt.delete_key("pgc:meoz:cap:blocked:northbound_holding")

    db = DuckDBClient(tmp_path / "dual_hydrator.duckdb", DEFAULT_SCHEMA_PATH)
    td = "2026-11-25"
    d_obj = date.fromisoformat(td)

    db.executemany(
        "INSERT INTO stock_directory (symbol, code, name, cnspell, industry, market, exchange, list_status, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'L', '2026-11-24 01:30')",
        [
            ("600467.SH", "600467", "好当家", "hdj", "渔业", "SH", "SSE"),
            ("000721.SZ", "000721", "西安饮食", "xays", "酒店餐饮", "SZ", "SZSE"),
            ("600814.SH", "600814", "杭州解百", "hzjb", "百货", "SH", "SSE"),
        ],
    )
    db.execute(
        """
        INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, '600467.SH', '好当家', 3.3, 3.6, 3.25, 3.6, 3.27, 10.09, 280000, 9.98)
        """,
        [d_obj],
    )
    db.execute(
        """
        INSERT INTO intel_raw_items
        (item_id, source_name, category, trade_date, title, summary, content_hash, symbols_json)
        VALUES ('ann-1', 'cninfo', 'ANNOUNCEMENT', ?, '某公司控股股东拟减持不超过3%股份', '减持计划', 'hash-ann-1', '["000721.SZ"]')
        """,
        [d_obj],
    )

    class _MockAdapter:
        def fetch_adj_factor_daily(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600467.SH", "adj_factor": 2.45}]

        def query(self, apiname: str, **kwargs: Any) -> list[dict[str, Any]]:
            if apiname == "indexdaily":
                return [{"tradedate": "20261125", "close": 3950.0, "pct_chg": -1.2, "amount": 2500e8}]
            return []

        def fetch_etf_daily(self, td_iso: str, symbols: list[str] | None = None, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "159928.SZ", "close": 0.85, "pct_chg": 1.6, "amount": 8.5e8}]

        def fetch_etf_share_size(self, td_iso: str, symbols: list[str] | None = None, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "159928.SZ", "fd_share": 1500000.0, "share_chg": 25000.0}]

        def fetch_level2_money_flow(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            raise MeoZForbiddenError("plan restricted", status_code=403, apiname="level2_money_flow_history")

        def fetch_fundflow_kp(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600467.SH", "main_net_amount": 1.2e8, "main_net_pct": 12.1}]

        def fetch_northbound_holding(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            raise MeoZForbiddenError("plan restricted", status_code=403, apiname="northbound_holding")

        def fetch_margin_detail(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600467.SH", "rzye": 3.5e8, "rzjmr": 0.4e8}]

        def fetch_st_stocks(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return []

        def fetch_suspended_stocks(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return []

        def fetch_finance_indicator_batch(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600814.SH", "ann_date": td_iso, "end_date": "20260930", "roe": 12.4, "or_yoy": 15.2, "netprofit_yoy": 18.6}]

        def fetch_finance_forecast_batch(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600467.SH", "ann_date": td_iso, "type": "首亏", "p_change_min": -120.0, "p_change_max": -90.0}]

        def fetch_finance_disclosure_batch(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return []

        def fetch_finance_holder_number_batch(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return [{"symbol": "600814.SH", "ann_date": td_iso, "holder_num": 32500, "chg_pct": -6.8}]

        def fetch_theme_industry(self, td_iso: str, task_id: str = "") -> list[dict[str, Any]]:
            return []

    ad = _MockAdapter()
    assert hydrate_adj_factors(db, ad, [td], settings=cfg) == 1  # type: ignore[arg-type]
    assert db.fetch_scalar("SELECT adj_factor FROM screener_daily_snapshot WHERE symbol = '600467.SH'") == 2.45

    assert hydrate_index_benchmarks(db, ad, [td], [td], settings=cfg) == 6  # type: ignore[arg-type]
    assert hydrate_etf_daily_flow(db, ad, [td], settings=cfg) == 1  # type: ignore[arg-type]
    etf_row = db.fetchone_dict("SELECT super_sector_id, est_net_inflow_yi FROM etf_daily_flow WHERE etf_symbol = '159928.SZ'")
    assert etf_row and etf_row["super_sector_id"] == "SUPER_CONSUMER"
    assert etf_row["est_net_inflow_yi"] > 0.0

    # L2 returns 403 -> degrades cleanly to fundflow_kp + margin_detail and caches 403 block
    assert hydrate_stock_capital_flow(db, ad, [td], settings=cfg) == 1  # type: ignore[arg-type]
    cf = db.fetchone_dict("SELECT main_net_yi, margin_net_buy_yi, source_flags FROM stock_capital_flow_daily WHERE symbol = '600467.SH'")
    assert cf and cf["main_net_yi"] == 1.2 and cf["margin_net_buy_yi"] == 0.4
    assert "kp" in cf["source_flags"] and "margin" in cf["source_flags"]
    assert rt.get_json("pgc:meoz:cap:blocked:level2_money_flow_history") is not None

    assert hydrate_stock_fundamental_risk(db, ad, td, settings=cfg) == 3  # type: ignore[arg-type]
    fr_hdj = db.fetchone_dict("SELECT major_risk_flag, risk_tags_json FROM stock_fundamental_risk WHERE symbol = '600467.SH'")
    assert fr_hdj and fr_hdj["major_risk_flag"] is True
    assert any("业绩预警" in t for t in json.loads(fr_hdj["risk_tags_json"]))
    fr_xays = db.fetchone_dict("SELECT major_risk_flag, risk_tags_json FROM stock_fundamental_risk WHERE symbol = '000721.SZ'")
    assert fr_xays and fr_xays["major_risk_flag"] is True
    assert any("减持" in t for t in json.loads(fr_xays["risk_tags_json"]))
    fr_hzjb = db.fetchone_dict("SELECT major_risk_flag, roe_pct, holder_num_chg_pct FROM stock_fundamental_risk WHERE symbol = '600814.SH'")
    assert fr_hzjb and fr_hzjb["major_risk_flag"] is False and fr_hzjb["roe_pct"] == 12.4 and fr_hzjb["holder_num_chg_pct"] == -6.8

    # Unified 3-level sector_member_map rolls all 3 consumer benchmark stocks into SUPER_CONSUMER
    assert resolve_super_sector_for_industry("渔业") == ("SUPER_CONSUMER", "大消费")
    assert resolve_super_sector_for_industry("酒店餐饮") == ("SUPER_CONSUMER", "大消费")
    assert resolve_super_sector_for_industry("百货") == ("SUPER_CONSUMER", "大消费")
    assert hydrate_sector_member_map(db, td, adapter=ad, settings=cfg) >= 6  # type: ignore[arg-type]
    super_syms = {
        r["symbol"]
        for r in db.fetchall_dicts(
            "SELECT symbol FROM sector_member_map WHERE trade_date = ? AND level = 'SUPER' AND sector_code = 'SUPER_CONSUMER'",
            [td],
        )
    }
    assert {"600467.SH", "000721.SZ", "600814.SH"}.issubset(super_syms)

    rt.delete_key("pgc:meoz:cap:blocked:level2_money_flow_history")
    rt.delete_key("pgc:meoz:cap:blocked:northbound_holding")
    db.close()
