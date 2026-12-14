"""Regression tests for R2: multi-day TP1/structural-stop backtest & V3 research pool lifecycle (PGC-S03)."""

from __future__ import annotations

import importlib.util
import uuid
from contextlib import redirect_stdout
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

import duckdb
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.membership.plans_service import ensure_default_membership_plans
from app.engines.strategy_arena.backtest import simulate_dual_track_metrics
from app.engines.strategy_arena.exit_simulator import (
    BURST_PULLBACK_PROFILE,
    TREND_CORE_PROFILE,
    get_exit_profile,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.models import MarketHistoryBundle
from app.engines.v3_buy_lifecycle import (
    compute_v3_defense_levels,
    evaluate_v3_pool_state,
    infer_default_entry_mode,
)
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

QUANT_API_ROOT = Path(__file__).resolve().parents[1]


def _make_bundle(
    dates: list[str],
    bars_by_sym: dict[str, dict[str, dict[str, Any]]],
    *,
    limits_by_date: dict[str, dict[str, dict[str, Any]]] | None = None,
    industry_map: dict[str, str] | None = None,
    pulse_by_date: dict[str, dict[str, Any]] | None = None,
) -> MarketHistoryBundle:
    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
    for sym, td_map in bars_by_sym.items():
        for td, bar in td_map.items():
            if td in bars_by_date:
                bars_by_date[td].append({"symbol": sym, **bar})
    default_pulse = {
        d: {"sentiment_temp": 68, "limit_up_cnt": 55, "limit_down_cnt": 2, "seal_rate": 80.0, "sh_pct": 0.4, "cy_pct": 0.6}
        for d in dates
    }
    if pulse_by_date:
        default_pulse.update(pulse_by_date)
    return MarketHistoryBundle(
        dates=dates,
        date_to_idx={d: i for i, d in enumerate(dates)},
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date or {},
        industry_map=industry_map or {},
        pulse_by_date=default_pulse,
        lhb_by_date={},
        hot_by_date={},
    )


def test_exit_simulator_close_confirm_tp1_sealed_limit_and_trail_exit() -> None:
    """Close-confirm structural stop refuses intraday fake-out; TP1 locks 50%; sealed ZT holds; MA/DD trails out."""
    dates = [f"2026-11-{d:02d}" for d in range(1, 16)]
    sym = "600410.SH"
    bars: dict[str, dict[str, Any]] = {}
    # History before entry (index 0..5) around 10.0 so MA5/MA10 ~ 10.0
    for d in dates[:6]:
        bars[d] = {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "pct_chg": 0.0, "vol": 1000.0}
    # Entry day = dates[5] ("2026-11-06"), buy_px = 10.00, struct_low = 9.65 -> struct_stop = 9.57, hard_stop = 9.25
    # T+1: intraday washout low=9.45 (< struct_stop 9.57, > hard_stop 9.25), closes 10.10 -> MUST NOT exit
    bars[dates[6]] = {"open": 9.95, "high": 10.15, "low": 9.45, "close": 10.10, "pct_chg": 1.0, "vol": 900.0}
    # T+2: hits TP1 (10.80) intraday at 10.90 -> locks 50%, raises floor to breakeven (10.03)
    bars[dates[7]] = {"open": 10.20, "high": 10.90, "low": 10.15, "close": 10.75, "pct_chg": 6.44, "vol": 1400.0}
    # T+3: sealed limit-up (+10.0%, close == high == 11.83) -> MUST skip trailing exit
    bars[dates[8]] = {"open": 11.20, "high": 11.83, "low": 11.10, "close": 11.83, "pct_chg": 10.05, "vol": 1600.0}
    # T+4: drops sharply below peak*(1-0.06)=11.12 -> triggers TRAIL_TP on remaining 50%
    bars[dates[9]] = {"open": 11.40, "high": 11.45, "low": 10.55, "close": 10.60, "pct_chg": -10.4, "vol": 1800.0}

    bundle = _make_bundle(
        dates,
        {sym: bars},
        limits_by_date={dates[8]: {sym: {"limit_type": "u", "is_break": False}}},
    )
    res = simulate_trade_exit_on_bundle(
        bundle,
        sym,
        dates[5],
        10.0,
        BURST_PULLBACK_PROFILE,
        struct_low=9.65,
    )
    assert res is not None
    assert res["tp1_hit"] is True
    assert res["exit_reason"] == "TRAIL_TP"
    assert res["exit_trade_date"] == dates[9]
    assert res["hold_days"] == 4
    assert res["escape_3d"] is True
    # 50% locked at 10.80 (+8%) + 50% exited at 10.60 (+6%) minus 0.30% RT cost => ~+6.7%
    assert 6.0 <= res["net_ret_pct"] <= 7.2


def test_exit_simulator_locked_limit_down_and_breakeven_floor() -> None:
    """Locked limit-down skips sell until unlocked; post-TP1 pullback to breakeven triggers BE_STOP."""
    dates = [f"2026-11-{d:02d}" for d in range(1, 10)]
    sym_ld = "000001.SZ"
    sym_be = "000002.SZ"

    bars_ld = {
        dates[0]: {"open": 10.0, "high": 10.2, "low": 9.9, "close": 10.0, "pct_chg": 0.0, "vol": 1000.0},
        # T+1 locked limit-down (o=h=l=c=9.00, pct=-10.0) -> cannot sell
        dates[1]: {"open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "pct_chg": -10.0, "vol": 100.0},
        # T+2 opens at 8.50 -> sells at open via HARD_STOP
        dates[2]: {"open": 8.5, "high": 8.7, "low": 8.4, "close": 8.6, "pct_chg": -4.44, "vol": 1500.0},
    }
    bars_be = {
        dates[0]: {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "pct_chg": 0.0, "vol": 1000.0},
        # T+1 hits TP1 (+10% for TREND_CORE_PROFILE = 11.00)
        dates[1]: {"open": 10.3, "high": 11.15, "low": 10.2, "close": 10.95, "pct_chg": 9.5, "vol": 1500.0},
        # T+2 falls intraday below breakeven +0.3% (10.03) -> exits at BE_STOP
        dates[2]: {"open": 10.5, "high": 10.6, "low": 9.90, "close": 10.10, "pct_chg": -7.76, "vol": 1400.0},
    }
    bundle = _make_bundle(dates, {sym_ld: bars_ld, sym_be: bars_be})

    r_ld = simulate_trade_exit_on_bundle(bundle, sym_ld, dates[0], 10.0, BURST_PULLBACK_PROFILE)
    assert r_ld is not None
    assert r_ld["exit_reason"] == "HARD_STOP"
    assert r_ld["exit_trade_date"] == dates[2]
    assert r_ld["hold_days"] == 2
    assert r_ld["net_ret_pct"] < -14.0

    r_be = simulate_trade_exit_on_bundle(bundle, sym_be, dates[0], 10.0, TREND_CORE_PROFILE)
    assert r_be is not None
    assert r_be["tp1_hit"] is True
    assert r_be["exit_reason"] == "BE_STOP"
    assert r_be["hold_days"] == 2
    # 50% at +10% + 50% at +0.3% minus cost => positive ~+4.8%
    assert r_be["net_ret_pct"] > 4.0


def test_simulate_dual_track_metrics_routes_split_trail_with_industry_cap_and_keeps_t1_for_first_board() -> None:
    """Trend/pullback strategies use split_trail + max-1-per-industry cap; first_board keeps t1_close."""
    assert get_exit_profile("first_board_pullback").mode == "split_trail"
    assert get_exit_profile("mainline_leader_dip").mode == "split_trail"
    assert get_exit_profile("vol_breakout").mode == "split_trail"
    assert get_exit_profile("first_board").mode == "t1_close"

    dates = [f"2026-11-{d:02d}" for d in range(1, 10)]
    bars_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    # Two picks in SAME industry ("半导体") on dates[0], one wins big, one loses hard; third in "通信" wins
    for sym, path in (
        ("688001.SH", [10.0, 10.4, 11.0, 11.2, 10.3]),
        ("688002.SH", [10.0, 9.1, 8.9, 8.8, 8.7]),
        ("000063.SZ", [20.0, 20.6, 22.0, 22.2, 20.4]),
    ):
        bars_by_sym[sym] = {}
        for idx, px in enumerate(path):
            bars_by_sym[sym][dates[idx]] = {
                "open": px,
                "high": round(px * 1.01, 2),
                "low": round(px * 0.99, 2),
                "close": px,
                "pct_chg": 0.0 if idx == 0 else round((px / path[idx - 1] - 1.0) * 100.0, 2),
                "vol": 1000.0,
            }

    bundle = _make_bundle(
        dates[:5],
        bars_by_sym,
        industry_map={"688001.SH": "半导体", "688002.SH": "半导体", "000063.SZ": "通信"},
    )
    picks = [
        {"trade_date": dates[0], "symbol": "688001.SH", "industry": "半导体", "rank_idx": 1, "score": 90, "grade": "S", "entry_close": 10.0, "next_open_pct": 4.0, "next_high_pct": 5.0, "next_close_pct": 4.0, "emotion_stage": "ferment", "is_big_noodle": False},
        {"trade_date": dates[0], "symbol": "688002.SH", "industry": "半导体", "rank_idx": 2, "score": 85, "grade": "S", "entry_close": 10.0, "next_open_pct": -9.0, "next_high_pct": -8.0, "next_close_pct": -9.0, "emotion_stage": "ferment", "is_big_noodle": True},
        {"trade_date": dates[0], "symbol": "000063.SZ", "industry": "通信", "rank_idx": 3, "score": 82, "grade": "A", "entry_close": 20.0, "next_open_pct": 3.0, "next_high_pct": 4.0, "next_close_pct": 3.0, "emotion_stage": "ferment", "is_big_noodle": False},
        # Include a later date pick so timeline spans multiple days for MTM settlement
        {"trade_date": dates[3], "symbol": "000063.SZ", "industry": "通信", "rank_idx": 1, "score": 80, "grade": "A", "entry_close": 22.2, "next_open_pct": -2.0, "next_high_pct": -1.0, "next_close_pct": -8.1, "emotion_stage": "ferment", "is_big_noodle": True},
    ]

    m_split = simulate_dual_track_metrics(bundle, picks, max_daily_picks=3, strategy_id="first_board_pullback")
    assert m_split["exit_mode"] == "split_trail"
    assert m_split["exit_mode_label"] == "分批止盈+5日结构防守"
    assert m_split["avg_hold_days"] > 1.0
    assert m_split["tp1_hit_rate"] > 0.0
    # Disciplined portfolio skipped 688002.SH (same industry as 688001.SH) so avoids its -9% hit
    assert m_split["portfolio_return_pct"] > m_split["unconstrained_return_pct"]

    m_t1 = simulate_dual_track_metrics(bundle, picks, max_daily_picks=3, strategy_id="first_board")
    assert m_t1["exit_mode"] == "t1_close"
    assert m_t1["exit_mode_label"] == "次日收盘兑现"
    assert m_t1["avg_hold_days"] == 1.0


def test_v3_buy_lifecycle_triple_gate_modes_eliminations_and_t0_guard() -> None:
    """Verify V3 triple gate, all 3 buy modes, 4 eliminations, holding exits, T+0 guard & pure-Chinese copy."""
    assert infer_default_entry_mode(source_tag="竞价分歧弱转强") == "AUC_CONFIRM"
    assert infer_default_entry_mode(source_tag="首板回踩", has_today_zt=True) == "BREAKOUT_RETEST"
    assert infer_default_entry_mode(source_tag="温和放量") == "RIGHT_DIP"

    # 1. Triple gate failure blocks trigger
    blocked = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="RIGHT_DIP",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.0, "high": 10.4, "low": 9.95, "close": 10.35, "pct_chg": 3.5},
        ma5=10.1,
        ma10=10.0,
        ma20=9.8,
        vol_mult=1.1,
        market_above_ma10=False,
        theme_above_ma10=True,
        theme_mf_net_yi=5.2,
    )
    assert blocked["lifecycle_stage"] == "WATCHING"
    assert blocked["v3_gate"]["passed"] is False
    assert "V3" not in blocked["action_hint"]

    # 2. All three buy-point modes trigger when triple gate passes
    t_dip = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="RIGHT_DIP",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=2,
        bar={"open": 10.05, "high": 10.40, "low": 10.00, "close": 10.35, "pct_chg": 3.5},
        ma5=10.2,
        ma10=10.0,
        ma20=9.7,
        vol_mult=1.05,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=3.8,
    )
    assert t_dip["lifecycle_stage"] == "TRIGGERED"
    assert t_dip["v3_gate"]["passed"] is True

    t_retest = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="BREAKOUT_RETEST",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.10, "high": 10.65, "low": 10.05, "close": 10.60, "pct_chg": 5.2},
        prev_bar={"open": 10.45, "close": 10.08},
        ma5=10.20,
        ma10=10.00,
        ma20=9.50,
        vol_mult=1.45,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=6.1,
    )
    assert t_retest["lifecycle_stage"] == "TRIGGERED"

    t_auc = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="AUC_CONFIRM",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.25, "high": 10.40, "low": 10.15, "close": 10.30, "pct_chg": 2.5},
        ma5=10.1,
        ma10=10.0,
        ma20=9.6,
        vol_mult=1.3,
        auc_pct=2.2,
        auc_vol_ratio=1.6,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=2.0,
    )
    assert t_auc["lifecycle_stage"] == "TRIGGERED"
    assert "V3" not in t_auc["action_hint"]

    # 3. Four elimination rules
    e_break = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=1,
        bar={"open": 9.8, "high": 9.9, "low": 9.1, "close": 9.2, "pct_chg": -6.0},
        ma5=9.9, ma10=10.0, ma20=9.8, vol_mult=1.2, struct_low=9.6,
    )
    assert e_break["lifecycle_stage"] == "ELIMINATED"

    e_climax = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=1,
        bar={"open": 10.6, "high": 10.7, "low": 9.8, "close": 9.85, "pct_chg": -4.5},
        ma5=10.0, ma10=9.9, ma20=9.5, vol_mult=3.1,
    )
    assert e_climax["lifecycle_stage"] == "ELIMINATED"

    e_runaway = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=2,
        bar={"open": 11.5, "high": 12.1, "low": 11.4, "close": 12.0, "pct_chg": 5.0},
        ma5=11.0, ma10=10.5, ma20=9.8, vol_mult=1.2,
    )
    assert e_runaway["lifecycle_stage"] == "ELIMINATED"

    e_timeout = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="BREAKOUT_RETEST", entry_ref_price=10.0, entry_price=None, watch_days=5,
        bar={"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "pct_chg": 0.0},
        ma5=10.0, ma10=9.9, ma20=9.6, vol_mult=1.0,
    )
    assert e_timeout["lifecycle_stage"] == "ELIMINATED"

    # 4. Holding defense: T+0 guard blocks same-day stop-out; T+1 executes hard/struct/BE/trail stops
    hold_t0 = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=10.0, watch_days=1,
        bar={"open": 9.5, "high": 10.2, "low": 9.0, "close": 10.0, "pct_chg": 0.0},
        ma5=10.0, ma10=9.9, ma20=9.6, struct_low=9.6, can_exit_today=False,
    )
    assert hold_t0["lifecycle_stage"] == "HOLDING"

    hold_hard = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=10.0, watch_days=2,
        bar={"open": 9.5, "high": 9.6, "low": 9.10, "close": 9.20, "pct_chg": -8.0},
        ma5=9.8, ma10=9.7, ma20=9.5, struct_low=9.6, can_exit_today=True,
    )
    assert hold_hard["lifecycle_stage"] == "EXITED"
    assert "硬止损" in hold_hard["exit_reason"]

    hold_be = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="BREAKOUT_RETEST", entry_ref_price=10.0, entry_price=10.0, watch_days=3,
        bar={"open": 10.5, "high": 10.6, "low": 9.98, "close": 10.10, "pct_chg": -4.0},
        ma5=10.4, ma10=10.1, ma20=9.6, high_since_entry=10.95, struct_low=9.6, can_exit_today=True,
    )
    assert hold_be["lifecycle_stage"] == "EXITED"
    assert hold_be["tp1_hit"] is True
    assert "保本" in hold_be["exit_reason"]

    defense = compute_v3_defense_levels(
        entry_price=10.0, struct_low=9.6, entry_mode="BREAKOUT_RETEST", high_since_entry=11.0, ma5=10.6, ma10=10.2
    )
    assert defense["tp1_hit"] is True
    assert defense["trailing_stop"] >= 10.03


