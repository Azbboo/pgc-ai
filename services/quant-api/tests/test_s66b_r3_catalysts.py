"""Check issuer roles and factual status before nomination, accepted prose and alerts."""

import pytest

from app.domains.trading_agent import catalyst_matching, funnel_engine, market_candidates
from tests.test_s66b_picks_and_catalysts import DAY, JINTIAN, RONGJI, _seed_c1_market
from tests.test_s66b_picks_and_catalysts import db as db
from tests.test_s66b_r1_catalysts import build, story
from tests.test_s66b_r1_delivery import model_case as model_case
from tests.test_s66b_r2_catalysts import test_qualifications_survive_all_prose_and_alerts as check_outputs


def issuers(db, *items):
    db.executemany(
        "INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)",
        [(symbol, symbol[:6], name) for symbol, name in items],
    )


@pytest.mark.parametrize(
    "comparison", ["与榕基软件同期业绩相比", "与榕基软件的业绩相比", "和榕基软件去年同期净利润对比"]
)
def test_comparison_metric_is_not_a_fact(db, comparison):
    cats = build(db, story("金田股份中标订单", comparison + "，增幅较大", symbols=[JINTIAN, RONGJI]))
    assert [(c["candidate_symbols"], c["direction"]) for c in cats] == [([JINTIAN], "BULL")]
    assert "榕基" not in cats[0]["summary"]


@pytest.mark.parametrize("tagged", [False, True])
def test_interactive_question_is_not_a_fact_for_mentioned_party(db, tagged):
    issuers(db, ("300052.SZ", "中青宝"), ("301316.SZ", "慧博云通"))
    rec = story(
        "中青宝：公司旗下拥有多个数据中心",
        "有投资者向中青宝提问，请问质押股份若无力还款是否会转入给慧博云通（301316.SZ）实控人？公司回答表示，公司旗下拥有多个数据中心。",
        category="FLASH",
        symbols=["300052.SZ", "301316.SZ"] if tagged else [],
    )
    cats = build(db, rec)
    assert all("301316.SZ" not in c["candidate_symbols"] for c in cats)
    assert not any("质押" in c["summary"] for c in cats if c["candidate_symbols"])
    assert build(db, story("慧博云通股东拟减持"))[0]["candidate_symbols"] == ["301316.SZ"]


@pytest.mark.parametrize(
    "intro,role",
    [("公告称", "大股东"), ("表示", "控股股东"), ("披露", "实控人"), ("称", "高管"), ("公告称", "子公司")],
)
async def test_adverse_role_continues_actor_and_blocks_only_that_stock(model_case, intro, role):
    db, _, _ = model_case
    rec = story(f"金田股份中标订单，榕基软件{intro}，{role}拟减持不超1%")
    cats = build(db, rec)
    by_symbol = {s: c for c in cats for s in c["candidate_symbols"]}
    assert RONGJI in by_symbol and by_symbol[RONGJI]["direction"] == "BEAR"
    assert role + "拟减持" in by_symbol[RONGJI]["summary"]
    assert JINTIAN in by_symbol and by_symbol[JINTIAN]["direction"] == "BULL"
    assert "减持" not in by_symbol[JINTIAN]["summary"]
    out = await funnel_engine.run_hybrid_funnel(
        db, run_id="roles", trade_date=DAY, raw_items=[rec], camps={}, offline_only=True
    )
    assert RONGJI not in {p["symbol"] for p in out["picks"]}


def test_introduction_alone_and_unknown_actor_are_not_direct_evidence(db):
    cats = build(db, story("金田股份中标订单，榕基软件公告称，另据报道，甲公司大股东拟减持"))
    assert [(c["candidate_symbols"], c["direction"]) for c in cats] == [([JINTIAN], "BULL")]
    assert not build(db, story("榕基软件公告称"))[0]["candidate_symbols"]
    positive = build(db, story("榕基软件中标订单，另据报道，甲公司大股东拟减持"))
    assert positive[0]["direction"] == "BULL" and "甲公司" not in positive[0]["summary"]


@pytest.mark.parametrize("event", ["中标亿元订单", "获单", "拿下亿元订单", "发布新品", "推出安全产品"])
def test_unidentified_vendor_does_not_boost_peers(db, event):
    _seed_c1_market(db)
    cats = build(db, story("网络安全厂商奇安信" + event, category="FLASH", themes=["网络安全"]))
    assert cats[0]["catalyst_scope"] == "MARKET" and not cats[0]["candidate_symbols"]
    pairs = catalyst_matching.match_candidates(
        market_candidates.build_market_candidates(db, DAY, cats), cats, run_id="r", trade_date=DAY
    )
    assert pairs and not any(ctx["has_catalyst_resonance"] for ctx, _ in pairs)
    assert (
        build(db, story("网络安全产业获政策支持", category="FLASH", themes=["网络安全"]))[0]["catalyst_scope"]
        == "INDUSTRY"
    )


