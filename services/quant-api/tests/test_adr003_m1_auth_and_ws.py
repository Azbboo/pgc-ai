"""ADR-003 M1 Tests: Auth/Session Hardening, Registration Modes, Brute-Force Limiter & WS force_logout."""

from __future__ import annotations

import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    decode_access_token_claims,
    invalidate_user_auth_cache,
)
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.admin.settings_store import set_registration_mode
from app.infra.redis_client import get_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def m1_client(tmp_path, public_workspace):
    db = DuckDBClient(tmp_path / "m1_auth.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db, app
    reset_db_singleton(None)


def _insert_invite_code(db: DuckDBClient, raw_code: str, *, max_uses: int = 1, expired: bool = False) -> str:
    norm_code = raw_code.strip().upper()
    code_id = f"code-{hashlib.sha256(norm_code.encode()).hexdigest()[:12]}"
    code_hash = hashlib.sha256(norm_code.encode("utf-8")).hexdigest()
    now = datetime.now(UTC).replace(tzinfo=None)
    exp = (now - timedelta(hours=1)) if expired else (now + timedelta(days=7))
    db.execute(
        """
        INSERT INTO redemption_codes (
            code_id, code_hash, code_prefix, code_display, code_type,
            batch_no, max_uses, used_count, status, expires_at, created_at
        )
        VALUES (?, ?, ?, ?, 'INVITE', 'BATCH-TEST', ?, 0, 'ACTIVE', ?, ?)
        """,
        [code_id, code_hash, norm_code[:4], norm_code, max_uses, exp, now],
    )
    return code_id


def test_jwt_default_60m_and_ver_sid_claims(m1_client) -> None:
    client, _db, _app = m1_client
    cfg = Settings()
    assert cfg.jwt_expire_minutes == 60

    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_jwt_user", "password": "secret123", "display_name": "JWT用户"},
    )
    assert reg.status_code == 200
    body = reg.json()
    token = body["access_token"]
    claims = decode_access_token_claims(token)
    assert claims is not None
    user, ver, sid = claims
    assert user.user_id == body["user"]["user_id"]
    assert ver == 1
    assert len(sid) >= 16
    assert body["user"]["role"] == "trader"
    assert body["user"]["status"] == "active"
    assert body["user"]["must_change_password"] is False
    assert body["user"]["plan_code"] == "free"


def test_registration_modes_open_invite_only_closed_and_concurrency(m1_client) -> None:
    client, db, app = m1_client

    # 1. Explicit public mode
    pub = client.get("/api/v1/auth/public-config")
    assert pub.status_code == 200
    flags = {"allow_guest_workspace": True, "us_market_enabled": False}
    assert pub.json() == {"registration_mode": "open", "invite_required": False, **flags}

    # 2. Closed mode blocks registration (403)
    set_registration_mode(db, "closed", updated_by="admin-test")
    pub_closed = client.get("/api/v1/auth/public-config")
    assert pub_closed.json() == {"registration_mode": "closed", "invite_required": False, **flags}
    res_closed = client.post("/api/v1/auth/register", json={"username": "m1_closed_u", "password": "secret123"})
    assert res_closed.status_code == 403

    # 3. Invite-only mode validates invite code & rejects expired/invalid/missing
    set_registration_mode(db, "invite_only", updated_by="admin-test")
    pub_inv = client.get("/api/v1/auth/public-config")
    assert pub_inv.json() == {"registration_mode": "invite_only", "invite_required": True, **flags}

    no_inv = client.post("/api/v1/auth/register", json={"username": "m1_inv_no", "password": "secret123"})
    assert no_inv.status_code == 400
    _insert_invite_code(db, "INV-EXPIRED-1", expired=True)
    exp_inv = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_inv_exp", "password": "secret123", "invite_code": "INV-EXPIRED-1"},
    )
    assert exp_inv.status_code == 400

    # 4. Concurrent registration racing for 1 single-use INVITE code -> exactly 1 succeeds!
    _insert_invite_code(db, "INV-RACE-ONCE", max_uses=1, expired=False)
    barrier = threading.Barrier(6)

    def _try_register(idx: int) -> int:
        barrier.wait(timeout=5.0)
        with TestClient(app) as c:
            r = c.post(
                "/api/v1/auth/register",
                json={
                    "username": f"m1_race_u{idx}",
                    "password": "secret123",
                    "invite_code": "INV-RACE-ONCE",
                },
            )
            return r.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(_try_register, range(6)))
    assert statuses.count(200) == 1
    assert statuses.count(400) == 5

    # Verify winning user received free default membership
    winner = db.fetchone_dict("SELECT user_id FROM users WHERE username LIKE 'm1_race_u%'")
    assert winner is not None
    mem = db.fetchone_dict("SELECT plan_code, status FROM user_memberships WHERE user_id = ?", [winner["user_id"]])
    assert mem == {"plan_code": "free", "status": "ACTIVE"}


