"""ADR-003 M1 Tests: Secret Redaction, Audit Hooks on User Write Paths, Zero High-Freq GET Audits & Presence."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.audit.presence import (
    clear_user_presence,
    get_online_count,
    get_online_user_ids,
    record_user_activity,
)
from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.infra.redis_client import get_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def m1_audit_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "m1_audit.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_secret_redaction_masks_sensitive_keys_and_inline_tokens() -> None:
    payload = {
        "password": "my-secret-password",
        "password_hash": "$argon2id$xyz",
        "api_key": "sk-1234567890abcdef",
        "access_token": "eyJhbGciOiJIUzI1NiJ9.abc.def",
        "refresh_token": "ref-xyz",
        "cookie": "pgc_access_token=abc",
        "secret": "top-secret",
        "authorization": "Bearer super-secret-jwt",
        "nested": {"token": "tok-123", "note": "Bearer inline-secret-999 and sk-abcdef123456"},
        "token_version": 2,
        "token_type": "bearer",
        "has_api_key": True,
        "llm_configured": False,
    }
    redacted = redact_sensitive(payload)
    for k in (
        "password",
        "password_hash",
        "api_key",
        "access_token",
        "refresh_token",
        "cookie",
        "secret",
        "authorization",
    ):
        assert redacted[k] == REDACTED_VALUE
    assert redacted["nested"]["token"] == REDACTED_VALUE
    assert "inline-secret-999" not in redacted["nested"]["note"]
    assert "sk-abcdef123456" not in redacted["nested"]["note"]
    assert REDACTED_VALUE in redacted["nested"]["note"]
    assert redacted["token_version"] == 2
    assert redacted["token_type"] == "bearer"
    assert redacted["has_api_key"] is True
    assert redacted["llm_configured"] is False

    llm_stats = {
        "max_tokens": 2048,
        "prompt_tokens": 120,
        "completion_tokens": 80,
        "total_tokens": 200,
        "X-API-Key": "secret-header-key",
        "x-api-key": "another-secret",
    }
    redacted_stats = redact_sensitive(llm_stats)
    assert redacted_stats["max_tokens"] == 2048
    assert redacted_stats["prompt_tokens"] == 120
    assert redacted_stats["completion_tokens"] == 80
    assert redacted_stats["total_tokens"] == 200
    assert redacted_stats["X-API-Key"] == REDACTED_VALUE
    assert redacted_stats["x-api-key"] == REDACTED_VALUE


def test_user_write_audit_hooks_and_zero_market_get_audits(m1_audit_client) -> None:
    client, db = m1_audit_client
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_audit_user", "password": "secret123"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]

    # 1. High-frequency market & read GETs must produce ZERO audit_logs rows
    before_get_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM audit_logs") or 0)
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/market/search?q=600519").status_code == 200
    assert client.get("/api/v1/market/kline/600519.SH").status_code == 200
    assert client.get("/api/v1/market/index-history").status_code == 200
    assert client.get("/api/v1/auth/public-config").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.get("/api/v1/watchlist").status_code == 200
    assert client.get("/api/v1/monitor/rules").status_code == 200
    after_get_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM audit_logs") or 0)
    assert after_get_cnt == before_get_cnt

    # 2. Watchlist mutations
    assert client.post("/api/v1/watchlist", json={"symbol": "600519.SH", "group_name": "核心"}).status_code == 200
    assert client.delete("/api/v1/watchlist/600519.SH").status_code == 200

    # 3. Monitor rule mutations
    rule_res = client.post(
        "/api/v1/monitor/rules",
        json={"symbol": "600519.SH", "name": "茅台突破", "rule_type": "PRICE_ABOVE", "threshold": 1800.0},
    )
    assert rule_res.status_code == 200
    rule_id = rule_res.json()["rule_id"]
    assert client.patch(f"/api/v1/monitor/rules/{rule_id}", json={"enabled": False}).status_code == 200
    assert client.delete(f"/api/v1/monitor/rules/{rule_id}").status_code == 200

    # 4. Research pool mutations (reanalyze must emit 1 log for multiple items)
    assert client.post("/api/v1/research-pool/add", json={"symbols": ["600519.SH", "300750.SZ"]}).status_code == 200
    assert client.patch("/api/v1/research-pool/600519.SH/meta", json={"planned_pct": 25}).status_code == 200
    assert client.post("/api/v1/research-pool/audit").status_code == 200
    re_before = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM audit_logs WHERE actor_user_id = ? AND action = 'research_pool_update'",
            [uid],
        )
        or 0
    )
    assert client.post("/api/v1/research-pool/reanalyze").status_code == 200
    re_after = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM audit_logs WHERE actor_user_id = ? AND action = 'research_pool_update'",
            [uid],
        )
        or 0
    )
    assert re_after - re_before == 1
    pool_id = db.fetch_scalar("SELECT pool_id FROM user_research_pool WHERE user_id = ? LIMIT 1", [uid])
    assert client.delete(f"/api/v1/research-pool/{pool_id}").status_code == 200

    # 5. Intel clip mutations
    clip_res = client.post(
        "/api/v1/intel/clips/parse",
        json={
            "source_platform": "淘股吧",
            "author_name": "测试游资",
            "title": "复盘",
            "raw_text": "关注贵州茅台 600519.SH 趋势企稳",
        },
    )
    assert clip_res.status_code == 200
    clip_id = clip_res.json()["clip_id"]
    assert client.delete(f"/api/v1/intel/clips/{clip_id}").status_code == 200

    # 6. Risk book mutations
    rb = client.get("/api/v1/user/risk-book").json()
    rb["slots"][0] = {
        "slot_idx": 0,
        "symbol": "600519.SH",
        "name": "贵州茅台",
        "theme": "消费",
        "trig": 1500.0,
        "stop": 1400.0,
        "target": 1700.0,
        "planned_pct": 15.0,
        "note": "测试",
        "status": "WAITING",
    }
    assert client.put("/api/v1/user/risk-book", json=rb).status_code == 200
    assert (
        client.post(
            "/api/v1/user/slots/0/convert-log",
            json={"mode": "A_CORE_PULLBACK", "entry_price": 1500.0, "exit_price": 1600.0},
        ).status_code
        == 200
    )

    # 7. AI Agents mutations + 429 audit
    assert (
        client.post("/api/v1/agents/diagnose", json={"symbol": "600519.SH", "question": "趋势如何"}).status_code
        == 200
    )
    with client.stream(
        "POST",
        "/api/v1/agents/diagnose/stream",
        json={"symbol": "600519.SH", "question": "流式诊断"},
    ) as stream_res:
        assert stream_res.status_code == 200
        _ = stream_res.read()
    assert (
        client.post(
            "/api/v1/agents/sentinel-brief",
            json={"symbol": "600519.SH", "event_text": "放量异动"},
        ).status_code
        == 200
    )
    assert client.post("/api/v1/agents/daily-review").status_code == 200

    r429 = None
    for _ in range(35):
        r429 = client.post(
            "/api/v1/agents/sentinel-brief",
            json={"symbol": "600519.SH", "event_text": "配额耗尽测试"},
        )
        if r429.status_code == 429:
            break
    assert r429 is not None and r429.status_code == 429

    actions = {
        r["action"]
        for r in db.fetchall_dicts(
            "SELECT action FROM audit_logs WHERE actor_user_id = ? AND category = 'user_action'",
            [uid],
        )
    }
    expected_actions = {
        "watchlist_add",
        "watchlist_remove",
        "monitor_rule_create",
        "monitor_rule_toggle",
        "monitor_rule_delete",
        "research_pool_update",
        "clip_create",
        "clip_delete",
        "risk_book_save",
        "ai_diagnose",
        "ai_sentinel",
        "ai_daily_review",
        "ai_quota_exceeded",
    }
    assert expected_actions.issubset(actions)

    all_details = db.fetchall_dicts("SELECT detail_json, before_json, after_json FROM audit_logs")
    for row in all_details:
        for col in ("detail_json", "before_json", "after_json"):
            val = str(row.get(col) or "")
            assert "secret123" not in val


def test_presence_zset_and_throttled_last_active_writeback(m1_audit_client) -> None:
    client, db = m1_audit_client
    rt = get_redis_runtime()
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_presence_user", "password": "secret123"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]

    assert uid in get_online_user_ids(rt=rt)
    assert get_online_count(rt=rt) >= 1

    # Reset DB last_active_at to NULL and verify 5-min throttle blocks immediate second write
    db.execute("UPDATE users SET last_active_at = NULL WHERE user_id = ?", [uid])
    record_user_activity(db, uid, rt=rt, force=False)
    assert db.fetch_scalar("SELECT last_active_at FROM users WHERE user_id = ?", [uid]) is None

    # Clearing presence & throttle slot allows fresh write-back
    clear_user_presence(uid, rt=rt)
    assert uid not in get_online_user_ids(rt=rt)
    record_user_activity(db, uid, rt=rt, force=False)
    assert uid in get_online_user_ids(rt=rt)
    assert db.fetch_scalar("SELECT last_active_at FROM users WHERE user_id = ?", [uid]) is not None
