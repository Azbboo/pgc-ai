"""Independent headlines and formatting differences must not suppress fresh sector evidence."""

from datetime import UTC, timedelta

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources.base import RawIntelRecord
from app.domains.market import sessions
from app.domains.sector.catalysts import available_news
from app.domains.sector.history_service import _load_sector_catalysts
from app.domains.trading_agent import collector_service as collector
from app.storage.duckdb_client import DuckDBClient
from tests.test_news_version_reconciliation import _sync_local_copy
from tests.test_public_news_versions import SYMBOL, at

DAY = "2026-12-16"
OLD = "2026-12-10"
TITLE = "公司回应市场传闻"
ORDER = "光模块订单落地"
WITHDRAWAL = "更正，取消前述订单"
WIRES = {
    "wire_newline": ORDER + "。\n客户确认供货。",
    "wire_double": ORDER + "。  客户确认供货。",
    "wire_plain": ORDER + "。 客户确认供货。",
    "wire_long": ORDER + "。\n客户确认供货。" * 150,
}
EDGE_CASES = ("prior_same", "prior_other", "prior_low", *WIRES)
CORRECTIONS = [
    pytest.param(WITHDRAWAL, id="withdraw"),
    pytest.param(WITHDRAWAL + "，网络安全重大合同中标", id="correct"),
]


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


async def _receive(store, monkeypatch, body, *, prior=False, title=TITLE, published="08:00"):
    day = 10 if prior else 16
    now = at("08:10" if prior else "08:25").replace(day=day)
    release = at(published).replace(day=day).astimezone(UTC).replace(tzinfo=None)
    record = RawIntelRecord(
        "",
        str(now.date()),
        "PUBLIC_FEED",
        "新浪快讯" if prior else "同花顺快讯",
        "FLASH",
        title,
        body,
        symbols=["688561.SH" if prior else SYMBOL],
        published_at=release,
        release_utc=release,
    )
    with monkeypatch.context() as m:
        if not prior and not store.read_only:
            m.setattr(store, "read_only", True)  # No bridge until a writer picks up the correction.
        m.setattr(sessions, "now_cn", lambda: now)
        m.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
        m.setattr(collector, "collect_public_feeds", lambda td: ([record], {}))
        (story,), _ = await collector.collect_multilayer_intel(
            store, trade_date=str(now.date()), cutoff_cn=now.replace(hour=15, minute=0)
        )
    assert story.materiality_passed == (body != WITHDRAWAL)
    return story


def _visible(store, monkeypatch, now):
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    day = str(now.date())
    rows = available_news(store, [day])[day]
    for dates in ([OLD, day], [day, OLD], [day, "2026-12-25", OLD, day]):
        assert available_news(store, dates)[day] == rows
    return rows


async def assert_catalyst_edge(writer, reader, monkeypatch, mode):
    if mode not in WIRES:
        title = TITLE + "旧闻" if mode == "prior_other" else TITLE
        old_body = WITHDRAWAL if mode == "prior_low" else "网络安全重大合同中标"
        await _receive(writer, monkeypatch, old_body, prior=True, title=title)
    body = WIRES.get(mode, ORDER)
    _sync_local_copy(writer, monkeypatch, DAY, TITLE, body)
    if mode in WIRES:
        story = await _receive(reader, monkeypatch, body)
        assert story.summary == " ".join(body.split())
    for clock in ("08:24:59", "08:25", "09:50", "15:00"):
        rows = _visible(writer, monkeypatch, at(clock).replace(day=16))
        assert [r["summary"] for r in rows] == [body[:1000]]
        assert rows[0]["news_id"].startswith("nw-")
        assert [r["title"] for r in _load_sector_catalysts(writer, "算力", "", DAY)] == [TITLE]


@pytest.mark.parametrize("mode", EDGE_CASES)
async def test_fresh_local_evidence(db, monkeypatch, mode):
    await assert_catalyst_edge(db, db, monkeypatch, mode)


@pytest.mark.parametrize("body", CORRECTIONS)
@pytest.mark.parametrize(
    "published,keep", [("07:54:59", True), ("07:55", False), ("08:00", False), ("08:01", False)]
)
async def test_correction_must_cover_the_local_event(db, monkeypatch, body, published, keep):
    _sync_local_copy(db, monkeypatch, DAY, TITLE, ORDER)
    await _receive(db, monkeypatch, body, published=published)
    assert len(_visible(db, monkeypatch, at("08:24:59").replace(day=16))) == 1
    assert bool(_visible(db, monkeypatch, at("08:25").replace(day=16))) == keep


@pytest.mark.parametrize("body", CORRECTIONS)
async def test_correction_does_not_revive_local_copy_at_72_hour_boundary(db, monkeypatch, body):
    _sync_local_copy(db, monkeypatch, DAY, TITLE, ORDER)
    await _receive(db, monkeypatch, body, published="07:55")
    expiry = at("07:55").replace(day=16) + timedelta(hours=72)
    for instant in (expiry - timedelta(seconds=1), expiry, expiry + timedelta(minutes=5)):
        assert not _visible(db, monkeypatch, instant)


async def test_short_local_prefix_does_not_hide_a_correction(db, monkeypatch):
    _sync_local_copy(db, monkeypatch, DAY, TITLE, ORDER)
    await _receive(db, monkeypatch, ORDER + "，更正，客户已取消订单。")
    assert not _visible(db, monkeypatch, at("08:25").replace(day=16))
