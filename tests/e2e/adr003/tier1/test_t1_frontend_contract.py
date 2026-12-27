"""Tier 1 Feature Tests: Frontend Cleanup, RBAC Guards, 4-Tab /account, 7-Module /admin & Contract (F-A3-07)."""

from __future__ import annotations

import importlib.util
import re

import pytest
from helpers.contract_helpers import (
    REPO_ROOT,
    assert_contract_paths_present,
    load_fixture,
)


def _load_dialog_audit():
    audit_path = REPO_ROOT / "tests" / "e2e" / "helpers" / "dialog_audit.py"
    spec = importlib.util.spec_from_file_location("e2e_dialog_audit", audit_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.find_native_dialog_calls


find_native_dialog_calls = _load_dialog_audit()

WEB_SRC = REPO_ROOT / "apps" / "web" / "src"
API_ROUTES = REPO_ROOT / "services" / "quant-api" / "app" / "routes"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_46_settings_modal_stripped_of_ops_and_llm_controls() -> None:
    """SettingsModal.tsx contains zero sync/systemStatus/agentConfig calls or ops copy."""
    modal_path = WEB_SRC / "components" / "modals" / "SettingsModal.tsx"
    assert modal_path.is_file()
    src = modal_path.read_text(encoding="utf-8")
    removed_markers = load_fixture("seed_vectors.json")["settings_removed_markers"]  # type: ignore[index]
    for marker in removed_markers:
        assert marker not in src, f"SettingsModal.tsx still contains removed ops marker: {marker}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_47_settings_modal_retains_color_scheme_and_viewing_prefs() -> None:
    """SettingsModal.tsx provides 红涨绿跌 / 绿涨红跌 color scheme toggle and viewing preferences."""
    src = (WEB_SRC / "components" / "modals" / "SettingsModal.tsx").read_text(encoding="utf-8")
    assert "红涨绿跌" in src
    assert "绿涨红跌" in src
    assert "看盘偏好" in src


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_48_topbar_menu_has_account_and_admin_role_guard() -> None:
    """TopWorkstationBar.tsx links /account, renames settings entry to 看盘偏好设置, and gates /admin by role."""
    src = (WEB_SRC / "components" / "layout" / "TopWorkstationBar.tsx").read_text(encoding="utf-8")
    assert "看盘偏好设置" in src
    assert "行情源与 AI 模型设置" not in src
    assert "/account" in src
    assert "/admin" in src
    assert 'role === "admin"' in src or "role === 'admin'" in src


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_49_strategy_evolution_panel_guards_non_admin_mutations() -> None:
    """StrategyEvolutionPanel.tsx checks admin role before rendering strategy evolution mutation controls."""
    src = (WEB_SRC / "components" / "screener" / "StrategyEvolutionPanel.tsx").read_text(encoding="utf-8")
    assert "authUser" in src or "useAuthStore" in src
    assert 'role === "admin"' in src or "role === 'admin'" in src or "isAdmin" in src


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_50_account_page_has_four_required_tabs() -> None:
    """/account page & components implement all 4 required self-service tabs."""
    acct_page = WEB_SRC / "app" / "account" / "page.tsx"
    assert acct_page.is_file(), f"Missing {acct_page}"
    acct_files = [acct_page] + list((WEB_SRC / "components" / "account").glob("*.tsx"))
    combined = "\n".join(p.read_text(encoding="utf-8") for p in acct_files if p.is_file())
    tab_labels = load_fixture("seed_vectors.json")["account_tab_labels"]  # type: ignore[index]
    for label in tab_labels:
        assert label in combined, f"Missing /account tab '{label}'"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_51_admin_layout_and_seven_modules_exist_without_market_strip() -> None:
    """/admin layout and 7 module pages exist, enforce admin role, and exclude trading WS/index strip."""
    layout_path = WEB_SRC / "app" / "admin" / "layout.tsx"
    assert layout_path.is_file(), f"Missing {layout_path}"
    layout_src = layout_path.read_text(encoding="utf-8")
    assert "useIntradaySocket" not in layout_src
    assert "返回看盘终端" in layout_src
    assert "admin" in layout_src

    expected_pages = [
        WEB_SRC / "app" / "admin" / "page.tsx",
        WEB_SRC / "app" / "admin" / "users" / "page.tsx",
        WEB_SRC / "app" / "admin" / "ai" / "page.tsx",
        WEB_SRC / "app" / "admin" / "data" / "page.tsx",
        WEB_SRC / "app" / "admin" / "strategy" / "page.tsx",
        WEB_SRC / "app" / "admin" / "content" / "page.tsx",
        WEB_SRC / "app" / "admin" / "ops" / "page.tsx",
    ]
    for p in expected_pages:
        assert p.is_file(), f"Missing admin module page: {p}"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_52_frontend_zero_native_dialogs_and_new_files_under_500_lines() -> None:
    """No alert/confirm/prompt calls in apps/web/src and ADR-003 frontend files remain < 500 lines."""
    for ts_file in WEB_SRC.rglob("*.ts*"):
        if "__tests__" in ts_file.parts:
            continue
        text = ts_file.read_text(encoding="utf-8")
        hits = find_native_dialog_calls(text)
        assert not hits, f"Native browser dialog found in {ts_file}: {hits}"

    for rel in ("app/account", "app/admin", "components/account", "components/admin"):
        folder = WEB_SRC / rel
        if not folder.exists():
            continue
        for fpath in folder.rglob("*.tsx"):
            line_count = len(fpath.read_text(encoding="utf-8").splitlines())
            assert line_count < 500, f"{fpath} has {line_count} lines (>= 500)"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-07")
def test_t1_53_openapi_contract_and_routes_zero_raw_sql() -> None:
    """packages/api-contract includes ADR-003 paths and app/routes/*.py contain zero raw SQL calls."""
    assert_contract_paths_present(
        [
            "/api/v1/auth/public-config",
            "/api/v1/account/profile",
            "/api/v1/account/password",
            "/api/v1/account/sessions",
            "/api/v1/account/membership",
            "/api/v1/account/redeem",
            "/api/v1/announcements/active",
            "/api/v1/admin/overview",
            "/api/v1/admin/users",
            "/api/v1/admin/plans",
            "/api/v1/admin/codes/batch",
            "/api/v1/admin/logs",
            "/api/v1/admin/logs/export",
            "/api/v1/admin/ai-usage",
            "/api/v1/admin/announcements",
            "/api/v1/admin/settings",
            "/api/v1/admin/ops/overview",
        ]
    )
    sql_call_re = re.compile(r"\.(?:fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany)\s*\(")
    for route_file in API_ROUTES.glob("*.py"):
        src = route_file.read_text(encoding="utf-8")
        assert not sql_call_re.search(src), f"Raw SQL call found in route file {route_file}"
