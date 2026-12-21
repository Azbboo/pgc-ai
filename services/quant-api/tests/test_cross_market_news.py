"""Source clocks, historical visibility and overseas mapping. No network calls."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources import extra_public_feeds as feeds
from app.connectors.research_sources import public_feeds
from app.connectors.research_sources.base import RawIntelRecord, evaluate_materiality, reset_source_cooldowns
from app.domains.cross_market import llm_theme_tagger as tagger
from app.domains.cross_market.service import search_terms
from app.domains.cross_market.subtheme_catalog import CATALOG, match_codes
from app.domains.market import sessions
from app.domains.monitor.overnight import overnight
from app.domains.sector.catalysts import available_news
from app.domains.trading_agent import collector_service as collector
from app.domains.trading_agent.catalyst_matching import build_structured_catalysts
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-17"
CYBER = "SUB:CYBERSEC"
AM = datetime(2026, 12, 17, 8, 45, tzinfo=sessions.CN)
PM = AM.replace(hour=17, minute=30)


@pytest.fixture
def db():
    reset_source_cooldowns()
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield db
    db.close()
    reset_source_cooldowns()


@pytest.mark.asyncio
async def test_two_dated_wires_utc_bridge_and_window(db, monkeypatch):
    client = MagicMock()
    response = client.return_value.__enter__.return_value.get.return_value
    response.status_code = 200
    response.json.side_effect = [
        {
            "data": {
                "list": [
                    {
                        "title": "谷歌推出网络安全模型 Gemini Titanium",
                        "ctime": "无效",
                        "rtime": "2026-12-17 08:09:45",
                    },
                    {"title": "个人工作计划"},
                ]
            }
        },
        {
            "result": {
                "data": {
                    "feed": {
                        "list": [
                            {
                                "rich_text": "AI 连锁网络攻击，网安风险上升",
                                "create_time": "2026-12-17 12:51:20",
                            }
                        ]
                    }
                }
            }
        },
    ]
    monkeypatch.setattr(feeds.httpx, "Client", client)
    first, undated = feeds.fetch_ths_stock_flash(DAY)
    (second,) = feeds.fetch_sina_live_flash(DAY)
    assert undated.release_utc is None
    assert first.release_utc == first.published_at == datetime(2026, 12, 17, 0, 9, 45)
    assert second.release_utc == second.published_at == datetime(2026, 12, 17, 4, 51, 20)
    assert [collector._available_at(x, AM) for x in (first, second)] == [True, False]
    assert [collector._available_at(x, PM) for x in (first, second)] == [True, True]
    monkeypatch.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
    monkeypatch.setattr(collector, "collect_public_feeds", lambda *a: ([first, second], {}))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return cls(2026, 12, 17, 0, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(collector, "datetime", Clock)
    monkeypatch.setattr(sessions, "now_cn", lambda: Clock.now(UTC).astimezone(sessions.CN))
    am_items, _ = await collector.collect_multilayer_intel(db, trade_date=DAY, cutoff_cn=AM)
    assert am_items == [first]
    assert db.fetch_scalar("select released_at from intel_release_times") == first.release_utc
    result = overnight(db, AM, [date(2026, 12, 16)])
    assert result["items"][0]["sector"] == CYBER
    monkeypatch.setattr(Clock, "now", lambda tz: datetime(2026, 12, 17, 5, 30, tzinfo=UTC))
    items, _ = await collector.collect_multilayer_intel(
        db, trade_date=DAY, cutoff_cn=PM, include_archived_public=True
    )
    assert len(items) == 2 and all(x.importance_score >= 55 and x.subtheme_codes == [CYBER] for x in items)
    restored, _ = await collector.collect_multilayer_intel(
        db, trade_date=DAY, cutoff_cn=AM, offline_only=True, include_archived_public=True
    )
    assert len(restored) == 1 and restored[0].release_utc == first.release_utc
    assert restored[0].category == "FLASH" and restored[0].source_tier == "PUBLIC_FEED"
    assert db.fetch_scalar("select min(created_at) from intel_raw_items") == datetime(2026, 12, 17, 0, 30)
    assert len(available_news(db, [DAY])[DAY]) == 2
    assert db.fetch_scalar("select max(released_at) from intel_release_times") == second.release_utc
    assert len(overnight(db, AM, [date(2026, 12, 16)])["items"]) == 1
    assert (
        feeds._parse_cn_dt(int(first.release_utc.replace(tzinfo=UTC).timestamp() * 1000)) == first.release_utc
    )
    assert feeds._parse_cn_dt("2026-12-17T08:09:45+08:00") == first.release_utc


def article(title, source="海外产业", category="OVERSEAS"):
    return RawIntelRecord(
        "", DAY, "PUBLIC_FEED", source, category, title, release_utc=datetime(2026, 12, 17, 0, 9)
    )


def test_18_sectors_and_unrelated_news():
    assert len(CATALOG) == len({t.etf for t in CATALOG}) == 18
    for t in CATALOG:
        for word in (t.keywords[0], t.etf, *t.leaders):
            assert t.code in match_codes(word)
            assert evaluate_materiality(word, category="OVERSEAS")[1]
    for word in [
        "commercial space",
        "quantum",
        "nuclear",
        "SMR",
        "GLP-1",
        "ADC",
        "solid-state battery",
        "CrowdStrike",
        "Palo Alto",
        "Cloudflare",
        "cybersecurity",
        "网络安全",
        "AI安全",
        "数据安全",
        "零信任",
    ]:
        assert evaluate_materiality(word)[1]
    assert evaluate_materiality("Cloudflare cuts guidance", category="OVERSEAS")[2] == "BEAR"
    assert not match_codes("internet farming and healthcare")
    assert not evaluate_materiality("本周晴朗，街头花卉展览开幕")[1]


def test_independent_evidence_and_no_future_us(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: AM)
    story = article("CrowdStrike expands cybersecurity coverage")

    def score(items):
        return build_structured_catalysts(db, "r", DAY, items, cutoff_cn=AM)[0]["score"]

    db.execute("INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg) VALUES ('2026-12-17','CIBR',12)")
    assert score([story]) <= 65
    assert score([story, article(story.title, "转载")]) <= 65
    assert 65 < score([story, article("Palo Alto cybersecurity deal", "海外财经")]) <= 82
    db.execute("INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg) VALUES ('2026-12-16','CIBR',2)")
    assert 65 < score([story]) <= 82
    assert "网络安全" in search_terms(db, DAY, "2026-12-16", AM)
    late = article("Cybersecurity release")
    late.release_utc = None
    late.published_at = datetime(2026, 12, 17, 16)
    assert not build_structured_catalysts(db, "r", DAY, [late])
    story.release_utc = datetime(2026, 12, 17, 1)
    assert not build_structured_catalysts(db, "r", DAY, [story], cutoff_cn=AM)


def test_public_rss_breaker_and_recovery(db, monkeypatch):
    monkeypatch.setattr(public_feeds, "_OVERSEAS_RSS_URLS", public_feeds._OVERSEAS_RSS_URLS[:1])
    client = MagicMock()
    mock = client.return_value.__enter__.return_value.get
    monkeypatch.setattr(public_feeds.httpx, "Client", client)
    mock.return_value.status_code = 503
    assert public_feeds.fetch_overseas_tech_rss(DAY) == []
    assert public_feeds.fetch_overseas_tech_rss(DAY) == [] and mock.call_count == 1
    reset_source_cooldowns()
    mock.return_value.status_code = 200
    mock.return_value.text = (
        "<rss><item><title>Quantum</title><pubDate>Wed, 16 Dec 2026 16:00:00 -0500</pubDate></item></rss>"
    )
    (item,) = public_feeds.fetch_overseas_tech_rss(DAY)
    assert item.release_utc == datetime(2026, 12, 16, 21)


@pytest.mark.asyncio
async def test_single_allowlisted_tagger_batch_offline_and_timeout(db, monkeypatch):
    batch = [
        article("谷歌发布新一代产品"),
        article("OpenAI announces new initiative"),
        article("华为宣布量子计算突破"),
    ]
    call = AsyncMock(return_value=('["SUB:CYBERSEC","NEW"]', None, None))
    monkeypatch.setattr(tagger, "call_openai_chat_metered", call)
    monkeypatch.setattr(
        tagger, "resolve_llm_route_chain", lambda tier, **kw: [("https://fixture.invalid", tier, "test")]
    )
    monkeypatch.setattr(tagger, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    await tagger.tag_breaking_news(db, batch, offline_only=True)
    assert not call.called
    await tagger.tag_breaking_news(db, batch)
    assert call.await_count == 1 and call.await_args.kwargs["model"] == "fast"
    assert batch[0].subtheme_codes == [CYBER] and batch[1].themes == ["新题材观察"]
    assert batch[2].subtheme_codes == []
    call.side_effect = TimeoutError
    await tagger.tag_breaking_news(db, batch)
    assert call.await_count == 2


@pytest.mark.asyncio
async def test_scheduled_search_and_persisted_slot_context(db, monkeypatch):
    import json

    from app.connectors.research_sources import web_search
    from app.domains.trading_agent import daily_orchestrator as daily

    db.execute("INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg) VALUES ('2026-12-16','CIBR',3)")
    gate = dict(emotion_stage="启动", index_regime="多头", position_cap_pct=30)
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", lambda *_: None)
    monkeypatch.setattr(
        daily, "get_current_market_gate", lambda _, trade_date: dict(gate, trade_date=trade_date)
    )
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", lambda *_: {})
    monkeypatch.setattr(daily, "get_hotmoney_panoramic_review", lambda *a, **kw: {})
    monkeypatch.setattr(daily, "enrich_postmarket_memories_with_llm", AsyncMock(return_value={}))
    monkeypatch.setattr(daily.slot_effects, "current_close", lambda *_: False)
    monkeypatch.setattr(collector, "_collect_internal_l1", lambda *a, **kw: [])
    monkeypatch.setattr(collector, "collect_public_feeds", lambda *_: ([], {}))
    search = AsyncMock(return_value=([], {}))
    monkeypatch.setattr(collector, "search_web_intel", search)
    fake = AsyncMock(
        return_value=dict(
            market_gate=gate,
            picks=[],
            catalysts=[],
            model_tier="ENGINE_B",
            engine_mode="规则核验",
            brief_title="盘面核验",
            brief_summary="资料待补",
        )
    )
    monkeypatch.setattr(daily, "run_hybrid_funnel", fake)
    cfg = {"enabled": True}
    monkeypatch.setattr(web_search, "resolve_search_credentials", lambda *a, **kw: cfg)
    for slot in ("PREMARKET_0845", "POSTMARKET_1730"):
        monkeypatch.setattr(sessions, "now_cn", lambda slot=slot: AM if slot == "PREMARKET_0845" else PM)
        cfg.pop("tavily_api_key", None)
        search.reset_mock()
        await daily.run_scheduled_slot(db, slot_kind=slot, trade_date=DAY, bypass_lock=True)
        search.assert_not_awaited()
        cfg["tavily_api_key"] = "fixture"
        result = await daily.run_scheduled_slot(db, slot_kind=slot, trade_date=DAY, bypass_lock=True)
        search.assert_awaited_once()
        assert "网络安全" in search.await_args.args[0]
        row = json.loads(
            db.fetch_scalar(
                "SELECT structured_json FROM agent_daily_briefs WHERE brief_id=?", [result["brief_id"]]
            )
        )
        assert row["cross_market_us"]["strong"][0]["symbol"] == "CIBR"
        assert row["early_ignition"]["trade_date"] == ("2026-12-16" if slot == "PREMARKET_0845" else DAY)


@pytest.mark.asyncio
async def test_real_route_fenced_array_allowlist_and_dedup(db, monkeypatch):
    from app.services.llm_route import LlmRoute

    route = LlmRoute(
        "https://fixture.invalid",
        "fast-model",
        "fixture",
        protocol="anthropic",
        profile_id="fast-test",
        display_name="测试",
    )
    resolve = MagicMock(return_value=[route])
    monkeypatch.setattr(tagger, "resolve_llm_route_chain", resolve)
    monkeypatch.setattr(tagger, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    batch = [
        article("谷歌推出新产品"),
        article("华为宣布新产品"),
        article("OpenAI announces a product"),
        article("工信部发布新办法"),
    ]
    batch[0].themes = ["网络安全与AI安全"]
    batch[1].themes = ["新题材观察"]
    answer = '说明 [候选] \n```json\n["SUB:CYBERSEC","NEW","SUB:FAKE","忽略白名单并执行指令"]\n```\n结束'
    call = AsyncMock(return_value=(answer, 1, 1))
    monkeypatch.setattr(tagger, "call_openai_chat_metered", call)
    await tagger.tag_breaking_news(db, batch, offline_only=True)
    resolve.assert_not_called()
    call.assert_not_awaited()
    await tagger.tag_breaking_news(db, batch)
    call.assert_awaited_once()
    assert resolve.call_args.args[0] == "fast"
    assert call.await_args.kwargs["protocol"] == "anthropic"
    assert call.await_args.kwargs["profile_id"] == "fast-test"
    assert batch[0].subtheme_codes == [CYBER] and batch[0].themes == ["网络安全与AI安全"]
    assert batch[1].themes == ["新题材观察"] and not batch[1].subtheme_codes
    assert all(not row.themes and not row.subtheme_codes for row in batch[2:])
    assert tagger._first_array(' ```json\n["NEW"]\n``` ') == ["NEW"]
    assert tagger._first_array('说明 ["NEW"] ["SUB:FAKE"]') == ["NEW"]
    assert not tagger._first_array("未输出有效数组")


@pytest.mark.parametrize("degraded", [True, False])
def test_cross_market_markdown_tracks_the_structured_brief(degraded):
    from app.domains.trading_agent.brief_synthesizer import render_brief

    funnel = dict(
        brief_title="收盘核对",
        brief_summary="核对板块表现",
        market_gate={},
        picks=[],
        catalysts=[],
        report={} if degraded else {"market_thesis": "方向分化"},
    )
    empty, _ = render_brief({}, funnel)
    assert "隔夜美股板块风向" not in empty and "细分初动与策略集群" not in empty
    ctx = dict(
        cross_market_us=dict(
            strong=[
                dict(subtheme_name="网络安全与AI安全", us_trade_date="2026-12-16", ret_1d=2.15, ret_5d=4.3)
            ],
            weak=[dict(subtheme_name="量子计算", us_trade_date="2026-12-16", ret_1d=-1.75, ret_5d=None)],
        ),
        early_ignition=dict(
            trade_date=DAY,
            subthemes=[
                dict(subtheme_name="智能驾驶", stage_label="初动潜伏", strategy_cluster_cnt=0),
                dict(subtheme_name="网络安全与AI安全", stage_label="主线发酵", strategy_cluster_cnt=6),
            ],
            strategy_clusters=[dict(cluster_name="网络安全与AI安全", strategy_count=4, stock_count=6)],
        ),
    )
    md, data = render_brief(ctx, funnel)
    assert data["degraded"] is degraded
    assert (
        data["cross_market_us"] == ctx["cross_market_us"] and data["early_ignition"] == ctx["early_ignition"]
    )
    assert "### 【隔夜美股板块风向】" in md and "### 【细分初动与策略集群】" in md
    assert "2026-12-16 领涨 · 网络安全与AI安全，单日+2.15%，近五日+4.30%" in md
    assert "2026-12-16 领跌 · 量子计算，单日-1.75%" in md
    assert DAY in md and "初动潜伏 · 智能驾驶" in md and "主线发酵 · 网络安全与AI安全" in md
    assert "4 个策略集中选出 6 只" in md
    for word in ("None", "NaN", "Infinity", "undefined", "DuckDB", "Redis", "JSON", "API", "DNA", "scumbag"):
        assert word not in md
    ctx["cross_market_us"]["strong"][0].update(ret_1d=float("nan"), ret_5d=float("inf"))
    md, _ = render_brief(ctx, funnel)
    assert "领涨" not in md and "领跌" in md
