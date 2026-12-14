"""No lookahead, invented board timing or substitute price for incomplete personal research."""

from datetime import date, timedelta

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.intel.clip_evidence import cross_check, outcomes
from app.domains.intel.clip_service import get_author_scorecard
from app.domains.screener.pool_analysis import analyze_pool_stock
from app.services.research_pool_service import add_and_analyze_pool
from app.storage.duckdb_client import DuckDBClient

SYM = "600410.SH"
DAYS = [str(date(2026, 11, 2) + timedelta(days=n)) for n in range(18) if n % 7 < 5]


def snapshot(db, days):
    db.executemany(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
           VALUES (?,?, '样本',10,13,9,?,10,1,100,1)""",
        [(day, SYM, 10 + i / 10) for i, day in enumerate(days)],
    )


@pytest.fixture
def db(tmp_path):
    db = DuckDBClient(tmp_path / "dates.duckdb", DEFAULT_SCHEMA_PATH)
    yield db
    db.close()


def test_source_tag_cannot_make_price_or_board(db):
    item = add_and_analyze_pool(db, "reader", [SYM, SYM], source_tag="首板后回调", emit_audit=False)[0]
    assert item["ai_grade"] == "PENDING" and item["strike_low"] is None and item["stop_price"] is None
    assert item["ai_summary"]["price"] is None and item["peak_chip"] is None and item["tp1_price"] == 0
    snapshot(db, DAYS)
    regular = analyze_pool_stock(db, SYM, "首板后回调")
    assert regular["ai_grade"] != "PENDING" and "首板" not in regular["pattern_label"]
    db.execute(
        """INSERT INTO limit_pool_history
        (trade_date,symbol,name,limit_type,is_break,limit_times,first_time,close)
        VALUES (?,?, '样本','u',FALSE,1,NULL,11)""",
        [DAYS[-1], SYM],
    )
    board = analyze_pool_stock(db, SYM)
    assert "首板" in board["pattern_label"] and "14:30" not in str(board)
    db.execute("UPDATE limit_pool_history SET trade_date=?,limit_times=2", [DAYS[-3]])
    db.execute("UPDATE screener_daily_snapshot SET close=12 WHERE trade_date=?", [DAYS[-3]])
    assert "首板" not in analyze_pool_stock(db, SYM, "首板回调")["pattern_label"]
    db.execute("UPDATE limit_pool_history SET limit_times=1")
    assert "首板后" in analyze_pool_stock(db, SYM)["pattern_label"]
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=0 WHERE trade_date=?", [DAYS[-3]])
    assert "首板后" not in analyze_pool_stock(db, SYM)["pattern_label"]


def test_cross_check_and_posterior_observations_are_for_exact_days(db):
    snapshot(db, DAYS)
    mention = {SYM: {"stance": "PULLBACK", "logic": "回调", "name": "样本"}}
    first = cross_check(db, mention, DAYS[0])[0]
    assert first["mention_price"] == 10 and "1.50" not in first["cross_reason"]
    assert cross_check(db, mention, "2026-10-01")[0]["mention_price"] is None
    ref = [{"symbol": SYM, "trade_date": DAYS[0]}]
    row = outcomes(db, ref)[SYM, DAYS[0]]
    assert row["ret_3d_pct"] == 3 and row["ret_5d_pct"] == 5 and row["latest_ret_pct"] == len(DAYS) - 1
    db.execute("UPDATE screener_daily_snapshot SET symbol='000001.SZ' WHERE trade_date=?", [DAYS[3]])
    row = outcomes(db, ref)[SYM, DAYS[0]]
    assert row["ret_3d_pct"] is None and row["ret_5d_pct"] == 5


def test_author_platform_isolation_and_three_day_denominator(db):
    snapshot(db, DAYS[:4])
    for i, (day, platform) in enumerate([(DAYS[0], "甲"), (DAYS[0], "甲"), (DAYS[2], "乙")]):
        db.execute(
            """INSERT INTO intel_clips
          (clip_id,user_id,trade_date,source_platform,author_name,title,raw_text,ai_summary)
          VALUES (?,'reader',?,?,'小张','原帖','文字','摘录')""",
            [str(i), day, platform],
        )
        db.execute(
            """INSERT INTO intel_clip_mentions
           (mention_id,clip_id,user_id,trade_date,symbol,name,stance,mention_price)
           VALUES (?,?,'reader',?,?,'样本','BULL',99)""",
            [str(i), str(i), day, SYM],
        )
    first, second = get_author_scorecard(db, "reader")
    assert first["platforms"] == ["甲"] and first["evaluated_count"] == 1 and first["avg_ret_3d_pct"] == 3
    assert second["win_rate_pct"] is None and second["evaluated_count"] == 0
    assert not get_author_scorecard(db, "other")
