"""Tier 4 Real-World End-to-End Closed-Loop Workflows (5 multi-step scenarios)."""

from __future__ import annotations

import csv
import io
import os
import re
import uuid
from typing import Any

import pytest
from helpers.auth_helpers import (
    create_batch_codes,
    login_admin,
    login_user,
    register_trader,
    temporary_registration_mode,
)
from helpers.contract_helpers import (
    REPO_ROOT,
    assert_no_nan_inf,
    extract_items,
    load_fixture,
)
from helpers.ws_helpers import ws_connect_intraday


@pytest.mark.tier4
@pytest.mark.feature("F-A3-01")
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-05")
def test_t4_01_invite_onboarding_pro_redeem_downgrade_soft_limit_workflow(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Workflow 1: invite_only -> INVITE register -> PRO redeem -> 8 rules -> downgrade Free -> soft-limit + Diff."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        invite_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )["codes"][0]
        pro_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="MEMBERSHIP",
            count=1,
            plan_code="pro",
            duration_days=30,
        )["codes"][0]

        # Public registration without invite blocked; with invite succeeds
        assert (
            make_client()
            .post(
                "/api/v1/auth/register",
                json={"username": f"w1_fail_{uuid.uuid4().hex[:6]}", "password": f"Pwd!{uuid.uuid4().hex[:8]}"},
            )
            .status_code
            in (400, 409, 422)
        )
        c = make_client()
        trader = register_trader(c, invite_code=invite_code)
        uid = trader["user"]["user_id"]

    # Redeem PRO code and create 8 monitor rules (> free limit 5)
    assert c.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": pro_code}).status_code == 200
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    rule_ids: list[str] = []
    for idx in range(8):
        r = c.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={"symbol": symbols[idx], "rule_type": "PRICE_BELOW", "threshold": 500.0},
        )
        assert r.status_code in (200, 201), r.text
        rule_ids.append(r.json()["rule_id"])

    # Downgrade to FREE: zero rules deleted, newest 3 paused, worker evaluator fires only earliest 5
    assert (
        adr003_api_client.post(
            f"/api/v1/admin/users/{uid}/membership",
            headers=admin["headers"],
            json={"plan_code": "free", "action": "revoke", "note": "到期降级验证"},
        ).status_code
        == 200
    )
    rules = c.get("/api/v1/monitor/rules", headers=trader["headers"]).json()
    assert len(rules) == 8
    by_id = {r["rule_id"]: r for r in rules}
    assert all(not by_id[rid]["over_limit_paused"] for rid in rule_ids[:5])
    assert all(by_id[rid]["over_limit_paused"] for rid in rule_ids[5:])

    if not os.environ.get("PGC_E2E_API_URL"):
        from app.services.monitor_service import evaluate_rules_for_ticks
        from app.storage.duckdb_client import get_db

        ticks = {s.upper(): {"symbol": s.upper(), "price": 10.0, "pct_chg": 0.0} for s in symbols[:8]}
        alerts = evaluate_rules_for_ticks(get_db(), uid, ticks)
        assert {a["rule_id"] for a in alerts} == set(rule_ids[:5])

    # Admin audit trail contains Diff for membership revocation
    logs = extract_items(
        adr003_api_client.get(
            "/api/v1/admin/logs",
            headers=admin["headers"],
            params={"category": "admin_action", "target_user_id": uid},
        ).json()
    )
    assert any(it.get("before_json") is not None and it.get("after_json") is not None for it in logs)


