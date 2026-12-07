"""Authentication and RBAC helpers for opaque-box E2E tests (zero hardcoded credentials)."""

from __future__ import annotations

import os
import uuid
from typing import Any


def auth_headers(token: str) -> dict[str, str]:
    """Return Bearer authorization header for an access token."""
    return {"Authorization": f"Bearer {token}"}


def register_trader(
    client: Any,
    username: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    """Register a fresh isolated trader user via POST /api/v1/auth/register."""
    uname = (username or f"e2e_trader_{uuid.uuid4().hex[:10]}").lower()
    pwd = password or f"Trd!{uuid.uuid4().hex[:12]}"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": uname,
            "password": pwd,
            "display_name": f"E2E {uname}",
        },
    )
    assert resp.status_code in (200, 201), (
        f"Expected register 200/201 for {uname}, got {resp.status_code}: {resp.text}"
    )
    data = resp.json()
    token = data["access_token"]
    return {
        "username": uname,
        "password": pwd,
        "access_token": token,
        "user": data["user"],
        "headers": auth_headers(token),
    }


def login_user(client: Any, username: str, password: str) -> dict[str, Any]:
    """Log in an existing user via POST /api/v1/auth/login."""
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, (
        f"Expected login 200 for {username}, got {resp.status_code}: {resp.text}"
    )
    data = resp.json()
    token = data["access_token"]
    return {
        "username": username,
        "password": password,
        "access_token": token,
        "user": data["user"],
        "headers": auth_headers(token),
    }


def login_admin(
    client: Any,
    username: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    """Log in as the test-configured bootstrap admin user."""
    uname = (
        username
        or os.environ.get("PGC_E2E_ADMIN_USERNAME")
        or os.environ.get("ADMIN_BOOTSTRAP_USERNAME")
        or ""
    ).strip()
    pwd = (
        password
        or os.environ.get("PGC_E2E_ADMIN_PASSWORD")
        or os.environ.get("ADMIN_BOOTSTRAP_PASSWORD")
        or ""
    ).strip()
    if not uname or not pwd:
        raise RuntimeError(
            "Admin credentials unavailable; ensure e2e_tmp_env or PGC_E2E_ADMIN_* env vars are set."
        )
    result = login_user(client, uname, pwd)
    assert result["user"].get("role") == "admin", (
        f"Expected admin role for {uname}, got {result['user']}"
    )
    return result
