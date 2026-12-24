"""Point-in-time assertions for old links and the market data worker."""

from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.intel.boards_service import get_daily_lhb_board
from app.domains.market import sessions
from app.domains.screener.lifecycle_service import _calc_watch_days, _load_v3_market_and_theme_ctx
from app.domains.screener.theme_hydrator import hydrate_theme_daily_flow, hydrate_theme_kpl_members
from app.services import theme_radar_service as radar
from app.storage.duckdb_client import DuckDBClient

TD = "2026-11-13"
DAYS = [str(date(2026, 11, 2) + timedelta(days=i)) for i in range(12) if i % 7 < 5]
SYM = "600410.SH"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 11, 16, 16, tzinfo=sessions.CN))
    cfg = Mock()
    cfg.has_meoz_api_key.return_value = False
    monkeypatch.setattr(radar, "get_settings", lambda: cfg)
    with_db = DuckDBClient(tmp_path / "test.duckdb", DEFAULT_SCHEMA_PATH)
    yield with_db
    with_db.close()


def test_empty_day_has_no_assumed_counts(db):
    board = radar.get_theme_radar_board(db)
    assert board["trade_date"] == "" and board["market_summary"]["zt_count"] is None
    detail = radar.get_theme_detail(db, "X")
    assert detail["hot_count"] is None and detail["catalysts"] == []
    assert all(v is None for v in detail["stats"].values())


def test_archive_no_invented_speed_or_counts_and_history_cannot_see_tomorrow(db):
    db.execute(
        """INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name,pct_chg,mf_net_yi)
        VALUES (?,'X','题材样本',1.5,0)""",
        [TD],
    )
    db.execute("""INSERT INTO theme_members_cache VALUES (?, 'X','["600410.SH"]')""", [TD])
    db.executemany(
        """INSERT INTO intel_catalyst_news
        (news_id,trade_date,pub_time,title,symbols_json,themes_json,created_at)
        VALUES (?,?,'10:00',?,'["600410.SH"]','[]',?)""",
        [
            ("on-time", TD, "开盘快讯", "2026-11-13 02:05:00"),
            ("late", TD, "事后补记", "2026-11-13 07:05:00"),
            ("future", "2026-11-16", "下周快讯", "2026-11-16 02:05:00"),
        ],
    )
    db.execute(
        """INSERT INTO intel_hot_ranks(trade_date,source,symbol,code,name,rank_num)
        VALUES ('2026-11-16','day',?,'600410','样本',1)""",
        [SYM],
    )
    board = radar.get_theme_radar_board(db)
    t = board["themes"][0]
    assert t["main_net_yi"] == 0 and t["pct_chg"] == 1.5
    for k in ("amount_yi", "chg_speed", "strength", "cum_5d_pct", "zt_count"):
        assert t[k] is None
    assert [c["news_id"] for c in board["catalyst_feed"]] == ["on-time"]
    detail = radar.get_theme_detail(db, "X")
    assert [c["news_id"] for c in detail["catalysts"]] == ["on-time"]
    assert detail["hot_count"] is None and detail["hot_stocks"] == []
    db.execute(
        """INSERT INTO intel_hot_ranks(trade_date,source,symbol,code,name,rank_num)
        VALUES (?,'day',?,'600410','样本',1)""",
        [TD, SYM],
    )
    detail = radar.get_theme_detail(db, "X")
    assert detail["hot_count"] == 1
    db.execute(
        """INSERT INTO intel_lhb_summary(trade_date,symbol,name) VALUES ('2026-11-16',?,'样本')""", [SYM]
    )
    assert not get_daily_lhb_board(db, TD)["items"]


def test_minutes_keep_observed_zero_and_leave_gaps(monkeypatch, db):
    def minute(code, at, value, td=TD):
        return {"theme_symbol": code, "trademin": at, "pct_chg": value, "tradedate": td}

    monkeypatch.setattr(
        radar,
        "_fetch_real_theme_bundle",
        lambda *_: {
            "trade_date": TD,
            "themes_daily": [minute("X", "0930", 1), minute("Y", "0930", 3)],
            "themes_minute": [
                minute("X", "0930", 0),
                minute("Y", "0935", 2),
                minute("X", "0940", 3),
                minute("X", "0935", 5, "2026-11-16"),
                minute("X", "1235", 2),
            ],
        },
    )
    curves = radar.get_theme_detail(db, "X")["intraday"]
    assert curves["minutes"] == ["09:30", "09:35", "09:40"]
    assert curves["curves"][0]["points"] == [0, None, 3]
    assert curves["curves"][1]["points"] == [None, 2, None]


