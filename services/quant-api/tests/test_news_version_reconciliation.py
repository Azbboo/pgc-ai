"""Regression tests for corrected searches, delayed release clocks and worker recovery."""

from datetime import date
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.cross_market.subtheme_pulse import catalyst_counts
from app.domains.market import sessions
from app.domains.monitor.overnight import overnight
from app.domains.sector.catalysts import available_news
from app.domains.sector.connections import verified_news
from app.domains.sector.history_service import _load_sector_catalysts
from app.domains.trading_agent import collector_service as collector
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_synthesis
from app.domains.trading_agent.archive_reads import dated_public_items, query_intel_raw_feed
from app.storage.duckdb_client import DuckDBClient
from tests.test_public_news_versions import DAY, SYMBOL, article, at, utc

CORRECTION = "更正，相关订单尚未确认，涉及主体为 002439"
REPLACEMENT = "002439.SZ"


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


def save(db, story, clock):
    story.observed_utc = utc(clock)
    return collector._persist_raw_items_and_bridge(db, [story], observed_by_collector=True)


def assert_corrected_search(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("10:20"))
    old = article(summary="光模块订单已获确认 002268", symbols=[SYMBOL])
    old.atlas_tracks = ["optical"]
    old.themes = ["AI_COMPUTE"]
    new = article(summary=CORRECTION, symbols=[REPLACEMENT])
    new.atlas_tracks = ["security"]
    new.category = "ANNOUNCEMENT"
    assert save(db, old, "08:10") == save(db, new, "10:10") == 1

    # A local copy without the usual ag_ prefix must not revive an obsolete public story.
    db.execute(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,title,summary,symbols_json,themes_json,created_at)
           VALUES ('legacy',?,?,?,'[]','[]',?)""",
        [DAY, old.title, old.summary, utc("08:11")],
    )

    def ids(**kw):
        return [r["item_id"] for r in query_intel_raw_feed(db, read_only=True, **kw)]

    assert ids() == ids(q="002439") == ids(track_key="security") == [new.item_id]
    assert not ids(q="002268") and not ids(q="光模块")
    assert not ids(category="FLASH") and not ids(track_key="optical")
    assert ids(evidence_ids=[old.item_id]) == ids(known_at=at("08:45"), q="光模块") == [old.item_id]
    assert not ids(evidence_ids=[new.item_id], known_at=at("08:45"))
    assert not ids(evidence_ids=[])
    day = date.fromisoformat(DAY)
    sector = dict(level="CONCEPT", members=[SYMBOL], sector_code="AI_COMPUTE")
    assert not verified_news(db, sector, day)
    result = verified_news(db, {**sector, "members": [REPLACEMENT]}, day)
    assert len(result) == 1 and result[0]["symbols"] == [REPLACEMENT]
    later = article(summary="光模块", symbols=[SYMBOL])
    assert save(db, later, "15:01") == 1
    assert not verified_news(db, sector, day)


def test_search_and_sector_links_filter_only_after_ranking(db, monkeypatch):
    assert_corrected_search(db, monkeypatch)


def test_local_only_search_uses_latest_visible_title(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("10:20"))
    db.executemany(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,title,summary,symbols_json,themes_json,created_at)
           VALUES (?,?,'公告',?,'[]','[]',?)""",
        [("a", DAY, "光模块", utc("08:10")), ("b", DAY, CORRECTION, utc("10:10"))],
    )
    assert not query_intel_raw_feed(db, read_only=True, q="光模块")
    assert query_intel_raw_feed(db, read_only=True, known_at=at("08:45"))[0]["item_id"] == "a"
    assert query_intel_raw_feed(db, read_only=True, q="002439")[0]["item_id"] == "b"


def assert_clock_repair(db, monkeypatch, first_reader=None):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("18:01"))
    original = article()
    original.published_at = utc("08:10")
    original.release_utc = None
    assert save(db, original, "08:10") == 1
    invalid = article()
    invalid.release_utc = utc("08:20")
    assert not save(db, invalid, "08:15")
    assert not db.fetch_scalar("SELECT count(*) FROM intel_release_times")
    assert db.fetch_scalar("SELECT pub_time FROM intel_catalyst_news") == ""
    assert not save(first_reader or db, article(), "08:20")
    assert not save(db, article(), "08:30")
    other = article()
    other.release_utc = utc("07:00")
    assert not save(db, other, "08:40")
    assert db.fetchall_tuples("SELECT item_id,created_at,published_at FROM intel_raw_items") == [
        (original.item_id, utc("08:10"), utc("08:10"))
    ]
    assert db.fetchall_tuples("SELECT item_id, released_at, first_seen FROM intel_release_times") == [
        (original.item_id, utc("08:00"), utc("08:20"))
    ]
    assert db.fetchall_tuples("SELECT created_at, pub_time FROM intel_catalyst_news") == [
        (utc("08:10"), "08:00")
    ]
    for when, expected in [("08:15", 0), ("08:19:59", 0), ("08:20", 1), ("08:45", 1)]:
        cutoff = at(when)
        assert len(dated_public_items(db, DAY, cutoff)) == expected
        assert len(query_intel_raw_feed(db, read_only=True, known_at=cutoff)) == expected
        assert catalyst_counts(db, DAY, cutoff)["SUB:CYBERSEC"] == expected
        assert len(overnight(db, cutoff, [date(2026, 12, 16)])["items"]) == expected
        monkeypatch.setattr(sessions, "now_cn", lambda cutoff=cutoff: cutoff)
        assert len(available_news(db, [DAY])[DAY]) == expected
        monkeypatch.setattr(sessions, "now_cn", lambda: at("18:01"))


