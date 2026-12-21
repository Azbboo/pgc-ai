"""Regression tests for corrected searches, delayed release clocks and worker recovery."""

from datetime import date
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.research_sources.base import RawIntelRecord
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
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:25"))
    assert not available_news(writer, [DAY])[DAY]  # The stronger correction is not bridged yet.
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


async def assert_withdrawn_order(writer, reader, monkeypatch):
    title = "公司回应市场传闻"
    order = "光模块订单落地"
    withdrawn = "更正，取消前述订单"
    confirmed = "再次确认服务器重大合同中标，业绩预亏修正为业绩预增"
    now = at("08:10")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])

    async def receive(db, clock, summary, score):
        nonlocal now
        now = at(clock)
        story = RawIntelRecord(
            "",
            DAY,
            "PUBLIC_FEED",
            "同花顺快讯",
            "FLASH",
            title,
            summary,
            symbols=[SYMBOL],
            published_at=utc("08:00"),
            release_utc=utc("08:00"),
        )
        monkeypatch.setattr(collector, "collect_public_feeds", lambda day: ([story], {}))
        (result,), _ = await collector.collect_multilayer_intel(db, trade_date=DAY, cutoff_cn=at("15:00"))
        assert result.importance_score == score and result.materiality_passed == (score >= 55)
        return result.item_id

    def check(clock, expected):
        nonlocal now
        now = at(clock)
        rows = available_news(writer, [DAY])[DAY]
        assert [r["summary"] for r in rows] == ([expected] if expected else [])
        assert len(_load_sector_catalysts(writer, "算力", "", DAY)) == int(bool(expected))
        assert catalyst_counts(writer, DAY, now)["SUB:AI_COMPUTE"] == int(bool(expected))

    first = await receive(writer, "08:10", order, 81)
    second = await receive(reader, "08:25", withdrawn, 28)
    check("08:24:59", order)
    check("08:25", None)
    for clock in ("09:40", "09:50"):
        assert await receive(writer, clock, withdrawn, 28) == second
        check(clock, None)
    check("15:00", None)
    assert writer.fetch_scalar("SELECT count(*) FROM intel_catalyst_news") == 1

    # A same-title local copy, even one imported out of order, cannot restore the withdrawn story.
    writer.execute(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,title,summary,pub_time,
                  symbols_json,themes_json,created_at) VALUES ('copy',?,?,?,'08:00','[]','["算力"]',?)""",
        [DAY, title, order, utc("08:15")],
    )
    check("08:30", None)
    third = await receive(writer, "11:00", confirmed, 85)
    assert len({first, second, third}) == 3
    assert writer.fetchall_tuples(
        """SELECT i.item_id,i.importance_score,i.created_at,t.first_seen
           FROM intel_raw_items i JOIN intel_release_times t USING(item_id,content_hash)
           WHERE i.title=? ORDER BY t.first_seen""",
        [title],
    ) == [
        (first, 81, utc("08:10"), utc("08:10")),
        (second, 28, utc("08:25"), utc("08:25")),
        (third, 85, utc("11:00"), utc("11:00")),
    ]
    assert writer.fetchall_tuples(
        "SELECT summary FROM intel_catalyst_news WHERE LEFT(news_id,3)='ag_' ORDER BY created_at"
    ) == [(order,), (confirmed,)]
    for clock, expected in [
        ("08:24:59", order),
        ("08:30", None),
        ("10:59:59", None),
        ("11:00", confirmed),
        ("11:10", confirmed),
        ("15:00", confirmed),
    ]:
        check(clock, expected)


async def test_low_score_withdrawal_before_reconfirmation(db, monkeypatch):
    await assert_withdrawn_order(db, db, monkeypatch)


@pytest.mark.parametrize("missing_table", [False, True])
def test_legacy_bridge_uses_its_own_release_clock(db, monkeypatch, missing_table):
    if missing_table:
        db.execute("DROP TABLE intel_raw_items")  # Isolated in-memory DuckDB only.
    db.execute(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,title,symbols_json,themes_json,created_at)
           VALUES ('ag_old',?,'旧闻','[]','[]',?)""",
        [DAY, utc("08:10")],
    )
    db.execute("INSERT INTO intel_release_times VALUES ('previous','old',?,?)", [utc("08:00"), utc("08:20")])
    with db.oltp_transaction():
        monkeypatch.setattr(sessions, "now_cn", lambda: at("08:19"))
        assert not available_news(db, [DAY])[DAY]
        monkeypatch.setattr(sessions, "now_cn", lambda: at("08:20"))
        assert [r["title"] for r in available_news(db, [DAY])[DAY]] == ["旧闻"]


