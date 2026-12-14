"""Manual sync acknowledgments must describe actual worker results."""

import time

import pytest

from app.domains.admin.command_results import classify
from app.domains.strategy import impact
from app.domains.strategy import lifecycle_service as life
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.infra.worker_commands import LIMIT, CommandUnavailable, dispatch
from tests.test_adr003_m4_ops_and_contract import _create_user_and_headers
from tests.test_adr003_m4_ops_and_contract import client_and_db as client_and_db
from tests.test_strategy_impact import proposal
from tests.test_strategy_tracking import db as db


def test_queued_not_done_and_offline_fallback_not_a_refresh():
    assert classify("screener_refresh", {"synced": True, "queued": True})[0] == "queued"
    assert classify("sync_directory", {"source": "starter", "count": 110})[0] == "skipped"
    assert classify("intel_refresh", {"synced": True, "hot_count": 0, "news_count": 0})[0] == "skipped"
    assert classify("full_sync", {"status": "failed"})[0] == "failed"
    assert classify("full_sync", {"status": "partial"})[0] == "partial"
    assert (
        classify("strategy_evolution", {"ok": True, "strategies_verified": 3, "model_skipped": True})[0]
        == "partial"
    )
    assert (
        classify("strategy_evolution", {"ok": True, "strategies_verified": 3, "history_days": 20})[0]
        == "done"
    )


def test_observability_is_admin_only_and_redis_failure_never_returns_queued(client_and_db, monkeypatch):
    client, store = client_and_db
    _, admin = _create_user_and_headers(store, username="adminops", role="admin")
    _, reader = _create_user_and_headers(store, username="reader")
    journal = "/api/v1/admin/quality/commands"
    path = "/api/v1/market/sync-directory"
    assert client.get(journal, headers=reader).status_code == 403
    assert client.post(path, headers=reader).status_code == 403
    rt = RedisRuntime("")
    reset_redis_runtime(rt)
    response = client.post(path, headers=admin)
    assert response.status_code == 200 and response.json()["outcome"] == "skipped"
    history = client.get(journal, headers=admin)
    row = history.json()["items"][0]
    assert row["command_id"] == response.json()["command_id"] and not row["scheduled"]
    assert "no-store" in history.headers["cache-control"]

    class Broken:
        def eval(self, *args):
            raise RuntimeError("private internal error")

    monkeypatch.setattr(store, "read_only", True)
    unavailable = client.post(path, headers=admin)
    assert unavailable.status_code == 503 and rt.pop_worker_command(0) is None
    monkeypatch.setattr(rt, "_sync_client", Broken())
    with pytest.raises(CommandUnavailable) as caught:
        dispatch(rt, "sync_directory")
    assert "private internal" not in str(caught.value)


def test_backpressure_never_evicts_and_stale_work_is_rejected(monkeypatch):
    rt = RedisRuntime("")
    with pytest.raises(CommandUnavailable):
        dispatch(rt, "sync_directory")
    ids = [rt.enqueue_worker_command("full_sync")["command_id"] for i in range(LIMIT)]
    with pytest.raises(CommandUnavailable):
        rt.enqueue_worker_command("full_sync")
    assert [rt.pop_worker_command(0)["command_id"] for _ in range(LIMIT)] == ids
    cmd = rt.enqueue_worker_command("sync_directory", {"mode": "not displayed"})
    later = time.time() + 3610
    monkeypatch.setattr(time, "time", lambda: later)
    assert rt.pop_worker_command(0) is None
    row = rt.command_history().items[0]
    assert row.state == "expired" and row.command_id == cmd["command_id"]
    assert "not displayed" not in row.model_dump_json()


def test_promotion_is_committed_even_if_rescan_is_unavailable(db, monkeypatch):
    proposal(db)
    before = impact.preview(db, "case", "adopt")

    def offline(*a, **kw):
        raise CommandUnavailable("internal details")

    monkeypatch.setattr(life, "_rescan_or_enqueue_version", offline)
    res = life.act_on_proposal(db, "case", "adopt", review_key=before.review_key)
    assert res["ok"] and res["rescan_state"] == "failed"
    assert "internal" not in str(res) and not res["queued_rescan"]
    assert (
        db.fetch_scalar("SELECT status FROM strategy_versions WHERE version_id=?", [res["version_id"]])
        == "ACTIVE"
    )
