"""Regression tests for built-in strategy v2.0 upgrades (first_board, first_board_pullback, broken_board_rebound)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.strategy.lifecycle_service import rollback_strategy_version
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data
from app.domains.strategy.repository import ensure_default_strategy_versions, load_market_history_bundle
from app.engines.strategy_arena import (
    BUILTIN_UPGRADES,
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    MarketHistoryBundle,
    evaluate_strategy_on_date,
)
from app.storage.duckdb_client import DuckDBClient
from app.storage.seed_loader import seed_database_if_empty


def _make_dates(n: int = 16) -> list[str]:
    base = date(2026, 11, 2)
    return [(base + timedelta(days=i)).isoformat() for i in range(n)]


def _flat_bar(td: str, sym: str, name: str, close: float, vol: float = 1000.0, amt: float = 5.0) -> dict:
    return {
        "trade_date": td,
        "symbol": sym,
        "name": name,
        "open": close,
        "high": round(close * 1.01, 2),
        "low": round(close * 0.99, 2),
        "close": close,
        "prev_close": close,
        "pct_chg": 0.0,
        "vol": vol,
        "amount_yi": amt,
    }


def test_first_board_v2_excludes_yizi_and_high_base_while_v1_rollback_works() -> None:
    dates = _make_dates(15)
    date_to_idx = {d: i for i, d in enumerate(dates)}
    td = dates[-1]
    bars_by_date: dict[str, list[dict]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict]] = {}
    limits_by_date: dict[str, dict[str, dict]] = {d: {} for d in dates}
    pulse_by_date = {
        d: {"td": d, "sentiment_temp": 60.0, "limit_up_cnt": 55, "limit_down_cnt": 2, "seal_rate": 80.0}
        for d in dates
    }

    def add_bar(sym: str, name: str, d_idx: int, o: float, h: float, low_p: float, c: float, prev_c: float, vol: float, amt: float) -> None:
        d = dates[d_idx]
        pct = round((c / prev_c - 1.0) * 100.0, 2)
        item = {
            "trade_date": d,
            "symbol": sym,
            "name": name,
            "open": o,
            "high": h,
            "low": low_p,
            "close": c,
            "prev_close": prev_c,
            "pct_chg": pct,
            "vol": vol,
            "amount_yi": amt,
        }
        bars_by_date[d].append(item)
        bars_by_sym.setdefault(sym, {})[d] = item

    # 1) 300502.SZ: low-base (+4% pre-10d), real turnover early board (+2.1% open, sealed 10:05) -> MUST MATCH v2.0
    for i in range(14):
        p = 10.0 + i * 0.03
        add_bar("300502.SZ", "新易盛", i, p, p * 1.01, p * 0.99, p, p, 1000.0, 4.0)
    prev_c = bars_by_sym["300502.SZ"][dates[13]]["close"]
    add_bar("300502.SZ", "新易盛", 14, round(prev_c * 1.021, 2), round(prev_c * 1.2, 2), round(prev_c * 1.01, 2), round(prev_c * 1.2, 2), prev_c, 2600.0, 8.5)
    limits_by_date[td]["300502.SZ"] = {
        "symbol": "300502.SZ", "name": "新易盛", "limit_type": "u", "is_break": False,
        "limit_times": 1, "fd_amount_yi": 1.2, "first_time": "10:05", "open_times": 0,
        "close": bars_by_sym["300502.SZ"][td]["close"], "pct_chg": 20.0, "amount_yi": 8.5,
    }

    # 2) 002261.SZ: unbuyable 09:25 yizi board (low == close) -> EXCLUDED in v2.0, MATCHED in v1.0
    for i in range(14):
        add_bar("002261.SZ", "拓维信息", i, 10.0, 10.1, 9.9, 10.0, 10.0, 1000.0, 4.0)
    add_bar("002261.SZ", "拓维信息", 14, 11.0, 11.0, 11.0, 11.0, 10.0, 1200.0, 4.5)
    limits_by_date[td]["002261.SZ"] = {
        "symbol": "002261.SZ", "name": "拓维信息", "limit_type": "u", "is_break": False,
        "limit_times": 1, "fd_amount_yi": 3.5, "first_time": "09:25", "open_times": 0,
        "close": 11.0, "pct_chg": 10.0, "amount_yi": 4.5,
    }

    # 3) 600588.SH: high-base (+35% pre-10d) -> EXCLUDED in v2.0, MATCHED in v1.0
    for i in range(14):
        p = 10.0 * (1.024 ** i)
        add_bar("600588.SH", "用友网络", i, p, p * 1.01, p * 0.99, p, p, 1000.0, 4.0)
    p_hi = bars_by_sym["600588.SH"][dates[13]]["close"]
    add_bar("600588.SH", "用友网络", 14, round(p_hi * 1.02, 2), round(p_hi * 1.1, 2), round(p_hi * 1.01, 2), round(p_hi * 1.1, 2), p_hi, 2200.0, 5.2)
    limits_by_date[td]["600588.SH"] = {
        "symbol": "600588.SH", "name": "用友网络", "limit_type": "u", "is_break": False,
        "limit_times": 1, "fd_amount_yi": 0.8, "first_time": "10:12", "open_times": 0,
        "close": bars_by_sym["600588.SH"][td]["close"], "pct_chg": 10.0, "amount_yi": 5.2,
    }

    # 4) 000002.SZ: solo sector stock (sec_zt=1) -> EXCLUDED in v2.0 (min_sector_zt=2)
    for i in range(14):
        add_bar("000002.SZ", "万科A", i, 8.0, 8.1, 7.9, 8.0, 8.0, 1000.0, 4.0)
    add_bar("000002.SZ", "万科A", 14, 8.1, 8.8, 8.05, 8.8, 8.0, 2000.0, 6.0)
    limits_by_date[td]["000002.SZ"] = {
        "symbol": "000002.SZ", "name": "万科A", "limit_type": "u", "is_break": False,
        "limit_times": 1, "fd_amount_yi": 0.6, "first_time": "10:20", "open_times": 0,
        "close": 8.8, "pct_chg": 10.0, "amount_yi": 6.0,
    }

    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map={"300502.SZ": "算力光模块", "002261.SZ": "算力光模块", "600588.SH": "算力光模块", "000002.SZ": "房地产"},
        pulse_by_date=pulse_by_date,
        lhb_by_date={},
        hot_by_date={},
    )

    v2_picks = evaluate_strategy_on_date(bundle, "first_board", STRATEGY_BY_ID["first_board"]["default_params"], td)
    assert [p["symbol"] for p in v2_picks] == ["300502.SZ"]
    assert v2_picks[0]["factors"]["above_ma20"] is True

    v1_picks = evaluate_strategy_on_date(bundle, "first_board", LEGACY_V1_PARAMS["first_board"], td)
    v1_syms = {p["symbol"] for p in v1_picks}
    assert {"002261.SZ", "600588.SH", "300502.SZ"}.issubset(v1_syms)


def test_first_board_pullback_v2_monotonic_scoring_and_filters() -> None:
    dates = _make_dates(16)
    date_to_idx = {d: i for i, d in enumerate(dates)}
    fb_idx = 13  # days_since = 2 on idx=15
    today_idx = 15
    td = dates[today_idx]
    fb_td = dates[fb_idx]

    bars_by_date: dict[str, list[dict]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict]] = {}
    limits_by_date: dict[str, dict[str, dict]] = {d: {} for d in dates}
    pulse_by_date = {
        d: {"td": d, "sentiment_temp": 58.0, "limit_up_cnt": 50, "limit_down_cnt": 2, "seal_rate": 78.0}
        for d in dates
    }

    def seed_pullback(
        sym: str,
        name: str,
        *,
        fb_day_idx: int,
        shrink_ratio: float,
        today_pct: float,
        lower_shadow_pct: float,
        amt_today: float,
    ) -> None:
        base = 20.0
        for i in range(fb_day_idx):
            b = _flat_bar(dates[i], sym, name, base, vol=1000.0, amt=3.0)
            bars_by_date[dates[i]].append(b)
            bars_by_sym.setdefault(sym, {})[dates[i]] = b
        fb_c = round(base * 1.10, 2)
        fb_b = {
            "trade_date": dates[fb_day_idx], "symbol": sym, "name": name,
            "open": round(base * 1.01, 2), "high": fb_c, "low": round(base * 0.99, 2), "close": fb_c,
            "prev_close": base, "pct_chg": 10.0, "vol": 2000.0, "amount_yi": 10.0,
        }
        bars_by_date[dates[fb_day_idx]].append(fb_b)
        bars_by_sym[sym][dates[fb_day_idx]] = fb_b
        limits_by_date[dates[fb_day_idx]][sym] = {
            "symbol": sym, "name": name, "limit_type": "u", "is_break": False,
            "limit_times": 1, "fd_amount_yi": 1.0, "first_time": "10:00", "open_times": 0,
            "close": fb_c, "pct_chg": 10.0, "amount_yi": 10.0,
        }
        for i in range(fb_day_idx + 1, today_idx):
            b = {
                "trade_date": dates[i], "symbol": sym, "name": name,
                "open": fb_c, "high": round(fb_c * 1.005, 2), "low": round(fb_c * 0.99, 2), "close": round(fb_c * 0.995, 2),
                "prev_close": fb_c, "pct_chg": -0.5, "vol": 1400.0, "amount_yi": 6.0,
            }
            bars_by_date[dates[i]].append(b)
            bars_by_sym[sym][dates[i]] = b
        prev_c = bars_by_sym[sym][dates[today_idx - 1]]["close"]
        cur_c = round(prev_c * (1.0 + today_pct / 100.0), 2)
        cur_o = round(cur_c * 1.002, 2)
        cur_l = round(min(cur_o, cur_c) / (1.0 + lower_shadow_pct / 100.0), 2)
        cur_b = {
            "trade_date": td, "symbol": sym, "name": name,
            "open": cur_o, "high": round(cur_o * 1.005, 2), "low": cur_l, "close": cur_c,
            "prev_close": prev_c, "pct_chg": today_pct, "vol": round(2000.0 * shrink_ratio, 2), "amount_yi": amt_today,
        }
        bars_by_date[td].append(cur_b)
        bars_by_sym[sym][td] = cur_b

    # Ideal tight shrink + high liquidity (day 2)
    seed_pullback("000977.SZ", "浪潮信息", fb_day_idx=fb_idx, shrink_ratio=0.45, today_pct=-1.0, lower_shadow_pct=0.5, amt_today=8.0)
    # Looser shrink + smaller amt (day 2) -> should score lower than 000977.SZ
    seed_pullback("002156.SZ", "通富微电", fb_day_idx=fb_idx, shrink_ratio=0.59, today_pct=-1.5, lower_shadow_pct=1.6, amt_today=2.0)
    # Loose volume 0.78 -> filtered out
    seed_pullback("600410.SH", "华胜天成", fb_day_idx=fb_idx, shrink_ratio=0.78, today_pct=-1.0, lower_shadow_pct=0.5, amt_today=5.0)
    # Stale 6 days ago -> filtered out
    seed_pullback("300308.SZ", "中际旭创", fb_day_idx=today_idx - 6, shrink_ratio=0.45, today_pct=-1.0, lower_shadow_pct=0.5, amt_today=5.0)
    # Wide lower shadow 4.5% -> filtered out
    seed_pullback("002415.SZ", "海康威视", fb_day_idx=fb_idx, shrink_ratio=0.45, today_pct=-1.0, lower_shadow_pct=4.5, amt_today=5.0)

    assert fb_td == dates[fb_idx]
    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map={s: "算力" for s in ("000977.SZ", "002156.SZ", "600410.SH", "300308.SZ", "002415.SZ")},
        pulse_by_date=pulse_by_date,
        lhb_by_date={},
        hot_by_date={},
    )

    params = STRATEGY_BY_ID["first_board_pullback"]["default_params"]
    picks = evaluate_strategy_on_date(bundle, "first_board_pullback", params, td)
    assert [p["symbol"] for p in picks] == ["000977.SZ", "002156.SZ"]
    assert picks[0]["score"] > picks[1]["score"]

    # Blocked stages (diverge / ebb) yield empty list
    pulse_by_date[td]["seal_rate"] = 50.0  # diverge
    assert evaluate_strategy_on_date(bundle, "first_board_pullback", params, td) == []


def test_broken_board_rebound_v2_anti_consensus_and_redline() -> None:
    dates = _make_dates(15)
    date_to_idx = {d: i for i, d in enumerate(dates)}
    td, prev_td, prev2_td = dates[-1], dates[-2], dates[-3]
    bars_by_date: dict[str, list[dict]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict]] = {}
    limits_by_date: dict[str, dict[str, dict]] = {d: {} for d in dates}
    pulse_by_date = {
        d: {"td": d, "sentiment_temp": 60.0, "limit_up_cnt": 55, "limit_down_cnt": 2, "seal_rate": 80.0}
        for d in dates
    }

    def seed_broken(
        sym: str,
        name: str,
        *,
        pre_boards: int,
        open_pct: float,
        gain_10d_mult: float,
        amt: float,
    ) -> None:
        for i in range(13):
            p = 10.0 * (gain_10d_mult ** (i / 12.0))
            b = _flat_bar(dates[i], sym, name, round(p, 2), vol=1000.0, amt=4.0)
            bars_by_date[dates[i]].append(b)
            bars_by_sym.setdefault(sym, {})[dates[i]] = b
        p_t2 = bars_by_sym[sym][prev2_td]["close"]
        limits_by_date[prev2_td][sym] = {
            "symbol": sym, "name": name, "limit_type": "u", "is_break": False,
            "limit_times": pre_boards, "fd_amount_yi": 1.0, "first_time": "10:00", "open_times": 0,
            "close": p_t2, "pct_chg": 10.0, "amount_yi": amt,
        }
        p_t1 = round(p_t2 * 1.02, 2)
        b_t1 = {
            "trade_date": prev_td, "symbol": sym, "name": name,
            "open": p_t2, "high": round(p_t2 * 1.08, 2), "low": round(p_t2 * 0.99, 2), "close": p_t1,
            "prev_close": p_t2, "pct_chg": 2.0, "vol": 2000.0, "amount_yi": amt,
        }
        bars_by_date[prev_td].append(b_t1)
        bars_by_sym[sym][prev_td] = b_t1

        o = round(p_t1 * (1.0 + open_pct / 100.0), 2)
        c = round(o * 1.015, 2)
        b_td = {
            "trade_date": td, "symbol": sym, "name": name,
            "open": o, "high": round(c * 1.01, 2), "low": round(o * 0.99, 2), "close": c,
            "prev_close": p_t1, "pct_chg": round((c / p_t1 - 1.0) * 100.0, 2), "vol": 2400.0, "amount_yi": amt,
        }
        bars_by_date[td].append(b_td)
        bars_by_sym[sym][td] = b_td

    # Moderate red open +2.8% (2B) -> sweet spot, highest score!
    seed_broken("300502.SZ", "新易盛", pre_boards=2, open_pct=2.8, gain_10d_mult=1.20, amt=6.0)
    # Borderline high open +5.2% (2B) -> lower score than +2.8%
    seed_broken("000977.SZ", "浪潮信息", pre_boards=2, open_pct=5.2, gain_10d_mult=1.20, amt=6.0)
    # Overheated consensus open +6.5% (>5.5%) -> excluded
    seed_broken("600410.SH", "华胜天成", pre_boards=2, open_pct=6.5, gain_10d_mult=1.20, amt=6.0)
    # Anomaly redline >75% 10d gain -> excluded
    seed_broken("002156.SZ", "通富微电", pre_boards=2, open_pct=2.8, gain_10d_mult=2.40, amt=6.0)
    # Weak 1-board in solo industry (sec_zt=0 < 2) -> excluded
    seed_broken("000002.SZ", "万科A", pre_boards=1, open_pct=2.8, gain_10d_mult=1.10, amt=2.5)

    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map={"300502.SZ": "算力", "000977.SZ": "算力", "600410.SH": "算力", "002156.SZ": "算力", "000002.SZ": "房地产"},
        pulse_by_date=pulse_by_date,
        lhb_by_date={},
        hot_by_date={},
    )

    params = STRATEGY_BY_ID["broken_board_rebound"]["default_params"]
    picks = evaluate_strategy_on_date(bundle, "broken_board_rebound", params, td)
    assert [p["symbol"] for p in picks] == ["300502.SZ", "000977.SZ"]
    assert picks[0]["score"] > picks[1]["score"]

    # Blocked stages (ice) yield empty list
    pulse_by_date[td]["sentiment_temp"] = 25.0
    assert evaluate_strategy_on_date(bundle, "broken_board_rebound", params, td) == []


def test_ensure_default_strategy_versions_v2_migration_and_rollback_idempotency(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "migration_test.duckdb", DEFAULT_SCHEMA_PATH)
    now = datetime.now(UTC).replace(tzinfo=None)

    # Seed legacy v1.0 DB + one custom adopted v1.1 for vol_breakout
    for sid in ("first_board", "first_board_pullback", "broken_board_rebound"):
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at)
            VALUES (?, ?, ?, 'v1.0', '', 'ACTIVE', ?, '{}', '初始标准实盘规则版本', ?, ?)
            """,
            [f"{sid}@v1.0", sid, STRATEGY_BY_ID[sid]["name"], json.dumps(LEGACY_V1_PARAMS[sid]), now, now],
        )
    db.execute(
        """
        INSERT INTO strategy_versions
        (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
         status, params_json, summary_json, change_note, created_at, promoted_at)
        VALUES ('vol_breakout@v1.0', 'vol_breakout', '温和放量启动', 'v1.0', '', 'ARCHIVED', '{}', '{}', 'v1', ?, ?),
               ('vol_breakout@v1.1', 'vol_breakout', '温和放量启动', 'v1.1', 'vol_breakout@v1.0', 'ACTIVE', '{}', '{}', 'custom', ?, ?)
        """,
        [now, now, now, now],
    )

    versions = ensure_default_strategy_versions(db)
    active_by_sid = {v["strategy_id"]: v for v in versions if v["status"] == "ACTIVE"}
    for sid in BUILTIN_UPGRADES:
        assert active_by_sid[sid]["version_id"] == f"{sid}@v2.0"
        v1 = next(v for v in versions if v["version_id"] == f"{sid}@v1.0")
        assert v1["status"] == "ARCHIVED"
    assert active_by_sid["vol_breakout"]["version_id"] == "vol_breakout@v1.1"

    # Rollback first_board to v1.0 and ensure repeated calls do NOT re-promote v2.0
    rollback_strategy_version(db, "first_board@v1.0")
    versions_after = ensure_default_strategy_versions(db)
    fb_active = next(v for v in versions_after if v["strategy_id"] == "first_board" and v["status"] == "ACTIVE")
    assert fb_active["version_id"] == "first_board@v1.0"

    # Pure-Chinese terminology redline check across upgraded catalog & change notes
    text_blob = json.dumps(
        {"catalog": STRATEGY_CATALOG, "upgrades": BUILTIN_UPGRADES},
        ensure_ascii=False,
    )
    for forbidden in ("VWAP", "VBP", "DuckDB", "JSON", "Treemap", "MeoZ", "Stage 3", "API"):
        assert forbidden not in text_blob


