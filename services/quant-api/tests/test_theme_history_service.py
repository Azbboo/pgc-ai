"""Unit tests for unified theme multi-day trend, capital flow, LHB aggregation & noise filtering."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from app.domains.sector.history_service import (
    get_mainlines_compare_payload,
    get_sector_history_payload,
    is_noise_concept_name,
)
from app.domains.sector.radar_service import get_dual_engine_sector_board, get_sector_constituents
from app.storage.duckdb_client import DuckDBClient

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "sql" / "schema.sql"


def _seed_theme_db() -> DuckDBClient:
    db = DuckDBClient(":memory:", SCHEMA_PATH)
    stocks = [
        ("300308.SZ", "中际旭创", "通信设备"),
        ("300502.SZ", "新易盛", "通信设备"),
        ("603083.SH", "剑桥科技", "通信设备"),
        ("300394.SZ", "天孚通信", "通信设备"),
        ("002281.SZ", "光迅科技", "通信设备"),
        ("600118.SH", "中国卫星", "航空航天"),
        ("300101.SZ", "振芯科技", "航空航天"),
        ("600879.SH", "航天电子", "航空航天"),
        ("002465.SZ", "海格通信", "航空航天"),
        ("000738.SZ", "航发控制", "航空航天"),
        ("688981.SH", "中芯国际", "半导体"),
        ("002371.SZ", "北方华创", "半导体"),
        ("603893.SH", "瑞芯微", "半导体"),
        ("688608.SH", "恒玄科技", "半导体"),
        ("300458.SZ", "全志科技", "半导体"),
    ]
    for sym, nm, ind in stocks:
        db.execute(
            "INSERT INTO stock_directory (symbol, code, name, industry, updated_at) VALUES (?, ?, ?, ?, '2026-11-01 01:00')",
            [sym, sym.split(".")[0], nm, ind],
        )

    start = date(2026, 11, 2)
    tds = [start + timedelta(days=i) for i in range(15)]
    for day_i, d in enumerate(tds):
        db.execute(
            "INSERT INTO market_pulse_daily (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi, limit_up_cnt, limit_down_cnt, seal_rate, max_board, sentiment_temp, regime_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [d, d.strftime("%m-%d"), 3300 + day_i * 5, 0.3, 0.5, 0.4, 16500.0, 62, 4, 80.0, 5, 68, "发酵"],
        )
        for s_i, (sym, nm, ind) in enumerate(stocks):
            pct = 4.2 if ind == "通信设备" else (2.6 if ind == "航空航天" else 1.5)
            close = 20.0 * ((1.0 + pct / 100.0) ** (day_i + 1))
            prev_c = close / (1.0 + pct / 100.0)
            amt = 18.0 if s_i % 5 == 0 else 4.5
            db.execute(
                "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [d, sym, nm, prev_c * 1.01, close * 1.02, prev_c * 0.99, close, prev_c, pct, 100000 + day_i * 5000, amt],
            )
            db.execute(
                "INSERT INTO stock_capital_flow_daily (trade_date, symbol, main_net_yi) VALUES (?, ?, ?)",
                [d, sym, 2.5 if ind == "通信设备" else 0.8],
            )
        # Concept definitions including 1 noise theme that MUST be filtered out
        for sym, _nm, _ind in stocks[:5]:
            db.execute(
                "INSERT INTO sector_member_map (trade_date, level, sector_code, sector_name, parent_sector_id, symbol) VALUES (?, 'CONCEPT', '803041k', '光通信', 'SUPER_AI_COMPUTE', ?)",
                [d, sym],
            )
            db.execute(
                "INSERT INTO sector_member_map (trade_date, level, sector_code, sector_name, parent_sector_id, symbol) VALUES (?, 'CONCEPT', 'NOISE1', '融资融券', '', ?)",
                [d, sym],
            )
        for sym, _nm, _ind in stocks[5:10]:
            db.execute(
                "INSERT INTO sector_member_map (trade_date, level, sector_code, sector_name, parent_sector_id, symbol) VALUES (?, 'CONCEPT', '801843k', '商业航天', 'SUPER_DEFENSE_SPACE', ?)",
                [d, sym],
            )
        for sym, _nm, _ind in stocks[10:15]:
            db.execute(
                "INSERT INTO sector_member_map (trade_date, level, sector_code, sector_name, parent_sector_id, symbol) VALUES (?, 'CONCEPT', '801878k', '端侧AI芯片', 'SUPER_SEMI_ELEC', ?)",
                [d, sym],
            )

    last_d = tds[-1]
    db.execute(
        "INSERT INTO limit_pool_history (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi) VALUES (?, '603083.SH', '剑桥科技', 'u', FALSE, 2, 1.5, '09:42', 0, 48.0, 10.0, 12.0)",
        [last_d],
    )
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) VALUES (?, '300308.SZ', 'BUY', 1, '机构专用', '', 'INSTITUTION', 5.2, 0.2, 5.0)",
        [last_d],
    )
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) VALUES (?, '603083.SH', 'BUY', 1, '中信建投北京东城', '呼家楼', 'HOT_MONEY', 2.4, 0.1, 2.3)",
        [last_d],
    )
    return db


def test_noise_concept_filter_blocks_pseudo_themes() -> None:
    assert is_noise_concept_name("融资融券") is True
    assert is_noise_concept_name("深股通") is True
    assert is_noise_concept_name("广东省") is True
    assert is_noise_concept_name("中报预增") is True
    assert is_noise_concept_name("801001k") is True
    assert is_noise_concept_name("光通信") is False
    assert is_noise_concept_name("人形机器人") is False
    assert is_noise_concept_name("商业航天") is False


def test_unified_concept_board_history_lhb_and_compare() -> None:
    db = _seed_theme_db()
    try:
        board = get_dual_engine_sector_board(db, level="CONCEPT", sort_by="rs_5d", limit=15)
        names = [s["sector_name"] for s in board["sectors"]]
        assert "光通信" in names
        assert "商业航天" in names
        assert "融资融券" not in names  # pseudo-concept noise filtered out
        assert len(board["sectors"][0]["sparkline"]) == 15

        hist = get_sector_history_payload(db, "803041k", level="CONCEPT", days=15)
        assert hist["sector_name"] == "光通信"
        assert len(hist["series"]) == 15
        assert hist["series"][0]["cum_pct"] == 0.0
        assert hist["series"][-1]["cum_pct"] > 0.0
        assert hist["capital_summary"]["lhb_inst_5d_yi"] == 5.0
        assert hist["capital_summary"]["lhb_hotmoney_5d_yi"] == 2.3
        assert hist["capital_summary"]["mf_5d_yi"] > 0

        mems = get_sector_constituents(db, "光通信", level="CONCEPT", limit=20)
        assert mems["sector_name"] == "光通信"
        assert len(mems["items"]) == 5
        top_item = mems["items"][0]
        assert top_item["role_tag"] == "前排领涨"
        assert "龙虎榜" in top_item["tier_tags"]

        cmp_res = get_mainlines_compare_payload(db, level="CONCEPT", days=15, top_n=5)
        assert len(cmp_res["mainlines"]) == 3
        assert len(cmp_res["dates"]) == len(cmp_res["benchmark_series"]) == 15
    finally:
        db.close()


def test_concept_dedup_and_rmb_capital_flow_sanitization() -> None:
    """Duplicate KPL:803041k + 803041k must collapse into 1 entry and undivided RMB flows must heal to yi."""
    from app.domains.screener.dual_engine_hydrator import _to_yi

    assert _to_yi(14160) == 0.0001
    assert _to_yi(-99987) == -0.001
    assert _to_yi(252200000) == 2.522

    db = _seed_theme_db()
    try:
        last_d = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
        # Duplicate KPL-prefixed concept rows with identical Chinese name `光通信`
        for sym in ("300308.SZ", "300502.SZ", "603083.SH", "300394.SZ", "002281.SZ"):
            db.execute(
                "INSERT INTO sector_member_map (trade_date, level, sector_code, sector_name, parent_sector_id, symbol) VALUES (?, 'CONCEPT', 'KPL:803041k', '光通信', 'SUPER_AI_COMPUTE', ?)",
                [last_d, sym],
            )
        # Inject corrupted legacy undivided RMB flow (-99987 yuan stored as -99987 yi)
        db.execute(
            "UPDATE stock_capital_flow_daily SET main_net_yi = -99987.0 WHERE trade_date = ? AND symbol = '300502.SZ'",
            [last_d],
        )

        board = get_dual_engine_sector_board(db, level="CONCEPT", limit=15)
        names = [s["sector_name"] for s in board["sectors"]]
        assert names.count("光通信") == 1
        assert [s["sector_name"] for s in board["focus_top5"]].count("光通信") == 1

        cmp_res = get_mainlines_compare_payload(db, level="CONCEPT", days=15, top_n=5)
        cmp_names = [m["sector_name"] for m in cmp_res["mainlines"]]
        assert cmp_names.count("光通信") == 1

        # Legacy `KPL:803041k` URL still resolves cleanly and heals RMB flow
        hist = get_sector_history_payload(db, "KPL:803041k", level="CONCEPT", days=15)
        assert hist["sector_name"] == "光通信"
        assert abs(hist["capital_summary"]["mf_1d_yi"]) < 25.0

        mems = get_sector_constituents(db, "KPL:803041k", level="CONCEPT", limit=20)
        corrupted = next(i for i in mems["items"] if i["symbol"] == "300502.SZ")
        assert abs(corrupted["mf_net_yi"]) < 1.0
    finally:
        db.close()


def test_membership_is_causal_and_equal_labels_do_not_merge() -> None:
    from app.domains.sector.membership import membership_timeline, resolve_sector_def

    db = _seed_theme_db()
    try:
        d1, d2 = "2026-11-15", "2026-11-16"
        before = get_sector_history_payload(db, "803041k", level="CONCEPT", days=15, trade_date=d1)
        db.execute("DELETE FROM sector_member_map WHERE sector_code='803041k' AND trade_date=?", [d2])
        db.execute("""INSERT INTO sector_member_map
                      SELECT trade_date, level, '803041k', '更新名称', parent_sector_id, symbol, source
                      FROM sector_member_map WHERE trade_date=? AND sector_name='商业航天'""", [d2])
        db.execute("""INSERT INTO sector_member_map
                      SELECT trade_date, level, 'OTHER', '更新名称', parent_sector_id, symbol, source
                      FROM sector_member_map WHERE trade_date=? AND sector_name='端侧AI芯片'""", [d2])
        dated = membership_timeline(db, [d1, d2])
        assert dated[d1]["803041k"]["sector_name"] == "光通信"
        assert "OTHER" not in dated[d1] and dated[d1]["803041k"]["members"].isdisjoint(dated[d2]["803041k"]["members"])
        assert resolve_sector_def({"CONCEPT": dated[d2]}, "更新名称", "CONCEPT")[2] is None
        after = get_sector_history_payload(db, "803041k", level="CONCEPT", days=15, trade_date=d2)
        assert before["series"] and before["series"] == after["series"][:-1]
    finally:
        db.close()


def test_verified_close_cannot_be_rewritten_and_review_is_personal() -> None:
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.auth.security import get_current_user
    from app.domains.sector.archive import capture_close
    from app.routes.themes import router
    from app.routes.workspace import router as workspace
    from app.storage.duckdb_client import get_db
    db = _seed_theme_db()
    app = FastAPI()
    app.include_router(router)
    app.include_router(workspace)
    user = SimpleNamespace(user_id="owner-1", role="user")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    td = "2026-11-16"
    at = datetime(2026, 11, 16, 15, 20, tzinfo=ZoneInfo("Asia/Shanghai"))
    codes = {r[0] for r in db.fetchall_tuples("SELECT symbol FROM stock_directory")}
    params = {"level": "CONCEPT", "sector_code": "803041k", "trade_date": td}
    url = "/user/workspace/sector-cases"
    try:
        with TestClient(app) as client:
            replay = client.get("/themes/decision", params=params).json()
            assert not replay["archived"]
            assert replay["decision"]["confirmed"][0]["state"] == "unknown"
            assert not capture_close(db, at, {"300308.SZ"})
            assert capture_close(db, at, codes) >= 2
            original = client.get("/themes/decision", params=params).json()
            assert original["archived"] and original["member_date"] == td
            assert original["digest"] != replay["digest"]
            db.execute("UPDATE screener_daily_snapshot SET pct_chg=-9.9 WHERE trade_date=?", [td])
            assert not capture_close(db, at, codes)
            fresh = client.get("/themes/decision", params=params).json()
            assert original == fresh
            review = {**params, "revision": 0, "outcome": "miss", "reason": "threshold", "note": "当时广度不足"}
            assert client.post(url, json={**review, "digest": replay["digest"]}).status_code == 409
            review["digest"] = original["digest"]
            assert client.post(url, json=review).status_code == 200
            assert client.post(url, json=review).status_code == 409
            assert client.post(url, json={**review, "revision": 1, "outcome": "confirmed"}).status_code == 200
            assert client.get(url, params=params).json()[1]["snapshot"] == original
            user.user_id = "owner-2"
            assert client.get(url).json() == []
            assert client.post(url, json={**review, "user_id": "owner-1"}).status_code == 422
            user.user_id = "user-demo-trader"
            assert client.post(url, json=review).status_code == 403
    finally:
        db.close()


def test_archived_ranking_curve_and_members_survive_a_late_revision() -> None:
    from datetime import UTC, datetime

    from app.domains.sector.archive import capture_close, read_closes, read_universe
    from app.domains.sector.audit import audit

    db = _seed_theme_db()
    td, code = "2026-11-16", "803041k"
    at = datetime(2026, 11, 16, 7, 5, tzinfo=UTC)
    try:
        symbols = {r[0] for r in db.fetchall_tuples("SELECT symbol FROM stock_directory")}
        assert capture_close(db, at - timedelta(seconds=1), symbols) == 0
        assert capture_close(db, at - timedelta(days=1), symbols) == 0
        assert capture_close(db, at.replace(tzinfo=None), symbols) == 0
        assert not read_universe(db, td)
        assert capture_close(db, at, symbols)
        assert read_closes(db, td, td, "CONCEPT", only="missing") == {td: {}}

        def read():
            board = get_dual_engine_sector_board(db, trade_date=td)
            sector = next(s for s in board["sectors"] if s["sector_code"] == code)
            history = get_sector_history_payload(db, code, trade_date=td, days=15)
            assert history["series"][-1]["archived"]
            assert history["series"][-1]["pct_chg"] == sector["avg_pct"]
            assert sector["sparkline"] == [r["cum_pct"] for r in history["series"]]
            members = get_sector_constituents(db, "光通信", trade_date=td)
            assert members["eligible_count"] == len(members["items"]) == 5
            assert members["items"][0]["price"] == sector["core_leaders"][0]["price"]
            return history["series"], members, audit(db, "CONCEPT", code, date.fromisoformat(td))

        original = read()
        db.execute("UPDATE screener_daily_snapshot SET close=3,pct_chg=-8 WHERE trade_date=?", [td])
        db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=NULL WHERE trade_date=?", [td])
        db.execute("UPDATE sector_member_map SET sector_name='修订名称' WHERE trade_date=?", [td])
        db.execute("DELETE FROM sector_member_map WHERE trade_date=? AND symbol='603083.SH'", [td])
        db.execute("UPDATE stock_directory SET industry='后来的行业'")
        assert not capture_close(db, at, symbols)
        assert read() == original
    finally:
        db.close()


def test_member_lookback_cannot_skip_a_missing_session() -> None:
    db = _seed_theme_db()
    try:
        symbol = "300308.SZ"
        db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date='2026-11-13' AND symbol=?", [symbol])
        members = get_sector_constituents(db, "803041k", focus=[symbol])
        assert members["eligible_count"] == 5 and len(members["items"]) == 1
        row = members["items"][0]
        assert not row["has_ret_5d"] and not row["has_vol_5d"]
    finally:
        db.close()


def test_latest_board_and_exact_time_machine_do_not_share_date_fallback() -> None:
    db = _seed_theme_db()
    try:
        day, after = "2026-11-16", "2026-11-17"
        latest = get_dual_engine_sector_board(db, as_of=after, include_members=True)
        assert latest["trade_date"] == day and latest["membership"]
        earlier = get_dual_engine_sector_board(db, as_of="2026-11-13")
        assert earlier["trade_date"] == "2026-11-13" and earlier["sectors"]
        assert not get_dual_engine_sector_board(db, as_of="2026-11-13", trade_date=day)["sectors"]
        assert not get_dual_engine_sector_board(db, trade_date=after)["sectors"]
        assert not get_mainlines_compare_payload(db, trade_date=after)["mainlines"]
        assert not get_sector_history_payload(db, "803041k", trade_date=after)["series"]
        assert not get_sector_constituents(db, "803041k", trade_date=after)["items"]
    finally:
        db.close()
