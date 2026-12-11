"""Worker command tests for strategy evolution rescan handoff & batch LLM overfitting review."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worker import main as worker_main
from worker.config import WorkerSettings, ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def test_worker_handles_rescan_strategy_version_command(monkeypatch: Any, tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "worker_rescan.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        cfg = Settings()
        ws = WorkerSettings(DUCKDB_PUBLISH_PATH="/tmp/pub_rescan.duckdb")  # type: ignore[call-arg]
        captured: dict[str, Any] = {}
        published: list[str] = []

        def _fake_rescan(_db: Any, version_id: str, *, force_rescan: bool = True, settings: Any = None) -> dict[str, Any]:
            captured["version_id"] = version_id
            captured["force_rescan"] = force_rescan
            return {"ok": True, "version_id": version_id}

        monkeypatch.setattr(worker_main, "rescan_single_strategy_version", _fake_rescan)
        monkeypatch.setattr(worker_main, "publish_duckdb_snapshot", lambda _db, p: published.append(p) or True)

        worker_main._handle_worker_command(
            {"action": "rescan_strategy_version", "version_id": "vol_breakout@shadow-123", "force_rescan": True},
            db,
            cfg,
            ws,
        )
        assert captured == {"version_id": "vol_breakout@shadow-123", "force_rescan": True}
        assert published == ["/tmp/pub_rescan.duckdb"]
    finally:
        db.close()


def test_worker_strategy_evolution_command_triggers_llm_review(monkeypatch: Any, tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "worker_evo_llm.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        cfg = Settings()
        ws = WorkerSettings(DUCKDB_PUBLISH_PATH="")  # type: ignore[call-arg]
        calls: list[str] = []

        monkeypatch.setattr(
            worker_main,
            "sync_and_verify_strategy_arena",
            lambda _db, **_k: calls.append("sync") or {"ok": True},
        )

        async def _fake_polish(_db: Any, *, max_proposals: int = 3, **_k: Any) -> int:
            calls.append(f"polish:{max_proposals}")
            return 2

        monkeypatch.setattr(worker_main, "polish_top_pending_proposal_with_llm", _fake_polish)
        worker_main._handle_worker_command(
            {"action": "strategy_evolution", "days": 45, "polish_with_llm": True},
            db,
            cfg,
            ws,
        )
        assert calls == ["sync", "polish:3"]
    finally:
        db.close()