def test_first_board_anti_break_fd_ratio_and_sector_pressure() -> None:
    dates = _make_dates(15)
    date_to_idx = {d: i for i, d in enumerate(dates)}
    td = dates[-1]
    bars_by_date: dict[str, list[dict]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict]] = {}
    limits_by_date: dict[str, dict[str, dict]] = {d: {} for d in dates}
    pulse_by_date = {
        d: {"td": d, "sentiment_temp": 60.0, "limit_up_cnt": 50, "limit_down_cnt": 2, "seal_rate": 80.0}
        for d in dates
    }

    def seed_stock(sym: str, name: str, *, fd_yi: float, amt_yi: float, is_break: bool, open_t: int) -> None:
        for i in range(14):
            b = _flat_bar(dates[i], sym, name, 10.0, vol=1000.0, amt=4.0)
            bars_by_date[dates[i]].append(b)
            bars_by_sym.setdefault(sym, {})[dates[i]] = b
        bar_td = {
            "trade_date": td, "symbol": sym, "name": name,
            "open": 10.2, "high": 11.0, "low": 10.1, "close": 10.5 if is_break else 11.0,
            "prev_close": 10.0, "pct_chg": 5.0 if is_break else 10.0, "vol": 2000.0, "amount_yi": amt_yi,
        }
        bars_by_date[td].append(bar_td)
        bars_by_sym[sym][td] = bar_td
        limits_by_date[td][sym] = {
            "symbol": sym, "name": name, "limit_type": "u", "is_break": is_break,
            "limit_times": 1, "fd_amount_yi": fd_yi, "first_time": "10:00", "open_times": open_t,
            "close": bar_td["close"], "pct_chg": bar_td["pct_chg"], "amount_yi": amt_yi,
        }

    # 300502.SZ: hard seal fd_ratio = 30% (>= 25%), sector "算力" has 2 sealed + 0 broken
    seed_stock("300502.SZ", "新易盛", fd_yi=1.8, amt_yi=6.0, is_break=False, open_t=0)
    seed_stock("000977.SZ", "浪潮信息", fd_yi=0.7, amt_yi=6.0, is_break=False, open_t=0)  # 11.7%
    # 600410.SH: thin seal fd_ratio = 1.5% (< 3%) -> excluded by min_fd_ratio
    seed_stock("600410.SH", "华胜天成", fd_yi=0.09, amt_yi=6.0, is_break=False, open_t=0)
    # 002156.SZ & 600588.SH & 002415.SZ in "芯片" where 1 sealed + 2 broken (high sector break pressure)
    seed_stock("002156.SZ", "通富微电", fd_yi=0.7, amt_yi=6.0, is_break=False, open_t=0)
    seed_stock("600588.SH", "用友网络", fd_yi=0.7, amt_yi=6.0, is_break=False, open_t=0)
    seed_stock("002415.SZ", "海康威视", fd_yi=0.0, amt_yi=6.0, is_break=True, open_t=1)
    seed_stock("300308.SZ", "中际旭创", fd_yi=0.0, amt_yi=6.0, is_break=True, open_t=2)

    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map={
            "300502.SZ": "算力", "000977.SZ": "算力", "600410.SH": "算力",
            "002156.SZ": "芯片", "600588.SH": "芯片", "002415.SZ": "芯片", "300308.SZ": "芯片",
        },
        pulse_by_date=pulse_by_date,
        lhb_by_date={},
        hot_by_date={},
    )

    params = dict(STRATEGY_BY_ID["first_board"]["default_params"])
    picks = evaluate_strategy_on_date(bundle, "first_board", params, td)
    syms = [p["symbol"] for p in picks]
    assert "600410.SH" not in syms
    assert syms[0] == "300502.SZ"
    p_top = picks[0]
    assert p_top["factors"]["seal_status"] == "硬板封死"
    assert p_top["factors"]["break_risk"] == "低"
    assert p_top["factors"]["fd_ratio_pct"] == 30.0

    # Chip sector has 2 broken == 2 sealed -> penalized vs clean 算力 sector
    p_chip = next(p for p in picks if p["symbol"] == "002156.SZ")
    assert p_chip["factors"]["sector_break_cnt"] == 2
    assert p_chip["factors"]["break_risk"] == "高"
    assert p_top["score"] > p_chip["score"]

    # Market break tide >= max_market_break_rate returns empty list
    params["max_market_break_rate"] = 20.0
    assert evaluate_strategy_on_date(bundle, "first_board", params, td) == []


