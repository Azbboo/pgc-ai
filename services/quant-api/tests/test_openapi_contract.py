"""The legacy dictionary schema must still accept all public auction fields and the new AI phase."""

import json
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import hot_cache, live_overlay_service, pipeline_service
from app.domains.market.sessions import CN
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


def test_auction_contract_matches_published_operations():
    published = Path(__file__).resolve().parents[3] / "packages/api-contract/openapi.json"
    paths = json.loads(published.read_text(encoding="utf-8"))["paths"]
    current = create_app().openapi()["paths"]
    for path in ("/api/v1/auction/matrix", "/api/v1/auction/run", "/api/v1/auction/dates"):
        assert current[path] == paths[path]


def test_pending_auction_response_keeps_legacy_fields_and_private_trace_out(public_workspace, monkeypatch):
    at = datetime(2026, 12, 4, 9, 26, tzinfo=CN)
    for module in (pipeline_service, live_overlay_service):
        monkeypatch.setattr(module, "now_cn", lambda: at)
    day = at.date().isoformat()
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            assert hot_cache.save_hot_auction_matrix(
                Settings(),
                day,
                {
                    "trade_date": day,
                    "is_frozen": True,
                    "ai_status": "pending",
                    "recorded_at_utc": "2026-12-04T01:25:08Z",
                    "candidates": [
                        {
                            "symbol": "600410.SH",
                            "name": "样本",
                            "strategy_tags": ["auction_hunter"],
                            "m_price": 10.1,
                            "auc_pct_chg": 1,
                            "hunter_score": 70,
                            "dual_ai_prob": 66,
                            "ai_degraded_reason": "temporary",
                            "_original_hunter_score": 70,
                            "_original_updated_at": "2026-12-04T01:25:08Z",
                            "trace_payload": {"internal": True},
                            "similar_cases": [],
                            "_tail_guard_applied": True,
                        }
                    ],
                },
            )
            response = client.get("/api/v1/auction/matrix", params={"strategy": "auction_hunter"})
            assert response.status_code == 200
            result = response.json()
            assert {
                "trade_date",
                "phase",
                "phase_label",
                "is_frozen",
                "is_historical_replay",
                "active_sector_filter",
                "engine_mode",
                "emotion",
                "sector_board",
                "nuclear_warnings",
                "overheat_warnings",
                "locked_limit_bellwethers",
                "strategy_counts",
                "calibration_summary",
                "candidates",
            } <= result.keys()
            assert result["ai_status"] == "pending" and result["ai_status_label"] == "量化秒出 · AI 评分中"
            assert result["phase_label"] == "09:25 已定格"
            row = result["candidates"][0]
            assert not {"trace_payload", "similar_cases", "_tail_guard_applied"} & row.keys()
            assert "ai_degraded_reason" not in row and not any(k.startswith("_") for k in row)
            assert row["quote_status"] == "PRE_OPEN" and row["cur_price"] is None
    finally:
        reset_db_singleton(None)
