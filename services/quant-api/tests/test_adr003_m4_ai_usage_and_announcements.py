"""M4 Tests: AI Usage Telemetry (#24) & Announcements Backend (#25)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.membership.plans_service import ensure_default_membership_plans
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from app.storage.us_duckdb_client import reset_us_duckdb_singleton
from tests._us_test_helpers import seed_test_us_symbol


@pytest.fixture()
def client_and_db(public_workspace, tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "m4_us.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "m4_us_pq"))
    get_settings.cache_clear()
    reset_redis_runtime(None)
    reset_us_duckdb_singleton(None)
    seed_test_us_symbol(tmp_path / "m4_us.duckdb", tmp_path / "m4_us_pq", "NVDA")
    db = DuckDBClient(tmp_path / "m4_ai_ann.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    ensure_default_membership_plans(db)
    app = create_app()
    with TestClient(app) as c:
        yield c, db
    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)
    reset_redis_runtime(None)
    get_settings.cache_clear()


def _create_user_and_headers(
    db: DuckDBClient,
    *,
    username: str,
    role: str = "trader",
) -> tuple[str, dict[str, str]]:
    uid = f"usr-{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO users (
            user_id, username, display_name, password_hash, role,
            status, token_version, must_change_password, created_at
        )
        VALUES (?, ?, ?, ?, ?, 'active', 1, FALSE, ?)
        """,
        [uid, username, username, hash_password("Password123!"), role, now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    token = create_access_token(
        AuthUser(user_id=uid, username=username, display_name=username, role=role),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return uid, {"Authorization": f"Bearer {token}"}


def _assert_finite(obj: Any) -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float found: {obj}"
    elif isinstance(obj, dict):
        for v in obj.values():
            _assert_finite(v)
    elif isinstance(obj, list):
        for v in obj:
            _assert_finite(v)


def test_m4_ai_usage_rbac_and_empty_dashboard(client_and_db) -> None:
    client, db = client_and_db
    _, trader_h = _create_user_and_headers(db, username="trader_empty", role="trader")
    _, admin_h = _create_user_and_headers(db, username="admin_empty", role="admin")

    assert client.get("/api/v1/admin/ai-usage").status_code == 401
    assert client.get("/api/v1/admin/ai-usage", headers=trader_h).status_code == 403

    resp = client.get("/api/v1/admin/ai-usage", headers=admin_h, params={"days": 7})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    _assert_finite(body)
    assert body["days"] == 7
    assert body["total_calls"] == 0
    assert body["avg_latency_ms"] == 0.0
    assert len(body["daily_trend"]) == 7
    assert body["by_role"] == []
    assert body["by_engine"] == []
    assert body["top_users"] == []


def test_m4_ai_usage_telemetry_for_all_copilots_and_fallback_ok(client_and_db) -> None:
    client, db = client_and_db
    uid, trader_h = _create_user_and_headers(db, username="trader_ai", role="trader")
    _, admin_h = _create_user_and_headers(db, username="admin_ai", role="admin")

    # Configure unreachable dummy LLM key to verify fallback-recovered calls record OK
    put_r = client.put(
        "/api/v1/admin/settings",
        headers=admin_h,
        json={"llm_config": {"base_url": "http://127.0.0.1:9/v1", "model": "mock-llm", "api_key": "sk-dummy-offline"}},
    )
    assert put_r.status_code == 200

    try:
        assert client.post("/api/v1/agents/diagnose", headers=trader_h, json={"symbol": "600410.SH", "question": "量价如何"}).status_code == 200
        with client.stream("POST", "/api/v1/agents/diagnose/stream", headers=trader_h, json={"symbol": "600410.SH", "question": "流式诊股"}) as stream_r:
            assert stream_r.status_code == 200
            _ = list(stream_r.iter_lines())
        assert client.post("/api/v1/agents/sentinel-brief", headers=trader_h, json={"symbol": "600410.SH", "event_text": "放量突破"}).status_code == 200
        assert client.post("/api/v1/agents/daily-review", headers=trader_h).status_code == 200
        assert client.post("/api/v1/us/copilot/analyze", headers=trader_h, json={"underlying": "NVDA", "question": "GEX结构"}).status_code == 200
        assert client.post("/api/v1/us/copilot/strategy-draft", headers=trader_h, json={"underlying": "NVDA", "prompt": "温和看涨"}).status_code == 200
        # Guest call (user_id IS NULL)
        assert client.post("/api/v1/agents/diagnose", json={"symbol": "600410.SH", "question": "游客诊股"}).status_code == 200

        dash = client.get("/api/v1/admin/ai-usage", headers=admin_h, params={"days": 14})
        assert dash.status_code == 200, dash.text
        data = dash.json()
        _assert_finite(data)
        assert data["total_calls"] == 7
        assert data["ok_calls"] == 7
        assert data["error_calls"] == 0
        assert data["fallback_calls"] == 7

        roles = {item["agent_role"]: item for item in data["by_role"]}
        assert roles["analyst"]["count"] == 3
        assert roles["sentinel"]["count"] == 1
        assert roles["reviewer"]["count"] == 1
        assert roles["us_options_copilot"]["count"] == 1
        assert roles["us_options_draft"]["count"] == 1

        # Guest calls included in totals, excluded from top_users
        assert len(data["top_users"]) == 1
        assert data["top_users"][0]["user_id"] == uid
        assert data["top_users"][0]["total_calls"] == 6
    finally:
        client.put("/api/v1/admin/settings", headers=admin_h, json={"llm_config": {"api_key": ""}})


def test_m4_ai_usage_rate_limited_and_error_recording(public_workspace, client_and_db) -> None:
    client, db = client_and_db
    uid, trader_h = _create_user_and_headers(db, username="trader_429", role="trader")
    _, admin_h = _create_user_and_headers(db, username="admin_429", role="admin")

    # Tighten free plan hourly AI quota to 1
    assert (
        client.put(
            "/api/v1/admin/plans/free",
            headers=admin_h,
            json={"quotas": {"ai_calls_per_hour": 1, "ai_calls_per_day": 10}},
        ).status_code
        == 200
    )

    assert client.post("/api/v1/agents/diagnose", headers=trader_h, json={"symbol": "600410.SH", "question": "第1次"}).status_code == 200
    r429 = client.post("/api/v1/agents/diagnose", headers=trader_h, json={"symbol": "600410.SH", "question": "第2次超限"})
    assert r429.status_code == 429

    # Guest 429 rate-limited event (user_id IS NULL)
    guest_client = TestClient(client.app)
    for idx in range(11):
        gr = guest_client.post("/api/v1/agents/diagnose", json={"symbol": "600410.SH", "question": f"游客{idx}"})
        if gr.status_code == 429:
            break
    guest_429_cnt = int(
        db.fetch_scalar("SELECT COUNT(*) FROM ai_usage_events WHERE user_id IS NULL AND status = 'RATE_LIMITED'") or 0
    )
    assert guest_429_cnt >= 1

    # Record an explicit ERROR telemetry event and verify clip_parser telemetry
    record_ai_usage_event(db, user_id=uid, agent_role="analyst", symbol="600410.SH", engine_mode="大模型", model_name="test-m", status="ERROR", latency_ms=120)
    clip_r = client.post(
        "/api/v1/intel/clips/parse",
        headers=trader_h,
        json={"raw_text": "华胜天成(600410)放量拉升，低吸观察。"},
    )
    assert clip_r.status_code == 200, clip_r.text

    dash = client.get("/api/v1/admin/ai-usage", headers=admin_h, params={"days": 14}).json()
    _assert_finite(dash)
    assert dash["rate_limited_calls"] >= 2
    assert dash["error_calls"] >= 1
    assert dash["ok_calls"] >= 2
    assert any(r["agent_role"] == "clip_parser" for r in dash["by_role"])

    ov = client.get("/api/v1/admin/overview", headers=admin_h).json()
    assert ov["today_ai_429"] >= 2
    assert ov["today_ai_calls"] >= 3


def test_m4_announcements_lifecycle_targeting_schedule_and_read(client_and_db) -> None:
    client, db = client_and_db
    free_uid, free_h = _create_user_and_headers(db, username="ann_free", role="trader")
    _, admin_h = _create_user_and_headers(db, username="ann_admin", role="admin")

    now = datetime.now(UTC).replace(tzinfo=None)

    # Validation errors
    bad_window = client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={
            "title": "时间窗倒挂",
            "content": "测试",
            "status": "PUBLISHED",
            "starts_at": (now + timedelta(hours=2)).isoformat(),
            "ends_at": (now + timedelta(hours=1)).isoformat(),
        },
    )
    assert bad_window.status_code in (400, 422)

    bad_kind = client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "非法类型", "content": "测试", "kind": "POPUP"},
    )
    assert bad_kind.status_code == 422

    # Create DRAFT, PUBLISHED all, PUBLISHED pro, future, expired
    draft = client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "草稿公告", "content": "未发布", "status": "DRAFT"},
    )
    assert draft.status_code == 200
    draft_id = draft.json()["announcement_id"]

    pub_all = client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "全员公告", "content": "所有人可见", "kind": "INBOX", "severity": "INFO", "target_plans": [], "status": "PUBLISHED"},
    ).json()
    pub_pro = client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "专业版公告", "content": "仅Pro可见", "kind": "BANNER", "severity": "IMPORTANT", "target_plans": ["pro"], "status": "PUBLISHED"},
    ).json()
    client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "未来公告", "content": "未开始", "status": "PUBLISHED", "starts_at": (now + timedelta(hours=3)).isoformat()},
    )
    client.post(
        "/api/v1/admin/announcements",
        headers=admin_h,
        json={"title": "过期公告", "content": "已结束", "status": "PUBLISHED", "ends_at": (now - timedelta(hours=1)).isoformat()},
    )

    # Guest sees only active all-user published announcements
    guest_items = client.get("/api/v1/announcements/active").json()["items"]
    assert {x["title"] for x in guest_items} == {"全员公告"}

    # Free user sees only all-user
    free_res = client.get("/api/v1/announcements/active", headers=free_h).json()
    assert {x["title"] for x in free_res["items"]} == {"全员公告"}
    assert free_res["unread_count"] == 1

    # Upgrade Free -> Pro; same JWT immediately sees Pro announcement!
    assert (
        client.post(
            f"/api/v1/admin/users/{free_uid}/membership",
            headers=admin_h,
            json={"plan_code": "pro", "duration_days": 30},
        ).status_code
        == 200
    )
    pro_res = client.get("/api/v1/announcements/active", headers=free_h).json()
    assert {x["title"] for x in pro_res["items"]} == {"全员公告", "专业版公告"}
    assert pro_res["unread_count"] == 2

    # Filter by kind=BANNER
    banner_res = client.get("/api/v1/announcements/active", headers=free_h, params={"kind": "BANNER"}).json()
    assert {x["title"] for x in banner_res["items"]} == {"专业版公告"}

    # Mark read: 401 unauth, 404 unknown, 200 idempotent
    assert client.post(f"/api/v1/announcements/{pub_all['announcement_id']}/read").status_code == 401
    assert client.post("/api/v1/announcements/ann-missing/read", headers=free_h).status_code == 404
    assert client.post(f"/api/v1/announcements/{pub_pro['announcement_id']}/read", headers=free_h).status_code == 200
    assert client.post(f"/api/v1/announcements/{pub_pro['announcement_id']}/read", headers=free_h).status_code == 200

    after_read = client.get("/api/v1/announcements/active", headers=free_h).json()
    assert after_read["unread_count"] == 1
    pro_entry = next(x for x in after_read["items"] if x["announcement_id"] == pub_pro["announcement_id"])
    assert pro_entry["is_read"] is True

    # Publish draft via PATCH, then DELETE and verify audit Diff
    assert client.patch(f"/api/v1/admin/announcements/{draft_id}", headers=admin_h, json={"status": "PUBLISHED"}).status_code == 200
    assert any(x["announcement_id"] == draft_id for x in client.get("/api/v1/announcements/active", headers=free_h).json()["items"])
    assert client.delete(f"/api/v1/admin/announcements/{draft_id}", headers=admin_h).status_code == 200
    assert not any(x["announcement_id"] == draft_id for x in client.get("/api/v1/announcements/active", headers=free_h).json()["items"])

    logs = client.get("/api/v1/admin/logs", headers=admin_h, params={"category": "admin_action", "action": "announcement_delete"}).json()["items"]
    assert len(logs) >= 1
    assert logs[0]["before_json"] is not None and logs[0]["after_json"] is not None
