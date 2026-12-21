"""Compare visibility at the original observation boundary and after a correction."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.research_sources import public_feeds, web_search
from app.connectors.research_sources.base import RawIntelRecord, reset_source_cooldowns
from app.domains.cross_market.subtheme_pulse import catalyst_counts
from app.domains.market import sessions
from app.domains.monitor.overnight import overnight
from app.domains.sector.catalysts import available_news
from app.domains.trading_agent import collector_service as collector
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_synthesis
from app.domains.trading_agent.archive_reads import dated_public_items, query_intel_raw_feed
from app.domains.trading_agent.catalyst_matching import build_structured_catalysts
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-17"
SYMBOL = "002268.SZ"


def at(hm):
    return datetime.fromisoformat(f"{DAY}T{hm}").replace(tzinfo=sessions.CN)


def utc(hm):
    return at(hm).astimezone(UTC).replace(tzinfo=None)


def article(title="网络安全重大合同", summary="", symbols=None):
    return RawIntelRecord(
        "",
        DAY,
        "PUBLIC_FEED",
        "同花顺快讯",
        "FLASH",
        title,
        summary,
        release_utc=utc("08:00"),
        published_at=utc("08:00"),
        materiality_passed=True,
        symbols=symbols or [],
    )


@pytest.fixture
def db():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    reset_source_cooldowns()
    try:
        yield db
    finally:
        db.close()
        reset_source_cooldowns()


def assert_public_versions(db, monkeypatch):
    class Clock(datetime):
        instant = at("08:10")

        @classmethod
        def now(cls, tz=UTC):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setattr(sessions, "now_cn", lambda: Clock.instant)
    save = collector._persist_raw_items_and_bridge
    story = article()
    assert save(db, [story]) == 1
    original_id = story.item_id
    Clock.instant = at("08:30")
    assert not save(db, [article()])
    Clock.instant = at("10:10")
    story.summary = "光模块"
    assert save(db, [story]) == 1
    assert story.item_id != original_id
    Clock.instant = at("10:30")
    repeat = article(summary="光模块")
    assert not save(db, [repeat]) and repeat.item_id == story.item_id
    assert db.fetchall_tuples(
        """SELECT summary,created_at,first_seen FROM intel_raw_items JOIN intel_release_times
           USING(item_id,content_hash) WHERE content_hash=? ORDER BY created_at""",
        [story.content_hash],
    ) == [("", utc("08:10"), utc("08:10")), ("光模块", utc("10:10"), utc("10:10"))]
    for when, expected, code_count in [("08:45", original_id, 0), ("10:30", story.item_id, 1)]:
        cutoff = at(when)
        dated = dated_public_items(db, DAY, cutoff)
        assert [r.item_id for r in dated] == [expected]
        assert [r["item_id"] for r in query_intel_raw_feed(db, known_at=cutoff, read_only=True)] == [expected]
        counts = catalyst_counts(db, DAY, cutoff)
        assert counts["SUB:CYBERSEC"] == 1 and counts["SUB:AI_COMPUTE"] == code_count
    assert [r["item_id"] for r in query_intel_raw_feed(db, evidence_ids=[original_id], read_only=True)] == [
        original_id
    ]
    first = overnight(db, at("08:45"), [date(2026, 12, 16)])["items"]
    assert len(first) == 1 and first[0]["sector"] == "SUB:CYBERSEC"
    if db.read_only:
        # The PG fixture models an API reader. Only the worker owns the analytical bridge.
        assert not available_news(db, [DAY])[DAY]
    else:
        assert available_news(db, [DAY])[DAY][0]["summary"] == "光模块"
    # An older release timestamp alone cannot authenticate a later body.
    db.execute("UPDATE intel_raw_items SET created_at=? WHERE item_id=?", [utc("11:00"), story.item_id])
    assert dated_public_items(db, DAY, at("10:30"))[0].item_id == original_id
    assert catalyst_counts(db, DAY, at("10:30"))["SUB:AI_COMPUTE"] == 0


def test_same_title_versions(db, monkeypatch):
    assert_public_versions(db, monkeypatch)


@pytest.mark.parametrize("slot,clock", [("PREMARKET_0845", "08:45"), ("POSTMARKET_1730", "17:30")])
async def test_historical_slot_does_not_recollect_or_accept_late_evidence(db, monkeypatch, slot, clock):
    now = at("18:01")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    late = article()
    late.observed_utc = utc("18:01")
    collector._persist_raw_items_and_bridge(db, [late], observed_by_collector=True)
    wire = Mock(return_value=([article()], {}))
    search = AsyncMock(return_value=([article()], {}))
    monkeypatch.setattr(collector, "collect_public_feeds", wire)
    monkeypatch.setattr(collector, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(collector, "search_web_intel", search)
    monkeypatch.setattr(
        web_search,
        "resolve_search_credentials",
        lambda *a, **kw: {"enabled": True, "bocha_api_key": "fixture"},
    )
    monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **kw: [])
    monkeypatch.setattr(daily, "get_hotmoney_panoramic_review", lambda *a, **kw: {})
    monkeypatch.setattr(daily, "enrich_postmarket_memories_with_llm", AsyncMock(return_value={}))
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    extra = article("迟到的额外消息")
    items, _ = await collector.collect_multilayer_intel(
        db,
        trade_date=DAY,
        cutoff_cn=at(clock),
        query="网安",
        include_web_search=True,
        scheduled_search=True,
        extra_records=[late, extra],
    )
    assert not items
    assert not build_structured_catalysts(db, "probe", DAY, [late, article(), extra], cutoff_cn=at(clock))
    for offline in (False, True):
        result = await daily.run_scheduled_slot(
            db,
            trade_date=DAY,
            slot_kind=slot,
            offline_only=offline,
            bypass_lock=True,
            settings=Settings(_env_file=None),
        )
        row = db.fetchone_dict(
            "SELECT summary_md,structured_json FROM agent_daily_briefs WHERE brief_id=?", [result["brief_id"]]
        )
        assert result["catalysts_count"] == 0 and late.title not in str(row)
    wire.assert_not_called()
    search.assert_not_awaited()
    assert db.fetchall_tuples("SELECT title,created_at FROM intel_raw_items") == [(late.title, utc("18:01"))]


async def test_explicit_source_tag_survives_replay_and_fresh_correction(db, monkeypatch):
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES(?, '002268','样本')", [SYMBOL])
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,prev_close,close,vol,amount_yi,pct_chg)
                  VALUES(?,?,'样本',10,11,9,9.8,10,100,3,2)""",
        [DAY, SYMBOL],
    )
    now = at("08:20")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
    feed = Mock(side_effect=lambda day: ([article("重大合同中标业绩预增", symbols=[SYMBOL])], {}))
    monkeypatch.setattr(collector, "collect_public_feeds", feed)
    results = []
    for offline in (False, True):
        items, _ = await collector.collect_multilayer_intel(
            db,
            trade_date=DAY,
            cutoff_cn=at("08:45"),
            include_archived_public=True,
            offline_only=offline,
        )
        assert len(items) == 1 and items[0].symbols == [SYMBOL]
        cats = build_structured_catalysts(db, "test", DAY, items, cutoff_cn=at("08:45"))
        monkeypatch.setattr(sessions, "now_cn", lambda: at("17:30"))
        candidates = build_market_candidates(db, DAY, cats)
        results.append(
            (
                items[0].item_id,
                cats[0]["candidate_symbols"],
                cats[0]["score"],
                [c["symbol"] for c in candidates],
            )
        )
    assert results[0] == results[1] and results[0][1:] == ([SYMBOL], 72, [SYMBOL])
    feed.assert_called_once()
    monkeypatch.setattr(sessions, "now_cn", lambda: at("17:20"))
    monkeypatch.setattr(
        collector, "collect_public_feeds", lambda day: ([article("重大合同中标业绩预增", "网络安全")], {})
    )
    updated, _ = await collector.collect_multilayer_intel(
        db, trade_date=DAY, cutoff_cn=at("17:30"), include_archived_public=True
    )
    assert len(updated) == 1 and updated[0].item_id != results[0][0]
    assert (
        not updated[0].symbols
        and db.fetch_scalar("SELECT symbols_json FROM intel_raw_items WHERE item_id=?", [updated[0].item_id])
        == "[]"
    )


