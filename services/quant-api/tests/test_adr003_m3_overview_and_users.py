"""M3 Tests (Features #20 & #21): Admin Overview, Users List/Detail & Soft-Control Cascades."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.auth.session_tokens import decode_access_token_claims
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.domains.admin.settings_store import set_registration_mode
from app.domains.audit.logger import write_audit_log, write_login_event
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_m3_env(tmp_path) -> tuple[TestClient, DuckDBClient, RedisRuntime, Settings]:
    db = DuckDBClient(tmp_path / "m3_users.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    client = TestClient(app)
    return client, db, rt, get_settings()


def _create_admin_headers(client: TestClient, db: DuckDBClient, username: str = "m3_admin") -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": "AdminPassword123!"},
    )
    assert reg.status_code == 200, reg.text
    uid = reg.json()["user"]["user_id"]
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    login = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "AdminPassword123!"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return uid, {"Authorization": f"Bearer {token}"}


def _expect_force_logout(ws) -> dict:
    for _ in range(12):
        frame = ws.receive_json()
        if frame.get("type") == "force_logout":
            return frame
    raise AssertionError("Expected force_logout frame on WebSocket")


def test_admin_overview_kpis_ai_fallback_and_plan_distribution(public_workspace, tmp_path) -> None:
    client, db, rt, _cfg = _make_m3_env(tmp_path)
    try:
        with client:
            _admin_uid, admin_h = _create_admin_headers(client, db)
            r1 = client.post("/api/v1/auth/register", json={"username": "u_pro", "password": "password123"})
            r2 = client.post("/api/v1/auth/register", json={"username": "u_dormant", "password": "password123"})
            assert r1.status_code == 200 and r2.status_code == 200
            u_pro = r1.json()["user"]["user_id"]
            u_dormant = r2.json()["user"]["user_id"]

            # Expired pro membership must count as free in plan_distribution
            past = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
            future = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=10)
            db.execute(
                "INSERT OR REPLACE INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at) VALUES (?, 'pro', 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)",
                [u_pro, past, future, past],
            )
            # Mark u_dormant inactive for 35 days and remove from Redis online set
            old_ts = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=35)
            db.execute("UPDATE users SET last_active_at = ?, last_login_at = ?, created_at = ? WHERE user_id = ?", [old_ts, old_ts, old_ts, u_dormant])
            rt.remove_presence(u_dormant)

            # Simulate AI audit logs (before M4 wires ai_usage_events)
            write_audit_log(db, category="user_action", action="ai_diagnose", actor_user_id=u_pro, actor_username="u_pro", outcome="SUCCESS")
            write_audit_log(db, category="user_action", action="ai_quota_exceeded", actor_user_id=u_pro, actor_username="u_pro", outcome="RATE_LIMITED")

            ov = client.get("/api/v1/admin/overview?days=7", headers=admin_h)
            assert ov.status_code == 200, ov.text
            data = ov.json()
            assert data["total_users"] >= 3
            assert data["online_count"] >= 2
            assert data["dau"] >= 2
            assert data["dormant_14d"] >= 1
            assert data["dormant_30d"] >= 1
            assert data["plan_distribution"]["pro"] == 1
            assert data["plan_distribution"]["free"] >= 2
            assert data["today_ai_calls"] >= 2
            assert data["today_ai_429"] >= 1
            assert len(data["daily_activity"]) == 7
            assert "oltp_backend" in data["system_health"]
    finally:
        db.close()


def test_admin_users_list_create_when_closed_and_detail(public_workspace, tmp_path) -> None:
    client, db, rt, _cfg = _make_m3_env(tmp_path)
    try:
        with client:
            _admin_uid, admin_h = _create_admin_headers(client, db)
            member = client.post("/api/v1/auth/register", json={"username": "tester_metrics", "password": "MemberRole1091"})
            assert member.status_code == 200
            member_headers = {"Authorization": "Bearer " + member.json()["access_token"]}
            assert client.get("/api/v1/admin/research-cycles", headers=member_headers).status_code == 403
            set_registration_mode(db, "closed", updated_by="test")

            # Manual creation succeeds even in closed mode
            create_r = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={
                    "username": "manual_vip",
                    "password": "InitPassword99",
                    "display_name": "手动开户VIP",
                    "role": "trader",
                    "email": "vip@example.com",
                    "phone": "13800138000",
                    "plan_code": "vip",
                    "duration_days": 15,
                    "must_change_password": True,
                    "admin_note": "内测重点客户",
                },
            )
            assert create_r.status_code == 200, create_r.text
            created = create_r.json()
            uid = created["user_id"]
            assert created["plan_code"] == "vip"
            assert created["must_change_password"] is True
            assert "password_hash" not in created

            # Duplicate username -> 409
            dup = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={"username": "manual_vip", "password": "InitPassword99"},
            )
            assert dup.status_code == 409

            url = "/api/v1/admin/research-cycles"
            client.cookies.clear()
            assert client.get(url).status_code == 401
            assert client.get(url + "?weeks=14", headers=admin_h).status_code == 422
            path = f"/api/v1/admin/users/{uid}"
            assert client.patch(path, headers=admin_h, json={"is_test": True}).json()["is_test"]
            measurements = client.get(url, headers=admin_h)
            assert measurements.status_code == 200
            assert "no-store" in measurements.headers["cache-control"]
            assert measurements.json()["test_accounts"] == 1
            assert client.get(path, headers=admin_h).json()["is_test"]
            assert not client.patch(path, headers=admin_h, json={"is_test": False}).json()["is_test"]

            # Filter by q, plan_code, status
            lst = client.get("/api/v1/admin/users?q=vip@example&plan_code=vip&status=active", headers=admin_h)
            assert lst.status_code == 200, lst.text
            assert lst.json()["total"] == 1
            assert lst.json()["items"][0]["user_id"] == uid

            # Expired VIP user resolves to free in filter
            past = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
            db.execute("UPDATE user_memberships SET expires_at = ? WHERE user_id = ?", [past, uid])
            lst_free = client.get("/api/v1/admin/users?q=manual_vip&plan_code=free", headers=admin_h)
            assert lst_free.status_code == 200
            assert lst_free.json()["total"] == 1

            # Detail view + 404 check (including RATE_LIMITED login_event with user_id=None)
            write_login_event(db, username="manual_vip", outcome="FAILED", failure_reason="RATE_LIMITED")
            detail = client.get(f"/api/v1/admin/users/{uid}", headers=admin_h)
            assert detail.status_code == 200, detail.text
            d = detail.json()
            for key in ("user", "sessions", "login_events", "membership", "quota_overrides", "recent_audit_logs"):
                assert key in d
            assert any(ev.get("failure_reason") == "RATE_LIMITED" for ev in d["login_events"])
            assert client.get(f"/api/v1/admin/users/{uuid.uuid4()}", headers=admin_h).status_code == 404

            # Audit log for user_create never leaks password
            logs = client.get(f"/api/v1/admin/logs?target_user_id={uid}", headers=admin_h).json()["items"]
            assert any(it["action"] == "user_create" and it["before_json"] and it["after_json"] for it in logs)
            assert "InitPassword99" not in json.dumps(logs, ensure_ascii=False)
    finally:
        db.close()


def test_admin_user_soft_controls_and_revocation_cascades(public_workspace, tmp_path) -> None:
    client, db, rt, _cfg = _make_m3_env(tmp_path)
    try:
        with client:
            admin_uid, admin_h = _create_admin_headers(client, db)

            # Self-disable and self-demote guards
            assert (
                client.post(
                    f"/api/v1/admin/users/{admin_uid}/status",
                    headers=admin_h,
                    json={"status": "disabled", "reason": "self"},
                ).status_code
                == 400
            )
            assert (
                client.patch(
                    f"/api/v1/admin/users/{admin_uid}",
                    headers=admin_h,
                    json={"role": "trader"},
                ).status_code
                == 400
            )

            # Register trader with two isolated client sessions
            c1 = TestClient(client.app)
            c2 = TestClient(client.app)
            reg = c1.post(
                "/api/v1/auth/register",
                json={"username": "ctl_trader", "password": "Password123"},
                headers={"User-Agent": "Mozilla/5.0 (Macintosh) Chrome/120.0"},
            )
            assert reg.status_code == 200
            uid = reg.json()["user"]["user_id"]
            tok1 = reg.json()["access_token"]

            login2 = c2.post(
                "/api/v1/auth/login",
                json={"username": "ctl_trader", "password": "Password123"},
                headers={"User-Agent": "Mozilla/5.0 (iPhone) Safari/604.1"},
            )
            assert login2.status_code == 200
            tok2 = login2.json()["access_token"]

            detail = client.get(f"/api/v1/admin/users/{uid}", headers=admin_h).json()
            assert len(detail["sessions"]) == 2
            claims1 = decode_access_token_claims(tok1, _cfg)
            assert claims1 is not None
            sid1 = claims1[2]

            # Single-session kick kills sid1 WS & HTTP while tok2 stays alive
            with c1.websocket_connect("/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok1}"}) as ws1, c2.websocket_connect(
                "/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok2}"}
            ) as ws2:
                assert ws1.receive_json()["type"] == "session_status"
                assert ws2.receive_json()["type"] == "session_status"

                kick_r = client.delete(f"/api/v1/admin/users/{uid}/sessions/{sid1}", headers=admin_h)
                assert kick_r.status_code == 200, kick_r.text
                assert _expect_force_logout(ws1)["type"] == "force_logout"

                ws2.send_json({"type": "ping"})
                assert ws2.receive_json()["type"] in ("pong", "vwap_tick", "heartbeat")

            assert rt.is_session_revoked(sid1)
            assert c1.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
            assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 200

            # Unknown session -> 404
            assert (
                client.delete(f"/api/v1/admin/users/{uid}/sessions/{uuid.uuid4()}", headers=admin_h).status_code
                == 404
            )

            # Disable kills remaining session + presence + WS
            with c2.websocket_connect("/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok2}"}) as ws:
                assert ws.receive_json()["type"] == "session_status"
                dis = client.post(
                    f"/api/v1/admin/users/{uid}/status",
                    headers=admin_h,
                    json={"status": "disabled", "reason": "风控封禁"},
                )
                assert dis.status_code == 200
                assert _expect_force_logout(ws)["type"] == "force_logout"

            assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
            assert uid not in rt.list_online_user_ids(within_seconds=300)

            # Re-enable does NOT resurrect tok2, fresh login works
            en = client.post(
                f"/api/v1/admin/users/{uid}/status",
                headers=admin_h,
                json={"status": "active", "reason": "解封"},
            )
            assert en.status_code == 200
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401

            fresh = client.post("/api/v1/auth/login", json={"username": "ctl_trader", "password": "Password123"})
            assert fresh.status_code == 200
            tok3 = fresh.json()["access_token"]

            # Force logout with EMPTY body works and invalidates tok3
            fl = client.post(f"/api/v1/admin/users/{uid}/force-logout", headers=admin_h)
            assert fl.status_code == 200, fl.text
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 401

            # Reset password (explicit & auto-generated) sets must_change_password & never leaks
            fresh2 = client.post("/api/v1/auth/login", json={"username": "ctl_trader", "password": "Password123"})
            tok4 = fresh2.json()["access_token"]
            secret_temp = "TmpResetPwd!9988"
            rst = client.post(
                f"/api/v1/admin/users/{uid}/reset-password",
                headers=admin_h,
                json={"new_password": secret_temp},
            )
            assert rst.status_code == 200
            assert rst.json()["must_change_password"] is True
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok4}"}).status_code == 401

            # Short password rejected
            assert (
                client.post(
                    f"/api/v1/admin/users/{uid}/reset-password",
                    headers=admin_h,
                    json={"new_password": "123"},
                ).status_code
                == 400
            )

            # Empty body auto-generates password
            rst_auto = client.post(f"/api/v1/admin/users/{uid}/reset-password", headers=admin_h)
            assert rst_auto.status_code == 200
            gen_pwd = rst_auto.json()["generated_password"]
            assert gen_pwd and len(gen_pwd) >= 6

            logs_txt = client.get(f"/api/v1/admin/logs?target_user_id={uid}", headers=admin_h).text
            assert secret_temp not in logs_txt
            assert gen_pwd not in logs_txt
    finally:
        db.close()
