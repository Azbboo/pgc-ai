"""Tests for AI Weighted Credits, Token/CNY Metering, Refunds & Tiered Daily Budget Circuit Breaker."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.copilot.metering import get_daily_budget_status
from app.domains.membership.entitlement import invalidate_user_membership_caches
from app.domains.membership.plans_service import ensure_default_membership_plans
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def metering_env(tmp_path):
    get_settings.cache_clear()
    db = DuckDBClient(tmp_path / "metering.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    ensure_default_membership_plans(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db, rt
    reset_redis_runtime(None)
    reset_db_singleton(None)
    get_settings.cache_clear()


def _create_user(
    db: DuckDBClient,
    *,
    username: str,
    role: str = "trader",
    plan_code: str = "free",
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
    if plan_code != "free":
        db.execute(
            """
            INSERT INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at)
            VALUES (?, ?, 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)
            """,
            [uid, plan_code, now, now + timedelta(days=30), now],
        )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name=username, role=role),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return uid, {"Authorization": f"Bearer {tok}"}


def test_weighted_quota_consume_and_refund_math() -> None:
    rt = RedisRuntime("")
    # Reserve 3 credits out of 5 hourly / 10 daily
    ok, rem, _rst, win = rt.consume_dual_quota("h:w1", 5, "d:w1", 10, units=3)
    assert ok is True and rem == 2 and win == ""
    # Next 3 credits rejected without partial burn
    ok2, _rem2, _rst2, win2 = rt.consume_dual_quota("h:w1", 5, "d:w1", 10, units=3)
    assert ok2 is False and win2 == "hour"
    assert rt.get_quota_usage("h:w1")[0] == 3
    assert rt.get_quota_usage("d:w1")[0] == 3
    # Refund 3 credits restores both buckets to 0
    rt.refund_dual_quota("h:w1", "d:w1", units=3)
    assert rt.get_quota_usage("h:w1")[0] == 0
    assert rt.get_quota_usage("d:w1")[0] == 0


def test_llm_success_charges_tokens_cost_and_failure_refunds_credits(metering_env, monkeypatch) -> None:
    client, db, rt = metering_env
    uid, trader_h = _create_user(db, username="meter_trader")
    _, admin_h = _create_user(db, username="meter_admin", role="admin")

    # Configure LLM key so metering runs in LLM-enabled mode
    assert (
        client.put(
            "/api/v1/admin/settings",
            headers=admin_h,
            json={"llm_config": {"base_url": "http://127.0.0.1:9/v1", "model": "deepseek-chat", "api_key": "sk-test-123"}},
        ).status_code
        == 200
    )

    # 1. Configured LLM fails -> falls back to built-in rules AND refunds reserved credits!
    r_fail = client.post("/api/v1/agents/diagnose", headers=trader_h, json={"symbol": "600410.SH", "question": "测试回退"})
    assert r_fail.status_code == 200
    assert r_fail.json()["engine"] == "量化规则视图"
    used_after_fail = rt.get_quota_usage(f"pgc:quota:llm:hour:{uid}")[0]
    assert used_after_fail == 0  # refunded!

    # 2. Configured LLM succeeds -> charges 1 credit + records tokens & CNY cost
    class _MockResp:
        status_code = 200

        def json(self):
            return {
                "choices": [{"message": {"content": "【立场】低吸观察，回踩5日线确认。"}}],
                "usage": {"prompt_tokens": 1200, "completion_tokens": 400, "total_tokens": 1600},
            }

    async def _fake_post(self, url, **_kwargs):
        if "/chat/completions" in str(url):
            return _MockResp()
        raise RuntimeError(f"Unexpected post url: {url}")

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    r_ok = client.post("/api/v1/agents/diagnose", headers=trader_h, json={"symbol": "600410.SH", "question": "正常模型"})
    assert r_ok.status_code == 200
    assert r_ok.json()["engine"] == "大模型"
    assert rt.get_quota_usage(f"pgc:quota:llm:hour:{uid}")[0] == 1

    # 3. Clips parse with LLM key configured charges 2 credits (even if LLM fails/returns None -> refunded)
    r_clip = client.post(
        "/api/v1/intel/clips/parse",
        headers=trader_h,
        json={"raw_text": "关注 600410 华胜天成 回踩低吸"},
    )
    assert r_clip.status_code == 200

    ev = db.fetchone_dict(
        "SELECT credits_charged, total_tokens, est_cost_cny FROM ai_usage_events WHERE user_id = ? AND agent_role = 'analyst' AND model_name = 'deepseek-chat' ORDER BY created_at DESC LIMIT 1",
        [uid],
    )
    assert ev is not None
    assert int(ev["credits_charged"]) == 1
    assert int(ev["total_tokens"]) == 1600
    # deepseek-chat: (1200*2 + 400*8)/1e6 = 0.0056 CNY
    assert float(ev["est_cost_cny"]) == pytest.approx(0.0056, abs=1e-5)

    # Legacy 9-column insert still works cleanly with defaults
    db.execute(
        "INSERT INTO ai_usage_events (usage_id, user_id, agent_role, symbol, engine_mode, model_name, status, latency_ms, created_at) "
        "VALUES ('legacy-1', NULL, 'analyst', '600410.SH', '量化规则视图', '', 'OK', 10, CURRENT_TIMESTAMP)"
    )
    leg = db.fetchone_dict("SELECT credits_charged, total_tokens, est_cost_cny FROM ai_usage_events WHERE usage_id = 'legacy-1'")
    assert leg == {"credits_charged": 0, "total_tokens": 0, "est_cost_cny": 0.0}


def test_tiered_daily_budget_circuit_breaker_and_admin_policy_rbac(metering_env, monkeypatch) -> None:
    client, db, rt = metering_env
    free_uid, free_h = _create_user(db, username="free_cb", plan_code="free")
    pro_uid, pro_h = _create_user(db, username="pro_cb", plan_code="pro")
    _, admin_h = _create_user(db, username="admin_cb", role="admin")
    invalidate_user_membership_caches(pro_uid, rt)

    # RBAC check
    assert client.get("/api/v1/admin/ai-metering/policy", headers=free_h).status_code == 403
    assert client.put("/api/v1/admin/ai-metering/policy", headers=free_h, json={"daily_budget_cny": 10}).status_code == 403

    # Configure LLM + tight daily budget ¥10.0, warn at 80% (¥8.0)
    assert (
        client.put(
            "/api/v1/admin/settings",
            headers=admin_h,
            json={"llm_config": {"base_url": "http://127.0.0.1:9/v1", "model": "deepseek-chat", "api_key": "sk-cb-key"}},
        ).status_code
        == 200
    )
    pol_r = client.put(
        "/api/v1/admin/ai-metering/policy",
        headers=admin_h,
        json={"daily_budget_cny": 10.0, "soft_warn_ratio": 0.80, "credit_weights": {"analyst": 1}},
    )
    assert pol_r.status_code == 200

    class _MockCbResp:
        status_code = 200

        def json(self):
            return {
                "choices": [{"message": {"content": "大模型正常输出"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
            }

    async def _fake_cb_post(self, url, **_kwargs):
        if "/chat/completions" in str(url):
            return _MockCbResp()
        raise RuntimeError(f"Unexpected post url: {url}")

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_cb_post)

    # Seed ¥8.50 today spend (85% -> SOFT_WARN): free degrades to built-in rules (0 credits), pro still gets LLM!
    day_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    rt.record_ai_budget_spend(day_iso, cost_cny=8.50, total_tokens=100_000)
    assert get_daily_budget_status(db)["state"] == "SOFT_WARN"

    r_free_warn = client.post("/api/v1/agents/diagnose", headers=free_h, json={"symbol": "600410.SH", "question": "预警测试"})
    assert r_free_warn.status_code == 200
    assert r_free_warn.json()["engine"] == "量化规则视图"
    assert rt.get_quota_usage(f"pgc:quota:llm:hour:{free_uid}")[0] == 0

    r_pro_warn = client.post("/api/v1/agents/diagnose", headers=pro_h, json={"symbol": "600410.SH", "question": "专业版通道"})
    assert r_pro_warn.status_code == 200
    assert r_pro_warn.json()["engine"] == "大模型"
    assert rt.get_quota_usage(f"pgc:quota:llm:hour:{pro_uid}")[0] == 1

    # Push spend to ¥10.20 (102% -> HARD_STOP): even pro degrades to built-in rules without burning credits
    rt.record_ai_budget_spend(day_iso, cost_cny=1.70, total_tokens=20_000)
    assert get_daily_budget_status(db)["state"] == "HARD_STOP"

    r_pro_stop = client.post("/api/v1/agents/diagnose", headers=pro_h, json={"symbol": "600410.SH", "question": "硬熔断"})
    assert r_pro_stop.status_code == 200
    assert r_pro_stop.json()["engine"] == "量化规则视图"
    assert rt.get_quota_usage(f"pgc:quota:llm:hour:{pro_uid}")[0] == 1  # unchanged!

    # Admin raises budget to ¥100 -> immediately restores NORMAL
    pol_up = client.put(
        "/api/v1/admin/ai-metering/policy",
        headers=admin_h,
        json={"daily_budget_cny": 100.0},
    )
    assert pol_up.status_code == 200
    assert pol_up.json()["budget_status"]["state"] == "NORMAL"
    r_free_restored = client.post("/api/v1/agents/diagnose", headers=free_h, json={"symbol": "600410.SH", "question": "恢复测试"})
    assert r_free_restored.status_code == 200
    assert r_free_restored.json()["engine"] == "大模型"

    # Dashboard reflects spend & audit log recorded policy update
    dash = client.get("/api/v1/admin/ai-usage", headers=admin_h, params={"days": 7}).json()
    assert dash["budget_status"]["daily_budget_cny"] == 100.0
    assert dash["total_credits_charged"] >= 2
    assert dash["total_est_cost_cny"] > 0
    aud = db.fetchone_dict("SELECT action FROM audit_logs WHERE action = 'ai_metering_policy_update' ORDER BY created_at DESC LIMIT 1")
    assert aud is not None
