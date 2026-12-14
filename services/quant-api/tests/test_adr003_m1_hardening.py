"""ADR-003 M1 Remediation Tests: Redaction, Fail-Closed JWT/Refresh, WS Cleanup & Register Rollback."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth.session_tokens import (
    REFRESH_COOKIE_NAME,
    decode_access_token_claims,
    rotate_refresh_token,
)
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.admin.settings_store import set_registration_mode
from app.domains.audit.logger import write_audit_log, write_login_event
from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.domains.auth.service import register_trader_account
from app.infra.redis_client import get_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def m1_harden_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "m1_harden.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db, app
    reset_db_singleton(None)


def test_redaction_inline_kv_raw_jwt_dotted_sk_and_safe_flags() -> None:
    raw_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1MSJ9.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    samples = {
        "meoz": "Request failed: MEOZ_API_KEY=meoz_secret_val_42&foo=bar",
        "massive": "URL https://api.massive.com/v3?apiKey=massive_secret_val_99&MASSIVE_API_KEY=massive_secret_val_88",
        "hdr_line": "Cookie pgc_refresh_token=refresh_secret_val_77 expired",
        "auth_line": "Authorization: Bearer super_secret_bearer_tok, X-Trace: ok",
        "login_line": "password=UserPass123! passwd: BackupPass456",
        "raw_jwt": f"Invalid JWT {raw_jwt} in body",
        "dotted_sk": "Bad key sk-proj.1234567890abcdef",
        "safe_inline": "must_change_password=False password_changed=True token_version=2",
        "must_change_password": True,
        "password_changed": False,
        "json_escaped": r'{\"api_key\": \"json_esc_222\", \"MEOZ_API_KEY\": \"meoz_esc_333\", \"symbol\": \"600519\"}',
        "nested_json": '{"error": "{\\"password\\": \\"nested_pwd_555\\"}"}',
        "kv_escaped": r'api_key=\"esc_val_444\" symbol=600519',
        "auth_basic_esc": r'{\"Authorization\": \"Basic dXNlcjpwYXNz\"}',
        "auth_basic_plain": "Authorization: Basic dXNlcjpwYXNz, X-Req: ok",
        "auth_scheme_tok": "Authorization: Token tok_abc_123; Path=/",
        "pg_url": "postgres://pgc:SuperDbPass99@localhost:5432/pgc_ai",
        "redis_url": "redis://:secret@host:6379/0",
        "safe_at_url": "https://example.com:8080/users/@alice",
        "safe_json_esc": r'{\"must_change_password\": false, \"password_changed\": true, \"token_version\": 3, \"symbol\": \"600519\"}',
    }
    redacted = redact_sensitive(samples)

    assert redacted["meoz"] == f"Request failed: MEOZ_API_KEY={REDACTED_VALUE}&foo=bar"
    assert (
        redacted["massive"]
        == f"URL https://api.massive.com/v3?apiKey={REDACTED_VALUE}&MASSIVE_API_KEY={REDACTED_VALUE}"
    )
    assert redacted["hdr_line"] == f"Cookie pgc_refresh_token={REDACTED_VALUE} expired"
    assert "super_secret_bearer_tok" not in redacted["auth_line"]
    assert "X-Trace: ok" in redacted["auth_line"]
    assert "UserPass123!" not in redacted["login_line"]
    assert "BackupPass456" not in redacted["login_line"]
    assert raw_jwt not in redacted["raw_jwt"]
    assert REDACTED_VALUE in redacted["raw_jwt"]
    assert "sk-proj.1234567890abcdef" not in redacted["dotted_sk"]
    assert REDACTED_VALUE in redacted["dotted_sk"]
    assert redacted["safe_inline"] == "must_change_password=False password_changed=True token_version=2"
    assert redacted["must_change_password"] is True
    assert redacted["password_changed"] is False
    assert "json_esc_222" not in redacted["json_escaped"]
    assert "meoz_esc_333" not in redacted["json_escaped"]
    assert "600519" in redacted["json_escaped"]
    assert "nested_pwd_555" not in redacted["nested_json"]
    assert REDACTED_VALUE in redacted["nested_json"]
    assert redacted["kv_escaped"] == f"api_key={REDACTED_VALUE} symbol=600519"
    assert "dXNlcjpwYXNz" not in redacted["auth_basic_esc"]
    assert REDACTED_VALUE in redacted["auth_basic_esc"]
    assert redacted["auth_basic_plain"] == f"Authorization: {REDACTED_VALUE}, X-Req: ok"
    assert redacted["auth_scheme_tok"] == f"Authorization: {REDACTED_VALUE}; Path=/"
    assert redacted["pg_url"] == f"postgres://pgc:{REDACTED_VALUE}@localhost:5432/pgc_ai"
    assert redacted["redis_url"] == f"redis://:{REDACTED_VALUE}@host:6379/0"
    assert redacted["safe_at_url"] == "https://example.com:8080/users/@alice"
    assert (
        redacted["safe_json_esc"]
        == r'{\"must_change_password\": false, \"password_changed\": true, \"token_version\": 3, \"symbol\": \"600519\"}'
    )


def test_redaction_redos_linear_scaling_and_edge_cases(m1_harden_client) -> None:
    _client, db, _app = m1_harden_client

    # 1. ReDoS / linear scaling probes on 40KB-100KB benign & adversarial payloads
    redos_cases = [
        ("a" * 100000, "<truncated:100000>"),
        ("eyJhbGciOiJIUzI1NiJ9" * 2000, "<truncated:40000>"),
        (":" + ".a" * 50000, "<truncated:100001>"),
        ("=" + "-a" * 50000, "<truncated:100001>"),
        ("password=\\\\\\\"" + "\\" * 40000, f"password={REDACTED_VALUE}"),
        ("https://" + "a" * 20000 + ":" + "b" * 20000, "<truncated:40009>"),
        (("token_" * 10000) + " ! :", "<truncated:60004>"),
        (("password_" * 10000) + " ! =", "<truncated:90004>"),
        (("a_token_" * 10000) + " ! :", "<truncated:80004>"),
        (("token_" * 10000) + "=sec123", "<truncated:60015>"),
    ]
    for payload, expected in redos_cases:
        t0 = time.perf_counter()
        out = redact_sensitive(payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert out == expected
        assert elapsed_ms < 50.0, f"Redaction too slow ({elapsed_ms:.2f}ms) for len={len(payload)}"

    t0 = time.perf_counter()
    long_tok_redacted = redact_sensitive(("token_" * 10000) + "=sec123", max_str_len=100000)
    assert (time.perf_counter() - t0) * 1000 < 50.0
    assert long_tok_redacted == ("token_" * 10000) + f"={REDACTED_VALUE}"

    t0 = time.perf_counter()
    eyj_out = redact_sensitive("eyJaaaaaaaa." * 800)
    assert (time.perf_counter() - t0) * 1000 < 50.0
    assert str(eyj_out).startswith("<truncated:")

    t0 = time.perf_counter()
    log_id = write_audit_log(
        db,
        category="user_action",
        action="redos_probe",
        detail={"blob": "a" * 40000, "msg": ("token_" * 5000) + " ! :"},
    )
    assert (time.perf_counter() - t0) * 1000 < 50.0
    row = db.fetchone_dict("SELECT detail_json FROM audit_logs WHERE log_id = ?", [log_id])
    assert row is not None
    assert '"blob": "<truncated:40000>"' in str(row["detail_json"])
    assert '"msg": "<truncated:30004>"' in str(row["detail_json"])

    # 2. token_type=bearer false positive guard & adjacent-secret redaction
    assert redact_sensitive("token_type=bearer symbol=600519") == "token_type=bearer symbol=600519"
    assert redact_sensitive("token_type: bearer symbol=600519") == "token_type: bearer symbol=600519"
    assert (
        redact_sensitive("must_change_password=False token_type=bearer symbol=600519")
        == "must_change_password=False token_type=bearer symbol=600519"
    )
    assert redact_sensitive("token_type=bearer Bearer tok_123") == f"token_type=bearer Bearer {REDACTED_VALUE}"
    assert redact_sensitive("Bearer tok_123") == f"Bearer {REDACTED_VALUE}"
    assert redact_sensitive("bearer tok_123") == f"bearer {REDACTED_VALUE}"
    assert redact_sensitive("Authorization: Bearer tok_123") == f"Authorization: {REDACTED_VALUE}"
    assert (
        redact_sensitive("token_type=bearer Authorization: Basic dXNlcjpwYXNz")
        == f"token_type=bearer Authorization: {REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type=bearer Authorization: Token tok_secret_99")
        == f"token_type=bearer Authorization: {REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type=bearer Authorization: Bearer tok_123")
        == f"token_type=bearer Authorization: {REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type=bearer access_token=secret_acc_123")
        == f"token_type=bearer access_token={REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type=bearer password=MySecretPass99")
        == f"token_type=bearer password={REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type=bearer MEOZ_API_KEY=meoz_secret_88")
        == f"token_type=bearer MEOZ_API_KEY={REDACTED_VALUE}"
    )
    assert (
        redact_sensitive("token_type: bearer access_token=secret_acc_123")
        == f"token_type: bearer access_token={REDACTED_VALUE}"
    )

    # 3. Nested escaped quote inside secret must not leak trailing chars or swallow next field
    nested_only = redact_sensitive(r'{"error": "{\"password\": \"abc\\\"def\"}"}')
    assert "abc" not in nested_only
    assert "def" not in nested_only
    assert REDACTED_VALUE in nested_only

    nested_with_next = redact_sensitive(r'{"error": "{\"password\": \"abc\\\"def\", \"symbol\": \"600519\"}"}')
    assert "abc" not in nested_with_next
    assert "def" not in nested_with_next
    assert nested_with_next == r'{"error": "{\"password\": ***REDACTED***, \"symbol\": \"600519\"}"}'

    nested_depth2 = redact_sensitive(r"{\"error\": \"{\\\"password\\\": \\\"abc\\\\\\\"def\\\"}\"}")
    assert "abc" not in nested_depth2
    assert "def" not in nested_depth2
    assert REDACTED_VALUE in nested_depth2


def test_redaction_unprintable_str_and_logger_exception_scrubbing(m1_harden_client, caplog) -> None:
    _client, db, _app = m1_harden_client

    class _BadStrObj:
        def __str__(self) -> str:
            raise RuntimeError("boom in __str__ with sk-secret12345678")

    res = redact_sensitive({"bad": _BadStrObj(), "ok": "visible"})
    assert res == {"bad": "<unprintable:_BadStrObj>", "ok": "visible"}

    log_id = write_audit_log(
        db,
        category="user_action",
        action="probe_bad_str",
        detail={"bad": _BadStrObj()},
    )
    row = db.fetchone_dict("SELECT detail_json FROM audit_logs WHERE log_id = ?", [log_id])
    assert row is not None
    assert "<unprintable:_BadStrObj>" in str(row["detail_json"])
    assert "sk-secret12345678" not in str(row["detail_json"])

    class _FailingDB:
        def execute(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError(
                "DB fail MEOZ_API_KEY=leak_meoz_123 sk-proj.leak9999 "
                "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1MSJ9.sig1234567890"
            )

    audit_logger = logging.getLogger("pgc_ai.audit")
    assert not audit_logger.disabled
    assert audit_logger.propagate

    with caplog.at_level(logging.WARNING, logger="pgc_ai.audit"):
        write_audit_log(_FailingDB(), category="user_action", action="db_fail_probe", detail={"k": "v"})  # type: ignore[arg-type]
        write_login_event(_FailingDB(), username="u1", outcome="FAILED", failure_reason="BAD_PASSWORD")  # type: ignore[arg-type]

    assert len(caplog.records) >= 2
    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "leak_meoz_123" not in joined
    assert "sk-proj.leak9999" not in joined
    assert "eyJhbGciOiJIUzI1NiJ9" not in joined
    assert REDACTED_VALUE in joined


def test_decode_access_token_claims_fail_closed_on_invalid_ver_and_sid(m1_harden_client) -> None:
    client, _db, _app = m1_harden_client
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_ver_guard", "password": "secret123"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]
    cfg = get_settings()
    secret = cfg.jwt_secret_key.get_secret_value()
    now = datetime.now(UTC)

    def _mint(extra: dict[str, Any]) -> str:
        payload = {
            "sub": uid,
            "username": "m1_ver_guard",
            "display_name": "Guard",
            "role": "trader",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=30)).timestamp()),
            **extra,
        }
        return jwt.encode(payload, secret, algorithm=cfg.jwt_algorithm)

    bad_tokens = [
        _mint({"sid": "sid-valid-1"}),  # missing ver
        _mint({"ver": 0, "sid": "sid-valid-1"}),  # ver=0
        _mint({"ver": -1, "sid": "sid-valid-1"}),  # negative ver
        _mint({"ver": True, "sid": "sid-valid-1"}),  # bool ver
        _mint({"ver": "1", "sid": "sid-valid-1"}),  # string ver
        _mint({"ver": 1}),  # missing sid
        _mint({"ver": 1, "sid": ""}),  # empty sid
        _mint({"ver": 1, "sid": 123}),  # int sid
        _mint({"ver": 1, "sid": True}),  # bool sid
    ]
    for tok in bad_tokens:
        assert decode_access_token_claims(tok, cfg) is None
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401

    good_tok = _mint({"ver": 1, "sid": "sid-valid-1"})
    claims = decode_access_token_claims(good_tok, cfg)
    assert claims is not None
    assert claims[1] == 1 and claims[2] == "sid-valid-1"
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {good_tok}"}).status_code == 200


def test_ws_force_logout_retrieves_receive_task_exception_cleanly(m1_harden_client, caplog) -> None:
    client, _db, _app = m1_harden_client
    rt = get_redis_runtime()
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_ws_clean", "password": "secret123"},
    )
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["user_id"]
    claims = decode_access_token_claims(tok)
    assert claims is not None
    _, _, sid = claims

    asyncio_logger = logging.getLogger("asyncio")
    assert not asyncio_logger.disabled
    assert asyncio_logger.propagate

    with caplog.at_level(logging.ERROR):
        for idx in range(5):
            with client.websocket_connect("/ws/v1/intraday-flash", headers={"cookie": f"pgc_access_token={tok}"}) as ws:
                first = ws.receive_json()
                assert first["type"] == "session_status"
                rt.publish_force_logout(uid, session_id=sid, reason=f"踢出-{idx}")
                frame = ws.receive_json()
                assert frame == {"type": "force_logout", "reason": f"踢出-{idx}"}

    assert "Task exception was never retrieved" not in caplog.text


def test_rotate_refresh_token_guards_token_version_status_and_revoked_sid(m1_harden_client) -> None:
    client, db, _app = m1_harden_client
    rt = get_redis_runtime()

    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "m1_ref_ver", "password": "secret123"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["user_id"]
    assert client.post("/api/v1/auth/refresh").status_code == 200

    # 1. Bump users.token_version WITHOUT revoking refresh_tokens in DB -> refresh must fail closed (401)
    db.execute("UPDATE users SET token_version = token_version + 1 WHERE user_id = ?", [uid])
    res_ver = client.post("/api/v1/auth/refresh")
    assert res_ver.status_code == 401
    mismatch_row = db.fetchone_dict(
        "SELECT revoke_reason FROM refresh_tokens WHERE user_id = ? AND revoke_reason = 'TOKEN_VERSION_MISMATCH'",
        [uid],
    )
    assert mismatch_row is not None

    # 2. Re-login, disable account -> refresh returns 401
    login_ok = client.post("/api/v1/auth/login", json={"username": "m1_ref_ver", "password": "secret123"})
    assert login_ok.status_code == 200
    db.execute("UPDATE users SET status = 'disabled' WHERE user_id = ?", [uid])
    assert client.post("/api/v1/auth/refresh").status_code == 401

    # 3. Re-enable & re-login, revoke sid in Redis -> refresh returns 401
    db.execute("UPDATE users SET status = 'active' WHERE user_id = ?", [uid])
    login_ok2 = client.post("/api/v1/auth/login", json={"username": "m1_ref_ver", "password": "secret123"})
    assert login_ok2.status_code == 200
    claims = decode_access_token_claims(login_ok2.json()["access_token"])
    assert claims is not None
    rt.revoke_session_id(claims[2], ttl_seconds=600)
    assert client.post("/api/v1/auth/refresh").status_code == 401

    # 4. Refresh row missing session_id fails closed
    raw_bad = "missing-sid-refresh-token-probe"
    tok_hash = hashlib.sha256(raw_bad.encode("utf-8")).hexdigest()
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO refresh_tokens (token_id, user_id, token_hash, session_id, expires_at, created_at)
        VALUES ('tok-no-sid', ?, ?, '', ?, ?)
        """,
        [uid, tok_hash, now + timedelta(days=1), now],
    )
    with pytest.raises(Exception) as exc_info:
        rotate_refresh_token(db, raw_bad)
    assert exc_info.value.status_code == 401
    assert client.cookies.get(REFRESH_COOKIE_NAME) is not None


