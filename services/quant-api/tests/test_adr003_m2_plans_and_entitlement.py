"""M2 Tests (Features #14 & #15 + Persisted LLM Config): Plans, Seeds, Entitlement & AuthUser.plan_code."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.membership.entitlement import (
    enforce_asset_cap,
    enforce_monthly_quota,
    get_user_entitlement,
    invalidate_user_membership_caches,
)
from app.domains.membership.plans_service import ensure_default_plans_seeded, get_plan, list_plans
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.services.llm_config_service import _resolve_llm_effective, set_runtime_llm_config
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_m2_env(tmp_path) -> tuple[TestClient, DuckDBClient, RedisRuntime]:
    db = DuckDBClient(tmp_path / "m2_plans.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    client = TestClient(app)
    return client, db, rt


def test_default_plans_seeded_idempotently_and_preserve_admin_edits(public_workspace, tmp_path) -> None:
    client, db, _rt = _make_m2_env(tmp_path)
    try:
        with client:
            plans = {p["plan_code"]: p for p in list_plans(db)}
            assert {"free", "pro", "vip"}.issubset(plans.keys())
            assert plans["free"]["tier_rank"] < plans["pro"]["tier_rank"] < plans["vip"]["tier_rank"]
            assert plans["free"]["quotas"] == {
                "ai_calls_per_hour": 15,
                "ai_calls_per_day": 60,
                "max_monitor_rules": 5,
                "max_watchlist": 30,
                "research_pool_monthly": 20,
                "clips_monthly": 30,
            }
            assert plans["pro"]["quotas"]["max_monitor_rules"] == 30
            assert plans["vip"]["quotas"]["ai_calls_per_day"] == 1200

            # Simulate admin customization on `pro` and corrupt JSON resilience on fallback
            custom_quotas = dict(plans["pro"]["quotas"])
            custom_quotas["max_monitor_rules"] = 42
            db.execute(
                "UPDATE membership_plans SET quotas_json = ? WHERE plan_code = 'pro'",
                [json.dumps(custom_quotas)],
            )
            ensure_default_plans_seeded(db)
            reloaded = get_plan(db, "pro")
            assert reloaded is not None
            assert reloaded["quotas"]["max_monitor_rules"] == 42

            # Corrupt JSON falls back safely without raising
            db.execute("UPDATE membership_plans SET quotas_json = '{bad' WHERE plan_code = 'vip'")
            vip_safe = get_plan(db, "vip")
            assert vip_safe is not None
            assert vip_safe["quotas"]["ai_calls_per_hour"] == 200
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_entitlement_resolution_overrides_expiry_expiring_soon_and_admin_bypass(public_workspace, tmp_path) -> None:
    client, db, rt = _make_m2_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "ent_user", "password": "password123"})
            assert reg.status_code == 200
            uid = reg.json()["user"]["user_id"]
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            assert reg.json()["user"]["plan_code"] == "free"

            # 1. Default free entitlement
            ent_free = get_user_entitlement(db, uid, rt=rt)
            assert ent_free["plan_code"] == "free"
            assert ent_free["is_expiring_soon"] is False
            assert ent_free["is_admin_bypass"] is False

            # 2. Prime auth cache via /auth/me, then grant active Pro expiring in 3 days (expiring_soon=True)
            assert client.get("/api/v1/auth/me", headers=headers).json()["user"]["plan_code"] == "free"
            now = datetime.now(UTC).replace(tzinfo=None)
            db.execute(
                """
                INSERT OR REPLACE INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at)
                VALUES (?, 'pro', 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)
                """,
                [uid, now, now + timedelta(days=3), now],
            )
            invalidate_user_membership_caches(uid, rt)

            ent_pro = get_user_entitlement(db, uid, rt=rt)
            assert ent_pro["plan_code"] == "pro"
            assert ent_pro["is_expiring_soon"] is True
            assert ent_pro["quotas"]["max_monitor_rules"] == 30
            assert client.get("/api/v1/auth/me", headers=headers).json()["user"]["plan_code"] == "pro"

            # 3. >7 days remaining => is_expiring_soon False
            db.execute(
                "UPDATE user_memberships SET expires_at = ? WHERE user_id = ?",
                [now + timedelta(days=20), uid],
            )
            invalidate_user_membership_caches(uid, rt)
            assert get_user_entitlement(db, uid, rt=rt)["is_expiring_soon"] is False

            # 4. Active + expired quota overrides
            db.execute(
                """
                INSERT INTO user_quota_overrides (override_id, user_id, quota_key, override_value_json, expires_at, reason, created_at)
                VALUES (?, ?, 'max_watchlist', '250', ?, 'active override', ?),
                       (?, ?, 'clips_monthly', '999', ?, 'expired override', ?)
                """,
                [
                    f"ov-{uuid.uuid4().hex[:8]}",
                    uid,
                    now + timedelta(hours=2),
                    now,
                    f"ov-{uuid.uuid4().hex[:8]}",
                    uid,
                    now - timedelta(minutes=5),
                    now,
                ],
            )
            invalidate_user_membership_caches(uid, rt)
            ent_ov = get_user_entitlement(db, uid, rt=rt)
            assert ent_ov["quotas"]["max_watchlist"] == 250
            assert ent_ov["quotas"]["clips_monthly"] == 200  # expired override ignored

            # 5. Expired membership falls back to free across entitlement, /auth/me, /auth/refresh & /auth/login
            db.execute(
                "UPDATE user_memberships SET expires_at = ? WHERE user_id = ?",
                [now - timedelta(seconds=10), uid],
            )
            invalidate_user_membership_caches(uid, rt)
            ent_exp = get_user_entitlement(db, uid, rt=rt)
            assert ent_exp["plan_code"] == "free"
            assert ent_exp["status"] == "EXPIRED"
            assert ent_exp["is_expiring_soon"] is False
            assert client.get("/api/v1/auth/me", headers=headers).json()["user"]["plan_code"] == "free"
            assert client.post("/api/v1/auth/refresh").json()["user"]["plan_code"] == "free"
            assert (
                client.post("/api/v1/auth/login", json={"username": "ent_user", "password": "password123"})
                .json()["user"]["plan_code"]
                == "free"
            )

            # 6. Admin bypass exempts asset & monthly quota helpers
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
            invalidate_user_membership_caches(uid, rt)
            ent_admin = get_user_entitlement(db, uid, role="admin", rt=rt)
            assert ent_admin["is_admin_bypass"] is True
            enforce_asset_cap(db, uid, current_count=9999, quota_key="max_monitor_rules", role="admin", rt=rt)
            enforce_monthly_quota(db, uid, used_count=9999, quota_key="clips_monthly", role="admin", rt=rt)

            # 7. Non-finite override values ignored cleanly; disabled plan falls back to free in resolve_user_plan_code
            from app.auth.session_tokens import resolve_user_plan_code

            db.execute(
                """
                INSERT INTO user_quota_overrides (override_id, user_id, quota_key, override_value_json, expires_at, reason, created_at)
                VALUES (?, ?, 'max_watchlist', 'NaN', NULL, 'non-finite guard', ?),
                       (?, ?, 'max_monitor_rules', 'Infinity', NULL, 'non-finite guard', ?)
                """,
                [f"ov-{uuid.uuid4().hex[:8]}", uid, now, f"ov-{uuid.uuid4().hex[:8]}", uid, now],
            )
            invalidate_user_membership_caches(uid, rt)
            ent_nf = get_user_entitlement(db, uid, role="trader", rt=rt)
            assert ent_nf["quotas"]["max_watchlist"] == 250
            assert ent_nf["quotas"]["max_monitor_rules"] == 5

            db.execute(
                "UPDATE user_memberships SET expires_at = NULL, status = 'ACTIVE', plan_code = 'pro' WHERE user_id = ?",
                [uid],
            )
            db.execute("UPDATE membership_plans SET enabled = FALSE WHERE plan_code = 'pro'")
            assert resolve_user_plan_code(db, uid) == "free"
            db.execute("UPDATE membership_plans SET enabled = TRUE WHERE plan_code = 'pro'")
            assert resolve_user_plan_code(db, uid) == "pro"
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_llm_config_persisted_in_platform_settings_across_restarts(public_workspace, tmp_path) -> None:
    db_path = tmp_path / "m2_llm.duckdb"
    db1 = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db1)
    reset_redis_runtime(RedisRuntime(""))
    seed_database_if_empty(db1, force=True)
    try:
        with TestClient(create_app()) as c1:
            reg = c1.post("/api/v1/auth/register", json={"username": "llm_admin", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            db1.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            res = c1.put(
                "/api/v1/agents/config",
                headers=hdr,
                json={
                    "base_url": "https://api.example-llm.test/v1",
                    "model": "qwen-max",
                    "api_key": "sk-persist-secret-123456",
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["llm_configured"] is True
            assert body["model"] == "qwen-max"
            assert "sk-persist-secret-123456" not in json.dumps(body)

        # Simulate process restart: clear in-memory runtime config, reopen same DuckDB file
        set_runtime_llm_config("", "", "")
        db1.close()
        db2 = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
        reset_db_singleton(db2)
        reset_redis_runtime(RedisRuntime(""))
        with TestClient(create_app()) as c2:
            public = c2.get("/api/v1/agents/config")
            assert public.json()["llm_configured"] is True
            assert "example-llm.test" not in public.text and "qwen-max" not in public.text
            member = c2.post("/api/v1/auth/register", json={"username":"llm_member", "password":"password123"})
            assert member.is_success
            assert "example-llm.test" not in c2.get("/api/v1/agents/config").text
            status_resp = c2.get("/api/v1/agents/config", headers=hdr)
            assert status_resp.status_code == 200
            st = status_resp.json()
            assert st["llm_configured"] is True
            assert st["base_url"] == "https://api.example-llm.test/v1"
            assert st["model"] == "qwen-max"
            assert "sk-persist-secret-123456" not in json.dumps(st)

            base_url, model, api_key = _resolve_llm_effective(Settings(), db=db2)
            assert base_url == "https://api.example-llm.test/v1"
            assert model == "qwen-max"
            assert api_key == "sk-persist-secret-123456"
    finally:
        set_runtime_llm_config("", "", "")
        reset_redis_runtime(None)
        reset_db_singleton(None)
