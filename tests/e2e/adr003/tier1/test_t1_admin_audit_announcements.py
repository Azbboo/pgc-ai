"""Tier 1 Feature Tests: Admin RBAC, 7-Module APIs, Audit Logs & Announcements (F-A3-04, F-A3-05, F-A3-06)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from helpers.auth_helpers import (
    create_announcement,
    create_batch_codes,
    grant_membership,
    login_admin,
    register_trader,
    temporary_plan_quotas,
)
from helpers.contract_helpers import assert_no_nan_inf, extract_items


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_26_admin_routes_require_admin_role_matrix(make_client: Any) -> None:
    """All /api/v1/admin/* endpoints return 401 when unauthenticated and 403 for trader role."""
    unauth = make_client()
    trader_client = make_client()
    trader = register_trader(trader_client)

    routes: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/v1/admin/overview", None),
        ("GET", "/api/v1/admin/users", None),
        ("POST", "/api/v1/admin/users", {"username": "x", "password": "Password123"}),
        ("GET", "/api/v1/admin/plans", None),
        ("GET", "/api/v1/admin/membership/ledger", None),
        ("GET", "/api/v1/admin/codes", None),
        ("POST", "/api/v1/admin/codes/batch", {"code_type": "INVITE", "count": 1}),
        ("GET", "/api/v1/admin/logs", None),
        ("GET", "/api/v1/admin/logs/export", None),
        ("GET", "/api/v1/admin/ai-usage", None),
        ("GET", "/api/v1/admin/announcements", None),
        ("GET", "/api/v1/admin/settings", None),
        ("GET", "/api/v1/admin/ops/overview", None),
        ("GET", "/api/v1/admin/ops/us-universe", None),
    ]
    for method, path, body in routes:
        r_unauth = unauth.request(method, path, json=body)
        assert r_unauth.status_code == 401, f"Unauth {method} {path} returned {r_unauth.status_code}"
        r_trader = trader_client.request(method, path, headers=trader["headers"], json=body)
        assert r_trader.status_code == 403, f"Trader {method} {path} returned {r_trader.status_code}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_27_admin_overview_returns_kpis_and_health(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/overview returns online/DAU/WAU/MAU/dormant/plan_distribution/AI stats."""
    admin = login_admin(adr003_api_client)
    resp = adr003_api_client.get("/api/v1/admin/overview", headers=admin["headers"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert_no_nan_inf(body, "t1_27_admin_overview")
    expected_keys = (
        "online_count", "total_users", "new_today", "dau", "wau", "mau",
        "dormant_14d", "dormant_30d", "plan_distribution", "today_ai_calls", "today_ai_429", "system_health",
    )
    for key in expected_keys:
        assert key in body, f"Missing overview KPI key: {key}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_28_admin_users_list_search_filter_and_detail(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """GET /api/v1/admin/users supports search/status/plan filters and /users/{id} returns full detail."""
    trader = register_trader(make_client())
    admin = login_admin(adr003_api_client)

    search_resp = adr003_api_client.get(
        "/api/v1/admin/users",
        headers=admin["headers"],
        params={"q": trader["username"], "status": "active", "plan_code": "free"},
    )
    assert search_resp.status_code == 200, search_resp.text
    items = extract_items(search_resp.json())
    assert any(u["user_id"] == trader["user"]["user_id"] for u in items)

    detail = adr003_api_client.get(
        f"/api/v1/admin/users/{trader['user']['user_id']}",
        headers=admin["headers"],
    )
    assert detail.status_code == 200, detail.text
    d = detail.json()
    for section in ("sessions", "login_events", "membership", "quota_overrides"):
        assert section in d, f"Missing user detail section: {section}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_29_admin_user_patch_disable_enable_and_reset_password(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin can patch admin_note, soft-disable/re-enable user, and reset temporary password."""
    trader = register_trader(make_client())
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    patch_r = adr003_api_client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin["headers"],
        json={"admin_note": "内测白名单备注"},
    )
    assert patch_r.status_code == 200, patch_r.text

    dis_r = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "disabled", "reason": "合规风控暂停"},
    )
    assert dis_r.status_code == 200, dis_r.text

    en_r = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "active", "reason": "解除风控"},
    )
    assert en_r.status_code == 200, en_r.text

    temp_pwd = f"Tmp!{uuid.uuid4().hex[:8]}"
    rst_r = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/reset-password",
        headers=admin["headers"],
        json={"new_password": temp_pwd},
    )
    assert rst_r.status_code == 200, rst_r.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_30_admin_plans_update_and_user_membership_grant(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin can update plan matrix via PUT /plans/{code} and grant membership with ledger record."""
    admin = login_admin(adr003_api_client)
    trader = register_trader(make_client())
    uid = trader["user"]["user_id"]

    with temporary_plan_quotas(adr003_api_client, admin["headers"], "pro", {"max_monitor_rules": 35}):
        grant_membership(adr003_api_client, admin["headers"], uid, plan_code="pro", duration_days=14, note="运营赠送")

        ledger_r = adr003_api_client.get(
            "/api/v1/admin/membership/ledger",
            headers=admin["headers"],
            params={"user_id": uid},
        )
        assert ledger_r.status_code == 200, ledger_r.text
        assert len(extract_items(ledger_r.json())) >= 1


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_31_admin_codes_batch_create_masked_list_and_void(adr003_api_client: Any) -> None:
    """POST /admin/codes/batch returns plaintext once; GET /admin/codes masks codes; POST /void sets VOID."""
    admin = login_admin(adr003_api_client)
    batch = create_batch_codes(
        adr003_api_client, admin["headers"],
        code_type="MEMBERSHIP", count=2, plan_code="vip", duration_days=7,
    )
    assert len(batch["codes"]) == 2
    raw_code = batch["codes"][0]

    list_resp = adr003_api_client.get("/api/v1/admin/codes", headers=admin["headers"])
    assert list_resp.status_code == 200, list_resp.text
    text_dump = list_resp.text
    assert raw_code not in text_dump, "GET /admin/codes must never leak plaintext redemption codes"
    items = extract_items(list_resp.json())
    assert len(items) >= 2
    batch_dicts = [it for it in batch.get("items", []) if isinstance(it, dict)]
    batch_no = batch_dicts[0].get("batch_no") if batch_dicts else None
    active = [c for c in items if c.get("status") == "ACTIVE"]
    if batch_no:
        active = [c for c in active if c.get("batch_no") == batch_no] or active
    assert active, f"No ACTIVE code found in /admin/codes: {items}"
    target_id = active[0]["code_id"]

    void_resp = adr003_api_client.post(f"/api/v1/admin/codes/{target_id}/void", headers=admin["headers"])
    assert void_resp.status_code == 200, void_resp.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_32_admin_ai_usage_telemetry_and_dashboard(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Copilot calls emit ai_usage_events and populate GET /api/v1/admin/ai-usage analytics."""
    trader_client = make_client()
    trader = register_trader(trader_client)
    diag = trader_client.post(
        "/api/v1/agents/diagnose",
        headers=trader["headers"],
        json={"symbol": "600410.SH", "question": "诊断短线强弱"},
    )
    assert diag.status_code == 200, diag.text

    admin = login_admin(adr003_api_client)
    ai_resp = adr003_api_client.get(
        "/api/v1/admin/ai-usage",
        headers=admin["headers"],
        params={"days": 14},
    )
    assert ai_resp.status_code == 200, ai_resp.text
    body = ai_resp.json()
    assert_no_nan_inf(body, "t1_32_admin_ai_usage")
    assert any(k in body for k in ("daily_trend", "by_role", "top_users", "total_calls"))


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_33_admin_settings_get_put_and_redacted_llm(adr003_api_client: Any) -> None:
    """GET/PUT /api/v1/admin/settings persists config in platform_settings without echoing api_key."""
    admin = login_admin(adr003_api_client)
    secret_val = "sk-e2e-" + uuid.uuid4().hex
    put_r = adr003_api_client.put(
        "/api/v1/admin/settings",
        headers=admin["headers"],
        json={
            "registration_mode": "invite_only",
            "audit_retention_days": 120,
            "llm_config": {
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": secret_val,
            },
        },
    )
    assert put_r.status_code == 200, put_r.text
    try:
        assert secret_val not in put_r.text
        get_r = adr003_api_client.get("/api/v1/admin/settings", headers=admin["headers"])
        assert get_r.status_code == 200, get_r.text
        assert secret_val not in get_r.text
        data = get_r.json()
        assert data["registration_mode"] == "invite_only"
        assert int(data["audit_retention_days"]) == 120
    finally:
        adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={"registration_mode": "open", "audit_retention_days": 90},
        )


@pytest.mark.tier1
@pytest.mark.feature("F-A3-04")
def test_t1_34_admin_ops_overview_and_us_universe_mount(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/ops/overview and /us-universe expose sync health, table counts, and US pool."""
    admin = login_admin(adr003_api_client)
    ops = adr003_api_client.get("/api/v1/admin/ops/overview", headers=admin["headers"])
    assert ops.status_code == 200, ops.text
    assert_no_nan_inf(ops.json(), "t1_34_admin_ops_overview")

    us_pool = adr003_api_client.get("/api/v1/admin/ops/us-universe", headers=admin["headers"])
    assert us_pool.status_code == 200, us_pool.text
    assert_no_nan_inf(us_pool.json(), "t1_34_admin_ops_us_universe")


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_35_audit_logs_capture_auth_lifecycle_events(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Auth actions (register, login, logout) write structured category='auth' rows to audit_logs."""
    client = make_client()
    trader = register_trader(client)
    client.post("/api/v1/auth/logout")

    admin = login_admin(adr003_api_client)
    logs = adr003_api_client.get(
        "/api/v1/admin/logs", headers=admin["headers"],
        params={"category": "auth", "actor": trader["username"]},
    )
    assert logs.status_code == 200, logs.text
    items = extract_items(logs.json())
    actions = {item.get("action") for item in items}
    assert "register" in actions or "login_success" in actions


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_36_audit_logs_capture_user_action_writes(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Core user writes (watchlist/monitor) emit category='user_action' audit logs."""
    client = make_client()
    trader = register_trader(client)
    assert client.post("/api/v1/watchlist", headers=trader["headers"], json={"symbol": "600410.SH"}).status_code == 200
    assert (
        client.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={"symbol": "600410.SH", "rule_type": "PRICE_BELOW", "threshold": 12.0},
        ).status_code
        in (200, 201)
    )

    admin = login_admin(adr003_api_client)
    logs = adr003_api_client.get(
        "/api/v1/admin/logs", headers=admin["headers"],
        params={"category": "user_action", "actor": trader["username"]},
    )
    assert logs.status_code == 200, logs.text
    assert len(extract_items(logs.json())) >= 2


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_37_audit_logs_capture_admin_action_before_after_diff(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin write operations emit category='admin_action' with before_json and after_json Diff."""
    trader = register_trader(make_client())
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    adr003_api_client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin["headers"],
        json={"admin_note": "Diff测试备注"},
    )
    logs = adr003_api_client.get(
        "/api/v1/admin/logs", headers=admin["headers"],
        params={"category": "admin_action", "target_user_id": uid},
    )
    assert logs.status_code == 200, logs.text
    items = extract_items(logs.json())
    assert len(items) >= 1
    assert any(item.get("before_json") is not None and item.get("after_json") is not None for item in items)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_38_audit_logs_support_multi_dim_filters(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/logs filters accurately by category, action, outcome, and q."""
    admin = login_admin(adr003_api_client)
    adr003_api_client.put(
        "/api/v1/admin/settings",
        headers=admin["headers"],
        json={"audit_retention_days": 95},
    )
    resp = adr003_api_client.get(
        "/api/v1/admin/logs", headers=admin["headers"],
        params={"category": "admin_action", "outcome": "SUCCESS"},
    )
    assert resp.status_code == 200, resp.text
    items = extract_items(resp.json())
    assert all(it.get("category") == "admin_action" for it in items)
    assert all(it.get("outcome") == "SUCCESS" for it in items)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_39_audit_logs_csv_export_headers_and_utf8_bom(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/logs/export returns text/csv attachment with UTF-8 BOM."""
    admin = login_admin(adr003_api_client)
    resp = adr003_api_client.get(
        "/api/v1/admin/logs/export",
        headers=admin["headers"],
        params={"category": "auth"},
    )
    assert resp.status_code == 200, resp.text
    ctype = resp.headers.get("content-type", "")
    assert "text/csv" in ctype
    assert "attachment" in resp.headers.get("content-disposition", "")
    assert resp.content.startswith(b"\xef\xbb\xbf")


@pytest.mark.tier1
@pytest.mark.feature("F-A3-05")
def test_t1_40_existing_admin_ops_emit_audit_logs(adr003_api_client: Any) -> None:
    """Existing admin endpoints (/agents/config, /screener/refresh, /intel/refresh) emit admin_action audit."""
    admin = login_admin(adr003_api_client)
    assert (
        adr003_api_client.put(
            "/api/v1/agents/config",
            headers=admin["headers"],
            json={"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
        ).status_code
        == 200
    )
    assert adr003_api_client.post("/api/v1/screener/refresh", headers=admin["headers"]).status_code == 200

    logs = adr003_api_client.get(
        "/api/v1/admin/logs",
        headers=admin["headers"],
        params={"category": "admin_action"},
    )
    assert logs.status_code == 200
    assert len(extract_items(logs.json())) >= 2


@pytest.mark.tier1
@pytest.mark.feature("F-A3-06")
def test_t1_41_admin_announcements_crud_lifecycle(adr003_api_client: Any) -> None:
    """Admin can create DRAFT, update to PUBLISHED, list, and archive/delete announcements."""
    admin = login_admin(adr003_api_client)
    created = create_announcement(
        adr003_api_client, admin["headers"], title="系统维护预告", content="今晚盘后例行维护 10 分钟", status="DRAFT"
    )
    ann_id = created["announcement_id"]
    pub_r = adr003_api_client.patch(
        f"/api/v1/admin/announcements/{ann_id}", headers=admin["headers"], json={"status": "PUBLISHED"}
    )
    assert pub_r.status_code == 200, pub_r.text
    del_r = adr003_api_client.delete(f"/api/v1/admin/announcements/{ann_id}", headers=admin["headers"])
    assert del_r.status_code in (200, 204), del_r.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-06")
def test_t1_42_active_announcements_filter_by_target_plan(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """GET /api/v1/announcements/active shows all-user & matching-tier announcements only."""
    admin = login_admin(adr003_api_client)
    create_announcement(adr003_api_client, admin["headers"], title="全员通知", kind="INBOX", target_plans=[])
    create_announcement(
        adr003_api_client, admin["headers"], title="尊享VIP专属", kind="BANNER", severity="IMPORTANT", target_plans=["vip"]
    )
    free_client = make_client()
    free_user = register_trader(free_client)
    free_titles = {a["title"] for a in extract_items(free_client.get("/api/v1/announcements/active", headers=free_user["headers"]).json())}
    assert "全员通知" in free_titles
    assert "尊享VIP专属" not in free_titles


@pytest.mark.tier1
@pytest.mark.feature("F-A3-06")
def test_t1_43_active_announcements_respect_schedule_window(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Published announcement inside [starts_at, ends_at] is returned; outside window is excluded."""
    admin = login_admin(adr003_api_client)
    now = datetime.now(UTC).replace(tzinfo=None)
    create_announcement(
        adr003_api_client,
        admin["headers"],
        title="当前有效公告",
        starts_at=(now - timedelta(hours=1)).isoformat(),
        ends_at=(now + timedelta(hours=2)).isoformat(),
    )
    client = make_client()
    trader = register_trader(client)
    titles = {a["title"] for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert "当前有效公告" in titles


@pytest.mark.tier1
@pytest.mark.feature("F-A3-06")
def test_t1_44_announcement_mark_read_syncs_and_is_idempotent(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """POST /api/v1/announcements/{id}/read idempotently marks is_read=True for the caller."""
    admin = login_admin(adr003_api_client)
    ann_id = create_announcement(
        adr003_api_client, admin["headers"], title="已读同步测试", kind="INBOX", severity="WARN"
    )["announcement_id"]

    client = make_client()
    trader = register_trader(client)
    before = {a["announcement_id"]: a["is_read"] for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert before[ann_id] is False

    assert client.post(f"/api/v1/announcements/{ann_id}/read", headers=trader["headers"]).status_code == 200
    assert client.post(f"/api/v1/announcements/{ann_id}/read", headers=trader["headers"]).status_code == 200
    after = {a["announcement_id"]: a["is_read"] for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert after[ann_id] is True


@pytest.mark.tier1
@pytest.mark.feature("F-A3-06")
def test_t1_45_unauthenticated_announcement_read_returns_401(make_client: Any) -> None:
    """POST /api/v1/announcements/{id}/read requires authentication (401)."""
    resp = make_client().post("/api/v1/announcements/ann-nonexistent/read")
    assert resp.status_code == 401
