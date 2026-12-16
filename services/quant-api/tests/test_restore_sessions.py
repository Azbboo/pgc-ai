"""Exercise the restore script's own DML and Redis commands without invoking Compose."""

import re
from datetime import datetime
from pathlib import Path
from secrets import token_urlsafe

import fakeredis
import pytest
from fastapi import HTTPException

from app.auth.security import (
    create_access_token,
    create_user_account,
    issue_refresh_token,
    rotate_refresh_token,
    verify_token_session,
)
from app.config import DEFAULT_SCHEMA_PATH
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

SCRIPT = (Path(__file__).resolve().parents[3] / "deploy/scripts/restore.sh").read_text()


def test_restore_revokes_existing_tokens_and_purges_cached_auth(tmp_path):
    replay, sql, cleanup = re.split(r"<<'SQL'\n|\nSQL\n", SCRIPT)
    assert replay.index("stop quant-worker-us quant-worker quant-api") < replay.index('gzip -dc "$dump"')
    assert "-v ON_ERROR_STOP=1" in replay.split("--single-transaction")[-1]
    assert sql.startswith("BEGIN;\n") and sql.endswith("\nCOMMIT;")
    assert "to_regclass('public.refresh_tokens')" in sql and "attname = 'token_version'" in sql
    updates = re.findall(r"^UPDATE .+;$", sql, re.MULTILINE)
    assert updates == [
        "UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, NOW()) WHERE revoked_at IS NULL;",
        "UPDATE users SET token_version = COALESCE(token_version, 1) + 1;",
    ]
    lua = cleanup.split("redis-cli -e EVAL '", 1)[1].split("' 0;", 1)[0]
    runtime = get_redis_runtime()
    redis = fakeredis.FakeRedis(decode_responses=True)
    runtime._sync_client = redis
    db = DuckDBClient(tmp_path / "restored.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        user = create_user_account(db, "restore_user", token_urlsafe())
        issue_refresh_token(db, user.user_id, session_id="previous")
        previous = datetime(2025, 1, 1)
        db.execute("UPDATE refresh_tokens SET revoked_at=? WHERE session_id='previous'", [previous])
        access = create_access_token(user, token_version=1, session_id="active")
        refresh = issue_refresh_token(db, user.user_id, token_version=1, session_id="active")
        assert verify_token_session(db, access) is not None
        assert runtime.get_auth_cache(user.user_id)["token_version"] == 1
        assert runtime.get_session_token_version("active") == 1
        # A post-backup password change may already have issued version 2.
        newer = create_access_token(user, token_version=2, session_id="post-backup")
        runtime.set_session_token_version("post-backup", 2, ttl_seconds=3600)
        uncached = create_access_token(user, token_version=1, session_id="not-in-redis")
        redis.set("pgc:auth:legacy", "cached")
        redis.set("pgc:entitlement:test", "cached")
        redis.set("pgc:market:snapshot:latest", "keep")
        runtime.revoke_session_id("previous")

        with db.oltp_transaction() as tx:
            for update in updates:
                tx.execute(update)
        assert redis.eval(lua, 0) == "OK"
        assert runtime.get_auth_cache(user.user_id) is None
        assert runtime.get_session_token_version("active") is None
        assert runtime.get_session_token_version("post-backup") is None
        assert redis.exists("pgc:auth:legacy", "pgc:entitlement:test") == 0
        assert runtime.is_session_revoked("previous")
        assert redis.get("pgc:market:snapshot:latest") == "keep"
        assert db.fetch_scalar("SELECT revoked_at FROM refresh_tokens WHERE session_id='previous'") == previous
        assert db.fetch_scalar("SELECT COUNT(*) FROM refresh_tokens WHERE revoked_at IS NULL") == 0
        assert db.fetch_scalar("SELECT token_version FROM users WHERE user_id=?", [user.user_id]) == 2
        assert verify_token_session(db, access) is None
        assert verify_token_session(db, uncached) is None
        assert verify_token_session(db, newer) is None
        with pytest.raises(HTTPException) as rejected:
            rotate_refresh_token(db, refresh)
        assert rejected.value.status_code == 401
        assert verify_token_session(db, create_access_token(user, token_version=2)) is not None
    finally:
        db.close()