def test_alembic_0010_and_duckdb_legacy_migration_idempotency(monkeypatch, tmp_path) -> None:
    """Verify Alembic 0010 revision length <= 32, offline upgrade/downgrade SQL & legacy DuckDB upgrade."""
    mig_path = QUANT_API_ROOT / "migrations" / "versions" / "0010_research_pool_lifecycle.py"
    spec = importlib.util.spec_from_file_location("m0010", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0010_research_pool_lifecycle"
    assert len(mod.revision) <= 32
    assert mod.down_revision == "0009_ai_usage_metering"

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()
    for col in (
        "lifecycle_stage",
        "entry_mode",
        "entry_price",
        "entry_date",
        "tp1_price",
        "trailing_stop",
        "watch_days",
        "exit_reason",
        "stage_updated_at",
    ):
        assert f"ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS {col}" in up_sql

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0010_research_pool_lifecycle:0009_ai_usage_metering", sql=True)
    down_sql = buf_down.getvalue()
    assert "ALTER TABLE user_research_pool DROP COLUMN IF EXISTS lifecycle_stage" in down_sql
    assert "ALTER TABLE user_research_pool DROP COLUMN IF EXISTS trailing_stop" in down_sql

    # Legacy pre-0010 DuckDB database upgrades idempotently
    legacy_path = tmp_path / "legacy_pre0010.duckdb"
    raw = duckdb.connect(str(legacy_path))
    raw.execute(
        """
        CREATE TABLE user_research_pool (
            pool_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            symbol VARCHAR(16) NOT NULL,
            name VARCHAR(64) NOT NULL,
            source_tag VARCHAR(32) NOT NULL,
            ai_grade VARCHAR(8) NOT NULL,
            pattern_label VARCHAR(64) NOT NULL,
            ai_summary_json TEXT NOT NULL,
            strike_low DOUBLE PRECISION NOT NULL,
            strike_high DOUBLE PRECISION NOT NULL,
            stop_price DOUBLE PRECISION NOT NULL,
            target_price DOUBLE PRECISION NOT NULL,
            rr_ratio DOUBLE PRECISION NOT NULL,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO user_research_pool
        (pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label, ai_summary_json,
         strike_low, strike_high, stop_price, target_price, rr_ratio)
        VALUES ('p_old', 'u1', '600410.SH', '华胜天成', '手动', 'A', '趋势', '{}', 9.5, 10.0, 9.0, 12.0, 2.0);
        """
    )
    raw.close()

    migrated = DuckDBClient(legacy_path, DEFAULT_SCHEMA_PATH)
    migrated.init_schema()
    row = migrated.fetchone_dict(
        "SELECT lifecycle_stage, entry_mode, tp1_price, trailing_stop, watch_days, exit_reason FROM user_research_pool WHERE pool_id = 'p_old'"
    )
    assert row == {
        "lifecycle_stage": "WATCHING",
        "entry_mode": "RIGHT_DIP",
        "tp1_price": 0.0,
        "trailing_stop": 0.0,
        "watch_days": 0,
        "exit_reason": "",
    }
    migrated.close()


@pytest.fixture()
def r2_client_and_db(tmp_path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "r2_lifecycle.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    ensure_default_membership_plans(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)
    reset_redis_runtime(None)
    db.close()


def _create_user_headers(db: DuckDBClient, username: str) -> tuple[str, dict[str, str]]:
    uid = f"usr-{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO users (
            user_id, username, display_name, password_hash, role,
            status, token_version, must_change_password, created_at
        ) VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE, ?)
        """,
        [uid, username, username, hash_password("Password123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    token = create_access_token(
        AuthUser(user_id=uid, username=username, display_name=username, role="trader"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return uid, {"Authorization": f"Bearer {token}"}


def test_research_pool_transition_api_idor_defense_alert_and_reanalyze_preservation(r2_client_and_db) -> None:
    """Verify full API lifecycle transitions, cross-user IDOR 404, STOP_LOSS auto-mount & HOLDING preservation."""
    client, db = r2_client_and_db
    uid_a, headers_a = _create_user_headers(db, "r2_trader_a")
    _, headers_b = _create_user_headers(db, "r2_trader_b")

    # Pick a real symbol from seeded database
    sym = str(db.fetch_scalar("SELECT symbol FROM daily_quotes LIMIT 1") or "600410.SH")

    add_r = client.post(
        "/api/v1/research-pool/add",
        headers=headers_a,
        json={"symbols": [sym], "source_tag": "首板回踩"},
    )
    assert add_r.status_code == 200, add_r.text
    pool = add_r.json()
    assert len(pool) == 1
    item = pool[0]
    pool_id = item["pool_id"]
    assert item["lifecycle_stage"] == "WATCHING"
    assert item["lifecycle_label"] == "观察等买点"
    assert item["tp1_price"] > 0
    assert item["trailing_stop"] > 0

    # Cross-user IDOR attempt MUST return 404
    idor_r = client.post(
        f"/api/v1/research-pool/{pool_id}/transition",
        headers=headers_b,
        json={"action": "CONFIRM_ENTRY", "entry_price": 12.5},
    )
    assert idor_r.status_code == 404

    # Confirm entry + auto-mount STOP_LOSS defense alert
    entry_px = round(float(item["ai_summary"]["price"]) or 12.0, 2)
    confirm_r = client.post(
        f"/api/v1/research-pool/{pool_id}/transition",
        headers=headers_a,
        json={
            "action": "CONFIRM_ENTRY",
            "entry_price": entry_px,
            "entry_mode": "BREAKOUT_RETEST",
            "mount_defense_alert": True,
        },
    )
    assert confirm_r.status_code == 200, confirm_r.text
    confirmed = confirm_r.json()[0]
    assert confirmed["lifecycle_stage"] == "HOLDING"
    assert confirmed["lifecycle_label"] == "持仓防守中"
    assert confirmed["entry_mode"] == "BREAKOUT_RETEST"
    assert confirmed["entry_price"] == entry_px
    assert confirmed["entry_date"] is not None
    assert confirmed["alerts_mounted"] is True

    # Verify auto-mounted monitor rule uses pure-Chinese copy (no "V3")
    rules = db.fetchall_dicts(
        "SELECT rule_type, threshold, note FROM monitor_rules WHERE user_id = ? AND UPPER(symbol) = ?",
        [uid_a, sym.upper()],
    )
    assert any(r["rule_type"] == "STOP_LOSS" for r in rules)
    for r in rules:
        assert "V3" not in str(r["note"] or "")

    # Reanalyze must preserve HOLDING and entry_price (T+0 guard prevents false stop-out)
    re_r = client.post("/api/v1/research-pool/reanalyze", headers=headers_a)
    assert re_r.status_code == 200, re_r.text
    re_item = re_r.json()[0]
    assert re_item["lifecycle_stage"] == "HOLDING"
    assert re_item["entry_price"] == entry_px

    # MARK_EXITED -> EXITED
    exit_r = client.post(
        f"/api/v1/research-pool/{pool_id}/transition",
        headers=headers_a,
        json={"action": "MARK_EXITED", "exit_reason": "触达第一目标落袋"},
    )
    assert exit_r.status_code == 200
    assert exit_r.json()[0]["lifecycle_stage"] == "EXITED"
    assert exit_r.json()[0]["exit_reason"] == "触达第一目标落袋"

    # RESET_WATCH -> WATCHING & clears entry_price
    reset_r = client.post(
        f"/api/v1/research-pool/{pool_id}/transition",
        headers=headers_a,
        json={"action": "RESET_WATCH"},
    )
    assert reset_r.status_code == 200
    reset_item = reset_r.json()[0]
    assert reset_item["lifecycle_stage"] == "WATCHING"
    assert reset_item["entry_price"] is None
    assert reset_item["watch_days"] == 0
    assert reset_item["ai_summary"]["watch_started_on"]
    assert not reset_item["ai_summary"].get("tp1_hit")
    assert reset_item["alerts_mounted"] is True

    # ELIMINATE -> ELIMINATED
    elim_r = client.post(
        f"/api/v1/research-pool/{pool_id}/transition",
        headers=headers_a,
        json={"action": "ELIMINATE"},
    )
    assert elim_r.status_code == 200
    assert elim_r.json()[0]["lifecycle_stage"] == "ELIMINATED"
