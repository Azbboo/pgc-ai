"""Attribution must survive real directory collisions and preserve the whole event."""

import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.domains.trading_agent import catalyst_matching as match
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_engine, market_candidates
from tests.test_s66b_picks_and_catalysts import DAY, GATE, JINTIAN, RONGJI, _seed_c1_market
from tests.test_s66b_picks_and_catalysts import db as db
from tests.test_s66b_r1_catalysts import build, story
from tests.test_s66b_r1_delivery import model_case as model_case


@pytest.mark.parametrize(
    "text",
    [
        "[中信证券·增持] 网络安全行业周报：政策提速",
        "[太平洋研报] 电子行业年度策略",
        "中信建投：网络安全行业周报",
        "央行开展逆回购（同花顺快讯）",
        "现货黄金失守3620美元 同花顺",
        "据同花顺，央行开展逆回购",
        "电力设备投资加快 来源：同花顺",
        "地平线机器人-W(09660.HK)涨0.55%",
        "百奥赛图-B公布业绩",
        "百奥赛图（02315.HK）公布业绩",
        "太平洋沿岸发布海啸预警",
        "手术机器人扩容升级",
        "工业机器人产量延续增长",
        "机器人行业迎来新政策",
        "投资是经济增长的关键驱动力",
        "太阳能板块走强",
    ],
)
def test_bylines_sectors_geography_and_hk_are_not_a_share_evidence(db, text):
    data = [
        ("300024.SZ", "机器人"),
        ("300033.SZ", "同花顺"),
        ("601099.SH", "太平洋"),
        ("601066.SH", "中信建投"),
        ("600030.SH", "中信证券"),
        ("920275.BJ", "驱动力"),
        ("000591.SZ", "太阳能"),
        ("688796.SH", "百奥赛图"),
    ]
    db.executemany(
        "INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)", [(s, s[:6], n) for s, n in data]
    )
    symbols = [s for s, n in data if n in text]
    for tags in ([], symbols):
        c = build(db, story(text, category="FLASH", symbols=tags, themes=["机器人", "网络安全"]))
        assert not any(row["candidate_symbols"] for row in c)
        if "行业" in text:
            assert c[0]["catalyst_scope"] == "INDUSTRY"
    for title in ("机器人（300024）发布中标公告", "机器人股份有限公司公告中标合同"):
        assert build(db, story(title))[0]["candidate_symbols"] == ["300024.SZ"]


@pytest.mark.parametrize(
    "text", ["与榕基软件相比，公司净利润增长", "可比公司为榕基软件", "榕基软件仅供业绩对比"]
)
def test_comparison_not_a_predicate(db, text):
    rec = story("金田股份中标订单", text, symbols=[RONGJI, JINTIAN])
    cats = build(db, rec)
    assert [c["candidate_symbols"] for c in cats] == [[JINTIAN]]
    assert "榕基" not in cats[0]["summary"]
    # Analyst-credit stripping must leave conflicting stock codes visible.
    conflict = build(db, story("金田股份（证券代码：002474）中标"))
    assert conflict[0]["catalyst_scope"] == "MARKET" and not conflict[0]["candidate_symbols"]


@pytest.mark.parametrize("unknown", [False, True])
def test_predicate_continuation_or_new_actor(db, unknown):
    title = (
        "榕基软件中标订单，另据报道，甲公司股东拟减持"
        if unknown
        else "金田股份中标订单，榕基软件股东表示，拟减持不超1%"
    )
    by_sym = {c["candidate_symbols"][0]: c for c in build(db, story(title)) if c["candidate_symbols"]}
    assert RONGJI in by_sym
    assert by_sym[RONGJI]["direction"] == ("BULL" if unknown else "BEAR")
    if unknown:
        assert "甲公司" not in by_sym[RONGJI]["summary"]
    else:
        assert "拟减持" in by_sym[RONGJI]["summary"] and by_sym[JINTIAN]["direction"] == "BULL"


@pytest.mark.parametrize(
    "title,kind", [("网络安全厂商甲公司发布业绩预亏公告", "FLASH"), ("Cloudflare公布年报", "OVERSEAS")]
)
def test_no_single_issuer_event_spread(db, title, kind):
    _seed_c1_market(db)
    for text, expected in [
        (title, False),
        (
            "Cloudflare expands cybersecurity services" if kind == "OVERSEAS" else "网络安全产业获政策支持",
            True,
        ),
    ]:
        cats = build(db, story(text, category=kind, themes=["网络安全"]))
        pairs = match.match_candidates(
            market_candidates.build_market_candidates(db, DAY, cats), cats, run_id="r", trade_date=DAY
        )
        assert any(ctx["has_catalyst_resonance"] for ctx, _ in pairs) == expected
        assert cats[0]["catalyst_scope"] == ("INDUSTRY" if expected else "MARKET")


@pytest.mark.parametrize(
    "event",
    [
        "中标传闻不实",
        "中标消息系谣言",
        "中标候选人公示",
        "拟中标重大合同",
        "中标合同，随后澄清消息不实",
        "中标消息，尚待确认",
        "中标，实际为第一候选人",
    ],
)
async def test_qualifications_survive_all_prose_and_alerts(model_case, monkeypatch, event):
    db, article, model = model_case
    article.title = "榕基软件" + event

    async def fake(**kw):
        payload = json.loads(kw["messages"][-1]["content"])
        refs = []
        for p in payload["picks"]:
            if p["symbol"] == RONGJI:
                ev = p["approved_evidence"]
                refs.append(
                    dict(
                        symbol=RONGJI,
                        catalyst_id=ev["catalyst_id"],
                        evidence_item_ids=ev["evidence_item_ids"],
                        summary="榕基软件中标",
                        extra_risk="中标",
                        four_elements=dict(
                            core_catalyst="中标",
                            structure_entry="回踩确认",
                            capital_verify="资金回流",
                            fatal_counterpoint="跌破前低",
                        ),
                    )
                )
        return (
            json.dumps(
                dict(
                    brief_title="榕基软件中标，市场情绪回暖",
                    market_thesis="榕基软件中标。资金回流",
                    watch_triggers="观察主线回流",
                    refinements=refs,
                )
            ),
            12,
            6,
        )

    model.side_effect = fake
    out = await funnel_engine.run_hybrid_funnel(
        db, run_id="qualification", trade_date=DAY, raw_items=[article], camps={}
    )
    pick = next((p for p in out["picks"] if p["symbol"] == RONGJI), None)
    assert not out["report"].get("market_thesis") and "榕基软件中标，市场" not in out["brief_title"]
    if pick:
        assert pick["conviction_summary"] != "榕基软件中标" and "中标" not in pick["risk_counterpoints"]
        assert pick["quant_facts"]["four_elements"]["core_catalyst"] != "中标"
    assert build(db, article)[0]["direction"] != "BULL"
    monkeypatch.setattr(
        daily, "collect_multilayer_intel", AsyncMock(return_value=([article], {"materiality_passed": 1}))
    )
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "get_current_market_gate", lambda *a, **kw: dict(GATE, trade_date=DAY))
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", lambda *_: {})
    monkeypatch.setattr(daily.slot_effects, "during_session", lambda *_: True)
    alert = Mock()
    monkeypatch.setattr(daily, "emit_intraday_sentinel_alert", alert)
    await daily.run_scheduled_slot(db, slot_kind="INTRADAY_ALERT", trade_date=DAY, bypass_lock=True)
    assert alert.call_count == 1 and alert.call_args.args[3] != "榕基软件中标"