def test_retraction_respects_each_trade_day_and_both_observation_clocks(db, monkeypatch):
    original = article(summary="光模块订单落地")
    correction = article(summary="取消前述订单")
    correction.materiality_passed = False
    assert save(db, original, "08:10") == save(db, correction, "08:25") == 1
    db.execute("UPDATE intel_raw_items SET created_at=? WHERE item_id=?", [utc("08:35"), correction.item_id])
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:30"))
    assert available_news(db, [DAY])[DAY][0]["summary"] == original.summary
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:35"))
    assert not available_news(db, [DAY])[DAY]
    db.execute("UPDATE intel_raw_items SET trade_date='2026-12-18' WHERE item_id=?", [correction.item_id])
    monkeypatch.setattr(sessions, "now_cn", lambda: at("15:00").replace(day=18))
    days = available_news(db, [DAY, "2026-12-18"])
    assert days[DAY][0]["summary"] == original.summary and not days["2026-12-18"]


def _sync_local_copy(writer, monkeypatch, day, title, body):
    from app.connectors import intel_sources
    from app.domains.intel import sync_service as sync

    adapter = Mock()
    wire = dict(
        pub_time="08:00:00", title=title, summary=body, symbols=[SYMBOL], themes=["算力"], source="同花顺快讯"
    )
    adapter.query.side_effect = lambda kind, **kw: [wire] if kind == "news" else []
    settings = Mock()
    settings.allow_market_demo_seed.return_value = False
    settings.has_meoz_api_key.return_value = True
    with monkeypatch.context() as m:
        m.setattr(intel_sources, "get_meoz_adapter", lambda *a, **kw: adapter)
        m.setattr(sync, "_last_intraday_sync_ts", 0.0)
        m.setattr(sync, "_latest_db_trade_date", lambda *a: day)
        m.setattr(sync, "datetime", Mock())
        sync.datetime.now.return_value = utc("08:10").replace(day=16)
        m.setattr(sync.MeoZIntelFetcher, "fetch_hot_stocks", lambda *a: [])
        for source in (sync._taoguba_adapter, sync._fupanla_adapter):
            m.setattr(source, "fetch_hot_ranks", Mock(return_value=[]))
        assert sync.sync_intraday_intel(writer, settings, force=True)["news_count"] == 1