def test_flow_day_filtered_exact_zero_and_partial_recovery(db):
    adapter = Mock()

    def daily(td, **_):
        return [
            {"theme_symbol": "X", "tradedate": td, "pct_chg": 1, "up_num": 17},
            {"theme_symbol": "Y", "tradedate": td, "main_net_amount": 0, "mf_net": 1e8, "zt_cnt": 0},
            {"theme_symbol": "Z", "tradedate": "2026-11-16", "pct_chg": 10},
            {"theme_symbol": "W", "pct_chg": 10},
        ]

    adapter.fetch_themedaily_jx.side_effect = daily
    adapter.fetch_themefundflow_jx.return_value = [
        {"theme_symbol": "X", "tradedate": "2026-11-16", "net_amount": 1e8}
    ]
    assert hydrate_theme_daily_flow(db, adapter, DAYS[:6] + DAYS[7:], DAYS) == 18

    def read(code):
        return db.fetchone_dict(
            "SELECT * FROM theme_daily_flow WHERE trade_date=? AND theme_code=?", [TD, code]
        )

    x, y = read("X"), read("Y")
    assert x["mf_net_yi"] is None and x["zt_cnt"] is None and x["amount_yi"] is None
    assert y["mf_net_yi"] == y["zt_cnt"] == 0 and y["pct_chg"] is None
    assert x["above_ma10"] is None and x["cum_5d_pct"] is None
    assert radar.get_theme_radar_board(db)["themes"][0]["cum_5d_pct"] is None
    assert hydrate_theme_daily_flow(db, adapter, [DAYS[6]], DAYS) == 2
    x, y = read("X"), read("Y")
    assert x["above_ma10"] is True and x["cum_5d_pct"] == 5.1
    assert y["above_ma10"] is None and y["cum_5d_pct"] is None
    assert radar.get_theme_radar_board(db)["themes"][0]["cum_5d_pct"] == 5.1


def test_no_redating_or_future_member_names_and_real_watch_sessions(db):
    assert _calc_watch_days("2026-09-30", "2026-10-08") == 1
    db.execute("""INSERT INTO theme_members_cache VALUES ('2026-11-12', 'X','["600410.SH"]')""")
    db.execute("""INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name,above_ma10,mf_net_yi)
        VALUES ('2026-11-16','X','新名称',TRUE, 5)""")
    adapter = Mock()
    adapter.fetch_thememembers_jx.return_value = [
        {"theme_symbol": "X", "tradedate": "2026-11-12", "symbols": [SYM]}
    ]
    assert hydrate_theme_kpl_members(db, adapter, TD) == 0
    # Fewer than 50 valid themes from upstream must not overwrite/write members.
    adapter.fetch_thememembers_jx.return_value = [
        {"theme_symbol": "X", "tradedate": TD, "symbols": [SYM, "BAD", ""]}
    ]
    assert hydrate_theme_kpl_members(db, adapter, TD) == 0
    adapter.fetch_thememembers_jx.return_value = [
        {"theme_symbol": "X", "tradedate": TD, "symbols": [SYM, "BAD", ""]},
        *[
            {"theme_symbol": f"T{i:03d}", "symbols": [f"{600000 + i:06d}.SH"]}
            for i in range(1, 50)
        ],
    ]
    assert hydrate_theme_kpl_members(db, adapter, TD) == 50
    assert db.fetch_scalar("SELECT theme_name FROM theme_kpl_members WHERE theme_code='X'") == "X"
    assert _load_v3_market_and_theme_ctx(db, [SYM], TD) == (None, {})
    assert _load_v3_market_and_theme_ctx(db, [SYM], "2026-11-16") == (None, {})
