"""M4 Tests: Admin Settings/Ops/US Universe Mount, Legacy Route Audit, M3 Cleanups & Contract."""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.membership.plans_service import ensure_default_membership_plans
from app.infra.oltp_store import classify_sql_layer, translate_duckdb_sql_to_postgres
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]


@pytest.fixture()
def client_and_db(tmp_path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "m4_ops.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    ensure_default_membership_plans(db)
    app = create_app()
    with TestClient(app) as c:
        yield c, db
    reset_db_singleton(None)
    reset_redis_runtime(None)


def _create_user_and_headers(
    db: DuckDBClient,
    *,
    username: str,
    role: str = "trader",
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
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    token = create_access_token(
        AuthUser(user_id=uid, username=username, display_name=username, role=role),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return uid, {"Authorization": f"Bearer {token}"}


def _assert_finite(obj: Any) -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float found: {obj}"
    elif isinstance(obj, dict):
        for v in obj.values():
            _assert_finite(v)
    elif isinstance(obj, list):
        for v in obj:
            _assert_finite(v)


def test_m4_admin_settings_partial_update_secret_preservation_and_redaction(client_and_db) -> None:
    client, db = client_and_db
    _, trader_h = _create_user_and_headers(db, username="ops_trader", role="trader")
    _, admin_h = _create_user_and_headers(db, username="ops_admin", role="admin")

    assert client.get("/api/v1/admin/settings").status_code == 401
    assert client.get("/api/v1/admin/settings", headers=trader_h).status_code == 403

    # Validation rejections
    assert client.put("/api/v1/admin/settings", headers=admin_h, json={"registration_mode": "everyone"}).status_code == 422
    assert client.put("/api/v1/admin/settings", headers=admin_h, json={"audit_retention_days": True}).status_code == 422
    assert client.put("/api/v1/admin/settings", headers=admin_h, json={"audit_retention_days": 5}).status_code == 422

    secret = "sk-m4-secret-" + uuid.uuid4().hex
    put_r = client.put(
        "/api/v1/admin/settings",
        headers=admin_h,
        json={
            "registration_mode": "invite_only",
            "allow_guest_workspace": True,
            "audit_retention_days": 180,
            "llm_config": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": secret},
        },
    )
    assert put_r.status_code == 200, put_r.text
    assert secret not in put_r.text
    assert put_r.json()["llm_config"]["llm_configured"] is True

    # Partial update omitting llm_config preserves existing llm_config and api_key
    partial1 = client.put("/api/v1/admin/settings", headers=admin_h, json={"audit_retention_days": 120})
    assert partial1.status_code == 200
    assert partial1.json()["registration_mode"] == "invite_only"
    assert partial1.json()["allow_guest_workspace"] is True
    assert client.get("/api/v1/watchlist").status_code == 200
    disable_guest = client.put("/api/v1/admin/settings", headers=admin_h, json={"allow_guest_workspace": False})
    assert disable_guest.json()["allow_guest_workspace"] is False
    assert client.get("/api/v1/watchlist").status_code == 401
    assert partial1.json()["audit_retention_days"] == 120
    assert partial1.json()["llm_config"]["llm_configured"] is True

    # Sending "***REDACTED***" preserves existing api_key
    partial2 = client.put(
        "/api/v1/admin/settings",
        headers=admin_h,
        json={"llm_config": {"model": "deepseek-reasoner", "api_key": "***REDACTED***"}},
    )
    assert partial2.status_code == 200
    assert partial2.json()["llm_config"]["model"] == "deepseek-reasoner"
    assert partial2.json()["llm_config"]["llm_configured"] is True

    # Audit logs and CSV export never echo secret and show ***REDACTED***
    logs_r = client.get("/api/v1/admin/logs", headers=admin_h, params={"category": "admin_action"})
    assert logs_r.status_code == 200
    assert secret not in logs_r.text
    assert "***REDACTED***" in logs_r.text

    csv_r = client.get("/api/v1/admin/logs/export", headers=admin_h, params={"category": "admin_action"})
    assert csv_r.status_code == 200
    csv_text = csv_r.content.decode("utf-8-sig")
    assert secret not in csv_text
    assert "***REDACTED***" in csv_text

    # Clearing api_key via empty string "" resets llm_configured
    cleared = client.put("/api/v1/admin/settings", headers=admin_h, json={"llm_config": {"api_key": ""}})
    assert cleared.status_code == 200
    assert cleared.json()["llm_config"]["llm_configured"] is False


def test_m4_admin_ops_overview_and_us_universe_mount_with_audit(client_and_db) -> None:
    client, db = client_and_db
    _, trader_h = _create_user_and_headers(db, username="ops_u_trader", role="trader")
    _, admin_h = _create_user_and_headers(db, username="ops_u_admin", role="admin")

    assert client.get("/api/v1/admin/ops/overview").status_code == 401
    assert client.get("/api/v1/admin/ops/overview", headers=trader_h).status_code == 403
    assert client.get("/api/v1/admin/ops/us-universe", headers=trader_h).status_code == 403

    ov = client.get("/api/v1/admin/ops/overview", headers=admin_h)
    assert ov.status_code == 200, ov.text
    ov_data = ov.json()
    _assert_finite(ov_data)
    assert ov_data["us_universe_total"] >= 25
    assert ov_data["oltp_backend"] in ("duckdb", "postgresql")
    assert "table_counts" in ov_data and "settings" in ov_data

    # US Universe CRUD through /admin/ops/us-universe
    up = client.post(
        "/api/v1/admin/ops/us-universe",
        headers=admin_h,
        json={"symbol": "SOXL", "name_cn": "三倍做多半导体ETF", "sector": "半导体ETF", "asset_class": "ETF", "enabled": True, "sort_order": 99},
    )
    assert up.status_code == 200, up.text
    assert up.json()["symbol"] == "SOXL"

    pt = client.patch("/api/v1/admin/ops/us-universe/SOXL", headers=admin_h, json={"enabled": False})
    assert pt.status_code == 200
    assert pt.json()["enabled"] is False

    dl = client.delete("/api/v1/admin/ops/us-universe/SOXL", headers=admin_h)
    assert dl.status_code == 200
    assert dl.json()["deleted"] is True

    logs = client.get("/api/v1/admin/logs", headers=admin_h, params={"category": "admin_action", "action": "us_universe_delete"}).json()["items"]
    assert len(logs) >= 1
    assert logs[0]["before_json"] is not None and logs[0]["after_json"] is not None


def test_m4_existing_admin_routes_emit_admin_action_audit(demo_market_data, client_and_db) -> None:
    client, db = client_and_db
    _, admin_h = _create_user_and_headers(db, username="legacy_audit_admin", role="admin")

    secret = "sk-legacy-" + uuid.uuid4().hex
    assert client.put("/api/v1/agents/config", headers=admin_h, json={"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": secret}).status_code == 200
    assert client.post("/api/v1/screener/refresh", headers=admin_h).status_code == 200
    assert client.post("/api/v1/intel/refresh", headers=admin_h, json={"mode": "intraday"}).status_code == 200
    assert client.post("/api/v1/market/sync-directory", headers=admin_h).status_code == 200
    assert client.post("/api/v1/system/sync", headers=admin_h).status_code == 200
    assert client.post("/api/v1/system/reseed", headers=admin_h).status_code == 200
    assert client.post("/api/v1/system/import-snapshot", headers=admin_h, json={"market_pulse_daily": [], "sector_anomalies": [], "intraday_vwap_bars": []}).status_code == 200

    evo_r = client.post("/api/v1/strategy/evolution/run", headers=admin_h, json={"days": 20, "hydrate_remote": False, "polish_with_llm": False})
    assert evo_r.status_code == 200
    proposals = evo_r.json().get("evolution", {}).get("proposals") or []
    if proposals:
        pid = proposals[0]["proposal_id"]
        assert client.post(f"/api/v1/strategy/evolution/proposals/{pid}/action", headers=admin_h, json={"action": "dismiss"}).status_code == 200
    versions = evo_r.json().get("evolution", {}).get("version_tree") or []
    if versions:
        vid = versions[0]["version_id"]
        assert client.post(f"/api/v1/strategy/versions/{vid}/rollback", headers=admin_h).status_code == 200

    # Clear key so global state stays clean
    client.put("/api/v1/agents/config", headers=admin_h, json={"api_key": ""})

    logs_r = client.get("/api/v1/admin/logs", headers=admin_h, params={"category": "admin_action", "limit": 100})
    assert logs_r.status_code == 200
    assert secret not in logs_r.text
    actions = {item["action"] for item in logs_r.json()["items"]}
    for expected in ("llm_config_update", "screener_refresh", "intel_refresh", "market_sync_trigger", "system_reseed", "snapshot_import", "strategy_evolution_run"):
        assert expected in actions


def test_m4_followups_m3_schemas_and_optional_themes_trade_date(client_and_db) -> None:
    client, db = client_and_db
    uid, trader_h = _create_user_and_headers(db, username="m3_followup_u", role="trader")
    _, admin_h = _create_user_and_headers(db, username="m3_followup_admin", role="admin")

    # Reject bool in PlanUpdateRequest.quotas
    bad_bool = client.put("/api/v1/admin/plans/pro", headers=admin_h, json={"quotas": {"ai_calls_per_hour": True}})
    assert bad_bool.status_code == 422

    # QuotaOverrideItem.quota_key max_length=48
    too_long = client.put(
        f"/api/v1/admin/users/{uid}/quota-overrides",
        headers=admin_h,
        json={"overrides": [{"quota_key": "k" * 49, "value": 10}]},
    )
    assert too_long.status_code == 422

    exact_48 = client.put(
        f"/api/v1/admin/users/{uid}/quota-overrides",
        headers=admin_h,
        json={"overrides": [{"quota_key": "k" * 48, "value": 10}]},
    )
    assert exact_48.status_code == 200

    # GET /api/v1/themes/anomalies works WITHOUT trade_date and still supports explicit trade_date
    r_auto = client.get("/api/v1/themes/anomalies", headers=trader_h)
    assert r_auto.status_code == 200, r_auto.text
    assert r_auto.json()["trade_date"]
    r_explicit = client.get("/api/v1/themes/anomalies", headers=trader_h, params={"trade_date": "2026-11-27", "kind": "ALL"})
    assert r_explicit.status_code == 200
    assert r_explicit.json()["trade_date"] == "2026-11-27"


def test_m4_pg_sql_translation_file_sizes_zero_route_sql_and_openapi_sync() -> None:
    # 1. PG SQL translation & pure-OLTP check for M4 statements
    m4_sqls = [
        ("INSERT INTO ai_usage_events (usage_id, user_id, agent_role, symbol, engine_mode, model_name, status, latency_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", ["u1", None, "analyst", "600410.SH", "量化引擎", "", "OK", 12, "2026-12-02"]),
        ("SELECT usage_id, user_id, agent_role, symbol, engine_mode, model_name, status, latency_ms, created_at FROM ai_usage_events WHERE created_at >= ? ORDER BY created_at DESC", ["2026-11-18"]),
        ("SELECT announcement_id, title, content, kind, severity, target_plans_json, status, starts_at, ends_at, created_at, updated_at FROM announcements WHERE status = 'PUBLISHED' AND (starts_at IS NULL OR starts_at <= ?) AND (ends_at IS NULL OR ends_at > ?)", ["2026-12-02", "2026-12-02"]),
        ("INSERT OR REPLACE INTO announcement_reads (user_id, announcement_id, read_at) VALUES (?, ?, ?)", ["u1", "ann-1", "2026-12-02"]),
        ("SELECT COUNT(*) FROM us_universe_symbols WHERE enabled = TRUE", []),
        ("SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status = 'PROPOSED'", []),
    ]
    for sql, params in m4_sqls:
        assert classify_sql_layer(sql) == "oltp", f"Expected pure-oltp for: {sql}"
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        assert "?" not in pg_sql
        assert len(binds) == len(params)
        if "INSERT OR REPLACE" in sql.upper():
            assert "ON CONFLICT (user_id, announcement_id) DO UPDATE SET" in pg_sql

    # 2. All ADR-003 & touched files < 500 lines and zero raw SQL in routes
    app_root = SERVICE_ROOT / "app"
    for rel in ("domains/admin", "domains/announcements", "domains/audit", "domains/membership", "domains/account", "routes"):
        for py_file in (app_root / rel).rglob("*.py"):
            line_cnt = len(py_file.read_text(encoding="utf-8").splitlines())
            assert line_cnt < 500, f"{py_file} exceeds 500 lines ({line_cnt})"

    for extra in ("services/agent_service.py", "domains/intel/clip_service.py", "domains/copilot/us_copilot_service.py"):
        p = app_root / extra
        assert len(p.read_text(encoding="utf-8").splitlines()) < 500, f"{p} exceeds 500 lines"

    sql_re = re.compile(r"\.(?:fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany)\s*\(")
    for route_py in (app_root / "routes").glob("*.py"):
        assert not sql_re.search(route_py.read_text(encoding="utf-8")), f"Raw SQL in {route_py}"

    # 3. OpenAPI + TS contract sync check
    chk = subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--check"],
        cwd=str(SERVICE_ROOT),
        capture_output=True,
        text=True,
    )
    assert chk.returncode == 0, f"OpenAPI drift: {chk.stdout}\n{chk.stderr}"

    openapi_data = json.loads((REPO_ROOT / "packages" / "api-contract" / "openapi.json").read_text(encoding="utf-8"))
    for p in (
        "/api/v1/announcements/active",
        "/api/v1/announcements/{announcement_id}/read",
        "/api/v1/admin/announcements",
        "/api/v1/admin/announcements/{announcement_id}",
        "/api/v1/admin/ai-usage",
        "/api/v1/admin/settings",
        "/api/v1/admin/ops/overview",
        "/api/v1/admin/ops/us-universe",
    ):
        assert p in openapi_data["paths"], f"Missing M4 path in openapi.json: {p}"
