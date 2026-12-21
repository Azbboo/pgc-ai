from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources.public_feeds import _reported_release
from app.domains.monitor.discovery_feed import DiscoveryChoice, decide, read_feed
from app.domains.monitor.market_shifts import CN, shifts
from app.domains.monitor.overnight import overnight
from app.domains.monitor.preferences import PreferenceChange, change_preferences
from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.storage.duckdb_client import DuckDBClient

NOW = datetime(2026, 12, 8, 8, 56, tzinfo=CN)


def sector(db, day, number, rises):
    for i in range(6):
        sym = f"600{number:02d}{i}.SH"
        db.execute(
            """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
               VALUES (?,'CONCEPT',?,?,?)""",
            [day, f"test{number}", f"方向{number}", sym],
        )
        if i == 5:
            continue
        delta = 2 if i < rises else -2
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol)
               VALUES (?,?,'观察',10,11,9,?,10,?,100)""",
            [day, sym, 10 + 0.1 * delta, delta],
        )


@pytest.fixture
def db():
    data = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for i in range(5):
        sector(data, "2026-12-04", i, 1)
        sector(data, "2026-12-07", i, 4)
        if i != 2:
            data.execute(
                "INSERT INTO user_watchlists(user_id,symbol) VALUES ('first',?)", [f"600{i:02d}0.SH"]
            )
    yield data
    data.close()


def action(item, choice, note=""):
    return DiscoveryChoice(
        event_id=item["id"],
        receipt=item["receipt"],
        revision=item["revision"],
        choice=choice,
        comment=note,
    )


def test_mixed_kpl_membership_and_legacy_sector_link(db):
    days = [date(2026, 12, 7), date(2026, 12, 4)]
    db.execute("""UPDATE sector_member_map SET sector_code=
        CASE WHEN trade_date='2026-12-07' THEN 'kPl:801519k' ELSE '801519k' END
        WHERE sector_code='test1'""")
    db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
        SELECT trade_date,level,'801519k',sector_name,symbol FROM sector_member_map
        WHERE sector_code='kPl:801519k' AND symbol='600010.SH'""")
    hits = [r for r in shifts(db, days) if r["title"].startswith("方向1")]
    assert len(hits) == 1 and hits[0]["sector"] == "801519k"
    assert "5/6" in hits[0]["basis"] and len(hits[0]["_members"]) == 5
    board = get_dual_engine_sector_board(db, trade_date=str(days[0]), q="KPL:801519k")
    assert [r["sector_code"] for r in board["sectors"]] == ["801519k"]

    at = NOW.astimezone(UTC).replace(tzinfo=None) - timedelta(hours=2)
    db.execute("""INSERT INTO intel_raw_items(item_id,trade_date,title,url,market,category,source_tier,
        source_name,content_hash,published_at,created_at,themes_json,materiality_passed)
        VALUES ('x',?,'核对事件','https://example.org','CN_A','OVERSEAS','PUBLIC_FEED',
                '来源','x',?,?,'["方向1"]',TRUE)""", [days[0], at, at])
    db.execute("INSERT INTO intel_release_times VALUES ('x','x',?,?)", [at, at])
    assert overnight(db, NOW, days)["items"][0]["sector"] == "801519k"
    db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
        VALUES (?,'CONCEPT','second','方向1','600010.SH')""", [days[0]])
    assert overnight(db, NOW, days)["items"] == []


def test_capped_outside_preference_freeze_and_owner_control(db):
    feed = read_feed(db, "first", now=NOW)
    items = feed["items"]
    assert len(items) == 3 and items[-1]["sector"] == "test2" and not items[-1]["matched"]
    assert "5/6" in items[0]["basis"]
    assert "2026-12-07" == feed["day"]
    task = action(items[0], "follow", "记录当时的个人判断")
    with pytest.raises(HTTPException):
        decide(db, "other", task, now=NOW)
    assert decide(db, "first", task, now=NOW)["revision"] == 1
    with pytest.raises(HTTPException):
        decide(db, "first", task, now=NOW)
    first = read_feed(db, "first", now=NOW)
    assert first["archive"][0]["observation"] is None
    assert not read_feed(db, "other", now=NOW)["archive"]
    assert task.event_id not in {r["id"] for r in first["items"]}
    sector(db, "2026-12-08", 0, 4)
    assert read_feed(db, "first", now=NOW + timedelta(hours=2))["archive"][0]["observation"] is None
    new = read_feed(db, "first", now=NOW + timedelta(hours=7))
    saved = new["archive"][0]
    assert saved["basis"] == items[0]["basis"] and saved["comment"] == task.comment
    assert saved["observation"]["confirmed"] and saved["observation"]["day"] == "2026-12-08"
    decide(db, "first", action(saved, "clear"), now=NOW + timedelta(hours=7))
    assert not read_feed(db, "first", now=NOW + timedelta(hours=7))["archive"]


def test_missing_members_are_not_a_shift_or_an_outcome(db):
    feed = read_feed(db, "first", now=NOW)
    choice = action(feed["items"][0], "wait")
    decide(db, "first", choice, now=NOW)
    sector(db, "2026-12-08", 1, 4)
    sector(db, "2026-12-09", 0, 5)
    checked = read_feed(db, "first", now=NOW + timedelta(days=2))
    first = checked["archive"][0]["observation"]
    assert not first["confirmed"] and first["day"] == "2026-12-08"
    assert not checked["items"]
    db.execute("DELETE FROM sector_member_map WHERE trade_date='2026-12-04'")
    assert not read_feed(db, "other", now=NOW)["items"]


def test_provenance_and_deduplication(db):
    assert _reported_release("2026-12-07T16:00:00") is None
    assert _reported_release("n/a") is None
    assert _reported_release("2026-12-08T00:00:00+08:00") == datetime(2026, 12, 7, 16)
    assert _reported_release("Mon, 07 Dec 2026 11:00:00 -0500") == datetime(2026, 12, 7, 16)
    for i in range(9):
        at = NOW.astimezone(UTC).replace(tzinfo=None) - timedelta(hours=2)
        if i == 4:
            at += timedelta(days=1)
        elif i == 5:
            at -= timedelta(days=1)
        db.execute(
            """INSERT INTO intel_raw_items
              (item_id,trade_date,title,url,market,category,source_tier,source_name,
               content_hash,published_at,created_at,themes_json,materiality_passed)
              VALUES (?,'2026-12-07',?,?,?,?,?,'来源',?,?,?,'["方向1"]',TRUE)""",
            [
                str(i),
                "核对事件" if i < 2 else f"排除{i}",
                "wrong" if i == 8 else "https://example.org/news",
                "US" if i == 6 else "CN_A",
                "CLIP" if i == 2 else "OVERSEAS",
                "WEB_SEARCH" if i == 3 else "PUBLIC_FEED",
                str(i),
                at,
                at,
            ],
        )
        if i != 7:
            db.execute("INSERT INTO intel_release_times VALUES (?,?,?,?)", [str(i), str(i), at, at])
    answer = read_feed(db, "first", now=NOW)["overnight"]
    assert answer["start"] == "2026-12-07T07:00:00+00:00"
    assert len(answer["items"]) == 1 and answer["items"][0]["repeats"] == 2
    assert answer["items"][0]["sector"] == "test1"
    change_preferences(
        db,
        "first",
        PreferenceChange.model_validate(
            {
                "market": "CN_A",
                "action": "configure",
                "settings": {"discoveries": 0},
                "revision": 0,
            }
        ),
    )
    assert not read_feed(db, "first", now=NOW)["items"]
