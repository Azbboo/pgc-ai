"""Tests for Screener v2: scenario categories, trader playbooks, hit counts & multi-strategy resonance."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def screener_client(public_workspace, demo_market_data, tmp_path):
    db = DuckDBClient(tmp_path / "screener_v2.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_arena_returns_categories_guides_hit_counts_and_pure_chinese(screener_client) -> None:
    client, _db = screener_client

    res = client.get("/api/v1/strategy/arena", params={"strategy_id": "vol_breakout"})
    assert res.status_code == 200, res.text
    body = res.json()

    # Categories & summary enrichment
    cat_keys = [c["key"] for c in body["categories"]]
    assert cat_keys == ["auction", "breakout", "pullback", "trend_rotation", "flow", "observation"]

    obs_items = [s for s in body["strategies"] if s.get("is_observation_demoted")]
    assert {s["strategy_id"] for s in obs_items} == {
        "weak_to_strong", "first_board_pullback", "r09_anti_nuke", "chan_structure_buy", "breakout_pullback_vcp",
        "mainline_leader_dip", "hotmoney_resonance", "broken_board_rebound",
        "auction_hunter", "r03_leader_relay", "sector_resonance_trend", "inst_vcp_breakout",
    }
    assert all(s["category"] == "observation" for s in obs_items)

    for s in body["strategies"]:
        assert isinstance(s["today_hit_count"], int) and s["today_hit_count"] >= 0
        assert s["category"] in cat_keys
        assert s["category_label"]

    # Selected strategy guide with dynamically translated thresholds
    guide = body["selected_strategy"]["guide"]
    assert guide["core_logic"]
    assert guide["entry_discipline"]
    assert guide["exit_discipline"]
    assert len(guide["risk_warnings"]) >= 2
    assert len(guide["thresholds"]) >= 3
    th_text = " ".join(f"{t['label']} {t['value']}" for t in guide["thresholds"])
    assert "量比" in th_text

    # Zero banned developer/technical jargon in user-facing guide payload
    guide_json = json.dumps(guide, ensure_ascii=False)
    for forbidden in ("VWAP", "VBP", "SOP", "DuckDB", "Redis", "JWT", "API", "JSON", "Treemap", "MeoZ"):
        assert forbidden not in guide_json


def test_arena_resonance_mode_excludes_observation_and_sorts_by_hit_count(screener_client) -> None:
    client, _db = screener_client

    res = client.get("/api/v1/strategy/arena", params={"strategy_id": "resonance"})
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["selected_strategy"]["strategy_id"] == "resonance"
    assert body["selected_strategy"]["guide"]["thresholds"]
    assert "resonance_summary" in body
    summary = body["resonance_summary"]
    assert summary["count"] == len(body["items"])
    assert summary["excluded_strategy_count"] >= 1  # observation strategy at minimum

    items = body["items"]
    for idx, it in enumerate(items):
        assert it["hit_strategy_count"] >= 2
        matched_ids = {m["strategy_id"] for m in it["matched_strategies"]}
        assert matched_ids.isdisjoint({"first_board_pullback", "weak_to_strong", "r09_anti_nuke"})
        if idx > 0:
            prev = items[idx - 1]
            assert (prev["hit_strategy_count"], prev["score"]) >= (it["hit_strategy_count"], it["score"])
