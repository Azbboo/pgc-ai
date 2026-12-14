"""Read-side strategy queries must not generate historical results or mutate existing data."""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import query_service, verification_service
from app.domains.strategy.repository import clear_bundle_cache
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


def test_first_arena_scan_only_evaluates_requested_day(public_workspace, demo_market_data, tmp_path):
    db = DuckDBClient(tmp_path / "scan.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client, ExitStack() as stack:
            dates = db.fetchall_tuples("SELECT DISTINCT CAST(trade_date AS VARCHAR) FROM screener_daily_snapshot ORDER BY 1")
            assert len(dates) > 2
            requested = dates[-2][0]
            stack.enter_context(patch.object(verification_service, "sync_and_verify_strategy_arena", side_effect=AssertionError))
            evaluate = stack.enter_context(patch.object(
                query_service, "evaluate_strategy_on_date", wraps=query_service.evaluate_strategy_on_date,
            ))
            writes = [stack.enter_context(patch.object(db, fn, wraps=getattr(db, fn))) for fn in ("execute", "executemany")]
            url = "/api/v1/strategy/arena"
            arena = client.get(url, params={"trade_date": requested, "refresh": True})
            assert arena.status_code == 200
            result = arena.json()
            assert result["trade_date"] == requested and "暂无历史验真" in result["history_notice"]
            assert len(evaluate.call_args_list) == len(result["strategies"])
            assert {call.args[3] for call in evaluate.call_args_list} == {requested}
            assert client.get(url, params={"trade_date": "1900-01-02"}).status_code == 404
            assert client.get("/api/v1/strategy/history").json()["total"] == 0
            perf = client.get("/api/v1/strategy/performance").json()
            assert perf["leaderboard"] == [] and perf["history_notice"]
            evo = client.get("/api/v1/strategy/evolution").json()
            assert "暂无" in evo["overall_brief"] and evo["pending_count"] == 0
            for write in writes:
                write.assert_not_called()
    finally:
        clear_bundle_cache()
        reset_db_singleton(None)
        db.close()


def test_no_snapshot_does_not_fabricate_candidates_or_replace_existing_ledger(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "empty.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            result = client.get("/api/v1/strategy/arena").json()
            assert result["items"] == [] and result["history_days"] == 0
            assert "暂无行情" in result["history_notice"]
            version, strategy = db.fetchall_tuples(
                "SELECT version_id, strategy_id FROM strategy_versions WHERE status = 'ACTIVE' LIMIT 1"
            )[0]
            db.execute(
                """
                INSERT INTO strategy_daily_picks (trade_date, version_id, strategy_id, symbol, name, factors_json)
                VALUES ('2026-11-25', ?, ?, '600519.SH', '历史样本', '{}')
                """,
                [version, strategy],
            )
            history = client.get("/api/v1/strategy/history").json()
            assert history["total"] == 1 and history["items"][0]["name"] == "历史样本"
            assert history["summary"]["verified"] == 0 and history["history_notice"]
            assert db.fetch_scalar("SELECT COUNT(*) FROM strategy_evolution_proposals") == 0
    finally:
        clear_bundle_cache()
        reset_db_singleton(None)
        db.close()
