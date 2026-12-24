"""v7.0 Contract & Engine Tests: 6-Strategy Arena, Multi-Horizon Verification, Dual-Track 100万 Portfolio, Self-Evolving Agent & Unified Battle Plan."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy.verification_service import sync_and_verify_strategy_arena
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from tests.strategy_evolution_samples import seed_breakout_samples


@pytest.fixture()
def v7_client(public_workspace, demo_market_data, tmp_path):
    db = DuckDBClient(tmp_path / "v7_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_v7_six_strategy_arena_and_dual_track_performance(v7_client) -> None:
    client, db = v7_client

    seed_breakout_samples(db)
    # 1. All 6 strategies return valid arena payloads with quadrant metadata & emotion advice
    strategy_ids = [
        "vol_breakout",
        "first_board",
        "first_board_pullback",
        "mainline_leader_dip",
        "weak_to_strong",
        "hotmoney_resonance",
        "broken_board_rebound",
        "r08_weak_to_strong",
        "auction_hunter",
        "r03_leader_relay",
        "r09_anti_nuke",
        "sector_resonance_trend",
        "inst_vcp_breakout",
        "trend_core_dip_v2",
        "consumer_dividend_rotation",
        "chan_structure_buy", "breakout_pullback_vcp",
    ]
    for sid in strategy_ids:
        res = client.get("/api/v1/strategy/arena", params={"strategy_id": sid})
        assert res.status_code == 200
        body = res.json()
        assert body["selected_strategy"]["strategy_id"] == sid
        assert len(body["strategies"]) == 17
        assert body["emotion"]["stage_key"] in ("ice", "start", "ferment", "climax", "diverge", "ebb")
        assert body["history_days"] >= 15
        for item in body["items"]:
            assert "quadrant" in item and "x" in item["quadrant"] and "y" in item["quadrant"]
            assert "levels" in item and item["levels"]["stop_price"] > 0

    # Backfill is an explicit worker/admin operation, never a side effect of opening the arena.
    assert db.fetch_scalar("SELECT COUNT(*) FROM strategy_daily_picks") == 0
    sync_and_verify_strategy_arena(db, days=45, run_evolution=False, hydrate_remote=False)
    # 2. Dual-track performance (100万 disciplined portfolio vs benchmarks + 15x6 emotion heatmap)
    perf_res = client.get("/api/v1/strategy/performance", params={"window_days": 45})
    assert perf_res.status_code == 200
    perf = perf_res.json()
    assert len(perf["leaderboard"]) >= 17
    assert len(perf["heatmap"]) == 17
    for row in perf["heatmap"]:
        assert len(row["cells"]) == 6
    for lb in perf["leaderboard"]:
        assert lb["portfolio_final_wan"] > 0
        assert 0.0 <= lb["win_rate"] <= 100.0
        assert 0.0 <= lb["big_noodle_rate"] <= 100.0

    # 3. Historical pick outcome ledger
    hist_res = client.get("/api/v1/strategy/history", params={"days": 25, "outcome_filter": "ALL"})
    assert hist_res.status_code == 200
    hist = hist_res.json()
    assert hist["total"] >= 1
    verified_rows = [x for x in hist["items"] if x["next_close_pct"] is not None]
    assert len(verified_rows) >= 1


def test_v7_self_evolving_agent_lifecycle_shadow_adopt_and_rollback(v7_client) -> None:
    client, db = v7_client
    seed_breakout_samples(db)
    reg = client.post("/api/v1/auth/register", json={"username": "evo_admin", "password": "password123"})
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    admin_hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Trigger full verification + evolution run offline as platform admin
    run_res = client.post(
        "/api/v1/strategy/evolution/run",
        headers=admin_hdr,
        json={"days": 45, "force_rescan": False, "hydrate_remote": False, "polish_with_llm": False},
    )
    assert run_res.status_code == 200
    run_body = run_res.json()
    assert run_body["ok"] is True
    evo = run_body["evolution"]
    assert len(evo["proposals"]) >= 1

    # Strict pure-Chinese redline check on Agent narratives
    evo_json = json.dumps(evo, ensure_ascii=False)
    for forbidden in ("VWAP", "VBP", "DuckDB", "Treemap", "MeoZ", "Stage 3"):
        assert forbidden not in evo_json

    prop0 = evo["proposals"][0]
    assert prop0["status"] == "PROPOSED"
    assert len(prop0["diff_items"]) >= 1

    # Action 1: Send proposal to shadow pool
    sh_res = client.post(
        f"/api/v1/strategy/evolution/proposals/{prop0['proposal_id']}/action",
        headers=admin_hdr,
        json={"action": "shadow"},
    )
    assert sh_res.status_code == 200
    assert sh_res.json()["ok"] is True
    assert len(sh_res.json()["evolution"]["shadow_versions"]) >= 1

    # Action 2: Adopt another proposal (if present) and verify rollback back to v1.0
    remaining = [p for p in sh_res.json()["evolution"]["proposals"] if p["status"] == "PROPOSED"]
    if not remaining:
        # The only proposal just entered observation. A stale copy cannot also be adopted.
        repeated = client.post(
            f"/api/v1/strategy/evolution/proposals/{prop0['proposal_id']}/action",
            headers=admin_hdr, json={"action": "adopt"},
        )
        assert repeated.status_code in (400, 409)
        another = client.post(
            "/api/v1/strategy/evolution/run", headers=admin_hdr,
            json={"days": 45, "hydrate_remote": False, "polish_with_llm": False},
        )
        assert another.status_code == 200
        remaining = [p for p in another.json()["evolution"]["proposals"] if p["status"] == "PROPOSED"]
    assert remaining
    target_prop = remaining[0]
    assert target_prop["proposal_id"] != prop0["proposal_id"]
    if target_prop["status"] == "PROPOSED":
        ad_res = client.post(
            f"/api/v1/strategy/evolution/proposals/{target_prop['proposal_id']}/action",
            headers=admin_hdr,
            json={"action": "adopt"},
        )
        assert ad_res.status_code == 200
        assert ad_res.json()["ok"] is True
        base_vid = target_prop["base_version_id"]

        rb_res = client.post(f"/api/v1/strategy/versions/{base_vid}/rollback", headers=admin_hdr)
        assert rb_res.status_code == 200
        assert rb_res.json()["ok"] is True
        tree = rb_res.json()["evolution"]["version_tree"]
        restored = next(v for v in tree if v["version_id"] == base_vid)
        assert restored["status"] == "ACTIVE"


def test_v7_unified_battle_plan_meta_audit_and_theme_quadrant(v7_client) -> None:
    client, db = v7_client
    reg = client.post("/api/v1/auth/register", json={"username": "battle_trader", "password": "password123"})
    assert reg.status_code == 200
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Add stock with strategy provenance + planned position %
    add_res = client.post(
        "/api/v1/research-pool/add",
        headers=hdr,
        json={
            "symbols": ["600410.SH"],
            "source_tag": "温和放量启动",
            "source_strategy": "vol_breakout",
            "planned_pct": 20,
        },
    )
    assert add_res.status_code == 200
    pool = add_res.json()
    item = next(x for x in pool if x["symbol"] == "600410.SH")
    assert item["planned_pct"] == 20
    assert item["ma5"] > 0 and item["ma10"] > 0 and item["peak_chip"] > 0

    # Update battle plan metadata
    patch_res = client.patch(
        "/api/v1/research-pool/600410.SH/meta",
        headers=hdr,
        json={"planned_pct": 25, "alerts_mounted": True, "plan_status": "READY"},
    )
    assert patch_res.status_code == 200
    patched = next(x for x in patch_res.json() if x["symbol"] == "600410.SH")
    assert patched["planned_pct"] == 25
    # A flag alone cannot stand in for a saved and enabled rule.
    assert patched["alerts_mounted"] is False
    rule = client.post("/api/v1/monitor/rules", headers=hdr,
        json={"symbol":"600410.SH", "name":"华胜天成","rule_type":"PRICE_BELOW","threshold":14})
    assert rule.status_code == 200
    def mounted():
        refreshed = client.get("/api/v1/research-pool",headers=hdr).json()
        return next(x for x in refreshed if x["symbol"] == "600410.SH")["alerts_mounted"]
    assert mounted() is True
    assert client.patch("/api/v1/monitor/rules/" + rule.json()["rule_id"],
        headers=hdr, json={"enabled":False}).status_code==200
    assert mounted() is False

    # Simulate an earlier added_trade_date so battle-plan auto-audit fills real T+1 outcome
    earliest_td = str(db.fetch_scalar("SELECT MIN(trade_date) FROM daily_quotes"))[:10]
    db.execute(
        "UPDATE user_battle_plan_meta SET added_trade_date = ? WHERE symbol = '600410.SH'",
        [earliest_td],
    )
    audit_res = client.post("/api/v1/research-pool/audit", headers=hdr)
    assert audit_res.status_code == 200
    assert audit_res.json()["audited"] >= 1
    audited_item = next(x for x in audit_res.json()["items"] if x["symbol"] == "600410.SH")
    assert audited_item["audit_t1_close_pct"] is not None
    assert audited_item["plan_status"] == "AUDITED"

    # Verify theme quadrant fields for M2 ThemeQuadrantChart
    tb_res = client.get("/api/v1/theme-radar/board")
    assert tb_res.status_code == 200
    themes = tb_res.json()["themes"]
    assert len(themes) >= 1
    assert "cum_5d_pct" in themes[0] and "quadrant_tag" in themes[0]
