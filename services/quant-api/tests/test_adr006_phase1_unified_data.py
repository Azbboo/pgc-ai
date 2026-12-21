"""Regression tests for ADR-006 Phase 1: Single-Source Data, LHB/Tenant/PG+DuckDB Fixes & UnifiedSelectionEngine."""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.meoz_adapter import MeoZAdapter, normalize_limit_pool_rows
from app.domains.intel.boards_service import _load_quote_lookup, get_hot_rank_board
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.domains.intel.sync_service import sync_intraday_intel, sync_postmarket_intel
from app.domains.screener.scan_service import scan_volume_breakout
from app.domains.strategy.verification_service import _ensure_arena_ready
from app.domains.trading_agent.funnel_engine import _evaluate_candidate_quant, get_current_market_gate
from app.engines.strategy_arena.evaluators_momentum import eval_hotmoney_resonance
from app.engines.strategy_arena.models import EvalContext, MarketHistoryBundle
from app.engines.unified_selection import evaluate_unified_stock
from app.infra.oltp_store import _OLTP_CONFLICT_KEYS, OLTP_TABLES, classify_sql_layer
from app.main import create_app
from app.services.research_pool_service import analyze_pool_stock
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_schema_and_alembic_0008_parity() -> None:
    schema_sql = (REPO_ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    olap_tables = [
        "market_emotion_daily",
        "daily_valuation",
        "daily_auction",
        "daily_auction_fd_frames",
        "theme_kpl_members",
        "theme_daily_flow",
        "theme_auction_daily",
    ]
    oltp_tables = [
        "auction_candidates_daily",
        "auction_ai_score_traces",
        "auction_ai_outcomes",
        "auction_calibration_bands",
    ]
    for tbl in olap_tables + oltp_tables:
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in schema_sql
    for tbl in oltp_tables:
        assert tbl in OLTP_TABLES
        assert tbl in _OLTP_CONFLICT_KEYS

    mig_path = REPO_ROOT / "services" / "quant-api" / "migrations" / "versions" / "0008_unified_auction_and_calibration.py"
    assert mig_path.exists()
    spec = importlib.util.spec_from_file_location("mig_0008", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0008_unified_auction_calib"
    assert mod.down_revision == "0007_intel_follows"

    migrations_dir = REPO_ROOT / "services" / "quant-api" / "migrations" / "versions"
    for ver_file in sorted(migrations_dir.glob("0*.py")):
        ver_spec = importlib.util.spec_from_file_location(f"mig_{ver_file.stem}", ver_file)
        assert ver_spec and ver_spec.loader
        ver_mod = importlib.util.module_from_spec(ver_spec)
        ver_spec.loader.exec_module(ver_mod)
        assert len(ver_mod.revision) <= 32, (
            f"{ver_file.name}: revision {ver_mod.revision!r} exceeds VARCHAR(32)"
        )


def test_normalize_limit_pool_rows_preserves_ub_without_overwriting_sealed_u() -> None:
    raw = [
        {"symbol": "000001.SZ", "name": "平安", "type": "u", "is_break": False, "limit_times": 2},
        {"symbol": "000001.SZ", "name": "平安", "type": "ub", "pre_limit_times": 2},
        {"symbol": "300750.SZ", "name": "宁德", "type": "ub", "pre_limit_times": 3},
        {"symbol": "600000.SH", "name": "浦发", "type": "d", "limit_times": 1},
    ]
    norm = normalize_limit_pool_rows(raw)
    by_sym = {r["symbol"]: r for r in norm}
    assert by_sym["000001.SZ"]["is_break"] is False
    assert by_sym["000001.SZ"]["limit_times"] == 2
    assert by_sym["300750.SZ"]["limit_type"] == "u"
    assert by_sym["300750.SZ"]["is_break"] is True
    assert by_sym["300750.SZ"]["limit_times"] == 3
    assert by_sym["600000.SH"]["limit_type"] == "d"


def test_meoz_adapter_auc_kp_down_isolated_to_history() -> None:
    cfg = Settings()
    ad = MeoZAdapter(settings=cfg)
    try:
        assert ad.resolve_service_scope("auc_kp_down") == "history"
    finally:
        ad.close()


def test_boards_quote_lookup_computes_real_5d_vol_ratio(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "vol_ratio.duckdb", DEFAULT_SCHEMA_PATH)
    base_d = date(2026, 11, 20)
    # 5 prior days with vol=100, today with vol=320 -> expected vol_mult == 3.2 (not hardcoded 1.6)
    rows = []
    for i in range(6):
        td = base_d + timedelta(days=i)
        vol = 320.0 if i == 5 else 100.0
        rows.append((td, "600410.SH", "华胜天成", 10.0, 10.5, 9.9, 10.4, 10.0, 4.0, vol, 8.5))
    db.executemany(
        """
        INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    _td_str, qmap, _bmap = _load_quote_lookup(db)
    assert abs(qmap["600410.SH"]["vol_mult"] - 3.2) < 0.01


def test_cross_tenant_clip_isolation_in_hot_ranks_and_dossier(demo_market_data, public_workspace, tmp_path) -> None:
    db = DuckDBClient(tmp_path / "tenant_clip.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    reset_db_singleton(db)
    td = date(2026, 11, 27)
    db.execute(
        """
        INSERT INTO intel_clips (clip_id, user_id, trade_date, source_platform, author_name, title, raw_text, ai_summary)
        VALUES ('clip-a1', 'user-a', ?, '淘股吧', '作者A', '私有笔记', '看好600410', '私有看多')
        """,
        [td],
    )
    db.execute(
        """
        INSERT INTO intel_clip_mentions (mention_id, clip_id, user_id, trade_date, symbol, name, stance, logic_note, cross_grade, cross_reason)
        VALUES ('m-a1', 'clip-a1', 'user-a', ?, '600410.SH', '华胜天成', 'BULL', '私有逻辑', 'A', '私有')
        """,
        [td],
    )

    guest_board = get_hot_rank_board(db, source="ALL", limit=20, user_id="")
    b_board = get_hot_rank_board(db, source="ALL", limit=20, user_id="user-b")
    a_board = get_hot_rank_board(db, source="ALL", limit=20, user_id="user-a")

    def _crowd(board: dict, sym: str) -> int:
        for it in board["items"]:
            if it["symbol"] == sym:
                return int(it.get("crowd_score") or 0)
        return 0

    guest_crowd = _crowd(guest_board, "600410.SH")
    b_crowd = _crowd(b_board, "600410.SH")
    a_crowd = _crowd(a_board, "600410.SH")
    assert guest_crowd == b_crowd
    assert a_crowd == b_crowd + 7

    guest_dos = get_stock_intel_dossier(db, "600410.SH", user_id="")
    b_dos = get_stock_intel_dossier(db, "600410.SH", user_id="user-b")
    a_dos = get_stock_intel_dossier(db, "600410.SH", user_id="user-a")
    assert guest_dos["related_clips"] == []
    assert b_dos["related_clips"] == []
    assert len(a_dos["related_clips"]) == 1

    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/intel/hot-ranks?source=ALL&limit=20")
        assert resp.status_code == 200
        assert _crowd(resp.json(), "600410.SH") == guest_crowd
    reset_db_singleton(None)


def test_ensure_arena_ready_runs_zero_hybrid_sql(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "no_hybrid.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    executed_sql: list[str] = []
    orig_scalar = db.fetch_scalar
    orig_dicts = db.fetchall_dicts

    def _spy_scalar(sql: str, params=None):
        executed_sql.append(sql)
        return orig_scalar(sql, params)

    def _spy_dicts(sql: str, params=None):
        executed_sql.append(sql)
        return orig_dicts(sql, params)

    with patch.object(db, "fetch_scalar", side_effect=_spy_scalar), patch.object(db, "fetchall_dicts", side_effect=_spy_dicts):
        _ensure_arena_ready(db)

    hybrid_hits = [s for s in executed_sql if classify_sql_layer(s) == "hybrid"]
    assert hybrid_hits == []


def test_eval_hotmoney_resonance_has_no_fake_proxy_without_lhb() -> None:
    td = "2026-11-27"
    bar = {
        "trade_date": td,
        "symbol": "000001.SZ",
        "name": "测试股",
        "open": 10.2,
        "high": 11.0,
        "low": 10.0,
        "close": 11.0,
        "prev_close": 10.0,
        "pct_chg": 10.0,
        "vol": 500000.0,
        "amount_yi": 12.0,
    }
    bundle = MarketHistoryBundle(
        dates=[td],
        date_to_idx={td: 0},
        bars_by_date={td: [bar]},
        bars_by_sym={"000001.SZ": {td: bar}},
        limits_by_date={td: {"000001.SZ": {"limit_type": "u", "is_break": False, "first_time": "09:40", "limit_times": 1}}},
        industry_map={"000001.SZ": "科技"},
        pulse_by_date={td: {"sentiment_temp": 65}},
        lhb_by_date={},
        hot_by_date={},
    )
    ctx = EvalContext(
        bundle=bundle,
        params={"min_net_yi": 0.2, "min_amount_yi": 2.5},
        trade_date=td,
        date_idx=0,
        day_bars=[bar],
        stage_key="ferment",
        temp=65,
        lims_today=bundle.limits_by_date[td],
        ind_zt_map={"科技": 2},
        max_meta_pct=70,
    )
    assert eval_hotmoney_resonance(ctx) == []


def test_online_intel_sync_never_calls_baseline_seed(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "no_mock.duckdb", DEFAULT_SCHEMA_PATH)
    cfg = Settings(meoz_api_key="dummy-test-key-123456")
    with (
        patch("app.domains.intel.sync_service.ensure_intel_baseline_if_empty") as mock_seed,
        patch("app.domains.intel.sync_service.MeoZIntelFetcher") as mock_fetcher_cls,
        patch("app.domains.intel.sync_service._latest_db_trade_date", return_value="2026-12-09"),
    ):
        inst = mock_fetcher_cls.return_value
        inst.fetch_hot_ranks.return_value = []
        inst.fetch_theme_reasons_and_news.return_value = []
        inst.fetch_lhb_bundle.return_value = ([], [])
        inst.fetch_anomaly_forecasts.return_value = []
        sync_intraday_intel(db, settings=cfg, force=True)
        sync_postmarket_intel(db, settings=cfg, trade_date="2026-12-09", force=True)
        assert mock_seed.call_count == 0


def test_cross_engine_consistency_uniformly_vetoes_danger_lasa_in_ebb(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "converge.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    sym = "600410.SH"
    td = date(2026, 11, 27)
    td_str = td.isoformat()

    # The daily seed has no execution snapshot. Require a real observation in the fixture
    # so this test reaches the independent anomaly and seat vetoes.
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
           SELECT trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
                  turnover_yi*1000000/NULLIF(close,0),turnover_yi FROM daily_quotes
           WHERE trade_date<=? AND symbol=?""",
        [td, sym],
    )

    # Make today ebb + DANGER anomaly + Lasa LHB
    db.execute(
        """
        INSERT OR REPLACE INTO market_emotion_daily
        (trade_date, zt_cnt, dt_cnt, broken_cnt, up_cnt, down_cnt, seal_rate, break_rate,
         promotion_rate, max_board, deep_retrace_cnt, market_amount_yi, emotion_score,
         emotion_stage, stage_label, sh_above_ma10, sh_above_ma20, cy_above_ma10, cy_above_ma20,
         index_regime, source_mode)
        VALUES (?, 18, 22, 16, 900, 4100, 52.0, 48.0, 10.0, 3, 18, 12000.0, 22, 'ebb', '退潮',
                FALSE, FALSE, FALSE, FALSE, 'BEAR', 'emoindic_daily')
        """,
        [td],
    )
    db.execute(
        """
        INSERT OR REPLACE INTO intel_anomaly_watch
        (trade_date, symbol, name, anomaly_type, dev_10d_pct, dev_30d_pct, room_to_trigger_pct, risk_level, forecast_note)
        VALUES (?, ?, '华胜天成', '10D异动', 88.5, 92.0, 4.0, 'DANGER', '逼近监管异动停牌线')
        """,
        [td, sym],
    )
    db.execute(
        """
        INSERT OR REPLACE INTO intel_lhb_summary
        (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note)
        VALUES (?, ?, '华胜天成', '涨幅偏离', 15.0, 10.0, 1.2, 2.0, -0.8, '拉萨接盘警示', '买榜拉萨扎堆')
        """,
        [td, sym],
    )

    verdict = evaluate_unified_stock(db, sym, base_score=90.0, trade_date=td_str)
    assert verdict.gate_passed is False
    assert verdict.final_grade == "AVOID"

    pool_res = analyze_pool_stock(db, sym, source_tag="测试")
    assert pool_res["ai_grade"] == "AVOID"

    scan_res = scan_volume_breakout(db, min_vol_mult=0.1, max_vol_mult=20.0, min_pct=-15.0, max_pct=25.0, min_amount_yi=0.1, bullish_only=False, limit=60)
    matched = [it for it in scan_res["items"] if it["symbol"] == sym]
    if matched:
        assert matched[0]["gatePassed"] is False
        assert matched[0]["unifiedGrade"] == "AVOID"

    gate = get_current_market_gate(db, trade_date=td_str)
    pick = _evaluate_candidate_quant(
        db,
        sym,
        {"catalyst_id": "c1", "title": "测试催化", "score": 85.0, "direction": "BULL"},
        style_mode="short_mainline",
        market_gate=gate,
        trade_date=td_str,
    )
    assert pick is not None
    assert pick["grade"] == "AVOID"
