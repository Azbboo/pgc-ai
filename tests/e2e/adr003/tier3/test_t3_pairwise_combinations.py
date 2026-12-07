"""Tier 3 Pairwise Cross-Feature Combination Tests (12 scenarios across F-A3-01..F-A3-07)."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from helpers.auth_helpers import (
    create_batch_codes,
    login_admin,
    login_user,
    register_trader,
    temporary_plan_quotas,
)
from helpers.contract_helpers import assert_no_nan_inf, extract_items, load_fixture
from helpers.ws_helpers import ws_connect_intraday


@pytest.mark.tier3
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
def test_t3_01_disable_user_triggers_http_401_and_ws_force_logout(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Admin disable -> active HTTP returns 401 AND open WS receives force_logout & closes."""
    c = make_client()
    trader = register_trader(c)
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    with ws_connect_intraday(c, token=trader["access_token"]) as ws:
        assert ws.receive_json()["type"] == "session_status"
        dis = adr003_api_client.post(
            f"/api/v1/admin/users/{uid}/status",
            headers=admin["headers"],
            json={"status": "disabled", "reason": "即时封禁验证"},
        )
        assert dis.status_code == 200, dis.text
        frame = ws.expect_force_logout(timeout=6.0)
        assert frame["type"] == "force_logout"

    assert c.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 401
    assert c.post("/api/v1/auth/refresh").status_code == 401


@pytest.mark.tier3
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
def test_t3_02_force_logout_and_reenable_requires_fresh_login(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Admin disable+force-logout kills old JWT; re-enabling does not resurrect old JWT."""
    c = make_client()
    trader = register_trader(c)
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "disabled", "reason": "暂停"},
    )
    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "active", "reason": "恢复"},
    )
    assert c.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 401
    fresh = login_user(make_client(), trader["username"], trader["password"])
    assert fresh["user"]["status"] == "active"


@pytest.mark.tier3
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
def test_t3_03_reset_password_kills_ws_and_account_change_clears_flag(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Admin reset-password terminates active WS, sets must_change_password, then /account/password clears it."""
    c = make_client()
    trader = register_trader(c)
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)
    temp_pwd = f"Rst!{uuid.uuid4().hex[:10]}"

    with ws_connect_intraday(c, token=trader["access_token"]) as ws:
        assert ws.receive_json()["type"] == "session_status"
        rst = adr003_api_client.post(
            f"/api/v1/admin/users/{uid}/reset-password",
            headers=admin["headers"],
            json={"new_password": temp_pwd},
        )
        assert rst.status_code == 200, rst.text
        frame = ws.expect_force_logout(timeout=6.0)
        assert frame["type"] == "force_logout"

    assert c.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 401
    c2 = make_client()
    logged = login_user(c2, trader["username"], temp_pwd)
    assert logged["user"]["must_change_password"] is True

    new_pwd = f"Fin!{uuid.uuid4().hex[:10]}"
    assert (
        c2.post(
            "/api/v1/account/password",
            headers=logged["headers"],
            json={"old_password": temp_pwd, "new_password": new_pwd},
        ).status_code
        == 200
    )
    assert c2.get("/api/v1/auth/me", headers=logged["headers"]).json()["user"]["must_change_password"] is False


@pytest.mark.tier3
@pytest.mark.feature("F-A3-02")
def test_t3_04_single_session_kick_disconnects_target_ws_preserves_other_device(
    make_client: Any,
) -> None:
    """Pairwise: Kicking Device B over /account/sessions/{sid_B} kills B's WS & HTTP while A stays alive."""
    c_a = make_client()
    c_b = make_client()
    dev_a = register_trader(c_a, user_agent="Device-A")
    dev_b = login_user(c_b, dev_a["username"], dev_a["password"], user_agent="Device-B")
    sid_b = dev_b["claims"]["sid"]

    with ws_connect_intraday(c_a, token=dev_a["access_token"]) as ws_a, ws_connect_intraday(
        c_b, token=dev_b["access_token"]
    ) as ws_b:
        assert ws_a.receive_json()["type"] == "session_status"
        assert ws_b.receive_json()["type"] == "session_status"

        kick = c_a.delete(f"/api/v1/account/sessions/{sid_b}", headers=dev_a["headers"])
        assert kick.status_code == 200, kick.text

        frame_b = ws_b.expect_force_logout(timeout=6.0)
        assert frame_b["type"] == "force_logout"

        ws_a.send_json({"type": "ping"})
        reply_a = ws_a.receive_json()
        assert reply_a["type"] in ("pong", "vwap_tick", "heartbeat")

    assert c_b.get("/api/v1/auth/me", headers=dev_b["headers"]).status_code == 401
    assert c_a.get("/api/v1/auth/me", headers=dev_a["headers"]).status_code == 200


