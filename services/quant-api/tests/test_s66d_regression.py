"""Same black-box expectations on the old and new archives."""

from app.domains.review.panoramic import flow_map, focus_watchlist
from app.domains.trading_agent import catalyst_validator, funnel_engine
from app.infra.oltp_store import classify_sql_layer
from app.main import create_app


def test_group1_no_spurious_industry_link_or_invented_returns():
    stock = dict(
        symbol="600001.SH",
        code="600001",
        name="甲股",
        industry="机器设备",
        pct_chg=4,
        lhb_net_yi=1,
        structure_tag="",
        structure_tone="",
        verdict="榜单",
    )
    line = dict(theme_symbol="X", theme_name="机器人", tier_tag="主线", pct_chg=7)
    data = flow_map._build_flow_map("2026-12-25", {"listed_stocks": [stock]}, [line], {})
    node = data["theme_nodes"][0]
    assert node["id"] != "thm_X"
    assert node["cum_5d_pct"] is None and node["cum_10d_pct"] is None


def test_group2_retired_strategies_never_supply_focus():
    market = getattr(focus_watchlist, "STRATEGIES", None)
    if market is None:
        from app.domains.review.panoramic.focus_qualification import TREND

        market = [TREND]
    assert set(market) == {"trend_core_dip_v2"}


def test_group3_weak_noise_preserves_stock_and_cancels_sync():
    picks = [
        dict(
            symbol="600001.SH",
            grade="S",
            auto_sync_eligible=True,
            quant_facts={},
            composite_score=98,
            risk_counterpoints=[],
        )
    ]
    reject = dict(symbol="600001.SH", ai_verdict="REJECT", decision_code="WEAK_NOISE")
    if hasattr(funnel_engine, "apply_focus"):
        funnel_engine.apply_focus(picks, [reject], "run")
    assert [(p["grade"], p["auto_sync_eligible"]) for p in picks] == [("B", False)]
    assert picks[0]["quant_facts"]["original_grade"] == "S"


def test_group4_batch_and_details_share_transactional_database():
    assert classify_sql_layer("SELECT * FROM daily_focus_ai_runs JOIN daily_focus_ai_verdicts USING(run_id)") == "oltp"


def test_group5_manual_admin_endpoint_acknowledges_queue():
    path = "/api/v1/review/focus-watchlist/ai-judge"
    paths = create_app().openapi()["paths"]
    assert path in paths
    assert "202" in paths[path]["post"]["responses"]


def test_group6_harmless_natural_commentary_is_accepted():
    guard = dict(names={}, symbol="600001.SH", name="甲股", industry="", capital={}, cat=None)
    assert catalyst_validator._narrative_ok("等待抛压自然消化，再观察承接是否持续", guard)
