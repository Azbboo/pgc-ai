"""Tier 1 Feature Tests: Account Self-Service, 3-Tier Membership, Entitlements & Redemption (F-A3-02, F-A3-03)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from helpers.auth_helpers import (
    create_batch_codes,
    login_admin,
    login_user,
    register_trader,
)
from helpers.contract_helpers import assert_no_nan_inf, extract_items, load_fixture


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_13_account_profile_get_and_patch(make_client: Any) -> None:
    """GET and PATCH /api/v1/account/profile read and update display_name, email, and phone."""
    client = make_client()
    assert client.get("/api/v1/account/profile").status_code == 401

    trader = register_trader(client)
    get_resp = client.get("/api/v1/account/profile", headers=trader["headers"])
    assert get_resp.status_code == 200, get_resp.text
    prof = get_resp.json()
    assert prof["username"] == trader["username"]

    patch_resp = client.patch(
        "/api/v1/account/profile",
        headers=trader["headers"],
        json={"display_name": "量化新昵称", "email": "trader_e2e@example.com", "phone": "13800138000"},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    updated = patch_resp.json()
    assert updated["display_name"] == "量化新昵称"
    assert updated["email"] == "trader_e2e@example.com"
    assert updated["phone"] == "13800138000"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_14_account_profile_cannot_escalate_role_or_status(make_client: Any) -> None:
    """PATCH /api/v1/account/profile ignores or rejects attempts to mutate role/status."""
    client = make_client()
    trader = register_trader(client)
    resp = client.patch(
        "/api/v1/account/profile",
        headers=trader["headers"],
        json={"display_name": "安全测试", "role": "admin", "status": "disabled"},
    )
    assert resp.status_code in (200, 400, 422)
    me = client.get("/api/v1/auth/me", headers=trader["headers"]).json()["user"]
    assert me["role"] == "trader"
    assert me["status"] == "active"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_15_account_password_change_clears_must_change_password(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """POST /api/v1/account/password updates password and clears must_change_password=True."""
    admin = login_admin(adr003_api_client)
    trader = register_trader(make_client())
    temp_pwd = f"Tmp!{uuid.uuid4().hex[:10]}"
    reset_resp = adr003_api_client.post(
        f"/api/v1/admin/users/{trader['user']['user_id']}/reset-password",
        headers=admin["headers"],
        json={"new_password": temp_pwd},
    )
    assert reset_resp.status_code == 200, reset_resp.text

    c2 = make_client()
    logged = login_user(c2, trader["username"], temp_pwd)
    assert logged["user"]["must_change_password"] is True

    new_pwd = f"New!{uuid.uuid4().hex[:10]}"
    chg_resp = c2.post(
        "/api/v1/account/password",
        headers=logged["headers"],
        json={"old_password": temp_pwd, "new_password": new_pwd},
    )
    assert chg_resp.status_code == 200, chg_resp.text

    me = c2.get("/api/v1/auth/me", headers=logged["headers"]).json()["user"]
    assert me["must_change_password"] is False
    # Old temp password fails, new password succeeds
    assert c2.post("/api/v1/auth/login", json={"username": trader["username"], "password": temp_pwd}).status_code == 401
    login_user(make_client(), trader["username"], new_pwd)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_16_account_sessions_lists_devices_with_is_current(make_client: Any) -> None:
    """GET /api/v1/account/sessions lists active sessions across devices with exactly one is_current=True."""
    c1 = make_client()
    trader = register_trader(c1, user_agent="Mozilla/5.0 (Macintosh) Chrome/158.0")
    c2 = make_client()
    login_user(c2, trader["username"], trader["password"], user_agent="Mozilla/5.0 (Windows NT) Firefox/130.0")

    sess_resp = c1.get("/api/v1/account/sessions", headers=trader["headers"])
    assert sess_resp.status_code == 200, sess_resp.text
    sessions = extract_items(sess_resp.json())
    assert len(sessions) >= 2
    current_flags = [bool(s.get("is_current")) for s in sessions]
    assert current_flags.count(True) == 1


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_17_account_single_session_kick_revokes_only_target_device(make_client: Any) -> None:
    """DELETE /api/v1/account/sessions/{sid} kicks target session while keeping caller alive."""
    c1 = make_client()
    trader = register_trader(c1, user_agent="Device-A")
    c2 = make_client()
    dev_b = login_user(c2, trader["username"], trader["password"], user_agent="Device-B")
    sid_b = dev_b["claims"]["sid"]

    del_resp = c1.delete(f"/api/v1/account/sessions/{sid_b}", headers=trader["headers"])
    assert del_resp.status_code == 200, del_resp.text

    # Device B must be invalidated; Device A remains valid
    assert c2.get("/api/v1/auth/me", headers=dev_b["headers"]).status_code == 401
    assert c1.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 200


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_18_default_user_receives_free_entitlement_and_quotas(make_client: Any) -> None:
    """GET /api/v1/account/membership returns Free plan matrix & finite usage counters."""
    client = make_client()
    trader = register_trader(client)
    resp = client.get("/api/v1/account/membership", headers=trader["headers"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert_no_nan_inf(body, "t1_18_account_membership")
    assert body["plan_code"] == "free"
    quotas = body["quotas"]
    expected = load_fixture("seed_vectors.json")["default_plans"]["free"]  # type: ignore[index]
    for key in (
        "ai_calls_per_hour",
        "ai_calls_per_day",
        "max_monitor_rules",
        "max_watchlist",
        "research_pool_monthly",
        "clips_monthly",
    ):
        assert quotas[key] == expected[key]


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_19_admin_plans_seed_free_pro_vip_matrix(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/plans exposes seeded free, pro, and vip plans with monotonic tier_rank."""
    admin = login_admin(adr003_api_client)
    resp = adr003_api_client.get("/api/v1/admin/plans", headers=admin["headers"])
    assert resp.status_code == 200, resp.text
    plans = {p["plan_code"]: p for p in extract_items(resp.json())}
    assert {"free", "pro", "vip"}.issubset(plans.keys())
    assert plans["free"]["tier_rank"] < plans["pro"]["tier_rank"] < plans["vip"]["tier_rank"]


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_20_account_redeem_pro_code_upgrades_membership_and_ledger(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """POST /api/v1/account/redeem activates pro membership and writes immutable membership_ledger."""
    admin = login_admin(adr003_api_client)
    batch = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
        max_uses=1,
    )
    pro_code = batch["codes"][0]

    client = make_client()
    trader = register_trader(client)
    redeem_resp = client.post(
        "/api/v1/account/redeem",
        headers=trader["headers"],
        json={"code": pro_code},
    )
    assert redeem_resp.status_code == 200, redeem_resp.text

    acct_m = client.get("/api/v1/account/membership", headers=trader["headers"]).json()
    assert acct_m["plan_code"] == "pro"
    ledger = acct_m.get("ledger") or acct_m.get("recent_ledger") or []
    assert len(ledger) >= 1
    assert any(entry.get("to_plan") == "pro" for entry in ledger)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_21_entitlement_enforces_monitor_rules_cap_per_plan(make_client: Any) -> None:
    """Free trader can create up to max_monitor_rules (5) rules; 6th creation returns 403/429."""
    client = make_client()
    trader = register_trader(client)
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for idx in range(5):
        r = client.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={
                "symbol": symbols[idx],
                "rule_type": "PRICE_BELOW",
                "threshold": 10.0 + idx,
                "note": f"rule_{idx}",
            },
        )
        assert r.status_code in (200, 201), f"Rule {idx} failed: {r.status_code} {r.text}"

    blocked = client.post(
        "/api/v1/monitor/rules",
        headers=trader["headers"],
        json={"symbol": symbols[5], "rule_type": "PRICE_BELOW", "threshold": 20.0},
    )
    assert blocked.status_code in (403, 429), blocked.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_22_entitlement_enforces_watchlist_cap_per_plan(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Watchlist creation honors effective max_watchlist cap via plan/override."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    ov_resp = adr003_api_client.put(
        f"/api/v1/admin/users/{trader['user']['user_id']}/quota-overrides",
        headers=admin["headers"],
        json={"overrides": [{"quota_key": "max_watchlist", "value": 2, "reason": "t1 cap test"}]},
    )
    assert ov_resp.status_code == 200, ov_resp.text

    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for i in range(2):
        res = client.post("/api/v1/watchlist", headers=trader["headers"], json={"symbol": symbols[i]})
        assert res.status_code == 200, res.text

    blocked = client.post("/api/v1/watchlist", headers=trader["headers"], json={"symbol": symbols[2]})
    assert blocked.status_code in (403, 429), blocked.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_23_entitlement_enforces_research_pool_and_clips_monthly_caps(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Research pool & intel clips enforce monthly quota overrides cleanly."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    ov = adr003_api_client.put(
        f"/api/v1/admin/users/{trader['user']['user_id']}/quota-overrides",
        headers=admin["headers"],
        json={
            "overrides": [
                {"quota_key": "research_pool_monthly", "value": 1, "reason": "pool cap"},
                {"quota_key": "clips_monthly", "value": 1, "reason": "clips cap"},
            ]
        },
    )
    assert ov.status_code == 200, ov.text

    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    pool_ok = client.post(
        "/api/v1/research-pool/add",
        headers=trader["headers"],
        json={"symbols": [symbols[0]], "source_tag": "选股入池"},
    )
    assert pool_ok.status_code == 200, pool_ok.text
    pool_blocked = client.post(
        "/api/v1/research-pool/add",
        headers=trader["headers"],
        json={"symbols": [symbols[1]], "source_tag": "选股入池"},
    )
    assert pool_blocked.status_code in (403, 429), pool_blocked.text

    clip_ok = client.post(
        "/api/v1/intel/clips/parse",
        headers=trader["headers"],
        json={"title": "复盘1", "raw_text": "关注 600410 华胜天成 回踩买点"},
    )
    assert clip_ok.status_code == 200, clip_ok.text
    clip_blocked = client.post(
        "/api/v1/intel/clips/parse",
        headers=trader["headers"],
        json={"title": "复盘2", "raw_text": "关注 300502 新易盛 买点"},
    )
    assert clip_blocked.status_code in (403, 429), clip_blocked.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_24_admin_bypass_exempts_admin_from_free_asset_caps(adr003_api_client: Any) -> None:
    """Admin role bypasses ordinary free-tier monitor_rules limit (>5 rules succeed)."""
    admin = login_admin(adr003_api_client)
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for idx in range(7):
        resp = adr003_api_client.post(
            "/api/v1/monitor/rules",
            headers=admin["headers"],
            json={"symbol": symbols[idx], "rule_type": "PRICE_BELOW", "threshold": 11.0 + idx},
        )
        assert resp.status_code in (200, 201), f"Admin rule {idx} blocked: {resp.status_code} {resp.text}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-03")
def test_t1_25_quota_override_grants_temporary_elevated_limit(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin PUT /quota-overrides invalidates entitlement cache and elevates user max_monitor_rules."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    ov = adr003_api_client.put(
        f"/api/v1/admin/users/{trader['user']['user_id']}/quota-overrides",
        headers=admin["headers"],
        json={"overrides": [{"quota_key": "max_monitor_rules", "value": 7, "reason": "vip trial"}]},
    )
    assert ov.status_code == 200, ov.text

    acct_m = client.get("/api/v1/account/membership", headers=trader["headers"]).json()
    assert acct_m["quotas"]["max_monitor_rules"] == 7
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    for idx in range(6):
        resp = client.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={"symbol": symbols[idx], "rule_type": "PRICE_BELOW", "threshold": 9.0 + idx},
        )
        assert resp.status_code in (200, 201), resp.text