@pytest.mark.tier3
@pytest.mark.feature("F-A3-01")
@pytest.mark.feature("F-A3-05")
def test_t3_05_registration_mode_transitions_with_audit_diff(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: open -> invite_only -> closed transitions enforce admission and record admin_action Diff."""
    admin = login_admin(adr003_api_client)
    assert make_client().get("/api/v1/auth/public-config").json()["registration_mode"] == "open"

    try:
        r_inv = adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={"registration_mode": "invite_only"},
        )
        assert r_inv.status_code == 200, r_inv.text
        inv_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )["codes"][0]
        u_inv = register_trader(make_client(), invite_code=inv_code)
        assert u_inv["user"]["role"] == "trader"

        r_cls = adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={"registration_mode": "closed"},
        )
        assert r_cls.status_code == 200, r_cls.text
        blocked = make_client().post(
            "/api/v1/auth/register",
            json={"username": f"blk_{uuid.uuid4().hex[:6]}", "password": f"Pwd!{uuid.uuid4().hex[:8]}"},
        )
        assert blocked.status_code == 403

        logs = extract_items(
            adr003_api_client.get(
                "/api/v1/admin/logs",
                headers=admin["headers"],
                params={"category": "admin_action"},
            ).json()
        )
        assert any(it.get("before_json") is not None and it.get("after_json") is not None for it in logs)
    finally:
        adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={"registration_mode": "open"},
        )


@pytest.mark.tier3
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-04")
def test_t3_06_plan_matrix_edit_invalidates_entitlement_cache_and_updates_rule_cap(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Admin PUT /plans/free immediately changes existing Free user's max_monitor_rules cap."""
    admin = login_admin(adr003_api_client)
    c = make_client()
    trader = register_trader(c)
    assert c.get("/api/v1/account/membership", headers=trader["headers"]).json()["quotas"]["max_monitor_rules"] == 5

    with temporary_plan_quotas(adr003_api_client, admin["headers"], "free", {"max_monitor_rules": 6}):
        updated = c.get("/api/v1/account/membership", headers=trader["headers"]).json()
        assert updated["quotas"]["max_monitor_rules"] == 6


@pytest.mark.tier3
@pytest.mark.feature("F-A3-03")
def test_t3_07_redeem_pro_create_rules_then_downgrade_soft_limits(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Redeem Pro -> create 7 rules -> downgrade to Free -> 7 preserved, newest 2 paused."""
    admin = login_admin(adr003_api_client)
    code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
    )["codes"][0]
    c = make_client()
    trader = register_trader(c)
    assert c.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": code}).status_code == 200

    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for i in range(7):
        assert (
            c.post(
                "/api/v1/monitor/rules",
                headers=trader["headers"],
                json={"symbol": symbols[i], "rule_type": "PRICE_BELOW", "threshold": 99.0},
            ).status_code
            in (200, 201)
        )

    assert (
        adr003_api_client.post(
            f"/api/v1/admin/users/{trader['user']['user_id']}/membership",
            headers=admin["headers"],
            json={"plan_code": "free", "action": "revoke"},
        ).status_code
        == 200
    )
    rules = c.get("/api/v1/monitor/rules", headers=trader["headers"]).json()
    assert len(rules) == 7
    assert sum(1 for r in rules if r.get("over_limit_paused")) == 2


@pytest.mark.tier3
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-04")
def test_t3_08_quota_override_unpauses_downgraded_rules(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Setting user_quota_overrides max_monitor_rules=10 immediately unpauses previously paused rules."""
    admin = login_admin(adr003_api_client)
    c = make_client()
    trader = register_trader(c)
    uid = trader["user"]["user_id"]
    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/membership",
        headers=admin["headers"],
        json={"plan_code": "pro", "duration_days": 30},
    )
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for i in range(7):
        c.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={"symbol": symbols[i], "rule_type": "PRICE_BELOW", "threshold": 50.0},
        )
    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/membership",
        headers=admin["headers"],
        json={"plan_code": "free", "action": "revoke"},
    )
    assert any(r["over_limit_paused"] for r in c.get("/api/v1/monitor/rules", headers=trader["headers"]).json())

    adr003_api_client.put(
        f"/api/v1/admin/users/{uid}/quota-overrides",
        headers=admin["headers"],
        json={"overrides": [{"quota_key": "max_monitor_rules", "value": 10, "reason": "unpause"}]},
    )
    rules_after = c.get("/api/v1/monitor/rules", headers=trader["headers"]).json()
    assert all(not r["over_limit_paused"] for r in rules_after)


