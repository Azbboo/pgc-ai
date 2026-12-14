from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.echelon.fallback_ladder import build_fallback_board_ladder
from app.domains.echelon.service import get_board_ladder_payload
from app.domains.review import daily_summary_service as summary
from app.domains.strategy.repository import clear_bundle_cache, load_market_history_bundle
from app.engines.strategy_arena import registry
from app.engines.strategy_arena.evaluators_trend import is_trend_fundamental_mine
from app.storage.duckdb_client import DuckDBClient

SYM = "600410.SH"
D1, D2 = "2026-11-24", "2026-11-25"


@pytest.fixture
def db():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for day, price in ((D1, 11), (D2, 55)):
        db.execute(
            "INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本', 11,55,11,?,11,5,100,500,1)",
            [day, SYM, price],
        )
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name,industry,updated_at) VALUES "
        "(?, '600410','样本','未来行业','2026-12-01')",
        [SYM],
    )
    db.execute(
        "INSERT INTO stock_industry_history VALUES (?, '2026-11-23', '原行业'),"
        "(?, '2026-11-24 07:01', '新行业')",
        [SYM, SYM],
    )
    db.execute("INSERT INTO user_watchlists(user_id,symbol) VALUES ('owner',?)", [SYM])
    try:
        yield db
    finally:
        clear_bundle_cache()
        db.close()


def test_no_ladder_demo_leak(db):
    for build in (build_fallback_board_ladder, get_board_ladder_payload):
        result = build(db, D1)
        assert result["sankey"] == {"nodes": [], "links": []}
        assert result["ladder_tiers"] == result["treemap"]["children"] == []


def test_exact_summary_and_unavailable_flow(db):
    data = summary.build_daily_review_summary(db, trade_date=D1, user_id="owner")
    assert data["my_stocks"][0]["industry"] == data["top_themes"][0]["theme_name"] == "原行业"
    assert data["top_themes"][0]["main_net_yi"] is None
    assert data["my_stocks"][0]["price"] == 11
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [D1])
    missing = summary.build_daily_review_summary(db, trade_date=D1, user_id="owner")
    assert not missing["quote_date"] and not missing["is_exact_quote_date"]
    assert missing["top_themes"] == [] and missing["my_stocks"][0]["price"] is None


def test_rotation_does_not_invent_limit_count(db):
    db.execute("DELETE FROM stock_industry_history")
    db.execute(
        "INSERT INTO theme_rotation_daily(trade_date,theme_id,theme_name,heat_score) VALUES (?, 't','主题',1)",
        [D1],
    )
    assert summary.fetch_themes_for_review_date(db, D1)[0]["zt_count"] == 0


def test_no_future_theme_membership(db, monkeypatch):
    db.execute("""INSERT INTO theme_members_cache VALUES (?, 't', '["600410.SH"]')""", [D2])
    monkeypatch.setattr(summary, "_review_theme_cache", {})
    monkeypatch.setattr(summary, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(
        summary,
        "get_meoz_adapter",
        lambda cfg: SimpleNamespace(query=lambda *a, **k: [{"theme_symbol": "t"}]),
    )
    assert not summary.fetch_themes_for_review_date(db, D1)[0]["leaders"]
    assert summary.fetch_themes_for_review_date(db, D2)[0]["leaders"][0]["symbol"] == SYM


def test_risk_changes_and_industry_revisions_are_visible_only_when_known(db, monkeypatch):
    db.execute(
        """INSERT INTO stock_fundamental_risk(as_of_date,symbol,major_risk_flag)
                  VALUES ('2026-11-20',?,false), (?, ?,true), (?, 'OTHER',true)""",
        [SYM, D2, SYM, D2],
    )
    bundle = load_market_history_bundle(db, initialize=False, use_cache=False)
    seen = []

    def probe(ctx):
        b = ctx.bundle
        seen.append(
            (
                is_trend_fundamental_mine(b, SYM),
                "OTHER" in b.fundamental_risk_by_sym,
                b.industry_map.get(SYM),
                b.fundamental_risk_by_sym[SYM]["as_of_date"],
            )
        )
        return []

    monkeypatch.setitem(registry.STRATEGY_EVALUATORS, "trend_core_dip_v2", probe)
    for day in (D2, D1, D2):
        registry.evaluate_strategy_on_date(bundle, "trend_core_dip_v2", {}, day)
    assert seen[0] == seen[2] == (True, True, "新行业", D2)
    assert seen[1] == (False, False, "原行业", "2026-11-20")