@pytest.mark.parametrize("raw", [DAY + " 08:00:00", int(at("08:00").timestamp() * 1000), DAY, None])
def test_domestic_feed_publication_and_archive_times(db, monkeypatch, raw):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("08:45"))
    client = MagicMock()
    req = client.return_value.__enter__.return_value
    res = req.get.return_value
    req.post.return_value = res
    res.status_code = 200
    res.json.return_value = {
        "data": {"fastNewsList": [dict(showTime=raw, title="网络安全重大合同发布")]},
        "announcements": [dict(announcementTime=raw, announcementTitle="网络安全中标公告", secCode="002268")],
    }
    monkeypatch.setattr(public_feeds.httpx, "Client", client)
    items = public_feeds.fetch_eastmoney_public_flash(DAY) + public_feeds.fetch_cninfo_public_announcements(
        DAY
    )
    assert len(items) == 2
    for r in items:
        if not raw or raw == DAY:
            assert r.release_utc is None
        else:
            assert r.release_utc == r.published_at == utc("08:00")
            r.observed_utc = utc("08:10")
    collector._persist_raw_items_and_bridge(db, items, observed_by_collector=True)
    archived = dated_public_items(db, DAY, at("08:45"))
    if not raw or raw == DAY:
        assert not archived
    else:
        stream = query_intel_raw_feed(db, known_at=at("08:45"), read_only=True)
        assert {v["item_id"] for v in stream} == {v.item_id for v in archived} == {v.item_id for v in items}