def test_repair_does_not_backdate_or_overwrite_the_clock(db, monkeypatch):
    assert_clock_repair(db, monkeypatch)
    with patch.object(db, "executemany", wraps=db.executemany) as write:
        assert not save(db, article(), "08:50")
        write.assert_not_called()


async def test_live_and_offline_briefs_keep_a_repaired_release(db, monkeypatch):
    monkeypatch.setattr(collector, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "get_hotmoney_panoramic_review", lambda *a, **kw: {})
    monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **kw: [])
    feed = Mock()
    monkeypatch.setattr(collector, "collect_public_feeds", feed)
    for clock in ("08:10", "08:20", "08:30", "18:01"):
        monkeypatch.setattr(sessions, "now_cn", lambda clock=clock: at(clock))
        story = article()
        if clock == "08:10":
            story.release_utc = None
            story.published_at = utc(clock)
        feed.return_value = ([story], {})
        result = await daily.run_scheduled_slot(
            db,
            trade_date=DAY,
            slot_kind="PREMARKET_0845",
            bypass_lock=True,
            offline_only=clock == "18:01",
            settings=Settings(_env_file=None),
        )
        if clock == "08:10":
            assert not db.fetch_scalar("SELECT count(*) FROM intel_release_times")
            continue
        assert result["catalysts_count"] == 1
        assert story.title in db.fetch_scalar(
            "SELECT summary_md FROM agent_daily_briefs WHERE brief_id=?", [result["brief_id"]]
        )
        assert db.fetchall_tuples("SELECT first_seen FROM intel_release_times") == [(utc("08:20"),)]
    assert feed.call_count == 3


def assert_worker_recovery(writer, reader, monkeypatch):
    original = article(summary="光模块订单落地")
    original.themes = ["AI算力与光模块"]
    assert save(writer, original, "08:10") == 1
    corrected = article(summary="更正，取消前述订单")
    assert reader.read_only and not writer.read_only
    assert save(reader, corrected, "08:25") == 1
    assert not reader.fetch_scalar("SELECT count(*) FROM intel_catalyst_news")
    assert writer.fetch_scalar("SELECT count(*) FROM intel_catalyst_news") == 1
    for when in ("09:40", "09:50"):
        repeat = article(summary=corrected.summary)
        repeat.themes = ["AI算力与光模块"]  # Recomputed tags must not displace the archived correction.
        repeat.release_utc = utc("09:00")
        assert not save(writer, repeat, when)
        assert repeat.item_id == corrected.item_id
        assert writer.fetchall_tuples(
            "SELECT summary, created_at, pub_time FROM intel_catalyst_news ORDER BY created_at"
        ) == [(original.summary, utc("08:10"), "08:00"), (corrected.summary, utc("08:25"), "08:00")]
    assert writer.fetchall_tuples(
        "SELECT item_id,first_seen FROM intel_release_times ORDER BY first_seen"
    ) == [(original.item_id, utc("08:10")), (corrected.item_id, utc("08:25"))]
    for when, story in [
        ("08:20", original),
        ("08:25", corrected),
        ("09:40", corrected),
        ("17:30", corrected),
    ]:
        monkeypatch.setattr(sessions, "now_cn", lambda when=when: at(when))
        rows = available_news(writer, [DAY])[DAY]
        assert [row["summary"] for row in rows] == [story.summary]
        assert bool(_load_sector_catalysts(writer, "算力", "", DAY)) == (story is original)


def test_worker_recreates_a_missing_web_bridge_without_new_raw_rows(db):
    story = article()
    story.source_tier = "WEB_SEARCH"
    assert save(db, story, "08:25") == 1
    db.execute("DELETE FROM intel_catalyst_news")
    assert not save(db, story, "09:40")
    assert not save(db, story, "09:50")
    assert db.fetchall_tuples("SELECT created_at,pub_time FROM intel_catalyst_news") == [
        (utc("08:25"), "08:00")
    ]
    assert not db.fetch_scalar("SELECT count(*) FROM intel_release_times")


@pytest.mark.parametrize("finished,expected", [("08:45", 1), ("08:45:01", 0)])
async def test_search_rechecks_cutoff_after_feed(db, monkeypatch, finished, expected):
    now = at("08:44")

    def feed(day):
        nonlocal now
        now = at(finished)
        return [], {}

    search = AsyncMock(return_value=([], {}))
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
    monkeypatch.setattr(collector, "collect_public_feeds", feed)
    monkeypatch.setattr(collector, "search_web_intel", search)
    await collector.collect_multilayer_intel(
        db, trade_date=DAY, cutoff_cn=at("08:45"), query="网安", include_web_search=True
    )
    assert search.await_count == expected