def test_login_rate_limit_events_refresh_and_instant_http_revocation(m1_client) -> None:
    client, db, _app = m1_client

    reg = client.post("/api/v1/auth/register", json={"username": "m1_login_user", "password": "goodpass123"})
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]

    # 1. Wrong password 5 times -> 401, 6th -> 429 + Retry-After
    for _ in range(5):
        bad = client.post(
            "/api/v1/auth/login",
            json={"username": "m1_login_user", "password": "wrongpass"},
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0"},
        )
        assert bad.status_code == 401

    rl = client.post("/api/v1/auth/login", json={"username": "m1_login_user", "password": "goodpass123"})
    assert rl.status_code == 429
    assert int(rl.headers["Retry-After"]) >= 1

    unknown = client.post("/api/v1/auth/login", json={"username": "no_such_user_xyz", "password": "bad"})
    assert unknown.status_code == 401

    rt = get_redis_runtime()
    rt.clear_local_state()

    ok = client.post(
        "/api/v1/auth/login",
        json={"username": "m1_login_user", "password": "goodpass123"},
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0"},
    )
    assert ok.status_code == 200
    access_tok = ok.json()["access_token"]
    _, _, sid_1 = decode_access_token_claims(access_tok) or (None, 0, "")
    assert sid_1

    rt_row = db.fetchone_dict(
        "SELECT session_id, device_label FROM refresh_tokens WHERE user_id = ? AND session_id = ? AND revoked_at IS NULL",
        [uid, sid_1],
    )
    assert rt_row is not None
    assert rt_row["session_id"] == sid_1
    assert "macOS" in str(rt_row["device_label"])

    # Refresh preserves session_id and marks old token ROTATED
    ref = client.post("/api/v1/auth/refresh")
    assert ref.status_code == 200
    new_tok = ref.json()["access_token"]
    _, _, sid_2 = decode_access_token_claims(new_tok) or (None, 0, "")
    assert sid_2 == sid_1
    rotated_row = db.fetchone_dict(
        "SELECT revoke_reason FROM refresh_tokens WHERE user_id = ? AND revoke_reason = 'ROTATED'",
        [uid],
    )
    assert rotated_row is not None

    # /auth/me works via Bearer and returns ADR-003 fields
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_tok}"})
    assert me.status_code == 200
    assert me.json()["user"]["plan_code"] == "free"
    assert me.json()["user"]["must_change_password"] is False

    # Bumping token_version invalidates active JWT immediately -> 401
    db.execute("UPDATE users SET token_version = token_version + 1 WHERE user_id = ?", [uid])
    invalidate_user_auth_cache(uid, rt)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 401

    # Re-login, then disable account -> login returns 403 and existing token returns 401
    ok2 = client.post("/api/v1/auth/login", json={"username": "m1_login_user", "password": "goodpass123"})
    assert ok2.status_code == 200
    tok2 = ok2.json()["access_token"]
    db.execute("UPDATE users SET status = 'disabled' WHERE user_id = ?", [uid])
    invalidate_user_auth_cache(uid, rt)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh").status_code == 401
    dis_login = client.post("/api/v1/auth/login", json={"username": "m1_login_user", "password": "goodpass123"})
    assert dis_login.status_code == 403

    reasons = {
        (r["outcome"], r["failure_reason"])
        for r in db.fetchall_dicts("SELECT outcome, failure_reason FROM login_events")
    }
    assert ("SUCCESS", None) in reasons
    assert ("FAILED", "BAD_PASSWORD") in reasons
    assert ("FAILED", "RATE_LIMITED") in reasons
    assert ("FAILED", "USER_NOT_FOUND") in reasons
    assert ("FAILED", "ACCOUNT_DISABLED") in reasons


