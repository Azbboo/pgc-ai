"""Shared E2E helper package for PGC-AI Phase U1-U4."""

from helpers.auth_helpers import auth_headers, login_admin, login_user, register_trader
from helpers.contract_helpers import (
    assert_contract_paths_present,
    assert_no_nan_inf,
    load_fixture,
    load_openapi_contract,
    scan_forbidden_terms,
    validate_occ_symbol,
)
from helpers.server_harness import (
    get_api_url,
    get_web_url,
    get_ws_us_options_url,
    is_live_browser_enabled,
    run_browser_scenario,
)

__all__ = [
    "assert_contract_paths_present",
    "assert_no_nan_inf",
    "auth_headers",
    "get_api_url",
    "get_web_url",
    "get_ws_us_options_url",
    "is_live_browser_enabled",
    "load_fixture",
    "load_openapi_contract",
    "login_admin",
    "login_user",
    "register_trader",
    "run_browser_scenario",
    "scan_forbidden_terms",
    "validate_occ_symbol",
]
