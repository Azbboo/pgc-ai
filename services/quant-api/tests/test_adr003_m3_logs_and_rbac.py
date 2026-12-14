"""M3 Tests (Feature #23 & Cross-Cutting): Audit Logs, CSV Export, RBAC & SQL Compatibility."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.logs_service import sanitize_csv_cell
from app.domains.audit import redact_sensitive_fields
from app.domains.audit.logger import write_audit_log
from app.infra.oltp_store import classify_sql_layer, translate_duckdb_sql_to_postgres
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_env(tmp_path) -> tuple[TestClient, DuckDBClient]:
    db = DuckDBClient(tmp_path / "m3_logs.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    return TestClient(app), db


def test_admin_rbac_matrix_returns_401_and_403(public_workspace, tmp_path) -> None:
    client, db = _make_env(tmp_path)
    try:
        with client:
            unauth = TestClient(client.app)
            t_reg = client.post("/api/v1/auth/register", json={"username": "rbac_trader", "password": "Password123!"})
            trader_h = {"Authorization": f"Bearer {t_reg.json()['access_token']}"}
            uid = t_reg.json()["user"]["user_id"]

            endpoints = [
                ("GET", "/api/v1/admin/overview", None),
                ("GET", "/api/v1/admin/users", None),
                ("POST", "/api/v1/admin/users", {"username": "x1", "password": "Password123"}),
                ("GET", f"/api/v1/admin/users/{uid}", None),
                ("PATCH", f"/api/v1/admin/users/{uid}", {"admin_note": "x"}),
                ("POST", f"/api/v1/admin/users/{uid}/status", {"status": "disabled"}),
                ("POST", f"/api/v1/admin/users/{uid}/force-logout", None),
                ("DELETE", f"/api/v1/admin/users/{uid}/sessions/s1", None),
                ("POST", f"/api/v1/admin/users/{uid}/reset-password", {"new_password": "Password123"}),
                ("GET", "/api/v1/admin/plans", None),
                ("PUT", "/api/v1/admin/plans/pro", {"name": "Pro"}),
                ("POST", f"/api/v1/admin/users/{uid}/membership", {"plan_code": "pro", "duration_days": 7}),
                ("PUT", f"/api/v1/admin/users/{uid}/quota-overrides", {"overrides": []}),
                ("GET", "/api/v1/admin/membership/ledger", None),
                ("GET", "/api/v1/admin/codes", None),
                ("POST", "/api/v1/admin/codes/batch", {"code_type": "INVITE", "count": 1}),
                ("POST", "/api/v1/admin/codes/c1/void", None),
                ("GET", "/api/v1/admin/logs", None),
                ("GET", "/api/v1/admin/logs/export", None),
            ]
            for method, path, body in endpoints:
                assert unauth.request(method, path, json=body).status_code == 401, f"{method} {path}"
                assert client.request(method, path, headers=trader_h, json=body).status_code == 403, f"{method} {path}"
    finally:
        db.close()


def test_audit_logs_filters_redaction_and_csv_formula_export(public_workspace, tmp_path) -> None:
    client, db = _make_env(tmp_path)
    try:
        with client:
            a_reg = client.post("/api/v1/auth/register", json={"username": "log_admin", "password": "AdminPassword123!"})
            a_uid = a_reg.json()["user"]["user_id"]
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [a_uid])
            a_login = client.post("/api/v1/auth/login", json={"username": "log_admin", "password": "AdminPassword123!"})
            admin_h = {"Authorization": f"Bearer {a_login.json()['access_token']}"}

            # Verify redact_sensitive_fields alias
            redacted = redact_sensitive_fields({"api_key": "sk-secret-12345678", "ok": 1})
            assert redacted["api_key"] == "***REDACTED***"
            assert redacted["ok"] == 1

            # Inject direct formula payloads + secrets to test both redaction and CSV formula sanitization
            write_audit_log(
                db,
                category="user_action",
                action="=CMD()|'/C calc'!A0",
                actor_user_id=a_uid,
                actor_username="log_admin",
                resource_type="test",
                resource_id="\t=1+1",
                outcome="SUCCESS",
                detail={"api_key": "sk-topsecret-999999", "note": "+SUM(1,1)", "neg": -42.5},
            )
            write_audit_log(
                db,
                category="admin_action",
                action="-1+1",
                actor_user_id=a_uid,
                actor_username="log_admin",
                resource_type="test",
                resource_id="@SUM(1,1)",
                outcome="FAILED",
                before={"k": "v1"},
                after={"k": "v2"},
            )

            # Filter by category, outcome, actor, q
            q_r = client.get(
                "/api/v1/admin/logs",
                headers=admin_h,
                params={"category": "admin_action", "outcome": "FAILED", "actor": "log_admin", "q": "@SUM"},
            )
            assert q_r.status_code == 200, q_r.text
            items = q_r.json()["items"]
            assert len(items) == 1
            assert items[0]["before_json"] is not None and items[0]["after_json"] is not None

            # CSV export headers, UTF-8 BOM, redaction & formula escaping
            exp = client.get("/api/v1/admin/logs/export", headers=admin_h)
            assert exp.status_code == 200, exp.text
            assert "text/csv" in exp.headers.get("content-type", "")
            assert "attachment" in exp.headers.get("content-disposition", "")
            assert exp.content.startswith(b"\xef\xbb\xbf")

            text = exp.content.decode("utf-8-sig")
            assert "sk-topsecret-999999" not in text
            rows = list(csv.reader(io.StringIO(text)))
            assert len(rows) >= 3
            plain_neg_re = re.compile(r"^-\d+(?:\.\d+)?$")
            for row in rows[1:]:
                for cell in row:
                    if not cell:
                        continue
                    assert cell[0] not in ("\t", "\r", "\n")
                    stripped = cell.lstrip("\t\r\n ")
                    assert not stripped.startswith(("=", "+", "@"))
                    if stripped.startswith("-"):
                        assert plain_neg_re.match(stripped)

            # Logs written with actor_user_id only (actor_username='') are still found via actor=<username>
            write_audit_log(
                db,
                category="user_action",
                action="watchlist_add",
                actor_user_id=a_uid,
                resource_type="watchlist",
                resource_id="600410.SH",
                outcome="SUCCESS",
            )
            by_actor_uname = client.get(
                "/api/v1/admin/logs",
                headers=admin_h,
                params={"category": "user_action", "actor": "log_admin", "action": "watchlist_add"},
            )
            assert by_actor_uname.status_code == 200
            assert len(by_actor_uname.json()["items"]) == 1
            assert by_actor_uname.json()["items"][0]["actor_username"] == "log_admin"

            # Export itself emits audit_logs_export
            exp_logs = client.get("/api/v1/admin/logs?action=audit_logs_export", headers=admin_h).json()["items"]
            assert len(exp_logs) >= 1
    finally:
        db.close()


def test_sanitize_csv_cell_unit_cases_and_pg_oltp_compatibility() -> None:
    assert sanitize_csv_cell("=1+1") == "'=1+1"
    assert sanitize_csv_cell("+CMD()") == "'+CMD()"
    assert sanitize_csv_cell("@SUM(1,1)") == "'@SUM(1,1)"
    assert sanitize_csv_cell("-1+1") == "'-1+1"
    assert sanitize_csv_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_csv_cell("  =1+1") == "'  =1+1"
    assert sanitize_csv_cell("-123.45") == "-123.45"

    # Verify M3 pure-OLTP SQL classifies as oltp and translates cleanly to PostgreSQL
    sample_sqls = [
        ("SELECT user_id, status FROM users WHERE user_id = ?", ["u1"]),
        (
            "INSERT OR REPLACE INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at) VALUES (?, ?, 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)",
            ["u1", "pro", "2026-01-01", "2026-02-01", "2026-01-01"],
        ),
        ("SELECT COUNT(*) FROM audit_logs WHERE category = ?", ["admin_action"]),
    ]
    for sql, params in sample_sqls:
        assert classify_sql_layer(sql) == "oltp"
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        assert "?" not in pg_sql
        assert len(binds) == len(params)

    # Verify line limits (< 500) on all M3 modules
    app_root = Path(__file__).resolve().parents[1] / "app"
    for p in list((app_root / "domains" / "admin").glob("*.py")) + [
        app_root / "routes" / "admin.py",
        app_root / "domains" / "audit" / "redaction.py",
    ]:
        assert len(p.read_text(encoding="utf-8").splitlines()) < 500, f"{p} >= 500 lines"


def test_historical_member_details_private_even_in_search_and_export(public_workspace, tmp_path):
    client, db = _make_env(tmp_path)
    try:
        with client:
            credentials = {"username": "privacy_admin", "password": "temporary123"}
            admin = client.post("/api/v1/auth/register", json=credentials).json()["user"]["user_id"]
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [admin])
            member = client.post("/api/v1/auth/register", json={**credentials, "username": "member_p"}).json()
            uid = member["user"]["user_id"]
            symbol = "600410.SH"
            assert client.post("/api/v1/watchlist", json={"symbol": symbol, "group_name":"hidden_group"}).is_success
            row = db.fetchone_dict(
                "SELECT log_id, resource_id, detail_json FROM audit_logs WHERE actor_user_id=? AND action='watchlist_add'",
                [uid],
            )
            assert row["resource_id"] == symbol and "hidden_group" not in str(row["detail_json"])
            db.execute(
                "UPDATE audit_logs SET detail_json=?, before_json=?, after_json=? WHERE log_id=?",
                ['{"threshold":123.456,"unknown":"secret_note"}', '{"entry_price":987.654}',
                 '{"symbol":"PRIVATE_STOCK"}', row["log_id"]],
            )
            own = client.get("/api/v1/user/research-notes/decisions?symbol="+symbol)
            assert own.is_success and own.json()["counts"]["discovery"] >= 1
            assert client.post("/api/v1/auth/login", json=credentials).is_success
            for path in ("logs", "logs/export", "users/"+uid):
                response = client.get("/api/v1/admin/"+path)
                assert response.is_success and row["log_id"] in response.text
                for private in (symbol, "123.456", "987.654", "secret_note", "PRIVATE_STOCK"):
                    assert private not in response.text
            for private in (symbol, "secret_note"):
                payload = client.get("/api/v1/admin/logs", params={"category":"user_action", "q":private}).json()
                assert payload["total"] == 0
    finally:
        db.close()
        reset_db_singleton(None)


def test_user_action_writer_drops_nested_private_fields(tmp_path):
    db = DuckDBClient(tmp_path / "private-fields.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        fields = ["symbol", "symbols", "underlying", "threshold", "previous", "entry_price",
                  "exit_price", "exit_reason", "note", "group_name", "author_name"]
        private = dict.fromkeys(fields, "private_value")
        uid = write_audit_log(db, category="user_action", action="monitor_rule_reprice",
                              detail={"nested": [private], "enabled": True}, before=private, after=private)
        row = db.fetchone_dict(
            "SELECT detail_json, before_json, after_json FROM audit_logs WHERE log_id=?", [uid],
        )
        assert "enabled" in row["detail_json"] and "private_value" not in str(row)
        assert not any(key in str(row) for key in fields)
    finally:
        db.close()