@pytest.mark.parametrize("suffix", ["-U", "-UW"])
def test_unique_issuer_alias_and_ambiguous_alias(db, suffix):
    issuers(db, ("688561.SH", "奇安信" + suffix))
    rec = story("网络安全厂商奇安信中标亿元订单", category="FLASH", themes=["网络安全"])
    cats = build(db, rec)
    assert [(c["catalyst_scope"], c["candidate_symbols"]) for c in cats] == [("ENTITY", ["688561.SH"])]
    issuers(db, ("600123.SH", "奇安信"))
    assert build(db, rec)[0]["catalyst_scope"] == "MARKET"
    assert build(db, story("奇安信（688561）中标亿元订单"))[0]["candidate_symbols"] == ["688561.SH"]


@pytest.mark.parametrize(
    "event",
    [
        "中标，记者核实后，消息系谣言",
        "中标，经核实，证实该消息不实",
        "中标，经查证，消息为假",
        "中标消息为假",
        "中标消息未获证实",
        "中标结果已被撤销",
        "中标，记者核实后，取消中标",
        "中标，随后终止合作",
        "中标，消息纯属捏造",
        "中标，据证券时报报道，消息不属实",
        "中标，公司回应称，未获证实",
        "中标，另据报道，记者核实后，消息为假",
    ],
)
async def test_disproved_or_unconfirmed_claim_fails_every_exit(model_case, monkeypatch, event):
    await check_outputs(model_case, monkeypatch, event)
    db, article, _ = model_case
    cats = build(db, article)
    assert cats[0]["catalyst_scope"] == "MARKET" and not cats[0]["candidate_symbols"]
    assert cats[0]["direction"] != "BULL"


@pytest.mark.parametrize("sector", ["交运", "建材"])
def test_broker_outlook_is_industry_evidence(db, sector):
    issuers(db, ("601995.SH", "中金公司"))
    title = f"中金{sector}板块2027年度展望：关注供给变化"
    rec = story(
        title,
        f"【{title}】中金公司发布{sector}板块2027年度展望称，行业迎来新机遇。",
        category="FLASH",
        symbols=["601995.SH"],
    )
    cat = build(db, rec)[0]
    assert cat["catalyst_scope"] == "INDUSTRY" and not cat["candidate_symbols"]
    assert sector in cat["grounded_themes"]
    assert build(db, story("中金公司股东拟减持"))[0]["candidate_symbols"] == ["601995.SH"]
    cats = build(db, story("金田股份午后涨停", "中金公司发表研报认为，铜业板块供给优化。", category="FLASH"))
    assert [c["candidate_symbols"] for c in cats] == [[JINTIAN]]


@pytest.mark.parametrize(
    "text",
    [
        "南向资金追踪｜净买入超6亿港元 加仓腾讯及汇丰控股抛售中芯国际",
        "港股中国平安(02318)发布业绩",
        "港股中国平安（82318）拟回购",
        "港股通净买入中芯国际",
        "中芯国际获净买入超6亿港元",
    ],
)
def test_hong_kong_trading_context_cannot_nominate_mainland_issuer(db, text):
    issuers(db, ("688981.SH", "中芯国际"), ("601318.SH", "中国平安"))
    cat = build(db, story(text, category="FLASH"))[0]
    assert cat["catalyst_scope"] == "MARKET" and not cat["candidate_symbols"]
    assert build(db, story("中国平安（601318）发布业绩"))[0]["candidate_symbols"] == ["601318.SH"]


@pytest.mark.parametrize(
    "summary", ["多方就此事作出回应，消息系谣言", "实际中标公司是金田股份", "经查证，消息未被证实"]
)
def test_full_event_qualifier_precedes_sentence_trimming(db, summary):
    cats = build(db, story("榕基软件中标", summary))
    assert not any(RONGJI in c["candidate_symbols"] for c in cats)
    assert all(c["direction"] != "BULL" for c in cats)


def test_independent_a_share_fact_survives_hk_reference(db):
    issuers(db, ("601318.SH", "中国平安"))
    cats = build(db, story("中国平安（02318.HK）拟回购，榕基软件中标"))
    assert [c["candidate_symbols"] for c in cats] == [[RONGJI]]
    assert "中国平安" not in cats[0]["summary"]
