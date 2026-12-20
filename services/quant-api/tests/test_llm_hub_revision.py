"""Optimistic concurrency, repair and runtime refresh of the shared configuration."""

from contextlib import contextmanager
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.domains.admin.schemas_llm_hub import AdminLlmHubUpdate
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.infra.oltp_store import PostgresOLTPStore
from app.services import llm_config_service as store
from tests.test_multi_model_hub import HUB, KEY, PING, payload, profile
from tests.test_multi_model_hub import hub as hub
from tests.test_research_jobs import desk as desk

LEGACY = "/api/v1/agents/config"


def test_two_editors_stale_update_cannot_delete_or_resurrect(hub):
    a, db, cfg = hub
    assert a.get(HUB).json()["version"] == 0
    assert a.put(HUB, json={"profiles": [], "expected_version": -1}).status_code == 422
    body = dict(profiles=[profile("main")], expected_version=0)
    assert a.put(HUB, json=body).json()["version"] == 1
    with TestClient(a.app, raise_server_exceptions=True) as b:
        version = b.get(HUB).json()["version"]
        both = dict(
            profiles=[profile("main"), profile("new")],
            scene_bindings={"brief": "new"},
            fallback_order=["new"],
            expected_version=version,
        )
        assert b.put(HUB, json=both).json()["version"] == 2
        before = get_setting(db, KEY_LLM_CONFIG)
        stale = a.put(HUB, json=dict(profiles=[profile("main", note="旧修改")], expected_version=version))
        assert stale.status_code == 409
        assert stale.json()["detail"] == "配置已被其他窗口更新，请先加载最新配置后重新核对保存"
        assert get_setting(db, KEY_LLM_CONFIG) == before
        store.load_persisted_llm_config(db, settings=cfg)
        assert store.resolve_llm_for_tier("brief", cfg, db).profile_id == "new"
        assert a.get(HUB).json()["fallback_order"] == ["new"]
        assert a.put(HUB, json={**body, "expected_version": 2}).json()["version"] == 3
        assert b.put(HUB, json={**both, "expected_version": 2}).status_code == 409
        assert [p["id"] for p in b.get(HUB).json()["profiles"]] == ["main"]
    assert a.put(LEGACY, json={"model": "fixed"}).is_success
    assert a.get(HUB).json()["version"] == 4
    assert a.put(HUB, json={**body, "expected_version": 3}).status_code == 409
    assert a.put("/api/v1/admin/settings", json={"llm_config": {"model": "field-update"}}).is_success
    assert get_setting(db, KEY_LLM_CONFIG)["hub_version"] == 5
    assert [p["id"] for p in a.get(HUB).json()["profiles"]] == ["main"]
    assert a.put(HUB, json={**payload(), "expected_version": 5}).json()["version"] == 6


def test_postgres_row_lock_precedes_version_read_and_commit_precedes_publication(hub, monkeypatch):
    _, _, cfg = hub
    tx = MagicMock(spec=PostgresOLTPStore)
    events = []
    tx.execute.side_effect = lambda sql, _: events.append(sql)
    tx.fetch_scalar.side_effect = lambda sql, _: events.append(sql)
    db = MagicMock()

    @contextmanager
    def transaction():
        yield tx
        events.append("commit")
        raise RuntimeError("commit failed")

    db.oltp_transaction = transaction

    def read(current, key, default):
        assert current is tx and key == KEY_LLM_CONFIG
        events.append("read")
        return {"hub_version": 7}

    monkeypatch.setattr(store, "get_setting", read)
    monkeypatch.setattr(
        store, "set_setting", lambda current, key, raw, **kw: events.append(raw["hub_version"])
    )
    body = AdminLlmHubUpdate(profiles=[], expected_version=7)
    with pytest.raises(RuntimeError, match="commit failed"):
        store.save_llm_hub(body, db=db, settings=cfg, updated_by="admin")
    assert "ON CONFLICT" in events[0] and "DO NOTHING" in events[0]
    assert "FOR UPDATE" in events[1]
    assert events[2:] == ["read", 8, "commit"]
    assert store.runtime_snapshot(cfg) == {}


@pytest.mark.parametrize("entry", [HUB, LEGACY])
def test_admin_can_repair_broken_legacy_fields_without_losing_good_values(hub, entry):
    client, db, cfg = hub
    assert client.put(HUB, json={**payload(), "expected_version": 0}).is_success
    old = get_setting(db, KEY_LLM_CONFIG)
    old.update(
        base_url="bad value",
        model="old",
        api_key="legacy-fixture",
        tier_routes={
            "risk": {"base_url": "file:///bad"},
            "fast": {"model": "kept", "api_key": "saved-fixture"},
        },
    )
    set_setting(db, KEY_LLM_CONFIG, old)
    assert store.load_persisted_llm_config(db, settings=cfg) == {}
    update = payload() if entry == HUB else dict(base_url="https://valid.invalid", model="fixed")
    if entry == HUB:
        for p in update["profiles"]:
            p.pop("api_key")
        update["expected_version"] = client.get(HUB).json()["version"]
    assert client.put(entry, json=update).is_success
    raw = get_setting(db, KEY_LLM_CONFIG)
    assert raw["hub_version"] == 2 and "bad" not in str(raw)
    assert raw["api_key"].startswith("enc:v1:") and KEY not in str(raw)
    snapshot = store.load_persisted_llm_config(db, settings=cfg)
    assert snapshot["api_key"] == "legacy-fixture"
    assert snapshot["tier_routes"]["fast"]["api_key"] == "saved-fixture"
    assert snapshot["model"] == ("old" if entry == HUB else "fixed")
    assert store.resolve_llm_for_tier("reasoning", cfg, db).profile_id == "deep"
    for invalid in ({"base_url": "bad value"}, {"tier_routes": {"fast": {"base_url": "bad value"}}}):
        assert client.put(LEGACY, json=invalid).status_code == 422
    assert get_setting(db, KEY_LLM_CONFIG) == raw