@pytest.mark.tier3
@pytest.mark.feature("F-A3-06")
@pytest.mark.feature("F-A3-03")
def test_t3_09_targeted_announcement_visibility_updates_on_tier_upgrade(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Free user upgrades to Pro via code redeem and immediately unlocks Pro-targeted banner + read sync."""
    admin = login_admin(adr003_api_client)
    ann_id = adr003_api_client.post(
        "/api/v1/admin/announcements",
        headers=admin["headers"],
        json={
            "title": "专业版专属研报通道上线",
            "content": "升级专业版即可查看",
            "kind": "BANNER",
            "severity": "INFO",
            "target_plans": ["pro", "vip"],
            "status": "PUBLISHED",
        },
    ).json()["announcement_id"]

    pro_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
    )["codes"][0]

    c = make_client()
    trader = register_trader(c)
    before_ids = {a["announcement_id"] for a in extract_items(c.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert ann_id not in before_ids

    assert c.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": pro_code}).status_code == 200
    after_items = extract_items(c.get("/api/v1/announcements/active", headers=trader["headers"]).json())
    assert any(a["announcement_id"] == ann_id and a["is_read"] is False for a in after_items)

    assert c.post(f"/api/v1/announcements/{ann_id}/read", headers=trader["headers"]).status_code == 200
    synced_items = extract_items(c.get("/api/v1/announcements/active", headers=trader["headers"]).json())
    assert any(a["announcement_id"] == ann_id and a["is_read"] is True for a in synced_items)


@pytest.mark.tier3
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-05")
def test_t3_10_admin_settings_llm_update_with_copilot_telemetry_and_redaction(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: PUT /admin/settings LLM config -> copilot call logs ai_usage_events -> /logs redacts api_key."""
    admin = login_admin(adr003_api_client)
    dummy_key = "sk-t3-" + uuid.uuid4().hex
    assert (
        adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={
                "llm_config": {
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": dummy_key,
                }
            },
        ).status_code
        == 200
    )
    c = make_client()
    trader = register_trader(c)
    # In offline test env with no outbound LLM or fallback, diagnose still works cleanly
    if not os.environ.get("PGC_E2E_API_URL"):
        diag = c.post("/api/v1/agents/diagnose", headers=trader["headers"], json={"symbol": "600410.SH"})
        assert diag.status_code == 200

    ai_stats = adr003_api_client.get("/api/v1/admin/ai-usage", headers=admin["headers"])
    assert ai_stats.status_code == 200
    assert_no_nan_inf(ai_stats.json(), "t3_10_ai_usage")

    logs_text = adr003_api_client.get("/api/v1/admin/logs", headers=admin["headers"]).text
    assert dummy_key not in logs_text


@pytest.mark.tier3
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-05")
def test_t3_11_ai_429_telemetry_recorded_in_ai_usage_and_audit_logs(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Hitting AI quota 429 records RATE_LIMITED in ai_usage_events and ai_quota_exceeded in audit_logs."""
    admin = login_admin(adr003_api_client)
    c = make_client()
    trader = register_trader(c)
    adr003_api_client.put(
        f"/api/v1/admin/users/{trader['user']['user_id']}/quota-overrides",
        headers=admin["headers"],
        json={"overrides": [{"quota_key": "ai_calls_per_hour", "value": 1, "reason": "429 telemetry"}]},
    )
    assert c.post("/api/v1/agents/diagnose", headers=trader["headers"], json={"symbol": "600410.SH"}).status_code == 200
    r429 = c.post("/api/v1/agents/diagnose", headers=trader["headers"], json={"symbol": "600410.SH"})
    assert r429.status_code == 429

    overview = adr003_api_client.get("/api/v1/admin/overview", headers=admin["headers"]).json()
    assert int(overview.get("today_ai_429", 0)) >= 1
    logs = extract_items(
        adr003_api_client.get(
            "/api/v1/admin/logs",
            headers=admin["headers"],
            params={"actor": trader["username"]},
        ).json()
    )
    assert any(it.get("outcome") == "RATE_LIMITED" or "quota" in str(it.get("action")) for it in logs)


@pytest.mark.tier3
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
def test_t3_12_presence_online_and_active_metrics_reflected_in_admin_overview(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Pairwise: Authenticated HTTP/WS activity refreshes presence online count in GET /admin/overview."""
    c = make_client()
    trader = register_trader(c)
    assert c.get("/api/v1/account/profile", headers=trader["headers"]).status_code == 200

    admin = login_admin(adr003_api_client)
    overview = adr003_api_client.get("/api/v1/admin/overview", headers=admin["headers"]).json()
    assert int(overview["online_count"]) >= 1
    assert int(overview["dau"]) >= 1
    assert int(overview["total_users"]) >= 2
