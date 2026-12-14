"""A chat question isn't an article, and unrelated quotes aren't candidate evidence."""

import pytest

from app.connectors.research_sources.base import RawIntelRecord
from app.domains.trading_agent import advisor_screen, candidate_review
from app.domains.trading_agent.funnel_engine import build_structured_catalysts, run_hybrid_funnel
from tests.test_market_consistency import add
from tests.test_market_consistency import db as db

DAY = "2026-12-04"


def article(day: str, symbol: str = "000001.SZ"):
    return RawIntelRecord(
        item_id="article",
        trade_date=day,
        source_tier="INTERNAL",
        source_name="公告",
        category="FLASH",
        title="样本一号",
        symbols=[symbol] if symbol else [],
    )


def test_query_does_not_manufacture_references_or_attach_unrelated_records(db):
    db.execute("INSERT INTO stock_directory (symbol, code, name) VALUES ('600123.SH','600123','样本企业')")
    query = "600123 选股"
    for records in [[], [article("2026-12-05", "600123.SH")], [article(DAY)]]:
        assert not build_structured_catalysts(db, "example", DAY, records, query=query)
    records = [article(DAY, "600123.SH")]
    base = build_structured_catalysts(db, "example", DAY, records)
    focused = build_structured_catalysts(db, "example", DAY, records, query=query)
    assert focused[0]["score"] == base[0]["score"]
    assert focused[0]["evidence_item_ids"] == ["article"]
    assert focused[0]["title"] == "样本一号"


@pytest.mark.asyncio
async def test_unmapped_items_do_not_use_top_turnover_as_evidence(db, monkeypatch):
    add(db, "600123.SH")

    def unexpected(*args, **kwargs):
        pytest.fail("must not score an unrelated ticker")

    monkeypatch.setattr("app.domains.trading_agent.funnel_engine._evaluate_candidate_quant", unexpected)
    res = await run_hybrid_funnel(db, run_id="example", trade_date=DAY, raw_items=[article(DAY, "")])
    assert not res["picks"]


@pytest.mark.asyncio
async def test_interrupted_screen_never_leaks_raw_exception(db, monkeypatch):
    async def fail(*args, **kwargs):
        raise RuntimeError("private-internal-note")

    monkeypatch.setattr(advisor_screen, "collect_multilayer_intel", fail)
    result, p, c = await advisor_screen.screen_for_chat(
        db,
        run_id="example",
        user_id="one",
        td_iso=DAY,
        message="筛选",
        style_mode="short_mainline",
        capital_tier="MID",
        settings=None,
    )
    assert result["state"] == "unavailable" and not result["picks"] and not (p + c)
    assert "private-internal-note" not in str(result)


def test_dated_candidate_rejects_out_of_session_prices(db, monkeypatch):
    db.execute("INSERT INTO stock_directory (symbol, code, name) VALUES ('600123.SH','600123','样本企业')")
    for day in ("2026-12-03", "2026-12-07"):

        def prices(*args, date=day, **kwargs):
            return {"quote": {"price": 12}, "latest_trade_date": date, "bars": [{"c": 12}] * 20}

        monkeypatch.setattr(candidate_review, "get_universal_kline", prices)
        assert (
            candidate_review._evaluate_candidate_quant(
                db, "600123.SH", {}, style_mode="short_mainline", market_gate={}, trade_date=DAY
            )
            is None
        )
