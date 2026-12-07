"""Tier 2 Adversarial & Compliance Tests: Admin Guards, Redaction, CSV Sanitization & UI Jargon (F-A3-04, F-A3-05, F-A3-07)."""

from __future__ import annotations

import csv
import io
import os
import re
import uuid
from typing import Any

import pytest
from helpers.auth_helpers import create_batch_codes, login_admin, register_trader
from helpers.contract_helpers import (
    REPO_ROOT,
    extract_items,
    extract_user_facing_ui_text,
    load_fixture,
    scan_forbidden_terms,
)

WEB_SRC = REPO_ROOT / "apps" / "web" / "src"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_28_admin_cannot_disable_or_demote_self(adr003_api_client: Any) -> None:
    """Admin cannot disable own account or demote own role (400/409 self-lockout guard)."""
    admin = login_admin(adr003_api_client)
    uid = admin["user"]["user_id"]

    dis = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "disabled", "reason": "self test"},
    )
    assert dis.status_code in (400, 409), dis.text

    demote = adr003_api_client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin["headers"],
        json={"role": "trader"},
    )
    assert demote.status_code in (400, 409), demote.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_29_admin_cannot_void_already_used_code(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Voiding a single-use code that has already been redeemed returns 409 Conflict."""
    admin = login_admin(adr003_api_client)
    code = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="MEMBERSHIP",
        count=1,
        plan_code="pro",
        duration_days=7,
        max_uses=1,
    )["codes"][0]

    trader_c = make_client()
    trader = register_trader(trader_c)
    assert trader_c.post("/api/v1/account/redeem", headers=trader["headers"], json={"code": code}).status_code == 200

    all_codes = extract_items(adr003_api_client.get("/api/v1/admin/codes", headers=admin["headers"]).json())
    used = [c for c in all_codes if c.get("status") == "USED"]
    assert len(used) >= 1
    void_resp = adr003_api_client.post(
        f"/api/v1/admin/codes/{used[0]['code_id']}/void",
        headers=admin["headers"],
    )
    assert void_resp.status_code == 409, void_resp.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_30_admin_rejects_negative_plan_quotas_and_invalid_membership_grant(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """PUT /admin/plans/{code} rejects negative quotas (400/422); invalid plan grant returns 400/404/422."""
    admin = login_admin(adr003_api_client)
    bad_plan = adr003_api_client.put(
        "/api/v1/admin/plans/pro",
        headers=admin["headers"],
        json={"quotas": {"ai_calls_per_hour": -5}},
    )
    assert bad_plan.status_code in (400, 422), bad_plan.text

    trader = register_trader(make_client())
    bad_grant = adr003_api_client.post(
        f"/api/v1/admin/users/{trader['user']['user_id']}/membership",
        headers=admin["headers"],
        json={"plan_code": "ultra_diamond", "duration_days": 30},
    )
    assert bad_grant.status_code in (400, 404, 422), bad_grant.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_31_admin_batch_codes_membership_validates_plan_and_positive_days(adr003_api_client: Any) -> None:
    """POST /admin/codes/batch for MEMBERSHIP rejects missing plan_code or duration_days <= 0."""
    admin = login_admin(adr003_api_client)
    r1 = adr003_api_client.post(
        "/api/v1/admin/codes/batch",
        headers=admin["headers"],
        json={"code_type": "MEMBERSHIP", "count": 1, "duration_days": 30},
    )
    assert r1.status_code in (400, 422)

    r2 = adr003_api_client.post(
        "/api/v1/admin/codes/batch",
        headers=admin["headers"],
        json={"code_type": "MEMBERSHIP", "count": 1, "plan_code": "pro", "duration_days": 0},
    )
    assert r2.status_code in (400, 422)


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_32_admin_unknown_user_and_session_return_404(adr003_api_client: Any) -> None:
    """Admin operations targeting nonexistent user_id or session_id return 404."""
    admin = login_admin(adr003_api_client)
    missing_uid = f"usr-{uuid.uuid4().hex[:10]}"
    assert adr003_api_client.get(f"/api/v1/admin/users/{missing_uid}", headers=admin["headers"]).status_code == 404
    assert (
        adr003_api_client.post(
            f"/api/v1/admin/users/{missing_uid}/force-logout",
            headers=admin["headers"],
        ).status_code
        == 404
    )
    assert (
        adr003_api_client.delete(
            f"/api/v1/admin/users/{admin['user']['user_id']}/sessions/{uuid.uuid4()}",
            headers=admin["headers"],
        ).status_code
        == 404
    )


@pytest.mark.tier2
@pytest.mark.feature("F-A3-04")
def test_t2_33_admin_codes_list_never_leaks_plaintext_or_hash(adr003_api_client: Any) -> None:
    """GET /api/v1/admin/codes returns masked code_display only, never plaintext code or raw SHA-256 code_hash."""
    admin = login_admin(adr003_api_client)
    codes = create_batch_codes(
        adr003_api_client,
        admin["headers"],
        code_type="INVITE",
        count=1,
        max_uses=1,
    )["codes"]
    raw_code = codes[0]
    resp = adr003_api_client.get("/api/v1/admin/codes", headers=admin["headers"])
    assert resp.status_code == 200
    assert raw_code not in resp.text
    for item in extract_items(resp.json()):
        assert "code_hash" not in item


@pytest.mark.tier2
@pytest.mark.feature("F-A3-05")
def test_t2_34_audit_redaction_recursively_masks_nested_sensitive_keys(adr003_api_client: Any) -> None:
    """Secret redactor recursively masks nested password/token/api_key/secret/cookie/authorization keys."""
    if not os.environ.get("PGC_E2E_API_URL"):
        from app.domains.audit.redaction import redact_sensitive_fields

        secret_token = "tok_" + uuid.uuid4().hex
        nested = {
            "user": {"password": secret_token, "Authorization": f"Bearer {secret_token}"},
            "items": [{"llm_api_key": secret_token, "safe": "ok"}],
            "Cookie": f"pgc_access_token={secret_token}",
        }
        redacted = redact_sensitive_fields(nested)
        assert secret_token not in str(redacted)
        assert "***REDACTED***" in str(redacted)
        assert redacted["items"][0]["safe"] == "ok"
        return

    admin = login_admin(adr003_api_client)
    secret_val = "sk-nested-" + uuid.uuid4().hex
    adr003_api_client.put(
        "/api/v1/admin/settings",
        headers=admin["headers"],
        json={"llm_config": {"api_key": secret_val, "model": "deepseek-chat"}},
    )
    logs_text = adr003_api_client.get("/api/v1/admin/logs", headers=admin["headers"]).text
    assert secret_val not in logs_text
    assert "***REDACTED***" in logs_text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-05")
def test_t2_35_audit_csv_export_neutralizes_formula_injection_payloads(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """CSV export prefixes formula payloads (=, +, -, @, tab) so Excel/Sheets cannot execute them."""
    admin = login_admin(adr003_api_client)
    payloads = load_fixture("seed_vectors.json")["csv_formula_payloads"]  # type: ignore[index]
    trader = register_trader(make_client())
    for p in payloads:
        adr003_api_client.patch(
            f"/api/v1/admin/users/{trader['user']['user_id']}",
            headers=admin["headers"],
            json={"admin_note": p},
        )

    csv_resp = adr003_api_client.get(
        "/api/v1/admin/logs/export",
        headers=admin["headers"],
        params={"category": "admin_action"},
    )
    assert csv_resp.status_code == 200
    text = csv_resp.content.decode("utf-8-sig")
    assert trader["user"]["user_id"] in text
    assert any(marker in text for marker in ("CMD()", "SUM(1,1)"))
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    assert len(rows) >= 2
    plain_neg_num_re = re.compile(r"^-\d+(?:\.\d+)?$")
    for row in rows[1:]:
        for cell in row:
            if not cell:
                continue
            if cell[0] in ("\t", "\r", "\n"):
                raise AssertionError(f"Unescaped leading whitespace/control prefix in CSV export: {cell!r}")
            stripped = cell.lstrip("\t\r\n ")
            if stripped.startswith(("=", "+", "@")) or (
                stripped.startswith("-") and not plain_neg_num_re.match(stripped)
            ):
                raise AssertionError(f"Unescaped formula injection cell in CSV export: {cell!r}")


@pytest.mark.tier2
@pytest.mark.feature("F-A3-05")
def test_t2_36_high_frequency_market_gets_never_written_to_audit_logs(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """High-frequency market/screener/themes GET polling must NEVER write rows to audit_logs."""
    client = make_client()
    trader = register_trader(client)
    for path in (
        "/api/v1/market/kline/600410.SH",
        "/api/v1/market/search?q=600",
        "/api/v1/overview/rolling20d",
        "/api/v1/screener/volume",
        "/api/v1/themes/anomalies",
    ):
        assert client.get(path, headers=trader["headers"]).status_code == 200

    admin = login_admin(adr003_api_client)
    logs = extract_items(
        adr003_api_client.get(
            "/api/v1/admin/logs",
            headers=admin["headers"],
            params={"actor": trader["username"]},
        ).json()
    )
    for entry in logs:
        action = str(entry.get("action") or "")
        assert "kline" not in action and "market_search" not in action and "rolling20d" not in action


@pytest.mark.tier2
@pytest.mark.feature("F-A3-05")
def test_t2_37_admin_reset_password_never_leaks_temp_password_in_audit_logs(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin reset-password writes admin_action audit log without leaking the temporary password."""
    trader = register_trader(make_client())
    admin = login_admin(adr003_api_client)
    temp_pwd = "TempSecret!" + uuid.uuid4().hex[:8]
    r = adr003_api_client.post(
        f"/api/v1/admin/users/{trader['user']['user_id']}/reset-password",
        headers=admin["headers"],
        json={"new_password": temp_pwd},
    )
    assert r.status_code == 200
    logs_resp = adr003_api_client.get(
        "/api/v1/admin/logs",
        headers=admin["headers"],
        params={"target_user_id": trader["user"]["user_id"]},
    )
    assert temp_pwd not in logs_resp.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-05")
def test_t2_38_admin_settings_llm_api_key_never_echoed_in_get_or_audit(adr003_api_client: Any) -> None:
    """LLM API key set via PUT /admin/settings never appears in GET /admin/settings, /logs, or /logs/export."""
    admin = login_admin(adr003_api_client)
    secret_key = "sk-audit-guard-" + uuid.uuid4().hex
    assert (
        adr003_api_client.put(
            "/api/v1/admin/settings",
            headers=admin["headers"],
            json={"llm_config": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": secret_key}},
        ).status_code
        == 200
    )
    assert secret_key not in adr003_api_client.get("/api/v1/admin/settings", headers=admin["headers"]).text
    assert secret_key not in adr003_api_client.get("/api/v1/admin/logs", headers=admin["headers"]).text
    assert secret_key not in adr003_api_client.get("/api/v1/admin/logs/export", headers=admin["headers"]).text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-07")
def test_t2_39_user_facing_ui_zero_prohibited_jargon_scan() -> None:
    """User-facing UI directories contain zero prohibited tech/vendor/A-share jargon in JSX text & labels."""
    dirs = [
        WEB_SRC / "app" / "(terminal)",
        WEB_SRC / "app" / "account",
        WEB_SRC / "app" / "login",
        WEB_SRC / "app" / "register",
        WEB_SRC / "components" / "account",
        WEB_SRC / "components" / "auth",
        WEB_SRC / "components" / "modals",
        WEB_SRC / "components" / "layout",
    ]
    violations: list[str] = []
    for d in dirs:
        if not d.exists():
            continue
        for fpath in sorted(d.rglob("*.tsx")):
            ui_text = extract_user_facing_ui_text(fpath.read_text(encoding="utf-8"))
            hits = scan_forbidden_terms(ui_text, scope="cn_a")
            if hits:
                violations.append(f"{fpath.relative_to(REPO_ROOT)}: {hits}")
    assert not violations, "Prohibited jargon found in user-facing UI:\n" + "\n".join(violations)


@pytest.mark.tier2
@pytest.mark.feature("F-A3-07")
def test_t2_40_backend_adr003_files_under_500_lines_and_routes_zero_sql() -> None:
    """All ADR-003 backend domain/route modules stay strictly < 500 lines and routes contain zero raw SQL."""
    api_app = REPO_ROOT / "services" / "quant-api" / "app"
    for sub in ("domains/audit", "domains/membership", "domains/account", "domains/announcements", "domains/admin"):
        d = api_app / sub
        if not d.exists():
            continue
        for py in d.rglob("*.py"):
            lines = len(py.read_text(encoding="utf-8").splitlines())
            assert lines < 500, f"{py} exceeds 500-line limit ({lines})"

    sql_re = re.compile(r"\.(?:fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany)\s*\(")
    for route_py in (api_app / "routes").glob("*.py"):
        assert not sql_re.search(route_py.read_text(encoding="utf-8")), f"Raw SQL in {route_py}"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-07")
def test_t2_41_settings_modal_zero_legacy_api_calls_or_ops_copy() -> None:
    """SettingsModal.tsx has zero legacy ops API invocations or ops wording."""
    src = (WEB_SRC / "components" / "modals" / "SettingsModal.tsx").read_text(encoding="utf-8")
    for forbidden in ("systemStatus", "syncDirectory", "triggerSync", "agentConfig", "updateAgentConfig", "离线演示模式"):
        assert forbidden not in src


@pytest.mark.tier2
@pytest.mark.feature("F-A3-07")
def test_t2_42_globals_css_defines_red_up_green_down_tokens() -> None:
    """globals.css defines --up-rgb / --down-rgb defaults and supports color scheme switching."""
    css = (WEB_SRC / "app" / "globals.css").read_text(encoding="utf-8")
    assert "--up-rgb: 242 54 69" in css
    assert "--down-rgb: 8 153 129" in css
    assert "green-up" in css or (WEB_SRC / "components" / "modals" / "SettingsModal.tsx").read_text(encoding="utf-8").find("green-up") != -1


@pytest.mark.tier2
@pytest.mark.feature("F-A3-07")
def test_t2_43_auth_split_screen_handles_public_config_and_must_change_password() -> None:
    """AuthSplitScreen.tsx queries public-config, supports invite_code/closed states, and handles must_change_password."""
    src = (WEB_SRC / "components" / "auth" / "AuthSplitScreen.tsx").read_text(encoding="utf-8")
    assert "public-config" in src or "publicConfig" in src
    assert "invite_code" in src or "inviteCode" in src
    assert "must_change_password" in src