async def assert_intraday_copy(writer, reader, monkeypatch, mode):
    first, second = "2026-12-16", DAY
    title = "公司回应市场传闻"
    order = "光模块订单落地"
    high = mode in ("high", "local", "internal")
    correction = "更正，取消前述订单" + ("，网络安全重大合同中标" if high else "")
    confirmed = "再次确认服务器重大合同中标，业绩预亏修正为业绩预增"
    release = utc("08:00").replace(day=16)

    async def receive(day, clock, summary, *, read_only=False):
        now = at(clock).replace(day=day)
        store = reader if read_only else writer
        record = RawIntelRecord(
            "", str(now.date()), "PUBLIC_FEED", "同花顺快讯", "FLASH", title, summary,
            symbols=[SYMBOL], published_at=release, release_utc=release,
        )
        with monkeypatch.context() as m:
            if writer is reader and read_only:  # Simulate the snapshot boundary in single-store tests.
                m.setattr(reader, "read_only", True)
            assert store.read_only == read_only
            m.setattr(sessions, "now_cn", lambda: now)
            m.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
            m.setattr(collector, "collect_public_feeds", lambda day: ([record], {}))
            (story,), _ = await collector.collect_multilayer_intel(
                store, trade_date=str(now.date()), cutoff_cn=at("15:00").replace(day=day)
            )
        return story

    def check(day, clock, expected):
        monkeypatch.setattr(sessions, "now_cn", lambda: at(clock).replace(day=day))
        singles = {d: available_news(writer, [d])[d] for d in (first, second)}
        target = first if day == 16 else second
        assert [r["summary"] for r in singles[target]] == ([expected] if expected else [])
        assert len(_load_sector_catalysts(writer, "算力", "", target)) == int(expected in (order, confirmed))
        if day == 17:
            assert not singles[first]
        for dates in ([first, second], [second, first], ["2026-12-10", second, "2026-12-25", first]):
            rows = available_news(writer, dates)
            assert all(rows[d] == singles[d] for d in singles)
        return singles[target]

    if mode in ("high", "flip"):
        assert (await receive(16, "08:10", order, read_only=True)).importance_score == 81
    _sync_local_copy(writer, monkeypatch, first, title, order)
    if mode == "internal":
        monkeypatch.setattr(sessions, "now_cn", lambda: at("08:11").replace(day=16))
        with patch.object(collector, "datetime", wraps=collector.datetime) as clock:
            clock.now.return_value = utc("08:11").replace(day=16)
            items, _ = await collector.collect_multilayer_intel(
                writer, trade_date=first, offline_only=True, cutoff_cn=at("15:00").replace(day=16)
            )
        assert any(r.source_tier == "INTERNAL" and r.summary == order for r in items)
    update = await receive(16, "08:25", order if mode == "match" else correction, read_only=True)
    assert update.materiality_passed == (high or mode == "match")
    if mode in ("local", "internal"):
        tiers = writer.fetchall_tuples(
            "SELECT source_tier FROM intel_raw_items WHERE title=? ORDER BY created_at", [title]
        )
        assert tiers == ([("INTERNAL",)] if mode == "internal" else []) + [("PUBLIC_FEED",)]
    assert writer.fetchall_tuples("SELECT news_id FROM intel_catalyst_news") == [("nw-751f7158e8232be9",)]
    check(16, "08:24:59", order)
    for clock_cn in ("08:25", "09:50", "15:00"):
        check(16, clock_cn, order if mode == "match" else None)
    if mode in ("match", "local_low"):
        return

    assert update.importance_score == (93 if high else 28)
    assert (await receive(16, "09:50", correction)).item_id == update.item_id
    if high:
        assert check(16, "09:50", correction)[0]["news_id"].startswith("ag_")
        assert not catalyst_counts(writer, first, sessions.now_cn())["SUB:AI_COMPUTE"]
        return
    check(16, "09:50", None)
    check(16, "15:00", None)
    assert (await receive(17, "11:00", confirmed)).importance_score == 85
    assert writer.fetch_scalar("SELECT count(*) FROM intel_raw_items") == 3
    assert writer.fetch_scalar("SELECT count(*) FROM intel_catalyst_news") == 2
    check(16, "08:24:59", order)
    check(16, "15:00", None)
    check(17, "10:59:59", None)
    check(17, "11:00", confirmed)
    check(17, "15:00", confirmed)


@pytest.mark.parametrize("mode", ["flip", "high", "local", "internal", "local_low", "match"])
async def test_standalone_intraday_copy(db, monkeypatch, mode):
    await assert_intraday_copy(db, db, monkeypatch, mode)


@pytest.mark.parametrize("mode", ["title", "fingerprint", "missing"])
def test_standalone_copy_with_legacy_identity_or_schema(db, monkeypatch, mode):
    title = "传闻核实"
    db.execute(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,title,summary,pub_time,
                 symbols_json,themes_json,created_at) VALUES ('nw-local',?,?,'原文','08:00','[]','[]',?)""",
        [DAY, title, utc("08:10")],
    )
    if mode == "missing":
        db.execute("DROP TABLE intel_raw_items")  # In-memory DuckDB only.
    else:
        story = article(title if mode == "title" else title + "！", "撤回")
        story.materiality_passed = False
        if mode == "title":
            story.content_hash = "legacy-fingerprint"
        assert save(db, story, "08:25") == 1
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:24:59"))
    assert len(available_news(db, [DAY])[DAY]) == 1
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:25"))
    assert bool(available_news(db, [DAY])[DAY]) == (mode == "missing")


def test_bridge_outside_the_target_days_window_cannot_affect_a_batch(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("15:00"))
    assert save(db, article(), "08:10") == 1
    db.execute("UPDATE intel_catalyst_news SET trade_date='2026-12-10'")
    assert available_news(db, ["2026-12-10", DAY])[DAY] == available_news(db, [DAY])[DAY] == []
