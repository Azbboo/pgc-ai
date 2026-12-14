"""M3 Tests (Feature #22): Admin Plans, Membership Grants, Quota Overrides, Ledger & Codes."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_env(tmp_path) -> tuple[TestClient, DuckDBClient]:
    db = DuckDBClient(tmp_path / "m3_mem.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    return TestClient(app), db


def _setup_admin_and_trader(client: TestClient, db: DuckDBClient) -> tuple[dict[str, str], str, dict[str, str]]:
    a_reg = client.post("/api/v1/auth/register", json={"username": "mem_admin", "password": "AdminPassword123!"})
    a_uid = a_reg.json()["user"]["user_id"]
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [a_uid])
    a_login = client.post("/api/v1/auth/login", json={"username": "mem_admin", "password": "AdminPassword123!"})
    admin_h = {"Authorization": f"Bearer {a_login.json()['access_token']}"}

    t_reg = client.post("/api/v1/auth/register", json={"username": "mem_trader", "password": "TraderPassword123!"})
    t_uid = t_reg.json()["user"]["user_id"]
    trader_h = {"Authorization": f"Bearer {t_reg.json()['access_token']}"}
    return admin_h, t_uid, trader_h


def test_admin_plans_bulk_invalidation_and_validation_guards(public_workspace, tmp_path) -> None:
    client, db = _make_env(tmp_path)
    try:
        with client:
            admin_h, _t_uid, trader_h = _setup_admin_and_trader(client, db)

            # Prime trader entitlement cache
            m0 = client.get("/api/v1/account/membership", headers=trader_h).json()
            assert m0["quotas"]["max_monitor_rules"] == 5

            # Negative quota and disabling free plan rejected
            assert (
                client.put("/api/v1/admin/plans/pro", headers=admin_h, json={"quotas": {"ai_calls_per_hour": -1}}).status_code
                == 400
            )
            assert client.put("/api/v1/admin/plans/free", headers=admin_h, json={"enabled": False}).status_code == 400
            assert client.put("/api/v1/admin/plans/nonexistent", headers=admin_h, json={"name": "X"}).status_code == 404

            # Edit free plan -> immediately invalidates all users' entitlement caches
            upd = client.put("/api/v1/admin/plans/free", headers=admin_h, json={"quotas": {"max_monitor_rules": 8}})
            assert upd.status_code == 200, upd.text
            assert upd.json()["quotas"]["max_monitor_rules"] == 8

            m1 = client.get("/api/v1/account/membership", headers=trader_h).json()
            assert m1["quotas"]["max_monitor_rules"] == 8

            plans = client.get("/api/v1/admin/plans", headers=admin_h).json()["items"]
            assert [p["plan_code"] for p in plans] == ["free", "pro", "vip"]
    finally:
        db.close()


def test_admin_grant_revoke_soft_limit_and_quota_overrides(public_workspace, tmp_path) -> None:
    client, db = _make_env(tmp_path)
    try:
        with client:
            admin_h, t_uid, trader_h = _setup_admin_and_trader(client, db)

            # Unknown plan or missing user rejected
            assert (
                client.post(
                    f"/api/v1/admin/users/{t_uid}/membership",
                    headers=admin_h,
                    json={"plan_code": "diamond_xxx", "duration_days": 30},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    f"/api/v1/admin/users/{uuid.uuid4()}/membership",
                    headers=admin_h,
                    json={"plan_code": "pro", "duration_days": 30},
                ).status_code
                == 404
            )

            # Grant Pro -> create 7 monitor rules -> revoke to Free -> rules preserved & 2 paused
            g = client.post(
                f"/api/v1/admin/users/{t_uid}/membership",
                headers=admin_h,
                json={"plan_code": "pro", "duration_days": 30, "note": "活动赠送"},
            )
            assert g.status_code == 200, g.text
            assert g.json()["membership"]["plan_code"] == "pro"

            for idx in range(7):
                r = client.post(
                    "/api/v1/monitor/rules",
                    headers=trader_h,
                    json={"symbol": f"60000{idx}.SH", "rule_type": "PRICE_BELOW", "threshold": 50.0},
                )
                assert r.status_code in (200, 201), r.text

            rev = client.post(
                f"/api/v1/admin/users/{t_uid}/membership",
                headers=admin_h,
                json={"plan_code": "free", "action": "revoke", "note": "手工回收"},
            )
            assert rev.status_code == 200
            assert rev.json()["membership"]["plan_code"] == "free"

            rules = client.get("/api/v1/monitor/rules", headers=trader_h).json()
            assert len(rules) == 7
            assert sum(1 for r in rules if r["over_limit_paused"]) == 2

            # Quota override via "value" & "override_value" unpauses rules immediately
            assert (
                client.put(
                    f"/api/v1/admin/users/{t_uid}/quota-overrides",
                    headers=admin_h,
                    json={"overrides": [{"quota_key": "max_monitor_rules", "value": -3}]},
                ).status_code
                == 422
            )
            ov = client.put(
                f"/api/v1/admin/users/{t_uid}/quota-overrides",
                headers=admin_h,
                json={
                    "overrides": [
                        {"quota_key": "max_monitor_rules", "value": 10, "reason": "临时扩容"},
                        {"quota_key": "us_options_basic", "override_value": True, "reason": "内测权限"},
                    ]
                },
            )
            assert ov.status_code == 200, ov.text
            assert ov.json()["membership"]["quotas"]["max_monitor_rules"] == 10
            assert ov.json()["membership"]["features"]["us_options_basic"] is True

            rules_after = client.get("/api/v1/monitor/rules", headers=trader_h).json()
            assert all(not r["over_limit_paused"] for r in rules_after)

            # Ledger lists ADMIN_GRANT entries
            ledger = client.get(f"/api/v1/admin/membership/ledger?user_id={t_uid}&source=ADMIN_GRANT", headers=admin_h).json()
            assert ledger["total"] == 2
    finally:
        db.close()


def test_admin_batch_codes_masking_expiration_and_void_409(public_workspace, tmp_path) -> None:
    client, db = _make_env(tmp_path)
    try:
        with client:
            admin_h, _t_uid, trader_h = _setup_admin_and_trader(client, db)

            # Validation guards for MEMBERSHIP batch
            assert (
                client.post(
                    "/api/v1/admin/codes/batch",
                    headers=admin_h,
                    json={"code_type": "MEMBERSHIP", "count": 1, "duration_days": 30},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/v1/admin/codes/batch",
                    headers=admin_h,
                    json={"code_type": "MEMBERSHIP", "count": 1, "plan_code": "pro", "duration_days": 0},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/v1/admin/codes/batch",
                    headers=admin_h,
                    json={"code_type": "MEMBERSHIP", "count": 1, "plan_code": "free", "duration_days": 30},
                ).status_code
                == 400
            )

            # Create 2 active VIP codes
            batch = client.post(
                "/api/v1/admin/codes/batch",
                headers=admin_h,
                json={"code_type": "MEMBERSHIP", "count": 2, "plan_code": "vip", "duration_days": 7, "note": "VIP活动"},
            )
            assert batch.status_code == 200, batch.text
            b_data = batch.json()
            assert len(b_data["codes"]) == 2
            assert len(b_data["items"]) == 2
            code_a = b_data["codes"][0]
            code_b = b_data["codes"][1]
            id_a = b_data["items"][0]["code_id"]
            id_b = b_data["items"][1]["code_id"]

            # Stored SHA-256 hash matches normalized plaintext
            stored = db.fetchone_dict("SELECT code_hash FROM redemption_codes WHERE code_id = ?", [id_a])
            assert stored is not None
            assert stored["code_hash"] == hashlib.sha256(code_a.strip().upper().encode("utf-8")).hexdigest()

            # GET /admin/codes never leaks plaintext or code_hash
            list_r = client.get("/api/v1/admin/codes", headers=admin_h)
            assert list_r.status_code == 200
            assert code_a not in list_r.text and code_b not in list_r.text
            for item in list_r.json()["items"]:
                assert "code_hash" not in item
                assert "****" in item["code_display"]

            # Audit log never leaks plaintext codes
            logs = client.get("/api/v1/admin/logs?action=code_batch_create", headers=admin_h).json()["items"]
            assert len(logs) >= 1
            assert code_a not in json.dumps(logs, ensure_ascii=False)

            # Redeem code_a -> voiding USED code_a returns 409 Conflict
            assert client.post("/api/v1/account/redeem", headers=trader_h, json={"code": code_a}).status_code == 200
            assert client.post(f"/api/v1/admin/codes/{id_a}/void", headers=admin_h).status_code == 409

            # Void unused code_b -> 200, then voiding again -> 409, unknown -> 404
            v_ok = client.post(f"/api/v1/admin/codes/{id_b}/void", headers=admin_h)
            assert v_ok.status_code == 200 and v_ok.json()["status"] == "VOID"
            assert client.post(f"/api/v1/admin/codes/{id_b}/void", headers=admin_h).status_code == 409
            assert client.post(f"/api/v1/admin/codes/{uuid.uuid4()}/void", headers=admin_h).status_code == 404

            # Past expires_at accepted at creation and reflected as EXPIRED in list
            past_iso = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
            exp_batch = client.post(
                "/api/v1/admin/codes/batch",
                headers=admin_h,
                json={"code_type": "INVITE", "count": 1, "expires_at": past_iso, "batch_no": "BATCH-EXP"},
            )
            assert exp_batch.status_code == 200
            exp_list = client.get("/api/v1/admin/codes?batch_no=BATCH-EXP&status=EXPIRED", headers=admin_h).json()
            assert exp_list["total"] == 1
            assert exp_list["items"][0]["status"] == "EXPIRED"
    finally:
        db.close()