def test_register_post_create_failure_cleans_up_orphan_user_and_refunds_invite(
    m1_harden_client, monkeypatch
) -> None:
    _client, db, _app = m1_harden_client
    set_registration_mode(db, "invite_only", updated_by="admin-test")
    raw_code = "INV-ROLLBACK-1"
    code_hash = hashlib.sha256(raw_code.encode("utf-8")).hexdigest()
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO redemption_codes (
            code_id, code_hash, code_prefix, code_display, code_type,
            batch_no, max_uses, used_count, status, expires_at, created_at
        )
        VALUES ('code-rb-1', ?, 'INV-', ?, 'INVITE', 'BATCH-RB', 1, 0, 'ACTIVE', ?, ?)
        """,
        [code_hash, raw_code, now + timedelta(days=7), now],
    )

    def _boom(*_args: Any, **_kwargs: Any) -> str:
        raise RuntimeError("simulated refresh_tokens DB outage")

    monkeypatch.setattr("app.domains.auth.service.issue_refresh_token", _boom)
    with pytest.raises(RuntimeError, match="simulated refresh_tokens DB outage"):
        register_trader_account(
            db,
            "m1_orphan_u",
            "secret123",
            invite_code=raw_code,
        )

    assert db.fetchone_dict("SELECT user_id FROM users WHERE username = 'm1_orphan_u'") is None
    code_row = db.fetchone_dict(
        "SELECT used_count, status FROM redemption_codes WHERE code_id = 'code-rb-1'"
    )
    assert code_row == {"used_count": 0, "status": "ACTIVE"}

    # Restoring issue_refresh_token allows registration with the refunded invite code
    monkeypatch.undo()
    payload, _acc, _ref = register_trader_account(
        db,
        "m1_orphan_u",
        "secret123",
        invite_code=raw_code,
    )
    assert payload["user"]["username"] == "m1_orphan_u"
    used_row = db.fetchone_dict(
        "SELECT used_count, status FROM redemption_codes WHERE code_id = 'code-rb-1'"
    )
    assert used_row == {"used_count": 1, "status": "USED"}
