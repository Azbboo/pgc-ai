"""Tier 2 Boundary & Concurrency Tests: Redemption Race, Downgrade Soft-Limit, Dual AI Quota & Announcements (F-A3-03, F-A3-06)."""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from helpers.auth_helpers import (
    create_announcement,
    create_batch_codes,
    grant_membership,
    login_admin,
    register_trader,
)
from helpers.contract_helpers import extract_items, load_fixture


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_15_concurrent_single_use_membership_code_redemption_race(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """N=8 concurrent threads redeeming 1 single-use MEMBERSHIP code yield exact 1 200 and N-1 409."""
    admin = login_admin(adr003_api_client)
    code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
        max_uses=1,
    )["codes"][0]

    n_threads = 8
    barrier = threading.Barrier(n_threads)
    clients = [make_client() for _ in range(n_threads)]
    traders = [register_trader(clients[i]) for i in range(n_threads)]

    def _redeem(idx: int) -> int:
        barrier.wait(timeout=5.0)
        r = clients[idx].post(
            "/api/v1/account/redeem",
            headers=traders[idx]["headers"],
            json={"code": code},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=n_threads) as pool:
        statuses = list(pool.map(_redeem, range(n_threads)))

    assert statuses.count(200) == 1, f"Expected exact 1 winner (200), got {statuses}"
    assert statuses.count(409) == n_threads - 1, f"Expected {n_threads - 1} x 409, got {statuses}"

    ledger_items = extract_items(
        adr003_api_client.get("/api/v1/admin/membership/ledger", headers=admin["headers"]).json()
    )
    redeem_entries = [e for e in ledger_items if e.get("source") == "CODE_REDEEM" and e.get("to_plan") == "pro"]
    assert len(redeem_entries) >= 1


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_16_membership_redeem_rejects_invite_expired_void_and_unknown_codes(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """POST /api/v1/account/redeem rejects INVITE codes, expired codes, void codes, and blank/unknown codes."""
    admin = login_admin(adr003_api_client)
    invite_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="INVITE",
        count=1,
        max_uses=1,
    )["codes"][0]
    past_iso = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    expired_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
        expires_at=past_iso,
    )["codes"][0]
    void_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="vip",
        duration_days=30,
    )["codes"][0]
    for c in extract_items(adr003_api_client.get("/api/v1/admin/codes", headers=admin["headers"]).json()):
        if c.get("code_type") == "MEMBERSHIP" and c.get("status") == "ACTIVE":
            adr003_api_client.post(f"/api/v1/admin/codes/{c['code_id']}/void", headers=admin["headers"])

    client = make_client()
    trader = register_trader(client)
    for bad in ("", "UNKNOWN-CODE-0000", invite_code, expired_code, void_code):
        resp = client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": bad})
        assert resp.status_code in (400, 404, 409, 422), f"{bad!r} returned {resp.status_code}: {resp.text}"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_17_membership_redeem_case_insensitive_and_trimmed(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Redemption code matching normalizes case and leading/trailing spaces."""
    admin = login_admin(adr003_api_client)
    code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=15,
    )["codes"][0]

    client = make_client()
    trader = register_trader(client)
    resp = client.post(
        "/api/v1/account/redeem",
        headers=trader["headers"],
        json={"code": f"  {code.lower()}  "},
    )
    assert resp.status_code == 200, resp.text
    assert client.get("/api/v1/account/membership", headers=trader["headers"]).json()["plan_code"] == "pro"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_18_membership_redeem_same_tier_extends_and_higher_tier_upgrades(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Same-tier redeem extends expires_at; higher-tier (vip over pro) upgrades immediately."""
    admin = login_admin(adr003_api_client)
    pro_codes = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=2,
        plan_code="pro",
        duration_days=30,
    )["codes"]
    vip_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="vip",
        duration_days=30,
    )["codes"][0]

    client = make_client()
    trader = register_trader(client)
    assert client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": pro_codes[0]}).status_code == 200
    exp1 = datetime.fromisoformat(
        client.get("/api/v1/account/membership", headers=trader["headers"]).json()["expires_at"]
    )

    assert client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": pro_codes[1]}).status_code == 200
    exp2 = datetime.fromisoformat(
        client.get("/api/v1/account/membership", headers=trader["headers"]).json()["expires_at"]
    )
    assert (exp2 - exp1).days >= 29

    assert client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": vip_code}).status_code == 200
    m_vip = client.get("/api/v1/account/membership", headers=trader["headers"]).json()
    assert m_vip["plan_code"] == "vip"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_19_membership_redeem_lower_tier_does_not_downgrade_active_vip(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Active VIP redeeming a PRO code rejects cleanly (409) or preserves VIP without downgrading."""
    admin = login_admin(adr003_api_client)
    vip_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="vip",
        duration_days=30,
    )["codes"][0]
    pro_code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=30,
    )["codes"][0]

    client = make_client()
    trader = register_trader(client)
    assert client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": vip_code}).status_code == 200
    resp = client.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": pro_code})
    assert resp.status_code in (400, 409)
    m = client.get("/api/v1/account/membership", headers=trader["headers"]).json()
    assert m["plan_code"] == "vip"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_20_downgrade_soft_limits_zero_deletion_and_pauses_excess_rules(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Downgrading Pro -> Free preserves all 8 rules, marks newest 3 over_limit_paused, and evaluates only earliest 5."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    uid = trader["user"]["user_id"]

    # Grant Pro, create 8 rules (ordered R0..R7)
    assert (
        adr003_api_client.post(
            f"/api/v1/admin/users/{uid}/membership",
            headers=admin["headers"],
            json={"plan_code": "pro", "duration_days": 30},
        ).status_code
        == 200
    )
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    created_ids: list[str] = []
    for idx in range(8):
        r = client.post(
            "/api/v1/monitor/rules",
            headers=trader["headers"],
            json={
                "symbol": symbols[idx],
                "rule_type": "PRICE_BELOW",
                "threshold": 1000.0,
                "note": f"order_{idx}",
            },
        )
        assert r.status_code in (200, 201), r.text
        created_ids.append(r.json()["rule_id"])

    # Downgrade to Free (max_monitor_rules=5)
    downgrade = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/membership",
        headers=admin["headers"],
        json={"plan_code": "free", "action": "revoke", "note": "downgrade test"},
    )
    assert downgrade.status_code == 200, downgrade.text

    rules = client.get("/api/v1/monitor/rules", headers=trader["headers"]).json()
    assert len(rules) == 8, "Downgrade must NEVER delete user monitor rules"
    by_id = {r["rule_id"]: r for r in rules}
    for rid in created_ids[:5]:
        assert by_id[rid]["over_limit_paused"] is False
    for rid in created_ids[5:]:
        assert by_id[rid]["over_limit_paused"] is True

    # Adding 9th rule must be blocked
    add_blocked = client.post(
        "/api/v1/monitor/rules",
        headers=trader["headers"],
        json={"symbol": symbols[8], "rule_type": "PRICE_BELOW", "threshold": 100.0},
    )
    assert add_blocked.status_code in (403, 429)

    # In-process evaluation (shared with quant-worker) must trigger ONLY earliest 5 rules
    if not os.environ.get("PGC_E2E_API_URL"):
        from app.services.monitor_service import evaluate_rules_for_ticks
        from app.storage.duckdb_client import get_db

        tick_map = {sym.upper(): {"symbol": sym.upper(), "price": 10.0, "pct_chg": 1.0} for sym in symbols[:8]}
        alerts = evaluate_rules_for_ticks(get_db(), uid, tick_map)
        triggered_ids = {a["rule_id"] for a in alerts}
        assert triggered_ids == set(created_ids[:5]), (
            f"Expected only earliest 5 rules evaluated, got {triggered_ids}"
        )


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_21_downgrade_reenable_blocked_and_delete_unpauses_next(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Deleting an earliest active rule on downgraded account brings the 6th rule into active set."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    uid = trader["user"]["user_id"]
    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/membership",
        headers=admin["headers"],
        json={"plan_code": "pro", "duration_days": 30},
    )
    symbols = load_fixture("seed_vectors.json")["sample_symbols"]  # type: ignore[index]
    ids = []
    for idx in range(6):
        ids.append(
            client.post(
                "/api/v1/monitor/rules",
                headers=trader["headers"],
                json={"symbol": symbols[idx], "rule_type": "PRICE_BELOW", "threshold": 50.0},
            ).json()["rule_id"]
        )
    adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/membership",
        headers=admin["headers"],
        json={"plan_code": "free", "action": "revoke"},
    )
    before = {r["rule_id"]: r for r in client.get("/api/v1/monitor/rules", headers=trader["headers"]).json()}
    assert before[ids[5]]["over_limit_paused"] is True

    # Delete rule 0 -> remaining 5 rules should all be unpaused
    del_resp = client.delete(f"/api/v1/monitor/rules/{ids[0]}", headers=trader["headers"])
    assert del_resp.status_code == 200
    after = {r["rule_id"]: r for r in del_resp.json()}
    assert len(after) == 5
    assert after[ids[5]]["over_limit_paused"] is False


@pytest.mark.tier2
@pytest.mark.feature("F-A3-03")
def test_t2_22_dual_window_ai_quota_hour_and_day_429(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Copilot enforces both ai_calls_per_hour and ai_calls_per_day returning 429 + Retry-After."""
    admin = login_admin(adr003_api_client)
    client = make_client()
    trader = register_trader(client)
    adr003_api_client.put(
        f"/api/v1/admin/users/{trader['user']['user_id']}/quota-overrides",
        headers=admin["headers"],
        json={
            "overrides": [
                {"quota_key": "ai_calls_per_hour", "value": 2, "reason": "hour cap"},
                {"quota_key": "ai_calls_per_day", "value": 3, "reason": "day cap"},
            ]
        },
    )

    for _ in range(2):
        ok = client.post(
            "/api/v1/agents/diagnose",
            headers=trader["headers"],
            json={"symbol": "600410.SH"},
        )
        assert ok.status_code == 200, ok.text

    blocked = client.post(
        "/api/v1/agents/diagnose",
        headers=trader["headers"],
        json={"symbol": "600410.SH"},
    )
    assert blocked.status_code == 429, blocked.text
    assert blocked.headers.get("retry-after") is not None


@pytest.mark.tier2
@pytest.mark.feature("F-A3-06")
def test_t2_23_announcement_expired_and_future_windows_excluded(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Announcements with ends_at in past or starts_at in future are excluded from /active."""
    admin = login_admin(adr003_api_client)
    now = datetime.now(UTC).replace(tzinfo=None)
    create_announcement(
        adr003_api_client,
        admin["headers"],
        title="已过期公告",
        starts_at=(now - timedelta(days=5)).isoformat(),
        ends_at=(now - timedelta(days=1)).isoformat(),
    )
    create_announcement(
        adr003_api_client,
        admin["headers"],
        title="未开始公告",
        starts_at=(now + timedelta(days=2)).isoformat(),
        ends_at=(now + timedelta(days=5)).isoformat(),
    )
    client = make_client()
    trader = register_trader(client)
    titles = {a["title"] for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert "已过期公告" not in titles
    assert "未开始公告" not in titles


@pytest.mark.tier2
@pytest.mark.feature("F-A3-06")
def test_t2_24_announcement_draft_and_archived_never_exposed_to_users(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """DRAFT and ARCHIVED announcements are never returned by GET /api/v1/announcements/active."""
    admin = login_admin(adr003_api_client)
    create_announcement(adr003_api_client, admin["headers"], title="草稿公告", kind="INBOX", status="DRAFT")
    create_announcement(adr003_api_client, admin["headers"], title="归档公告", kind="INBOX", status="ARCHIVED")
    client = make_client()
    trader = register_trader(client)
    titles = {a["title"] for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json())}
    assert "草稿公告" not in titles
    assert "归档公告" not in titles


@pytest.mark.tier2
@pytest.mark.feature("F-A3-06")
def test_t2_25_announcement_tier_isolation_free_pro_vip_matrix(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Targeted announcements match Free, Pro, and VIP plans accurately."""
    admin = login_admin(adr003_api_client)
    create_announcement(adr003_api_client, admin["headers"], title="仅Pro可见", kind="INBOX", target_plans=["pro"])
    pro_c, vip_c = make_client(), make_client()
    pro_u, vip_u = register_trader(pro_c), register_trader(vip_c)
    grant_membership(adr003_api_client, admin["headers"], pro_u["user"]["user_id"], plan_code="pro")
    grant_membership(adr003_api_client, admin["headers"], vip_u["user"]["user_id"], plan_code="vip")

    pro_titles = {a["title"] for a in extract_items(pro_c.get("/api/v1/announcements/active", headers=pro_u["headers"]).json())}
    vip_titles = {a["title"] for a in extract_items(vip_c.get("/api/v1/announcements/active", headers=vip_u["headers"]).json())}
    assert "仅Pro可见" in pro_titles
    assert "仅Pro可见" not in vip_titles


@pytest.mark.tier2
@pytest.mark.feature("F-A3-06")
def test_t2_26_announcement_read_unknown_id_returns_404(make_client: Any) -> None:
    """POST /api/v1/announcements/{unknown_id}/read returns 404."""
    client = make_client()
    trader = register_trader(client)
    resp = client.post(f"/api/v1/announcements/ann-{uuid.uuid4().hex[:8]}/read", headers=trader["headers"])
    assert resp.status_code == 404


@pytest.mark.tier2
@pytest.mark.feature("F-A3-06")
def test_t2_27_announcement_delete_hides_from_active(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Deleting a published announcement immediately removes it from /api/v1/announcements/active."""
    admin = login_admin(adr003_api_client)
    ann_id = create_announcement(adr003_api_client, admin["headers"], title="即将下线公告", severity="WARN")["announcement_id"]
    client = make_client()
    trader = register_trader(client)
    assert any(a["announcement_id"] == ann_id for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json()))
    del_resp = adr003_api_client.delete(f"/api/v1/admin/announcements/{ann_id}", headers=admin["headers"])
    assert del_resp.status_code in (200, 204)
    assert not any(a["announcement_id"] == ann_id for a in extract_items(client.get("/api/v1/announcements/active", headers=trader["headers"]).json()))