def test_logout_revokes_sid_and_ws_force_logout(m1_client) -> None:
    client, db, _app = m1_client
    rt = get_redis_runtime()
    reg = client.post("/api/v1/auth/register", json={"username": "m1_ws_user", "password": "secret123"})
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["user_id"]
    _, _, sid = decode_access_token_claims(tok) or (None, 0, "")
    assert sid

    # 1. Active WS disconnects immediately on matching force_logout
    with client.websocket_connect("/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok}"}) as ws:
        first = ws.receive_json()
        assert first["type"] == "session_status"
        # Non-matching session_id should NOT close this connection
        rt.publish_force_logout(uid, session_id="other-session-id", reason="other")
        # Matching session_id triggers immediate force_logout + close(4001)
        rt.publish_force_logout(uid, session_id=sid, reason="管理员强制下线")
        msg = ws.receive_json()
        assert msg == {"type": "force_logout", "reason": "管理员强制下线"}

    # 2. Logout blacklists sid and clears cookies; Bearer & WS handshake with old token both fail
    out = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok}"})
    assert out.status_code == 200
    assert client.cookies.get(ACCESS_COOKIE_NAME) is None
    assert client.cookies.get(REFRESH_COOKIE_NAME) is None
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401

    with client.websocket_connect("/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok}"}) as ws_revoked:
        frame = ws_revoked.receive_json()
        assert frame["type"] == "force_logout"

    ref_row = db.fetchone_dict(
        "SELECT revoke_reason FROM refresh_tokens WHERE user_id = ? AND session_id = ?",
        [uid, sid],
    )
    assert ref_row is not None and ref_row["revoke_reason"] == "LOGOUT"


def test_disabled_account_wrong_password_returns_403_without_oracle(m1_client) -> None:
    client, db, _app = m1_client
    reg = client.post("/api/v1/auth/register", json={"username": "m1_disabled_u", "password": "rightpass123"})
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]
    db.execute("UPDATE users SET status = 'disabled' WHERE user_id = ?", [uid])

    wrong = client.post("/api/v1/auth/login", json={"username": "m1_disabled_u", "password": "wrongpass999"})
    assert wrong.status_code == 403
    ev = db.fetchone_dict(
        "SELECT outcome, failure_reason FROM login_events WHERE user_id = ? ORDER BY created_at DESC LIMIT 1",
        [uid],
    )
    assert ev == {"outcome": "FAILED", "failure_reason": "ACCOUNT_DISABLED"}
    audit = db.fetchone_dict(
        "SELECT outcome, detail_json FROM audit_logs WHERE actor_user_id = ? AND action = 'login_failed' ORDER BY created_at DESC LIMIT 1",
        [uid],
    )
    assert audit is not None and audit["outcome"] == "DENIED"
    assert "ACCOUNT_DISABLED" in str(audit["detail_json"])


def test_concurrent_refresh_rotation_allows_exactly_one_winner(m1_client) -> None:
    client, _db, app = m1_client
    reg = client.post("/api/v1/auth/register", json={"username": "m1_ref_race_u", "password": "secret123"})
    assert reg.status_code == 200
    refresh_tok = client.cookies.get(REFRESH_COOKIE_NAME)
    assert refresh_tok

    barrier = threading.Barrier(4)
    clients = [TestClient(app) for _ in range(4)]
    for c in clients:
        c.cookies.set(REFRESH_COOKIE_NAME, refresh_tok)

    def _hit_refresh(idx: int) -> int:
        barrier.wait(timeout=5.0)
        return clients[idx].post("/api/v1/auth/refresh").status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_hit_refresh, range(4)))
    assert statuses.count(200) == 1
    assert statuses.count(401) == 3


def test_concurrent_same_username_invite_race_refunds_loser_code(m1_client) -> None:
    client, db, app = m1_client
    set_registration_mode(db, "invite_only", updated_by="admin-test")
    cid_a = _insert_invite_code(db, "INV-SAMEU-A", max_uses=1)
    cid_b = _insert_invite_code(db, "INV-SAMEU-B", max_uses=1)

    barrier = threading.Barrier(2)
    clients = [TestClient(app), TestClient(app)]

    def _race_register(args: tuple[int, str]) -> int:
        idx, code = args
        barrier.wait(timeout=5.0)
        r = clients[idx].post(
            "/api/v1/auth/register",
            json={"username": "same_target_u", "password": "secret123", "invite_code": code},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(_race_register, [(0, "INV-SAMEU-A"), (1, "INV-SAMEU-B")]))
    assert statuses == [200, 409]

    row_a = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [cid_a])
    row_b = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [cid_b])
    pairs = sorted([(row_a["used_count"], row_a["status"]), (row_b["used_count"], row_b["status"])])
    assert pairs == [(0, "ACTIVE"), (1, "USED")]

    failed_audit = db.fetchone_dict(
        "SELECT outcome, detail_json FROM audit_logs WHERE action = 'register' AND actor_username = 'same_target_u' AND outcome = 'FAILED'",
    )
    assert failed_audit is not None