@pytest.mark.parametrize("cleared", [None, [], "invalid"])
def test_hot_refresh_preserves_on_read_failure_but_clears_on_empty(hub, monkeypatch, cleared):
    client, db, cfg = hub
    assert client.put(HUB, json={**payload(), "expected_version": 0}).is_success
    monkeypatch.setattr(store, "_runtime_llm_loaded_at", -100)
    with monkeypatch.context() as patch:

        def unavailable(*args):
            raise HTTPException(503, "unavailable")

        patch.setattr(store, "get_setting", unavailable)
        assert store.list_public_chat_models(cfg, db=db)["models"]
    set_setting(db, KEY_LLM_CONFIG, cleared)
    assert not store.list_public_chat_models(cfg, db=db)["models"]
    assert store.runtime_snapshot(cfg) == store.load_persisted_llm_config(db, settings=cfg) == {}


def test_admin_get_skips_stale_process_cache(hub):
    client, db, _ = hub
    client.put(HUB, json={**payload(), "expected_version": 0})
    set_setting(db, KEY_LLM_CONFIG, {"profiles": [], "hub_version": 10})
    assert client.get(HUB).json()["version"] == 10
    assert client.get(HUB).json()["profiles"] == []
    assert client.put(HUB, json={**payload(), "expected_version": 1}).status_code == 409


@pytest.mark.parametrize(
    "condition",
    [
        {},
        {"expected_version": None},
        {"expected_version": False},
        {"expected_version": "1"},
        {"expected_version": 1.5},
    ],
)
@pytest.mark.parametrize("deleting", [True, False])
def test_versionless_replacement_cannot_undo_an_add_or_delete(hub, condition, deleting):
    first, db, cfg = hub
    single = {"profiles": [profile("main")]}
    both = dict(
        profiles=[profile("main"), profile("new")], scene_bindings={"brief": "new"}, fallback_order=["new"]
    )
    start, updated = (both, single) if deleting else (single, both)
    assert first.put(HUB, json={**start, "expected_version": 0}).is_success
    second = TestClient(first.app)
    try:
        assert second.put(HUB, json={**updated, "expected_version": 1}).is_success
    finally:
        second.close()
    raw = get_setting(db, KEY_LLM_CONFIG)
    before = first.get(HUB).json()
    start["profiles"][0]["note"] = "过期草稿"
    rejected = first.put(HUB, json={**start, **condition})
    assert rejected.status_code == 422 and KEY not in rejected.text
    assert get_setting(db, KEY_LLM_CONFIG) == raw
    store.load_persisted_llm_config(db, settings=cfg)
    assert first.get(HUB).json() == before
    assert before["version"] == 2
    assert before["scene_bindings"]["brief"] == ("" if deleting else "new")
    assert before["fallback_order"] == ([] if deleting else ["new"])


def test_probe_resolves_fresh_version_and_key_even_while_runtime_is_stale(hub, monkeypatch):
    client, db, cfg = hub
    assert client.put(HUB, json={"profiles": [profile("main")], "expected_version": 0}).is_success
    cached = store.runtime_snapshot(cfg)
    fresh_key = "second-test-only"
    new_key = "third-test-only"
    update = dict(
        profiles=[profile("main", api_key=fresh_key), profile("new", api_key=new_key)], expected_version=1
    )
    assert client.put(HUB, json=update).json()["version"] == 2
    monkeypatch.setattr(store, "_runtime_llm_cfg", cached)
    assert store.runtime_snapshot(cfg)["hub_version"] == 1
    assert client.get(HUB).json()["version"] == 2
    seen = []
    original = httpx.AsyncClient

    def upstream(req):
        seen.append(req.headers["authorization"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(upstream)))
    for pid in ("main", "new", "removed"):
        stale = client.post(PING, json={"profile_id": pid, "expected_version": 1})
        assert (
            stale.status_code == 409 and stale.json()["detail"] == "配置版本已更新，请先加载最新配置后再测通"
        )
    assert not seen
    for body in (
        {"profile_id": "new", "expected_version": 2},
        {"profile_id": "main", "expected_version": 2},
        {"profile_id": "main"},
    ):
        response = client.post(PING, json=body)
        assert response.is_success and response.json()["ok"] and response.json()["version"] == 2
        assert all(key not in response.text for key in (KEY, fresh_key, new_key))
    assert seen == ["Bearer " + new_key, "Bearer " + fresh_key, "Bearer " + fresh_key]
    assert store.runtime_snapshot(cfg)["hub_version"] == 1
