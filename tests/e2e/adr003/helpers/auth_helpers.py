"""Authentication, JWT inspection, and RBAC helpers for ADR-003 opaque-box E2E tests."""

from __future__ import annotations

import base64
import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


def auth_headers(token: str) -> dict[str, str]:
    """Return Bearer authorization header for an access token."""
    return {"Authorization": f"Bearer {token}"}


def decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode JWT payload claims without assuming signing secret (opaque-box inspection)."""
    parts = token.split(".")
    if len(parts) != 3:
        raise AssertionError(f"Expected 3-segment JWT, got {len(parts)} segments")
    payload_b64 = parts[1]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    assert isinstance(data, dict)
    return data


def register_trader(
    client: Any,
    username: str | None = None,
    password: str | None = None,
    display_name: str | None = None,
    invite_code: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    """Register a fresh isolated trader user via POST /api/v1/auth/register."""
    uname = (username or f"a3_trader_{uuid.uuid4().hex[:10]}").lower()
    pwd = password or f"Trd!{uuid.uuid4().hex[:12]}"
    body: dict[str, Any] = {
        "username": uname,
        "password": pwd,
        "display_name": display_name or f"测试交易员_{uname[-4:]}",
    }
    if invite_code is not None:
        body["invite_code"] = invite_code

    headers = {"User-Agent": user_agent} if user_agent else {}
    resp = client.post("/api/v1/auth/register", json=body, headers=headers)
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
        "claims": decode_jwt_payload(token),
    }


def login_user(
    client: Any,
    username: str,
    password: str,
    user_agent: str | None = None,
) -> dict[str, Any]:
    """Log in an existing user via POST /api/v1/auth/login."""
    headers = {"User-Agent": user_agent} if user_agent else {}
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers=headers,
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
        "claims": decode_jwt_payload(token),
    }


def login_admin(
    client: Any,
    username: str | None = None,
    password: str | None = None,
    user_agent: str | None = None,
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
            "Admin credentials unavailable; ensure adr003_tmp_env or PGC_E2E_ADMIN_* env vars are set."
        )
    result = login_user(client, uname, pwd, user_agent=user_agent)
    assert result["user"].get("role") == "admin", (
        f"Expected admin role for {uname}, got {result['user']}"
    )
    return result


def create_batch_codes(
    client: Any,
    admin_headers: dict[str, str],
    *,
    code_type: str = "MEMBERSHIP",
    count: int = 1,
    plan_code: str | None = "pro",
    duration_days: int | None = 30,
    max_uses: int = 1,
    expires_at: str | None = None,
    note: str = "adr003-e2e",
) -> dict[str, Any]:
    """Create redemption/invite codes via POST /api/v1/admin/codes/batch and normalize returned codes."""
    payload: dict[str, Any] = {
        "code_type": code_type,
        "count": count,
        "max_uses": max_uses,
        "note": note,
    }
    if code_type == "MEMBERSHIP":
        if plan_code is not None:
            payload["plan_code"] = plan_code
        if duration_days is not None:
            payload["duration_days"] = duration_days
    if expires_at is not None:
        payload["expires_at"] = expires_at

    resp = client.post("/api/v1/admin/codes/batch", headers=admin_headers, json=payload)
    assert resp.status_code in (200, 201), f"Batch code creation failed: {resp.status_code} {resp.text}"
    data = resp.json()
    raw_items = data.get("codes") or data.get("items") or []
    plaintext_codes: list[str] = []
    for entry in raw_items:
        if isinstance(entry, str):
            plaintext_codes.append(entry)
        elif isinstance(entry, dict):
            code_val = entry.get("code") or entry.get("plaintext_code") or entry.get("raw_code") or ""
            if code_val:
                plaintext_codes.append(str(code_val))
    return {"raw": data, "codes": plaintext_codes, "items": raw_items}


def grant_membership(
    client: Any,
    admin_headers: dict[str, str],
    user_id: str,
    *,
    plan_code: str = "pro",
    duration_days: int | None = 30,
    action: str | None = None,
    note: str = "e2e",
) -> dict[str, Any]:
    """Grant, extend, or revoke user membership via POST /api/v1/admin/users/{user_id}/membership."""
    payload: dict[str, Any] = {"plan_code": plan_code, "note": note}
    if duration_days is not None:
        payload["duration_days"] = duration_days
    if action is not None:
        payload["action"] = action
    resp = client.post(
        f"/api/v1/admin/users/{user_id}/membership",
        headers=admin_headers,
        json=payload,
    )
    assert resp.status_code == 200, f"Grant membership failed: {resp.status_code} {resp.text}"
    return resp.json()


def create_announcement(
    client: Any,
    admin_headers: dict[str, str],
    *,
    title: str,
    content: str = "测试公告内容",
    kind: str = "BANNER",
    severity: str = "INFO",
    target_plans: list[str] | None = None,
    status: str = "PUBLISHED",
    starts_at: str | None = None,
    ends_at: str | None = None,
) -> dict[str, Any]:
    """Create an announcement via POST /api/v1/admin/announcements."""
    payload: dict[str, Any] = {
        "title": title,
        "content": content,
        "kind": kind,
        "severity": severity,
        "target_plans": target_plans if target_plans is not None else [],
        "status": status,
    }
    if starts_at is not None:
        payload["starts_at"] = starts_at
    if ends_at is not None:
        payload["ends_at"] = ends_at
    resp = client.post("/api/v1/admin/announcements", headers=admin_headers, json=payload)
    assert resp.status_code in (200, 201), f"Create announcement failed: {resp.status_code} {resp.text}"
    return resp.json()


@contextmanager
def temporary_registration_mode(
    client: Any,
    admin_headers: dict[str, str],
    mode: str,
) -> Iterator[None]:
    """Set registration_mode temporarily and always restore 'open' in finally."""
    resp = client.put(
        "/api/v1/admin/settings",
        headers=admin_headers,
        json={"registration_mode": mode},
    )
    assert resp.status_code == 200, f"Failed to set registration_mode={mode}: {resp.status_code} {resp.text}"
    try:
        yield
    finally:
        client.put(
            "/api/v1/admin/settings",
            headers=admin_headers,
            json={"registration_mode": "open"},
        )


@contextmanager
def temporary_plan_quotas(
    client: Any,
    admin_headers: dict[str, str],
    plan_code: str,
    quota_updates: dict[str, Any],
) -> Iterator[None]:
    """Update plan quotas temporarily and always restore original quotas in finally."""
    plans_resp = client.get("/api/v1/admin/plans", headers=admin_headers)
    assert plans_resp.status_code == 200, plans_resp.text
    raw = plans_resp.json()
    plans_list = raw if isinstance(raw, list) else (raw.get("items") or raw.get("plans") or [])
    orig_plan = next(p for p in plans_list if p.get("plan_code") == plan_code)
    orig_quotas = dict(orig_plan["quotas"])
    new_quotas = {**orig_quotas, **quota_updates}
    upd = client.put(
        f"/api/v1/admin/plans/{plan_code}",
        headers=admin_headers,
        json={"quotas": new_quotas},
    )
    assert upd.status_code == 200, upd.text
    try:
        yield
    finally:
        client.put(
            f"/api/v1/admin/plans/{plan_code}",
            headers=admin_headers,
            json={"quotas": orig_quotas},
        )
