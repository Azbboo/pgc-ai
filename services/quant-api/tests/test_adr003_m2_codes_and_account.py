"""M2 Tests (Features #18 & #19): Atomic Code Redemption & /api/v1/account/* Self-Service."""

from __future__ import annotations

import asyncio
import hashlib
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.auth.session_tokens import decode_access_token_claims, resolve_user_plan_code
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.membership.entitlement import invalidate_user_membership_caches
from app.infra.redis_client import CONTROL_EVENTS_CHANNEL, RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_m2_env(tmp_path) -> tuple[TestClient, DuckDBClient, RedisRuntime]:
    db = DuckDBClient(tmp_path / "m2_account.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    client = TestClient(app)
    return client, db, rt


def _insert_code(
    db: DuckDBClient,
    raw_code: str,
    *,
    code_type: str = "MEMBERSHIP",
    plan_code: str = "pro",
    duration_days: int = 30,
    max_uses: int = 1,
    status: str = "ACTIVE",
    expires_at: datetime | None = None,
) -> str:
    code_id = f"code-{uuid.uuid4().hex[:10]}"
    norm = raw_code.strip().upper()
    code_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO redemption_codes (
            code_id, code_hash, code_prefix, code_display, code_type, batch_no,
            plan_code, duration_days, max_uses, used_count, status, expires_at,
            created_by, note, created_at
        )
        VALUES (?, ?, ?, ?, ?, 'BATCH-TEST', ?, ?, ?, 0, ?, ?, 'admin', 'm2 test', ?)
        """,
        [
            code_id,
            code_hash,
            norm[:8],
            f"{norm[:4]}****{norm[-4:]}",
            code_type,
            plan_code,
            duration_days,
            max_uses,
            status,
            expires_at,
            now,
        ],
    )
    return code_id


def test_concurrent_code_redemption_race_and_validation_guards(public_workspace, tmp_path) -> None:
    client, db, _rt = _make_m2_env(tmp_path)
    try:
        with client:
            raw_race = f"PRO-RACE-{uuid.uuid4().hex[:8].upper()}"
            _insert_code(db, raw_race, plan_code="pro", duration_days=30, max_uses=1)

            n_threads = 8
            barrier = threading.Barrier(n_threads)
            headers_list: list[dict[str, str]] = []
            for i in range(n_threads):
                reg = client.post(
                    "/api/v1/auth/register",
                    json={"username": f"racer_{i}", "password": "password123"},
                )
                assert reg.status_code == 200
                headers_list.append({"Authorization": f"Bearer {reg.json()['access_token']}"})

            def _redeem(idx: int) -> int:
                barrier.wait(timeout=5.0)
                return client.post(
                    "/api/v1/account/redeem",
                    headers=headers_list[idx],
                    json={"code": f"  {raw_race.lower()}  "},
                ).status_code

            with ThreadPoolExecutor(max_workers=n_threads) as pool:
                statuses = list(pool.map(_redeem, range(n_threads)))

            assert statuses.count(200) == 1
            assert statuses.count(409) == n_threads - 1

            # Ledger & audit check (plaintext code never leaked into audit_logs)
            ledger_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM membership_ledger WHERE source = 'CODE_REDEEM'") or 0)
            assert ledger_cnt == 1
            audit_rows = db.fetchall_dicts("SELECT detail_json FROM audit_logs WHERE action = 'code_redeem'")
            assert len(audit_rows) == 1
            assert raw_race not in str(audit_rows[0]["detail_json"])

            # Error codes: unknown -> 404, INVITE -> 400, VOID -> 400, EXPIRED -> 400, blank -> 400
            now = datetime.now(UTC).replace(tzinfo=None)
            _insert_code(db, "INV-ONLY-1111", code_type="INVITE", plan_code="")
            _insert_code(db, "PRO-VOID-2222", status="VOID")
            _insert_code(db, "PRO-EXP-3333", expires_at=now - timedelta(hours=1))

            h0 = headers_list[0]
            assert client.post("/api/v1/account/redeem", headers=h0, json={"code": "   "}).status_code == 400
            assert client.post("/api/v1/account/redeem", headers=h0, json={"code": "NOPE-9999"}).status_code == 404
            assert client.post("/api/v1/account/redeem", headers=h0, json={"code": "INV-ONLY-1111"}).status_code == 400
            assert client.post("/api/v1/account/redeem", headers=h0, json={"code": "PRO-VOID-2222"}).status_code == 400
            assert client.post("/api/v1/account/redeem", headers=h0, json={"code": "PRO-EXP-3333"}).status_code == 400
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_redeem_extend_upgrade_and_lower_tier_guard(public_workspace, tmp_path) -> None:
    client, db, _rt = _make_m2_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "tier_user", "password": "password123"})
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            _insert_code(db, "PRO-EXT-1", plan_code="pro", duration_days=30)
            _insert_code(db, "PRO-EXT-2", plan_code="pro", duration_days=30)
            _insert_code(db, "VIP-UPG-3", plan_code="vip", duration_days=30)
            pro_low_id = _insert_code(db, "PRO-LOW-4", plan_code="pro", duration_days=30)

            r1 = client.post("/api/v1/account/redeem", headers=hdr, json={"code": "PRO-EXT-1"})
            assert r1.status_code == 200 and r1.json()["action"] == "REDEEM"
            exp1 = datetime.fromisoformat(r1.json()["expires_at"])

            r2 = client.post("/api/v1/account/redeem", headers=hdr, json={"code": "PRO-EXT-2"})
            assert r2.status_code == 200 and r2.json()["action"] == "EXTEND"
            exp2 = datetime.fromisoformat(r2.json()["expires_at"])
            assert (exp2 - exp1).days >= 29

            r3 = client.post("/api/v1/account/redeem", headers=hdr, json={"code": "VIP-UPG-3"})
            assert r3.status_code == 200 and r3.json()["action"] == "UPGRADE"
            assert client.get("/api/v1/account/membership", headers=hdr).json()["plan_code"] == "vip"

            # Active VIP redeeming PRO code returns 409, keeps VIP, and refunds code usage to 0
            r4 = client.post("/api/v1/account/redeem", headers=hdr, json={"code": "PRO-LOW-4"})
            assert r4.status_code == 409
            assert client.get("/api/v1/account/membership", headers=hdr).json()["plan_code"] == "vip"
            row_low = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [pro_low_id])
            assert row_low is not None and row_low["used_count"] == 0 and row_low["status"] == "ACTIVE"

            # A renewal shifts the recovery date without discarding any of the unused term.
            summary = client.get("/api/v1/account/membership", headers=hdr).json()
            starts = datetime.fromisoformat(summary["scheduled_plans"][0]["starts_at"])
            ends = datetime.fromisoformat(summary["scheduled_plans"][0]["expires_at"])
            assert starts == datetime.fromisoformat(r3.json()["expires_at"])
            assert ends - starts == exp2 - datetime.fromisoformat(summary["starts_at"])
            _insert_code(db, "VIP-RENEW-7", plan_code="vip", duration_days=7)
            renewal = client.post("/api/v1/account/redeem", headers=hdr, json={"code": "VIP-RENEW-7"})
            assert renewal.status_code == 200
            after = client.get("/api/v1/account/membership", headers=hdr).json()
            restored = after["scheduled_plans"][0]
            assert restored["plan_code"] == "pro"
            assert datetime.fromisoformat(restored["expires_at"]) == ends + timedelta(days=7)
            uid = reg.json()["user"]["user_id"]
            backdated = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=4)
            db.execute("UPDATE user_memberships SET expires_at = ? WHERE user_id = ?", [backdated, uid])
            invalidate_user_membership_caches(uid)
            assert resolve_user_plan_code(db, uid) == "pro"
            resumed = client.get("/api/v1/account/membership", headers=hdr).json()
            assert resumed["plan_code"] == "pro" and resumed["source"] == "RESUMED"
            assert datetime.fromisoformat(resumed["expires_at"]) == backdated + (ends - starts)
            assert resumed["scheduled_plans"] == []
            assert client.get("/api/v1/auth/me", headers=hdr).json()["user"]["plan_code"] == "pro"

            # Permanent membership (expires_at IS NULL) rejects same-tier redeem with 409 & refunds code, allows upgrade
            reg_perm = client.post("/api/v1/auth/register", json={"username": "perm_user", "password": "password123"})
            perm_uid = reg_perm.json()["user"]["user_id"]
            perm_hdr = {"Authorization": f"Bearer {reg_perm.json()['access_token']}"}
            now = datetime.now(UTC).replace(tzinfo=None)
            db.execute(
                """
                INSERT OR REPLACE INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at)
                VALUES (?, 'pro', 'ACTIVE', ?, NULL, 'ADMIN_GRANT', ?)
                """,
                [perm_uid, now, now],
            )
            pro_same_id = _insert_code(db, "PRO-SAME-5", plan_code="pro", duration_days=30)
            _insert_code(db, "VIP-PERM-6", plan_code="vip", duration_days=30)
            r_same = client.post("/api/v1/account/redeem", headers=perm_hdr, json={"code": "PRO-SAME-5"})
            assert r_same.status_code == 409
            mem_perm = db.fetchone_dict("SELECT plan_code, expires_at FROM user_memberships WHERE user_id = ?", [perm_uid])
            assert mem_perm is not None and mem_perm["plan_code"] == "pro" and mem_perm["expires_at"] is None
            same_row = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [pro_same_id])
            assert same_row is not None and same_row["used_count"] == 0 and same_row["status"] == "ACTIVE"
            r_upg = client.post("/api/v1/account/redeem", headers=perm_hdr, json={"code": "VIP-PERM-6"})
            assert r_upg.status_code == 200 and r_upg.json()["action"] == "UPGRADE"
            permanent = client.get("/api/v1/account/membership", headers=perm_hdr).json()
            assert permanent["scheduled_plans"][0]["expires_at"] is None
            db.execute("UPDATE user_memberships SET expires_at = ? WHERE user_id = ?", [backdated, perm_uid])
            assert resolve_user_plan_code(db, perm_uid) == "pro"
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_account_profile_password_sessions_and_membership_summary(public_workspace, tmp_path) -> None:
    client, db, rt = _make_m2_env(tmp_path)
    try:
        with client:
            assert client.get("/api/v1/account/profile").status_code == 401

            # Device A registers, refreshes (rotates refresh token preserving session_id)
            reg_a = client.post(
                "/api/v1/auth/register",
                headers={"User-Agent": "Mozilla/5.0 (Macintosh) Chrome/120.0"},
                json={"username": "acct_user", "password": "password123"},
            )
            assert reg_a.status_code == 200
            tok_a = reg_a.json()["access_token"]
            uid = reg_a.json()["user"]["user_id"]
            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            assert client.post("/api/v1/auth/refresh").status_code == 200

            # Device B logs in on separate client
            c_b = TestClient(create_app())
            login_b = c_b.post(
                "/api/v1/auth/login",
                headers={"User-Agent": "Mozilla/5.0 (Windows) Firefox/130.0"},
                json={"username": "acct_user", "password": "password123"},
            )
            assert login_b.status_code == 200
            tok_b = login_b.json()["access_token"]
            hdr_b = {"Authorization": f"Bearer {tok_b}"}
            claims_b = decode_access_token_claims(tok_b)
            assert claims_b is not None
            sid_b = claims_b[2]

            # Profile GET & PATCH (ignores role/status escalation)
            prof = client.get("/api/v1/account/profile", headers=hdr_a).json()
            assert prof["username"] == "acct_user"
            patched = client.patch(
                "/api/v1/account/profile",
                headers=hdr_a,
                json={"display_name": "新交易员", "email": "trader@pgc.test", "phone": "13900001111", "role": "admin", "status": "disabled"},
            )
            assert patched.status_code == 200
            assert patched.json()["display_name"] == "新交易员"
            assert patched.json()["role"] == "trader"
            assert patched.json()["status"] == "active"

            # Sessions list: deduplicated per session_id with exact 1 is_current=True
            sess_res = client.get("/api/v1/account/sessions", headers=hdr_a).json()
            sessions = sess_res["items"]
            assert len(sessions) == 2
            assert [s["is_current"] for s in sessions].count(True) == 1

            # Cross-user & missing kick return 404
            other_reg = client.post("/api/v1/auth/register", json={"username": "other_u", "password": "password123"})
            other_hdr = {"Authorization": f"Bearer {other_reg.json()['access_token']}"}
            assert client.delete(f"/api/v1/account/sessions/{sid_b}", headers=other_hdr).status_code == 404
            assert client.delete(f"/api/v1/account/sessions/{uuid.uuid4()}", headers=hdr_a).status_code == 404

            # Kick Device B -> publishes force_logout, revokes B's token, keeps A alive
            events: list[dict] = []

            async def _kick_and_listen() -> None:
                async def _sub() -> None:
                    async for ev in rt.subscribe_events(channel=CONTROL_EVENTS_CHANNEL):
                        events.append(ev)
                        break

                task = asyncio.create_task(_sub())
                await asyncio.sleep(0.02)
                k = client.delete(f"/api/v1/account/sessions/{sid_b}", headers=hdr_a)
                assert k.status_code == 200
                await asyncio.wait_for(task, timeout=2.0)

            asyncio.run(_kick_and_listen())
            assert events and events[0]["type"] == "force_logout" and events[0]["session_id"] == sid_b
            assert c_b.get("/api/v1/auth/me", headers=hdr_b).status_code == 401
            assert client.get("/api/v1/auth/me", headers=hdr_a).status_code == 200

            # Simulate must_change_password=True, then change password -> rotates both cookies and invalidates the old bearer.
            db.execute("UPDATE users SET must_change_password = TRUE WHERE user_id = ?", [uid])
            rt.invalidate_auth_cache(uid)
            assert client.post(
                "/api/v1/account/password",
                headers=hdr_a,
                json={"old_password": "wrong_pwd", "new_password": "NewPassword!9"},
            ).status_code == 400
            assert client.post(
                "/api/v1/account/password",
                headers=hdr_a,
                json={"old_password": "password123", "new_password": "123"},
            ).status_code in (400, 422)
            chg = client.post(
                "/api/v1/account/password",
                headers=hdr_a,
                json={"old_password": "password123", "new_password": "NewPassword!9"},
            )
            assert chg.status_code == 200
            assert chg.json()["must_change_password"] is False
            assert client.get("/api/v1/auth/me", headers=hdr_a).status_code == 401
            assert "pgc_access_token" in chg.cookies and "pgc_refresh_token" in chg.cookies
            assert chg.json()["access_token"] == chg.cookies["pgc_access_token"]
            me_after = client.get("/api/v1/auth/me")
            assert me_after.status_code == 200
            assert me_after.json()["user"]["must_change_password"] is False

            # Membership summary returns finite usage + quotas
            assert client.post("/api/v1/auth/refresh").status_code == 200
            m_sum = client.get("/api/v1/account/membership")
            assert m_sum.status_code == 200
            assert m_sum.json()["plan_code"] == "free"
            assert m_sum.json()["usage"]["ai_calls_hour_used"] == 0
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
