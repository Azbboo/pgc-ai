"""Hub HTTP, storage, metering and advisor contracts using only isolated test data."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, get_optional_user
from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.copilot.llm_gateway import call_openai_chat_metered
from app.domains.copilot.metering import reserve_ai_credits
from app.infra.secret_crypto import decrypt_secret
from app.main import create_app
from app.services import agent_service
from app.services import llm_config_service as store
from app.storage.duckdb_client import get_db
from tests.advisor_v2_support import BODY, ask, response, setup
from tests.test_research_jobs import OWNER, STOCK
from tests.test_research_jobs import desk as desk

ROOT = "/api/v1/admin/llm"
HUB = ROOT + "/hub"
PING = ROOT + "/test"
CATALOG = "/api/v1/agents/models"
KEY = "fake-profile-key-only"
ADMIN = AuthUser(user_id=OWNER, username=OWNER, display_name="管理员", role="admin")
MEMBER = AuthUser(user_id="bravo", username="bravo", display_name="会员", role="trader")


def profile(pid="fast", **kwargs):
    return dict(
        {
            "id": pid,
            "display_name": "样本" + pid,
            "protocol": "openai",
            "model": "internal-" + pid,
            "base_url": "https://models.invalid/v1/",
            "api_key": KEY,
        },
        **kwargs,
    )


def payload():
    return dict(
        profiles=[
            profile("deep", protocol="anthropic", sort_order=3, display_name="深度旗舰"),
            profile("fast", sort_order=1, display_name="极速备援"),
            profile("daily", protocol="gemini", sort_order=2),
            profile("expensive", sort_order=4),
            profile("stopped", enabled=False),
            profile("missing", api_key=""),
        ],
        scene_bindings=dict(fast="fast", reasoning="deep", brief="daily"),
        fallback_order=["fast", "fast"],
    )


@pytest.fixture()
def hub(desk, monkeypatch):
    db = desk[0]
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    cfg = Settings(llm_api_key=None)
    db.execute("UPDATE users SET role='admin' WHERE user_id=?", [OWNER])
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_optional_user] = lambda: ADMIN
    monkeypatch.setattr(store, "_runtime_llm_cfg", {})
    monkeypatch.setattr(store, "_runtime_llm_loaded_at", 0)
    client = TestClient(app)
    yield client, db, cfg
    client.close()


def put_hub(client, body):
    version = client.get(HUB).json()["version"]
    return client.put(HUB, json={**body, "expected_version": version})


def test_admin_catalog_privacy_and_metering(hub):
    client, db, cfg = hub
    assert not client.get(HUB).json()["llm_configured"]
    saved = put_hub(client, payload())
    assert saved.status_code == 200 and KEY not in saved.text
    assert client.get(HUB).json() == saved.json()
    assert all("api_key" not in p for p in saved.json()["profiles"])
    assert saved.json()["fallback_order"] == ["fast"]
    raw = get_setting(db, KEY_LLM_CONFIG)
    assert KEY not in str(raw)
    assert all(row["api_key"].startswith("enc:v1:") for row in raw["profiles"] if row["id"] != "missing")
    logs = db.fetchall_dicts("SELECT * FROM audit_logs WHERE action='llm_config_update'")
    assert logs and KEY not in str(logs)
    store.load_persisted_llm_config(db, settings=cfg)
    assert store._resolve_llm_effective(cfg, db).profile_id == "fast"
    assert reserve_ai_credits(None, ADMIN, cfg, db=db).llm_configured
    status = store.get_redacted_llm_status(cfg, db=db)
    assert status["model"] == status["fast_model"] == "internal-fast"
    assert status["reasoning_model"] == status["risk_model"] == "internal-deep"
    assert status["pro_model"] == "internal-daily" and KEY not in str(status)
    client.app.dependency_overrides[get_optional_user] = lambda: MEMBER
    assert client.put(HUB, json={**payload(), "expected_version": saved.json()["version"]}).status_code == 403
    assert client.get(HUB).status_code == 403
    assert client.post(PING, json={"profile_id": "deep"}).status_code == 403
    response = client.get(CATALOG)
    public = response.json()
    assert public["default_mode"] == "auto" and public["llm_configured"]
    assert [p["id"] for p in public["models"]] == ["fast", "daily", "deep", "expensive"]
    assert all(set(p) == {"id", "label", "scenes", "is_default"} for p in public["models"])
    assert public["models"][0] == dict(id="fast", label="极速备援", scenes=["快速问答"], is_default=True)
    assert public["models"][2]["scenes"] == ["深度会诊"]
    assert not any(x in response.text for x in [KEY, "models.invalid", "anthropic", "gemini", "internal-"])
    client.app.dependency_overrides[get_optional_user] = lambda: None
    assert client.get(CATALOG).status_code == 401


def test_updates_preserve_both_legacy_and_profile_credentials(hub):
    client, db, cfg = hub
    store.set_runtime_llm_config(
        "https://old.invalid",
        "old",
        "legacy-fixture",
        db=db,
        settings=cfg,
        tier_routes={"fallback": {"model": "legacy-spare", "api_key": "fallback-fixture"}},
    )
    row = profile()
    row.pop("id")
    saved = put_hub(client, {"profiles": [row]}).json()["profiles"][0]
    assert re.fullmatch(r"prof_[a-f0-9]{8}", saved["id"])
    pid = saved["id"]
    store.set_runtime_llm_config(None, None, None, fast_model="older", db=db, settings=cfg)
    for patch, expected in [
        ({}, KEY),
        ({"api_key": None}, KEY),
        ({"api_key": REDACTED_VALUE}, KEY),
        ({"api_key": "replacement-fixture"}, "replacement-fixture"),
        ({"api_key": ""}, ""),
    ]:
        rows = [{**row, "id": pid, **patch} if patch else saved_without_key(saved)]
        updated = put_hub(client, {"profiles": rows})
        assert updated.status_code == 200
        raw = get_setting(db, KEY_LLM_CONFIG)
        assert raw["api_key"].startswith("enc:v1:") and raw["tier_routes"]["fallback"]["api_key"].startswith(
            "enc:v1:"
        )
        assert decrypt_secret(raw["profiles"][0]["api_key"], settings=cfg) == expected
        assert updated.json()["profiles"][0]["has_api_key"] == bool(expected)
        assert not any(
            v in str(raw) + updated.text
            for v in [KEY, "replacement-fixture", "legacy-fixture", "fallback-fixture"]
        )
    assert store.resolve_llm_for_tier("fast", cfg, db)[1] == "older"


def saved_without_key(saved):
    return {k: v for k, v in saved.items() if k != "has_api_key"}


@pytest.mark.parametrize("bad_value", [None, ["invalid"], "unexpected"])
def test_hub_put_replaces_non_object_setting(hub, bad_value):
    client, db, cfg = hub
    set_setting(db, KEY_LLM_CONFIG, bad_value)
    saved = put_hub(client, payload())
    assert saved.status_code == 200 and saved.json()["llm_configured"] and KEY not in saved.text
    raw = get_setting(db, KEY_LLM_CONFIG)
    assert raw["profiles"] and KEY not in str(raw)
    store.load_persisted_llm_config(db, settings=cfg)
    assert store.resolve_llm_for_tier("fast", cfg, db).profile_id == "fast"


def test_invalid_update_is_atomic_and_validation_does_not_echo(hub):
    client, db, cfg = hub
    assert put_hub(client, payload()).status_code == 200
    before = get_setting(db, KEY_LLM_CONFIG)
    changes = [
        {"profiles": [profile(base_url=url)]}
        for url in [
            "",
            "file:///foo",
            "https://a:b@test",
            "https://test?key=" + KEY,
            "https://test/#bad",
            "https://a:99999",
        ]
    ]
    changes.extend(
        [
            {"profiles": [profile(), profile()]},
            {"profiles": [profile(protocol="unknown")]},
            {"profiles": [profile("x")]},
            {"profiles": [profile("auto")]},
            {"profiles": [profile(display_name=" ")]},
            {"profiles": [profile(str(100 + i)) for i in range(21)]},
            {"profiles": [], "scene_bindings": {"fast": "gone"}},
            {"profiles": [], "fallback_order": ["gone"]},
        ]
    )
    for body in changes:
        res = put_hub(client, body)
        assert res.status_code == 422 and KEY not in res.text
    assert get_setting(db, KEY_LLM_CONFIG) == before
    assert store.resolve_llm_for_tier("reasoning", cfg, db).profile_id == "deep"
    assert KEY not in client.post(PING, json={"api_key": {"x": KEY}}).text


def test_scene_priority_and_strict_backup_list(hub):
    client, db, cfg = hub
    assert put_hub(client, payload()).status_code == 200
    for tier, expected in {
        "default": ["fast"],
        "fast": ["fast"],
        "reasoning": ["deep", "fast"],
        "risk": ["deep", "fast"],
        "pro": ["daily", "fast"],
        "brief": ["daily", "fast"],
    }.items():
        chain = store.resolve_llm_route_chain(tier, cfg, db)
        assert [r.profile_id for r in chain] == expected
    chosen = store.resolve_llm_route_plan("reasoning", cfg, db, model_profile_id="daily")
    assert [r.profile_id for r in chosen.routes] == ["daily", "fast"]
    assert chosen.requested_profile_id == "daily" and chosen.requested_label == "样本daily"
    for pid, reason in [("stopped", "停用"), ("missing", "未配置密钥"), ("deleted", "移除")]:
        plan = store.resolve_llm_route_plan("reasoning", cfg, db, model_profile_id=pid)
        assert reason in plan.requested_unavailable_reason and plan.routes[0].profile_id == "deep"
    body = payload()
    body["scene_bindings"]["brief"] = ""
    put_hub(client, body)
    assert store.resolve_llm_for_tier("brief", cfg, db).profile_id == "fast"
    body["scene_bindings"] = {}
    body["fallback_order"] = ["missing", "stopped"]
    put_hub(client, body)
    assert [
        r.profile_id for r in store.resolve_llm_route_chain("fast", cfg, db, model_profile_id="deep")
    ] == ["deep"]
    assert store.resolve_llm_for_tier("default", cfg, db).profile_id == "fast"
    put_hub(client, {"profiles": []})
    assert not store.is_llm_configured(cfg, db=db)
    assert not store.resolve_llm_for_tier("fast", cfg, db)[2]
    store.set_runtime_llm_config(
        None, None, None, db=db, settings=cfg, tier_routes={"risk": {"api_key": KEY}}
    )
    assert store.is_llm_configured(cfg, db=db)


def test_explicit_backups_exclude_other_scenes_and_legacy_primary(hub):
    client, db, cfg = hub
    body = payload()
    body["scene_bindings"]["reasoning"] = "expensive"
    body["fallback_order"] = ["stopped", "daily", "missing", "fast", "deep", "daily"]
    assert put_hub(client, body).status_code == 200
    store.set_runtime_llm_config("https://old.invalid", "legacy", KEY, db=db, settings=cfg)

    def chain(pid):
        routes = store.resolve_llm_route_chain("reasoning", cfg, db, model_profile_id=pid)
        return [r.profile_id or r[1] for r in routes]

    assert chain("fast") == ["fast", "daily", "deep"]
    assert chain("auto") == chain("stopped") == ["expensive", "daily", "fast", "deep"]
    store.set_runtime_llm_config(
        None, None, None, db=db, settings=cfg, tier_routes={"fallback": {"model": "last", "api_key": KEY}}
    )
    assert chain("fast") == ["fast", "daily", "deep", "last"]
    body["fallback_order"] = []
    put_hub(client, body)
    assert chain("fast") == ["fast", "expensive", "legacy", "last"]


@pytest.mark.parametrize("pid", ["auto", "main", "stopped"])
async def test_no_unlisted_scene_after_503(hub, monkeypatch, pid):
    client, db, cfg = hub
    body = dict(
        profiles=[profile("main"), profile("lab"), profile("spare"), profile("stopped", enabled=False)],
        scene_bindings={"reasoning": "main", "fast": "lab"},
        fallback_order=["spare"],
    )
    assert put_hub(client, body).status_code == 200
    chain = store.resolve_llm_route_chain("reasoning", cfg, db, model_profile_id=pid)
    assert [r.profile_id for r in chain] == ["main", "spare"]

    async def refuse(request):
        return httpx.Response(503)

    requests, _ = setup(monkeypatch, refuse, chain=chain)
    _, done = await ask(db, settings=cfg, model_profile_id=pid, deep_consult=True)
    assert not done["llm_used"] and len(requests) == 4
    for role in ("主攻多头派", "空头风控派"):
        sent = [r["model"] for r in requests if role in r["messages"][0]["content"]]
        assert sent == ["internal-main", "internal-spare"]


@pytest.mark.parametrize("enabled", [True, False])
def test_unbound_scenes_follow_catalog_default_before_any_backup(hub, enabled):
    client, db, cfg = hub
    profiles = [profile("spare", sort_order=2, enabled=enabled), profile("main", sort_order=1)]
    assert put_hub(client, dict(profiles=profiles, fallback_order=["spare"])).is_success
    assert [m["id"] for m in client.get(CATALOG).json()["models"] if m["is_default"]] == ["main"]
    for tier in ("default", "fast", "reasoning", "risk", "brief", "pro"):
        for pid in ("auto", "gone"):
            routes = store.resolve_llm_route_chain(tier, cfg, db, model_profile_id=pid)
            assert [r.profile_id for r in routes] == (["main", "spare"] if enabled else ["main"])


def test_probe_stored_draft_and_failures(hub, monkeypatch):
    client, db, _ = hub
    put_hub(client, payload())
    initial = get_setting(db, KEY_LLM_CONFIG)
    original = httpx.AsyncClient
    requests = []
    status = 200

    def handler(req):
        requests.append(req)
        if status is None:
            raise httpx.ReadTimeout(KEY)
        if status != 200:
            return httpx.Response(status, json={"error": KEY})
        return httpx.Response(200, json={"content": [{"type": "text", "text": "OK " + KEY}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(handler)))
    for body in (
        {"profile_id": "deep"},
        dict(protocol="anthropic", base_url="https://draft.invalid", model="demo", api_key=KEY),
    ):
        res = client.post(PING, json=body)
        assert res.status_code == 200 and res.json()["ok"] and KEY not in res.text
        assert requests[-1].headers["x-api-key"] == KEY and KEY not in str(requests[-1].url)
        data = json.loads(requests[-1].content)
        assert data["max_tokens"] == 128 and data["messages"][0]["content"][0]["text"] == "只回复OK"
    for status, code in [
        (401, "auth_error"),
        (403, "auth_error"),
        (404, "not_found"),
        (429, "rate_limit"),
        (502, "upstream_error"),
        (None, "timeout"),
    ]:
        res = client.post(PING, json={"profile_id": "deep"})
        assert res.status_code == 200 and not res.json()["ok"] and KEY not in res.text
        assert res.json()["status_code"] == status and res.json()["error_code"] == code
    assert len(requests) == 8 and get_setting(db, KEY_LLM_CONFIG) == initial


@pytest.mark.parametrize("protocol", ["openai", "anthropic", "gemini"])
async def test_probe_accepts_short_truncated_text_but_chat_keeps_threshold(hub, monkeypatch, protocol):
    client, _, _ = hub
    original = httpx.AsyncClient
    sent = []
    reply = "好的，收到！OK"

    def handler(req):
        sent.append(json.loads(req.content))
        if protocol == "openai":
            data = {"choices": [{"message": {"content": reply}, "finish_reason": "length"}]}
        elif protocol == "anthropic":
            data = {"content": [{"type": "text", "text": reply}], "stop_reason": "max_tokens"}
        else:
            data = {"candidates": [{"content": {"parts": [{"text": reply}]}, "finishReason": "MAX_TOKENS"}]}
        return httpx.Response(200, json=data)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(handler)))
    draft = dict(protocol=protocol, base_url="https://draft.invalid", model="demo", api_key=KEY)
    result = client.post(PING, json=draft).json()
    assert result["ok"] and result["reply_preview"] == reply
    assert sent[0].get("max_tokens", sent[0].get("generationConfig", {}).get("maxOutputTokens")) == 128
    usage = {}
    text, _, _ = await call_openai_chat_metered(
        **draft, messages=[{"role": "user", "content": "分析"}], usage_out=usage, bypass_request_guard=True
    )
    assert text is None and usage["reason_code"] == "truncated_empty"
    reply = "好"
    assert client.post(PING, json=draft).json()["ok"]
    reply = " "
    assert not client.post(PING, json=draft).json()["ok"]


@pytest.mark.parametrize("streaming", [False, True])
async def test_advisor_pre_accept_failover_keeps_model_mode(hub, monkeypatch, streaming):
    client, db, cfg = hub
    put_hub(client, payload())

    async def reply(body):
        if body["model"] == "internal-deep":
            raise httpx.ConnectTimeout(KEY)
        return (
            response({"content": BODY})
            if streaming
            else httpx.Response(200, json={"choices": [{"message": {"content": BODY}}]})
        )

    requests, meter = setup(monkeypatch, reply)
    events, done = await ask(db, settings=cfg, streaming=streaming, model_profile_id="deep")
    assert [r["model"] for r in requests] == ["internal-deep", "internal-fast"]
    assert done["engine_mode"] == "大模型交易参谋" and done["llm_used"] and not done["degraded"]
    assert done["fallback_used"] and done["profile_id"] == "fast" and done["model_used"] == "internal-fast"
    assert done["fallback_from_label"] == "深度旗舰" and done["model_label"] == "极速备援"
    assert "响应超时" in done["fallback_notice"] == dict(events)["meta"]["fallback_notice"]
    assert KEY not in str(events) and meter.call_args.kwargs["model_name"] == "internal-fast"
    if not streaming:
        info = await agent_service.run_stock_analyst(
            db, OWNER, STOCK, "个股研判", cfg, model_profile_id="stopped"
        )
        assert info["engine_mode"] == "大模型" and "停用" in info["fallback_notice"]


async def test_http_200_native_stream_is_committed_even_before_first_delta(hub, monkeypatch):
    client, db, cfg = hub
    put_hub(client, payload())

    async def broken(_):
        return httpx.Response(200, text='data: {"type":"message_start","message":{}}\n\n')

    requests, meter = setup(monkeypatch, broken)
    _, done = await ask(db, settings=cfg, model_profile_id="deep")
    assert len(requests) == 1 and done["degraded"] and not meter.call_args.kwargs["llm_used"]
    assert not done["fallback_used"] and not done["fallback_notice"]


def test_database_failure_does_not_publish_an_unsaved_config(hub, monkeypatch):
    client, db, cfg = hub
    put_hub(client, payload())
    previous = store.get_redacted_llm_status(cfg, db=db)

    def failed(*args, **kwargs):
        raise RuntimeError("write rejected")

    monkeypatch.setattr(store, "set_setting", failed)
    with pytest.raises(RuntimeError, match="write rejected"):
        put_hub(client, {"profiles": []})
    assert store.get_redacted_llm_status(cfg, db=db) == previous
    assert get_setting(db, KEY_LLM_CONFIG)["profiles"]


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
@pytest.mark.parametrize("streaming", [True, False])
async def test_native_advisor_tool_roundtrip(hub, monkeypatch, protocol, streaming):
    from tests.test_llm_protocols import A_PARTS, G_PARTS, anthropic, frames, gemini, stream_response

    client, db, cfg = hub
    put_hub(client, payload())

    async def reply(body):
        if protocol == "anthropic":
            is_followup = body["messages"][-1]["content"][0]["type"] == "tool_result"
            if not is_followup:
                return (
                    stream_response(frames(protocol))
                    if streaming
                    else httpx.Response(200, json=anthropic(A_PARTS))
                )
            assert body["messages"][-1]["content"][0]["tool_use_id"] == "abc"
            if streaming:
                return stream_response(
                    [
                        {"type": "content_block_start", "content_block": {"type": "text", "text": BODY}},
                        {"type": "message_stop"},
                    ]
                )
            return httpx.Response(200, json=anthropic([{"type": "text", "text": BODY}]))
        response_part = body["contents"][-1]["parts"][0].get("functionResponse")
        if not response_part:
            return (
                stream_response(frames(protocol)) if streaming else httpx.Response(200, json=gemini(G_PARTS))
            )
        assert response_part["name"] == "quote"
        assert body["contents"][-2]["parts"][-1]["thoughtSignature"] == "signature"
        result = gemini([{"text": BODY}])
        return stream_response([result]) if streaming else httpx.Response(200, json=result)

    requests, _ = setup(monkeypatch, reply)
    pid = "deep" if protocol == "anthropic" else "daily"
    events, done = await ask(db, settings=cfg, streaming=streaming, model_profile_id=pid)
    assert len(requests) == 2 and done["llm_used"] and done["reply"] == BODY
    assert done["profile_id"] == pid and not done["fallback_used"]
    assert dict(events)["tool_result"]["ok"] is False