def test_concurrent_brute_force_and_xff_spoofing_blocked(m1_client) -> None:
    client, db, app = m1_client
    reg = client.post("/api/v1/auth/register", json={"username": "m1_bf_race_u", "password": "correctpass123"})
    assert reg.status_code == 200

    # Direct atomic consume_sliding_window concurrency test (20 threads, limit=5)
    rt = get_redis_runtime()
    rt.clear_local_state()
    sw_barrier = threading.Barrier(20)

    def _consume_sw(_idx: int) -> bool:
        sw_barrier.wait(timeout=5.0)
        allowed, _rem, _retry = rt.consume_sliding_window("pgc:test:sw_race", limit=5, window_seconds=300)
        return allowed

    with ThreadPoolExecutor(max_workers=20) as pool:
        sw_results = list(pool.map(_consume_sw, range(20)))
    assert sw_results.count(True) == 5
    assert sw_results.count(False) == 15

    rt.clear_local_state()
    barrier = threading.Barrier(10)
    clients = [TestClient(app) for _ in range(10)]

    def _wrong_login(idx: int) -> int:
        barrier.wait(timeout=5.0)
        r = clients[idx].post(
            "/api/v1/auth/login",
            json={"username": "m1_bf_race_u", "password": "wrongpass"},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_wrong_login, range(10)))
    assert statuses.count(401) == 5
    assert statuses.count(429) == 5

    # Rotating X-Forwarded-For must NOT bypass rate limiting when trust_proxy_headers=False
    rt = get_redis_runtime()
    rt.clear_local_state()
    xff_statuses = [
        client.post(
            "/api/v1/auth/login",
            json={"username": "m1_bf_race_u", "password": "wrongpass"},
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
        ).status_code
        for i in range(8)
    ]
    assert xff_statuses[:5] == [401, 401, 401, 401, 401]
    assert xff_statuses[5:] == [429, 429, 429]

    # Per-username fallback cap (limit * 2 = 10) stops distributed-IP brute force & clears on success
    from app.domains.auth.service import authenticate_user_login

    rt.clear_local_state()
    for i in range(10):
        with pytest.raises(Exception) as exc_info:
            authenticate_user_login(db, "m1_bf_race_u", "wrongpass", ip_address=f"198.51.100.{i + 1}")
        assert exc_info.value.status_code == 401
    with pytest.raises(Exception) as blocked_exc:
        authenticate_user_login(db, "m1_bf_race_u", "wrongpass", ip_address="198.51.100.99")
    assert blocked_exc.value.status_code == 429

    rt.clear_local_state()
    ok = client.post("/api/v1/auth/login", json={"username": "m1_bf_race_u", "password": "correctpass123"})
    assert ok.status_code == 200


def test_username_char_policy_parity_and_invite_case_normalization(m1_client) -> None:
    client, db, _app = m1_client
    assert client.get("/api/v1/auth/check-username", params={"username": "bad user!"}).json()["valid"] is False
    bad_reg = client.post("/api/v1/auth/register", json={"username": "bad user!", "password": "secret123"})
    assert bad_reg.status_code == 400

    set_registration_mode(db, "invite_only", updated_by="admin-test")
    cid = _insert_invite_code(db, "INV-CASE-NORM", max_uses=1)
    bad_inv = client.post(
        "/api/v1/auth/register",
        json={"username": "bad user!", "password": "secret123", "invite_code": "INV-CASE-NORM"},
    )
    assert bad_inv.status_code == 400
    code_row = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [cid])
    assert code_row == {"used_count": 0, "status": "ACTIVE"}

    ok_lower = client.post(
        "/api/v1/auth/register",
        json={"username": "good_norm_u", "password": "secret123", "invite_code": "  inv-case-norm  "},
    )
    assert ok_lower.status_code == 200
    code_row_after = db.fetchone_dict("SELECT used_count, status FROM redemption_codes WHERE code_id = ?", [cid])
    assert code_row_after == {"used_count": 1, "status": "USED"}


def test_bearer_only_logout_revokes_db_refresh_tokens(m1_client) -> None:
    client, db, app = m1_client
    reg = client.post("/api/v1/auth/register", json={"username": "m1_bearer_lo_u", "password": "secret123"})
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    refresh_tok = client.cookies.get(REFRESH_COOKIE_NAME)
    assert refresh_tok
    _, _, sid = decode_access_token_claims(tok) or (None, 0, "")
    assert sid

    # Logout with Bearer header ONLY (no pgc_refresh_token cookie)
    bearer_client = TestClient(app)
    lo = bearer_client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok}"})
    assert lo.status_code == 200

    row = db.fetchone_dict(
        "SELECT revoked_at, revoke_reason FROM refresh_tokens WHERE session_id = ?",
        [sid],
    )
    assert row is not None and row["revoked_at"] is not None and row["revoke_reason"] == "LOGOUT"

    # Even after Redis TTL / state clear, old refresh token cannot be used
    get_redis_runtime().clear_local_state()
    ref_client = TestClient(app)
    ref_client.cookies.set(REFRESH_COOKIE_NAME, refresh_tok)
    ref = ref_client.post("/api/v1/auth/refresh")
    assert ref.status_code == 401
