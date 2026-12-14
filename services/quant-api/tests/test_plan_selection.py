"""Q152-1: historical selection is distinct from the current risk review."""

import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.domains.review.trade_plans import journal_plans
from app.domains.screener.selection import SelectionRef, capture_selection
from app.domains.screener.service import reanalyze_research_pool
from app.domains.sector.radar_service import get_sector_constituents
from app.services.research_pool_service import add_and_analyze_pool
from tests.test_shared_market_cycle import db as db

DAY = "2026-11-23"
A, B, C = "600410.SH", "600411.SH", "600419.SH"
OWNER = "reviewer"


def ref(**opts):
    return SelectionRef(
        **{
            "source": "theme",
            "day": DAY,
            "sector": "C10",
            "level": "CONCEPT",
            "compared": [B, A],
            "reason": "错误外部文本",
            "filters": {"horizon": "20", "track": "trend", "metric": "amount_yi"},
            **opts,
        }
    )


@pytest.fixture
def selection_db(db):
    db.execute(
        """INSERT INTO users(user_id,username,display_name,password_hash)
        VALUES (?, ?, ?, 'disabled')""",
        [OWNER, OWNER, OWNER],
    )
    db.execute("INSERT INTO theme_members_cache VALUES (?,'C10',?)", [DAY, json.dumps([A, B])])
    db.execute(
        """INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name)
      VALUES (?,'C10','当日板块'),('2026-11-24','C10','次日名称')""",
        [DAY],
    )
    for i, s in enumerate([A, B, C]):
        db.execute(
            "INSERT INTO stock_directory(symbol,code,name,industry) VALUES (?,?,?,'元器件')",
            [s, s[:6], "样本" + str(i)],
        )
        for d in (16, 17, 18, 19, 20, 23, 24):
            value = 10 + i + (d - 16) * i
            db.execute(
                """INSERT INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi,adj_factor)
            VALUES(?,?,?,?,?,?,?,10,?,100,12,1)""",
                [f"2026-11-{d}", s, "样本" + str(i), value, value, value, value, i],
            )
    return db


def test_save_same_day_roles_then_reanalyze_without_rewriting_history(selection_db):
    db = selection_db
    board = get_sector_constituents(db, "C10", trade_date=DAY)
    [added] = add_and_analyze_pool(db, OWNER, [A], source_tag="板块研究", selection=ref())
    record = added["ai_summary"]["selection"]
    assert [p["symbol"] for p in record["peers"]] == [B, A]
    assert record["peers"][0]["price"] == 18 and not record["partial"]
    assert record["sector_name"] == "当日板块" and record["day"] == DAY
    assert record["basis"] == next(r["note"] for r in board["items"] if r["symbol"] == A)
    assert "错误外部文本" not in str(record)
    with pytest.raises(HTTPException) as exc:
        add_and_analyze_pool(db, OWNER, [A], selection=ref(compared=[]))
    assert exc.value.status_code == 409
    db.execute("DELETE FROM theme_members_cache")
    reanalyze_research_pool(db, OWNER)
    [plan] = journal_plans(db, OWNER)
    assert plan["selection"] == {**record, "analysis_day": "2026-11-24"}
    assert not journal_plans(db, "someone-else")


def test_wrong_peer_unknown_sector_or_fallback_day_does_not_form_a_plan(selection_db):
    db = selection_db
    for selection in [
        ref(compared=[A, C]),
        ref(day="2026-11-22"),
        ref(sector="当日板块"),
        ref(compared=[B, C]),
        ref(day="2099-10-02"),
    ]:
        with pytest.raises(HTTPException) as exc:
            add_and_analyze_pool(db, OWNER, [A], selection=selection)
        assert exc.value.status_code in (409, 422)
    assert not journal_plans(db, OWNER)
    assert not db.fetch_scalar("SELECT COUNT(*) FROM user_research_pool")
    for opts in [
        {"compared": [A, A]},
        {"filters": {"redirect": "test"}},
        {"sector": "//outside"},
        {"compared": [B]},
    ]:
        with pytest.raises(ValidationError):
            ref(**opts)


def test_select_from_screener_separates_comment_and_price(selection_db):
    saved = capture_selection(
        selection_db,
        [B],
        SelectionRef(source="screener", day=DAY, reason="个人判断", filters={"sort": "volume"}),
    )
    assert saved["close"] == 18 and saved["reason"] == "个人判断"
    assert "basis" not in saved
    with pytest.raises(HTTPException):
        add_and_analyze_pool(selection_db, OWNER, [A], selection=SelectionRef(source="research", day=DAY))
    assert not journal_plans(selection_db, OWNER)


def test_selection_carries_a_valid_intraday_cursor_only(selection_db):
    filters = dict(horizon="intraday", at="09:31", sort="amount", track="short",
                   metric="pct_chg", tier="0", order="desc")
    evidence = capture_selection(selection_db, [A], ref(filters=filters))
    assert evidence["filters"] == filters
    for minute in ("09:25", "9:30", "11:31", "13:01:00", "15:01", "bad"):
        with pytest.raises(ValidationError):
            ref(filters={**filters, "at": minute})
    with pytest.raises(ValidationError):
        ref(filters={**filters, "horizon": "20"})