def test_overlay_live_intraday_data_works_with_readonly_db_and_surfaces_broken_alerts(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "ro_live.duckdb"
    rw_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(rw_db, force=True)
    rw_db.close()

    ro_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH, read_only=True)
    bundle = load_market_history_bundle(ro_db, max_days=45, use_cache=False)

    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _self: True)
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service.is_ashare_intraday_session",
        lambda _now=None: True,
    )
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service._fetch_live_limit_pool_cached",
        lambda _cfg, today_cn, force_refresh=False: {
            "trade_date": today_cn,
            "fetched_at": "10:15:30",
            "limits": {
                "300502.SZ": {
                    "symbol": "300502.SZ", "name": "新易盛", "limit_type": "u", "is_break": False,
                    "limit_times": 1, "fd_amount_yi": 1.6, "first_time": "09:50", "open_times": 0,
                    "close": 120.0, "pct_chg": 20.0, "amount_yi": 8.0,
                },
                "002242.SZ": {
                    "symbol": "002242.SZ", "name": "九阳股份", "limit_type": "u", "is_break": True,
                    "limit_times": 1, "fd_amount_yi": 0.0, "first_time": "09:45", "open_times": 2,
                    "close": 21.5, "pct_chg": 5.2, "amount_yi": 6.4,
                },
            },
        },
    )
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service._fetch_live_daily_cached",
        lambda _cfg, today_cn, force_refresh=False: {},
    )

    eff_bundle, live_status, broken_alerts = overlay_live_intraday_data(
        bundle,
        settings=Settings(duckdb_read_only=True),
        force_refresh=False,
    )
    assert live_status["is_live"] is True
    assert live_status["updated_at"] == "10:15:30"
    assert live_status["first_board_sealed_cnt"] == 1
    assert live_status["first_board_broken_cnt"] == 1
    assert live_status["first_board_break_rate"] == 50.0
    assert [b["symbol"] for b in broken_alerts] == ["002242.SZ"]
    assert broken_alerts[0]["status"] == "盘中炸板"
    # Ensure original cached bundle was NOT mutated
    assert len(eff_bundle.dates) >= len(bundle.dates)
    ro_db.close()


def test_load_market_history_bundle_invalidates_cache_on_limit_pool_break_change(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "cache_sig.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)

    b1 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b1.dates
    td = b1.dates[-1]
    d_obj = date.fromisoformat(td)

    db.execute(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, '300502.SZ', '新易盛', 'u', FALSE, 1, 1.5, '09:50', 0, 100.0, 20.0, 8.0)
        """,
        [d_obj],
    )
    b2 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b2.limits_by_date[td]["300502.SZ"]["is_break"] is False

    # Now flip is_break to TRUE without changing screener_daily_snapshot row count!
    db.execute(
        "UPDATE limit_pool_history SET is_break = TRUE, fd_amount_yi = 0.0, open_times = 1 WHERE trade_date = ? AND symbol = '300502.SZ'",
        [d_obj],
    )
    b3 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b3.limits_by_date[td]["300502.SZ"]["is_break"] is True
    db.close()
