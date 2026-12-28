from datetime import UTC, date, datetime, timedelta

import pytest

from app.domains.review.auction_plans import opening_book
from tests.test_plan_versions import PLAN, SYMBOL, TERMS, change
from tests.test_plan_versions import desk as desk

DAY = date(2026, 11, 23)
CALL = datetime(2026, 11, 23, 1, 15, tzinfo=UTC)


def commit_at(desk, at, **changes):
    client, user, db = desk
    assert change(client, **changes).status_code == 200
    db.execute(
        "UPDATE user_plan_versions SET recorded_at=? WHERE user_id=? AND revision=?",
        [at.replace(tzinfo=None), user.user_id, changes.get("revision", 0) + 1],
    )


def auction(db, price=10):
    db.execute(
        "INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt) VALUES (?,?,?,1000,10000)",
        [DAY, SYMBOL, price],
    )


def test_opening_cutoff_before_first_bid_and_owner_isolation(desk):
    client, user, db = desk
    commit_at(desk, CALL - timedelta(minutes=1))
    commit_at(desk, CALL, revision=1, terms={**TERMS, "goal": "竞价开始后的判断"})
    commit_at(desk, CALL + timedelta(minutes=15), revision=2, action="archive")
    auction(db)
    assert not opening_book(db, "member-b", DAY, CALL).items
    before = opening_book(db, user.user_id, DAY, CALL - timedelta(minutes=2))
    assert not before.items and before.phase == "before"
    pending = opening_book(db, user.user_id, DAY, CALL)
    assert pending.phase == "auction" and pending.items[0].source == "waiting"
    assert not pending.checked and pending.items[0].price is None
    end = opening_book(db, user.user_id, DAY, CALL + timedelta(minutes=90))
    assert end.phase == "ended" and not end.checked and end.items[0].source == "unverified"
    next_day = DAY + timedelta(days=1)
    assert not opening_book(db, user.user_id, next_day, CALL + timedelta(days=1)).items
    response = client.get("/user/plans/auction?day=" + DAY.isoformat())
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert "竞价开始后" not in response.text and response.json()["items"][0]["goal"] == TERMS["goal"]
    assert client.get("/user/plans/auction?day=2099-01-01").status_code == 422


@pytest.mark.parametrize(
    ("price", "position", "delta"),
    [(10, "inside", 0), (7.2, "defense", -10), (12.6, "target", 5), (8.55, "below", -5), (11.55, "above", 5)],
)
def test_price_comparison_requires_volume_and_corroboration(desk, price, position, delta):
    _, user, db = desk
    commit_at(desk, CALL - timedelta(hours=6))
    auction(db, price)
    db.execute(
        "INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg) VALUES (?,?,'样本',?,20,2,10,10,0)", [DAY, SYMBOL, price]
    )

    def get(minutes):
        return opening_book(db, user.user_id, DAY, CALL + timedelta(minutes=minutes)).items[0]

    assert get(9).price is None and get(14).price is None
    a = get(15)
    assert a.source == "matched" and a.price == price
    assert a.position == position and a.difference_pct == delta
    assert a.generation == 1 and a.plan_id == PLAN
    db.execute("UPDATE screener_daily_snapshot SET open=200 WHERE trade_date=?", [DAY])
    assert get(20).source == "mismatch" and get(20).difference_pct is None
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [DAY])
    db.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,symbol,trade_date,is_frozen,created_at,updated_at)
                  VALUES ('frozen',?,?,TRUE,?,?)""",
        [SYMBOL, DAY, CALL.replace(tzinfo=None) + timedelta(minutes=10), CALL.replace(tzinfo=None) + timedelta(minutes=12)],
    )
    assert get(11).price is None and get(12).source == "frozen"
    db.execute("UPDATE daily_auction SET auc_amt=0")
    assert get(12).source == "unverified" and get(12).price is None


def test_calendar_and_absence_are_explicit(desk):
    _, user, db = desk
    commit_at(desk, CALL - timedelta(hours=24))
    assert opening_book(db, user.user_id, DAY, CALL + timedelta(hours=9)).items[0].source == "missing"
    assert opening_book(db, user.user_id, date(2026, 10, 2), CALL).phase == "closed"
    assert opening_book(db, user.user_id, date(2024, 9, 6), CALL).phase == "unknown"
