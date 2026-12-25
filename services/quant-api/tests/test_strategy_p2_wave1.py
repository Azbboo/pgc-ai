"""Focused unit tests for PGC-AI Strategy Phase 2 Wave 1 (Modules 1-5)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.barrage import strategy_signals as barrage_sig
from app.domains.cross_market.subtheme_pulse import classify
from app.domains.market import sessions
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.lhb_loader import local_lhb
from app.domains.screener import dual_engine_hydrator as dual_mod
from app.domains.screener import snapshot_service as snap_mod
from app.domains.screener import theme_hydrator as theme_mod
from app.domains.strategy.bundle_loader import load_adr007_bundle_extras, load_industry_revisions
from app.domains.strategy.intraday_projection import (
    EARLY_PACE_FLOOR,
    ashare_volume_pace_fraction,
    passes_early_raw_amount_floor,
    project_intraday_bars,
)
from app.domains.strategy.intraday_timeline_query import _flash
from app.domains.strategy.seat_profiles import is_dominant_fake_inst, load_seat_profiles
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.engines.strategy_arena import STRATEGY_BY_ID, MarketHistoryBundle
from app.engines.strategy_arena.registry import evaluate_strategy_on_date
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_matches, session_matches_or_unlabelled


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    client.close()


# ---------------------------------------------------------------------------
# Module 1: Concept mapping + 5d causal fallback + pre-history industry fallback
# ---------------------------------------------------------------------------


def test_session_matches_or_unlabelled_and_theme_guards(db, monkeypatch, caplog):
    td = "2026-12-22"
    assert session_matches_or_unlabelled({"theme_symbol": "T1"}, td) is True
    assert session_matches_or_unlabelled({"tradedate": "  ", "date": None}, td) is True
    assert session_matches_or_unlabelled({"tradedate": "20261222"}, td) is True
    assert session_matches_or_unlabelled({"tradedate": "20261221"}, td) is False
    assert session_matches_or_unlabelled({"trade_date": "bad-date"}, td) is False
    assert session_matches({"theme_symbol": "T1"}, td) is False

    # Existing rows must NOT be overwritten when upstream returns < 50 themes
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 22, 16, 0, tzinfo=sessions.CN))
    db.execute("INSERT INTO theme_kpl_members VALUES ('2026-12-22', 'KEEP', '600001.SH', '保留', 'jx')")
    adapter = Mock()
    adapter.fetch_thememembers_jx.return_value = [{"theme_symbol": "NEW1", "symbols": ["600002.SH"]}]
    assert theme_mod.hydrate_theme_kpl_members(db, adapter, td) == 1
    assert db.fetch_scalar("SELECT theme_code FROM theme_kpl_members WHERE trade_date=?", [td]) == "KEEP"

    # Empty day with < 50 unlabelled rows refuses to write and logs warning
    db.execute("DELETE FROM theme_kpl_members")
    with caplog.at_level("WARNING"):
        assert theme_mod.hydrate_theme_kpl_members(db, adapter, td) == 0
    assert "Skipped theme_kpl_members write" in caplog.text

    # >= 50 unlabelled rows writes cleanly
    adapter.fetch_thememembers_jx.return_value = [
        {"theme_symbol": f"TH{i:03d}", "symbols": [f"{600000 + i:06d}.SH"]} for i in range(50)
    ]
    assert theme_mod.hydrate_theme_kpl_members(db, adapter, td) == 50

    # MeoZAdapter fetch_theme_lib_detail_kp sends theme_id for both theme_id and theme_code
    cfg = Settings(_env_file=None)
    ad = MeoZAdapter(cfg)
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(ad, "query", lambda op, **kw: (calls.append((op, kw["params"])), [])[1])
    ad.fetch_theme_lib_detail_kp(trade_date=td, theme_id="801001")
    ad.fetch_theme_lib_detail_kp(trade_date=td, theme_code="801002")
    ad.close()
    assert calls == [
        ("theme_lib_detail_kp", {"tradedate": "20261222", "theme_id": "801001"}),
        ("theme_lib_detail_kp", {"tradedate": "20261222", "theme_id": "801002"}),
    ]


def test_dual_engine_has_map_checks_concept_level(db, monkeypatch):
    td = "2026-12-22"
    db.execute(
        "INSERT INTO sector_member_map VALUES (?, 'INDUSTRY', 'IND:软件', '软件', 'SUPER_AI', '600001.SH', 'directory')",
        [td],
    )
    called = []
    monkeypatch.setattr(dual_mod, "hydrate_sector_member_map", lambda *a, **k: (called.append(True), 10)[1])
    monkeypatch.setattr(dual_mod, "hydrate_stock_fundamental_risk", lambda *a, **k: 0)
    monkeypatch.setattr(dual_mod, "refresh_sector_universe", lambda *a, **k: 0)
    db.execute("INSERT INTO stock_fundamental_risk (as_of_date, symbol, roe_pct) VALUES (?, '600001.SH', 10.0)", [td])
    dual_mod.hydrate_dual_engine_wide_tables(db, None, [td], latest_td=td)
    assert called == [True]


def test_bundle_loader_concept_5d_causal_fallback_and_no_lookahead(db):
    # T-6 (too old), T-3 (valid), T (INDUSTRY only), T+1 (future CONCEPT must never leak)
    db.executemany(
        "INSERT INTO sector_member_map VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("2026-12-09", "CONCEPT", "OLD", "过期概念", "", "600001.SH", "jx"),
            ("2026-12-16", "CONCEPT", "AI", "人工智能", "", "600001.SH", "jx"),
            ("2026-12-21", "INDUSTRY", "IND:软件", "软件", "", "600001.SH", "directory"),
            ("2026-12-22", "CONCEPT", "FUT", "未来概念", "", "600001.SH", "jx"),
        ],
    )
    extras = load_adr007_bundle_extras(
        db, "2026-12-18", "2026-12-21", trade_dates=["2026-12-18", "2026-12-21"]
    )
    rows_21 = extras["symbol_sectors_by_date"]["2026-12-21"]["600001.SH"]
    assert {(r["level"], r["sector_code"]) for r in rows_21} == {("INDUSTRY", "IND:软件"), ("CONCEPT", "AI")}

    # Before 2026-12-16, 2026-12-15 is 4 sessions after 2026-12-09 (within 5), while 2026-12-18 is >5 after 12-09
    db.execute("DELETE FROM sector_member_map WHERE trade_date IN ('2026-12-16', '2026-12-22')")
    extras2 = load_adr007_bundle_extras(db, "2026-12-18", "2026-12-21", trade_dates=["2026-12-18", "2026-12-21"])
    rows_stale = extras2["symbol_sectors_by_date"]["2026-12-21"]["600001.SH"]
    assert {(r["level"], r["sector_code"]) for r in rows_stale} == {("INDUSTRY", "IND:软件")}


def test_load_industry_revisions_pre_history_fallback_and_revision_integrity(db):
    db.executemany(
        "INSERT INTO stock_directory(symbol, code, name, industry, updated_at) VALUES (?, ?, '样本', ?, ?)",
        [
            ("600001.SH", "600001", "食品", "2026-12-20 06:00:00"),
            ("600002.SH", "600002", "银行", "2026-12-13 06:00:00"),
            ("600003.SH", "600003", "医药", "2026-12-13 06:00:00"),
            ("600004.SH", "600004", "新股半导体", "2026-12-20 06:00:00"),
            ("600005.SH", "600005", "未来补录行业", "2026-12-20 06:00:00"),
        ],
    )
    # Bulk baseline on 2026-12-13 + isolated early row + later revision + newly listed stock + blank earliest obs
    db.executemany(
        "INSERT INTO stock_industry_history VALUES (?, ?, ?)",
        [
            ("600003.SH", "2026-12-03 06:00:00", "医药"),
            ("600001.SH", "2026-12-13 06:00:00", "白酒"),
            ("600002.SH", "2026-12-13 06:00:00", "银行"),
            ("600005.SH", "2026-12-13 06:00:00", ""),
            ("600001.SH", "2026-12-20 06:00:00", "食品"),
            ("600004.SH", "2026-12-20 06:00:00", "新股半导体"),
        ],
    )
    revs = load_industry_revisions(db, "2026-11-01", "2026-12-24")
    # Pre-baseline date gets earliest industry (never leaking 12-20 reclassification or future fill)
    assert revs.at("2026-12-10")["600001.SH"] == "白酒"
    assert revs.at("2026-12-10")["600002.SH"] == "银行"
    assert revs.at("2026-12-10")["600003.SH"] == "医药"
    assert "600004.SH" not in revs.at("2026-12-10")
    assert "600005.SH" not in revs.at("2026-12-10")
    # Recorded revisions >= 2026-12-13 stay exact
    assert revs.at("2026-12-15")["600001.SH"] == "白酒"
    assert "600004.SH" not in revs.at("2026-12-15")
    assert revs.at("2026-12-20")["600001.SH"] == "食品"
    assert revs.at("2026-12-20")["600004.SH"] == "新股半导体"


def test_market_candidates_per_level_5d_causal_fallback(db):
    td = "2026-12-21"
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH', '测试股', 10, 10.6, 9.9, 10.5, 10, 5.0, 1000, 3.0, 1)",
        [td],
    )
    db.execute(
        """INSERT INTO sector_universe_daily
           (trade_date,parent_sector_id, level, sector_code, sector_name, lifecycle_stage, resonance_score)
           VALUES (?, 'lag1-v1:', 'CONCEPT', 'AI', '人工智能', 'FERMENTING', 88.0)""",
        [td],
    )
    db.executemany(
        "INSERT INTO sector_member_map VALUES (?, ?, ?, ?, '', '600001.SH', 'jx')",
        [
            ("2026-12-17", "CONCEPT", "AI", "人工智能"),
            (td, "INDUSTRY", "IND:软件", "软件"),
            ("2026-12-22", "CONCEPT", "FUT", "未来题材"),
        ],
    )
    cands = build_market_candidates(db, td, [], cutoff_cn=datetime(2026, 12, 21, 16, 0, tzinfo=sessions.CN))
    assert len(cands) == 1
    c = cands[0]
    assert c["industry"] == "软件"
    assert c["concepts"] == ["人工智能"]
    assert "未来题材" not in c["concepts"]


# ---------------------------------------------------------------------------
# Module 2: 17:20 limit_pool settlement + first_board@v2.2
# ---------------------------------------------------------------------------


def test_snapshot_service_1505_vs_1720_settlement_and_empty_guard(db, monkeypatch):
    td = "2026-12-22"
    cfg = Settings(_env_file=None, meoz_api_key="test-key-123456")
    rt = snap_mod.get_redis_runtime(cfg)
    rt.delete_key(f"pgc:screener:last_sync:{td}")
    snap_mod._last_today_sync_meta.clear()

    # 15:05 CST: closed final, NOT settled final
    monkeypatch.setattr(snap_mod, "_cst_now", lambda: datetime(2026, 12, 22, 15, 5, tzinfo=UTC))
    assert snap_mod._should_refresh_latest_td(td, set(), cfg) == (True, True)
    assert snap_mod._should_settle_limit_pool(td, {td}, cfg) == (False, False)

    # Seed residual limit_pool row from 15:05
    db.execute(
        "INSERT INTO limit_pool_history VALUES (?, '300674.SZ', '宇信科技', 'u', FALSE, 1, 0.05, '10:00', 0, 20.0, 20.0, 5.0)",
        [td],
    )
    rt.set_json(f"pgc:screener:last_sync:{td}", {"trade_date": td, "ts": 1.0, "is_closed_final": True, "is_settled_final": False})

    # 17:20 CST: settlement is due
    monkeypatch.setattr(snap_mod, "_cst_now", lambda: datetime(2026, 12, 22, 17, 20, tzinfo=UTC))
    assert snap_mod._should_settle_limit_pool(td, {td}, cfg) == (True, True)

    # Empty upstream response must NOT wipe existing limit_pool_history
    empty_ad = Mock()
    empty_ad.query.return_value = []
    monkeypatch.setattr(snap_mod, "get_meoz_adapter", lambda _cfg: empty_ad)
    res_empty = snap_mod.refresh_limit_pool_dates(db, [td], settings=cfg)
    assert res_empty["refreshed_dates"] == [] and res_empty["skipped_dates"] == [td]
    assert db.fetch_scalar("SELECT fd_amount_yi FROM limit_pool_history WHERE symbol='300674.SZ'") == 0.05

    # Valid official response atomically overwrites fd_amount_yi
    ok_ad = Mock()
    ok_ad.query.return_value = [
        {
            "tradedate": "20261222", "symbol": "300674.SZ", "name": "宇信科技", "type": "u",
            "is_break": False, "limit_times": 1, "fd_amount": 1.2e8, "first_time": "100000",
            "open_times": 0, "close": 20.0, "pct_chg": 20.0, "amount": 5.0e8,
        }
    ]
    monkeypatch.setattr(snap_mod, "get_meoz_adapter", lambda _cfg: ok_ad)
    res_ok = snap_mod.refresh_limit_pool_dates(db, [td], settings=cfg)
    assert res_ok["refreshed_dates"] == [td] and res_ok["rows_written"] == 1
    assert db.fetch_scalar("SELECT fd_amount_yi FROM limit_pool_history WHERE symbol='300674.SZ'") == 1.2
    rt.delete_key(f"pgc:screener:last_sync:{td}")


def _fb_bundle(td: str, items: list[tuple[str, str, float, float, float]]) -> MarketHistoryBundle:
    dates = [f"2026-12-{d:02d}" for d in range(1, 15)] + [td]
    bars_by_date = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict]] = {}
    limits_by_date: dict[str, dict[str, dict]] = {d: {} for d in dates}
    ind_map = {}
    for sym, name, fd_yi, amt_yi, open_pct in items:
        ind_map[sym] = "软件"
        for d in dates[:-1]:
            b = {"trade_date": d, "symbol": sym, "name": name, "open": 10.0, "high": 10.2, "low": 9.8,
                 "close": 10.0, "prev_close": 10.0, "pct_chg": 0.0, "vol": 1000.0, "amount_yi": 4.0}
            bars_by_date[d].append(b)
            bars_by_sym.setdefault(sym, {})[d] = b
        is_20 = sym.startswith(("300", "688"))
        close_p = 12.0 if is_20 else 11.0
        open_p = round(10.0 * (1.0 + open_pct / 100.0), 3)
        bt = {"trade_date": td, "symbol": sym, "name": name, "open": open_p, "high": close_p, "low": open_p - 0.1,
              "close": close_p, "prev_close": 10.0, "pct_chg": 20.0 if is_20 else 10.0, "vol": 2000.0, "amount_yi": amt_yi}
        bars_by_date[td].append(bt)
        bars_by_sym[sym][td] = bt
        limits_by_date[td][sym] = {
            "symbol": sym, "name": name, "limit_type": "u", "is_break": False, "limit_times": 1,
            "fd_amount_yi": fd_yi, "first_time": "10:15", "open_times": 1,
            "close": close_p, "pct_chg": bt["pct_chg"], "amount_yi": amt_yi,
        }
    return MarketHistoryBundle(
        dates=dates, date_to_idx={d: i for i, d in enumerate(dates)},
        bars_by_date=bars_by_date, bars_by_sym=bars_by_sym, limits_by_date=limits_by_date,
        industry_map=ind_map,
        pulse_by_date={d: {"sentiment_temp": 60.0, "limit_up_cnt": 50, "limit_down_cnt": 1, "seal_rate": 85.0} for d in dates},
        lhb_by_date={}, hot_by_date={},
    )


def test_first_board_v22_normal_residual_and_20cm_scaling():
    td = "2026-12-21"
    params = STRATEGY_BY_ID["first_board"]["default_params"]
    assert params["min_fd_ratio"] == 0.08

    # 1. Normal mode: 10% passes, 5% rejected; 20cm +6.52% passes while 10cm +6.52% rejected
    b_norm = _fb_bundle(td, [
        ("300674.SZ", "宇信科技", 0.50, 5.0, 6.52),   # 20cm, fd=10%, open +6.52% <= 9.75% -> PASS
        ("600001.SH", "主板高开", 0.50, 5.0, 6.52),   # 10cm, fd=10%, open +6.52% > 6.5% -> REJECT
        ("600002.SH", "薄封样本", 0.25, 5.0, 2.00),   # 10cm, fd=5% < 8% -> REJECT
    ])
    picks_norm = evaluate_strategy_on_date(b_norm, "first_board", params, td)
    assert [p["symbol"] for p in picks_norm] == ["300674.SZ"]
    assert picks_norm[0]["factors"]["seal_mode"] == "ratio"

    # 2. Residual mode (median < 3%): top 40% passes, bottom rejected, fd<=0 never passes
    b_res = _fb_bundle(td, [
        ("300674.SZ", "宇信科技", 0.12, 5.0, 6.52),   # 2.4% (rank 1/5 -> 0.90) -> PASS
        ("600010.SH", "强势次高", 0.08, 5.0, 2.00),   # 1.6% (rank 2/5 -> 0.70) -> PASS
        ("600011.SH", "中位样本", 0.05, 5.0, 2.00),   # 1.0% (rank 3/5 -> 0.50) -> REJECT
        ("600012.SH", "偏低样本", 0.03, 5.0, 2.00),   # 0.6% -> REJECT
        ("600013.SH", "垫底样本", 0.01, 5.0, 2.00),   # 0.2% -> REJECT
        ("600014.SH", "零封单股", 0.00, 5.0, 2.00),   # fd=0 -> NEVER PASS
    ])
    picks_res = evaluate_strategy_on_date(b_res, "first_board", params, td)
    assert {p["symbol"] for p in picks_res} == {"300674.SZ", "600010.SH"}
    assert all(p["factors"]["seal_mode"] == "residual_rank" and p["factors"]["fd_pct_rank"] >= 0.60 for p in picks_res)


# ---------------------------------------------------------------------------
# Module 3: Dominant fake-inst weighting & seat_profiles / capital_camps parity
# ---------------------------------------------------------------------------


def test_is_dominant_fake_inst_all_branches_and_camps_parity(db):
    real_buy = {"role_type": "INST", "auth_grade": "HIGH", "buy_wan": 5000.0, "sell_wan": 0.0}
    fake_small = {"role_type": "INST", "auth_grade": "MIXED_QUANT", "buy_wan": 400.0, "sell_wan": 400.0}
    fake_large = {"role_type": "INST", "auth_grade": "MIXED_QUANT", "buy_wan": 1500.0, "sell_wan": 1500.0}

    assert is_dominant_fake_inst([real_buy], buy_side_count=1, real_inst_net=5000, real_hot_net=0) is False
    assert is_dominant_fake_inst([fake_small, real_buy], buy_side_count=2, real_inst_net=5000, real_hot_net=0) is True
    assert is_dominant_fake_inst([real_buy, fake_large], buy_side_count=1, real_inst_net=5000, real_hot_net=0) is True
    assert is_dominant_fake_inst([{"role_type": "INST", "auth_grade": "MIXED_QUANT", "buy_wan": 0.0, "sell_wan": 0.0}], buy_side_count=0, real_inst_net=100, real_hot_net=0) is True
    assert is_dominant_fake_inst([real_buy, fake_small], buy_side_count=1, real_inst_net=0, real_hot_net=0) is True
    assert is_dominant_fake_inst([real_buy, fake_small], buy_side_count=1, real_inst_net=5000, real_hot_net=0) is False

    # End-to-end consistency between seat_profiles and capital_camps on real DuckDB rows
    td, sym = "2026-12-21", "600500.SH"
    db.execute("INSERT INTO stock_directory(symbol, code, name, industry) VALUES (?, '600500', '样本股', '软件')", [sym])
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本股', 10, 11, 9.9, 11, 10, 10, 1000, 10, 1)", [td, sym])
    db.execute(
        "INSERT INTO intel_lhb_summary(trade_date, symbol, name, buy_yi, sell_yi, net_yi, close, pct_chg) VALUES (?, ?, '样本股', 1.2, 0.2, 1.0, 11, 10)",
        [td, sym],
    )
    db.executemany(
        "INSERT INTO intel_lhb_seats(trade_date, symbol, side, seat_idx, seat_name, buy_yi, sell_yi, net_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (td, sym, "BUY", 1, "机构专用", 0.60, 0.00, 0.60),
            (td, sym, "BUY", 2, "机构专用", 0.60, 0.00, 0.60),
            (td, sym, "SELL", 1, "机构专用", 0.08, 0.09, -0.01),  # sell-side small fake-inst (< 20% turnover)
        ],
    )
    bundle = MarketHistoryBundle(
        dates=[td], date_to_idx={td: 0},
        bars_by_date={td: [{"symbol": sym, "amount_yi": 10.0, "pct_chg": 10.0}]},
        bars_by_sym={sym: {td: {"symbol": sym, "amount_yi": 10.0, "pct_chg": 10.0}}},
        limits_by_date={}, industry_map={sym: "软件"}, pulse_by_date={},
        lhb_by_date={td: {sym: {"buy_yi": 1.2, "sell_yi": 0.2, "net_yi": 1.0}}},
        hot_by_date={},
    )
    profiles = load_seat_profiles(db, bundle)
    assert profiles[td][sym]["has_fake_inst"] is False

    stocks, seats = local_lhb(db, td)
    sec = briefing_sections(
        db, td, mainlines=[], mem_map={}, dir_map={sym: {"name": "样本股", "industry": "软件"}},
        snap_by_sym={sym: {"name": "样本股", "close": 11.0, "pct_chg": 10.0}}, sealed={}, stage_key="ferment",
        space_dragons=[], broken_board_watch=[], broken_boards=[], limit_downs_and_nukes=[], deep_retrace_traps=[],
        lhb_stocks=stocks, lhb_seats=seats,
    )
    assert not any(t["trap_type"] == "FAKE_INST" for t in sec["capital_camps"]["capital_traps"])
    assert "卖榜小额机构做T（未主导）" in sec["capital_camps"]["stock_signals"][sym]["seat_notes"]
    assert "卖榜小额机构做T（未主导）" in sec["dragon_tiger"]["listed_stocks"][0]["hot_money_tags"]
    assert sym not in sec["focus_watchlist"]["blocked_symbols"]


# ---------------------------------------------------------------------------
# Module 4: Early pace cap + raw turnover guard + N=3 barrage hysteresis & _flash
# ---------------------------------------------------------------------------


def test_intraday_projection_early_cap_and_raw_turnover_guard(monkeypatch):
    assert ashare_volume_pace_fraction(datetime(2026, 12, 22, 9, 30)) == pytest.approx(EARLY_PACE_FLOOR)
    assert ashare_volume_pace_fraction(datetime(2026, 12, 22, 9, 54)) == pytest.approx(EARLY_PACE_FLOOR)
    assert ashare_volume_pace_fraction(datetime(2026, 12, 22, 9, 55)) > EARLY_PACE_FLOOR

    proj_early, pace = project_intraday_bars({"600001.SH": {"vol": 100, "amount_yi": 0.40}}, datetime(2026, 12, 22, 9, 35))
    assert pace == pytest.approx(0.25)
    assert proj_early["600001.SH"]["amount_yi"] == 1.60
    assert proj_early["600001.SH"]["early_session_guard"] is True
    assert passes_early_raw_amount_floor(proj_early["600001.SH"], 3.0) is False  # 0.40 < 0.45
    assert passes_early_raw_amount_floor(proj_early["600001.SH"], 2.0) is True   # 0.40 >= 0.30

    proj_late, _ = project_intraday_bars({"600001.SH": {"vol": 100, "amount_yi": 0.40}}, datetime(2026, 12, 22, 9, 45))
    assert proj_late["600001.SH"]["early_session_guard"] is False
    assert passes_early_raw_amount_floor(proj_late["600001.SH"], 3.0) is True

    # Registry enforces raw turnover floor on non-auction strategies only
    td = "2026-12-22"
    bar = {**proj_early["600001.SH"], "symbol": "600001.SH", "name": "测试股", "close": 10.0, "pct_chg": 3.0}
    bundle = MarketHistoryBundle(
        dates=["2026-12-21", td], date_to_idx={"2026-12-21": 0, td: 1},
        bars_by_date={"2026-12-21": [bar], td: [bar]},
        bars_by_sym={"600001.SH": {"2026-12-21": bar, td: bar}},
        limits_by_date={}, industry_map={}, pulse_by_date={},
        lhb_by_date={}, hot_by_date={},
    )
    def fake_pick(_ctx):
        return [{"symbol": "600001.SH", "name": "测试股", "score": 85.0, "grade": "A", "amount_yi": 3.0, "factors": {}}]
    from app.engines.strategy_arena import registry

    monkeypatch.setitem(registry.STRATEGY_EVALUATORS, "vol_breakout", fake_pick)
    monkeypatch.setitem(registry.STRATEGY_EVALUATORS, "r08_weak_to_strong", fake_pick)
    assert evaluate_strategy_on_date(bundle, "vol_breakout", {"min_amount_yi": 3.0}, td) == []
    assert len(evaluate_strategy_on_date(bundle, "r08_weak_to_strong", {"min_amount_yi": 3.0}, td)) == 1


def test_barrage_hysteresis_transitions_and_flash_filter(db):
    td, sym = "2026-12-22", "600001.SH"
    rt = Mock()
    bars = {sym: {"close": 10.5, "open": 10.2, "pct_chg": 5.0}}
    pick = {"symbol": sym, "name": "样本", "grade": "A", "score": 86.0}

    def row(sid, hits, status="ACTIVE"):
        return {"trade_date": td, "strategy_id": sid, "symbol": sym, "first_grade": "A", "hit_count": hits, "status": status}

    # Continuous strategy: 1->2 silent, 2->3 fires once, 3->4 silent, fade+re-entry silent
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[row("trend_core_dip_v2", 1)], next_rows=[row("trend_core_dip_v2", 2)], picks_by_sid={"trend_core_dip_v2": [pick]}, bars_map=bars)["published"] == 0
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[row("trend_core_dip_v2", 2)], next_rows=[row("trend_core_dip_v2", 3)], picks_by_sid={"trend_core_dip_v2": [pick]}, bars_map=bars)["published"] == 1
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[row("trend_core_dip_v2", 3)], next_rows=[row("trend_core_dip_v2", 4)], picks_by_sid={"trend_core_dip_v2": [pick]}, bars_map=bars)["published"] == 0
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[row("trend_core_dip_v2", 3, "FADED")], next_rows=[row("trend_core_dip_v2", 4, "ACTIVE")], picks_by_sid={"trend_core_dip_v2": [pick]}, bars_map=bars)["published"] == 0

    # Sealed first_board: hit 1 silent, hit 2 fires once
    sym2 = "000002.SZ"
    bars2 = {sym2: {"close": 11.0, "pct_chg": 10.0}}
    pick2 = {"symbol": sym2, "name": "首板样", "grade": "S", "score": 90.0}
    def fb(h, st="LIMIT_UP"):
        return {"trade_date": td, "strategy_id": "first_board", "symbol": sym2, "first_grade": "S", "hit_count": h, "status": st}
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[], next_rows=[fb(1)], picks_by_sid={"first_board": [pick2]}, bars_map=bars2)["published"] == 0
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[fb(1)], next_rows=[fb(2)], picks_by_sid={"first_board": [pick2]}, bars_map=bars2)["published"] == 1

    # Auction strategy: hit 1 fires immediately
    sym3 = "300003.SZ"
    bars3 = {sym3: {"open": 10.5, "close": 0.0, "pct_chg": 5.0}}
    pick3 = {"symbol": sym3, "name": "竞价样", "grade": "S", "score": 92.0}
    auc = {"trade_date": td, "strategy_id": "r08_weak_to_strong", "symbol": sym3, "first_grade": "S", "hit_count": 1, "status": "ACTIVE"}
    assert barrage_sig.publish_intraday_strategy_signals(db, rt, trade_date=td, prev_rows=[], next_rows=[auc], picks_by_sid={"r08_weak_to_strong": [pick3]}, bars_map=bars3)["published"] == 1

    # _flash filter semantics
    assert _flash({"strategy_id": "r08_weak_to_strong", "status": "FADED", "hit_count": 1}) is False
    assert _flash({"strategy_id": "first_board", "status": "LIMIT_UP", "hit_count": 2}) is False
    assert _flash({"strategy_id": "first_board", "status": "LIMIT_UP", "hit_count": 1}) is True
    assert _flash({"strategy_id": "vol_breakout", "status": "ACTIVE", "hit_count": 2}) is True
    assert _flash({"strategy_id": "vol_breakout", "status": "ACTIVE", "hit_count": 3}) is False


# ---------------------------------------------------------------------------
# Module 5: Subtheme wave-2 rs5_pre Option A (7 live samples)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "avg", "red", "rs5", "rs5_pre", "rs20", "vr5", "flow", "hits", "expected"),
    [
        ("12-16 机器人", 5.39, 100.0, 11.53, 5.20, 26.17, 1.84, 8.53, 8, "FERMENTING"),
        ("12-17 机器人", 0.10, 31.25, 12.39, 11.53, 26.22, 1.29, 0.55, 5, "CROWDED"),
        ("12-21 网安", 12.31, 100.0, 13.70, 1.03, 57.76, 1.27, 9.11, 1, "FERMENTING"),
        ("12-22 网安", -3.99, 21.05, 15.76, 13.70, 53.73, 1.74, 0.09, 0, "CROWDED"),
        ("12-24 机器人", 6.59, 100.0, 9.05, 2.50, 31.71, 1.27, 21.91, 1, "FERMENTING"),
        ("12-24 金融科技", 4.08, 100.0, 9.39, 5.10, 25.23, 1.21, 7.36, 2, "FERMENTING"),
        ("12-24 网安 rs5_pre=10.21", 4.15, 100.0, 8.69, 10.21, 58.99, 0.94, 10.26, 1, "CROWDED"),
    ],
)
def test_subtheme_pulse_seven_live_samples_option_a(label, avg, red, rs5, rs5_pre, rs20, vr5, flow, hits, expected):
    payload = dict(
        avg_pct=avg, rs_1d_pct=avg, rs_5d_pct=rs5, rs_20d_pct=rs20,
        red_ratio_pct=red, vol_ratio_5d=vr5, mf_net_yi=flow, strategy_cluster_cnt=hits,
        rank_delta_3d=0, catalyst_cnt_72h=0, zt_cnt=0, us_etf_ret_1d=None, us_etf_ret_5d=None,
    )
    stage, _, _ = classify(payload, rs5_pre=rs5_pre)
    assert stage == expected, f"{label} expected {expected}, got {stage}"