@pytest.mark.tier4
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-05")
def test_t4_02_bruteforce_investigation_temp_password_reset_ws_kick_workflow(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Workflow 2: Brute-force -> 429 in login_events/audit -> admin temp pwd reset kills WS -> /account pwd change."""
    c = make_client()
    trader = register_trader(c)
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    with ws_connect_intraday(c, token=trader["access_token"]) as ws:
        assert ws.receive_json()["type"] == "session_status"

        # Trigger brute-force lockout from attacker client
        for _ in range(12):
            resp = make_client().post(
                "/api/v1/auth/login",
                json={"username": trader["username"], "password": "BadPassword!123"},
            )
            if resp.status_code == 429:
                break

        detail = adr003_api_client.get(f"/api/v1/admin/users/{uid}", headers=admin["headers"]).json()
        assert any(ev.get("failure_reason") == "RATE_LIMITED" for ev in detail.get("login_events", []))

        temp_pwd = f"TmpReset!{uuid.uuid4().hex[:8]}"
        rst = adr003_api_client.post(
            f"/api/v1/admin/users/{uid}/reset-password",
            headers=admin["headers"],
            json={"new_password": temp_pwd},
        )
        assert rst.status_code == 200
        assert ws.expect_force_logout(timeout=6.0)["type"] == "force_logout"

    assert c.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 401

    logs_text = adr003_api_client.get(
        "/api/v1/admin/logs",
        headers=admin["headers"],
        params={"target_user_id": uid},
    ).text
    assert temp_pwd not in logs_text

    c2 = make_client()
    post_reset_login = c2.post(
        "/api/v1/auth/login",
        json={"username": trader["username"], "password": temp_pwd},
    )
    assert post_reset_login.status_code in (200, 429), post_reset_login.text
    if post_reset_login.status_code == 200:
        body = post_reset_login.json()
        assert body["user"]["must_change_password"] is True
        tok = body["access_token"]
        new_pwd = f"Cleared!{uuid.uuid4().hex[:8]}"
        chg = c2.post(
            "/api/v1/account/password",
            headers={"Authorization": f"Bearer {tok}"},
            json={"old_password": temp_pwd, "new_password": new_pwd},
        )
        assert chg.status_code == 200, chg.text
        assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()["user"]["must_change_password"] is False


@pytest.mark.tier4
@pytest.mark.feature("F-A3-01")
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-05")
@pytest.mark.feature("F-A3-07")
def test_t4_03_admin_ops_llm_governance_redacted_csv_and_user_settings_isolation(
    adr003_api_client: Any,
) -> None:
    """Workflow 3: Admin updates LLM + registration_mode -> CSV export redacts key & escapes formulas -> SettingsModal clean."""
    admin = login_admin(adr003_api_client)
    secret_key = "sk-wf3-" + uuid.uuid4().hex
    assert (
        adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={
                "registration_mode": "open",
                "audit_retention_days": 180,
                "llm_config": {
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": secret_key,
                },
            },
        ).status_code
        == 200
    )

    csv_resp = adr003_api_client.get("/api/v1/admin/logs/export", headers=admin["headers"])
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")
    csv_text = csv_resp.content.decode("utf-8-sig")
    assert secret_key not in csv_text
    assert "***REDACTED***" in csv_text
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(rows) >= 2

    modal_src = (REPO_ROOT / "apps" / "web" / "src" / "components" / "modals" / "SettingsModal.tsx").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"(?:syncDirectory|triggerSync|systemStatus|agentConfig|updateAgentConfig)", modal_src)
    assert "红涨绿跌" in modal_src and "绿涨红跌" in modal_src


@pytest.mark.tier4
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-06")
def test_t4_04_targeted_announcement_lifecycle_tier_gate_and_inbox_read_sync(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Workflow 4: Admin publishes VIP BANNER + all-user INBOX -> Free/VIP filtering -> mark-read sync."""
    admin = login_admin(adr003_api_client)
    banner_id = adr003_api_client.post(
        "/api/v1/admin/announcements",
        headers=admin["headers"],
        json={
            "title": "VIP算力优先通道开启",
            "content": "仅旗舰版可见公告",
            "kind": "BANNER",
            "severity": "IMPORTANT",
            "target_plans": ["vip"],
            "status": "PUBLISHED",
        },
    ).json()["announcement_id"]
    inbox_id = adr003_api_client.post(
        "/api/v1/admin/announcements",
        headers=admin["headers"],
        json={
            "title": "全员盘后复盘提醒",
            "content": "每日15:30生成复盘",
            "kind": "INBOX",
            "severity": "INFO",
            "target_plans": [],
            "status": "PUBLISHED",
        },
    ).json()["announcement_id"]

    free_c = make_client()
    free_u = register_trader(free_c)
    vip_c = make_client()
    vip_u = register_trader(vip_c)
    adr003_api_client.post(
        f"/api/v1/admin/users/{vip_u['user']['user_id']}/membership",
        headers=admin["headers"],
        json={"plan_code": "vip", "duration_days": 30},
    )

    free_items = extract_items(free_c.get("/api/v1/announcements/active", headers=free_u["headers"]).json())
    assert not any(a["announcement_id"] == banner_id for a in free_items)
    assert any(a["announcement_id"] == inbox_id for a in free_items)

    vip_items = extract_items(vip_c.get("/api/v1/announcements/active", headers=vip_u["headers"]).json())
    assert_no_nan_inf(vip_items, "t4_04_vip_announcements")
    assert any(a["announcement_id"] == banner_id and a["is_read"] is False for a in vip_items)

    assert vip_c.post(f"/api/v1/announcements/{banner_id}/read", headers=vip_u["headers"]).status_code == 200
    vip_after = extract_items(vip_c.get("/api/v1/announcements/active", headers=vip_u["headers"]).json())
    assert any(a["announcement_id"] == banner_id and a["is_read"] is True for a in vip_after)


@pytest.mark.tier4
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-05")
def test_t4_05_multi_device_concurrent_ws_and_selective_session_revocation(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Workflow 5: Device 1 & 2 connect WS -> Device 2 kicks Device 1 -> sid_1 gets 401+WS force_logout while sid_2 stays live."""
    c1 = make_client()
    c2 = make_client()
    dev1 = register_trader(c1, user_agent="macOS Chrome")
    dev2 = login_user(c2, dev1["username"], dev1["password"], user_agent="iPhone Safari")
    sid1 = dev1["claims"]["sid"]

    sessions = extract_items(c2.get("/api/v1/account/sessions", headers=dev2["headers"]).json())
    assert len(sessions) == 2

    with ws_connect_intraday(c1, token=dev1["access_token"]) as ws1, ws_connect_intraday(
        c2, token=dev2["access_token"]
    ) as ws2:
        assert ws1.receive_json()["type"] == "session_status"
        assert ws2.receive_json()["type"] == "session_status"

        assert c2.delete(f"/api/v1/account/sessions/{sid1}", headers=dev2["headers"]).status_code == 200
        assert ws1.expect_force_logout(timeout=6.0)["type"] == "force_logout"

        ws2.send_json({"type": "ping"})
        assert ws2.receive_json()["type"] in ("pong", "vwap_tick", "heartbeat")

    assert c1.get("/api/v1/auth/me", headers=dev1["headers"]).status_code == 401
    assert c2.get("/api/v1/auth/me", headers=dev2["headers"]).status_code == 200

    admin = login_admin(adr003_api_client)
    logs = extract_items(
        adr003_api_client.get(
            "/api/v1/admin/logs",
            headers=admin["headers"],
            params={"category": "auth", "actor": dev1["username"]},
        ).json()
    )
    assert any(it.get("action") == "session_revoked" for it in logs)
