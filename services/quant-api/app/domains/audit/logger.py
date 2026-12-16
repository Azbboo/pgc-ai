"""Structured audit logger (`audit_logs`) & login history ledger (`login_events`)."""

from __future__ import annotations

import ipaddress
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Request

from app.config import Settings, get_settings
from app.domains.audit.redaction import redact_sensitive, safe_json_dumps
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.audit")

_PRIVATE_TRADING_FIELDS = frozenset({
    "symbol", "symbols", "underlying", "threshold", "previous", "entry_price",
    "exit_price", "exit_reason", "note", "group_name", "author_name",
})


def parse_device_label(user_agent: str | None) -> str:
    """Extract a concise human-readable device label from User-Agent (max 96 chars)."""
    ua = (user_agent or "").strip()
    if not ua:
        return "未知设备"
    low = ua.lower()

    if "iphone" in low or "ipad" in low or "ios" in low:
        os_name = "iOS"
    elif "android" in low:
        os_name = "Android"
    elif "macintosh" in low or "mac os" in low:
        os_name = "macOS"
    elif "windows" in low:
        os_name = "Windows"
    elif "linux" in low:
        os_name = "Linux"
    else:
        os_name = ""

    if "edg/" in low or "edge/" in low:
        client = "Edge"
    elif "chrome/" in low and "chromium" not in low:
        client = "Chrome"
    elif "firefox/" in low:
        client = "Firefox"
    elif "safari/" in low and "chrome/" not in low:
        client = "Safari"
    elif "curl/" in low:
        client = "curl"
    elif "python" in low or "httpx" in low or "testclient" in low:
        client = "API客户端"
    else:
        client = ua.split(" ")[0][:24] if not os_name else "浏览器"

    label = f"{os_name} · {client}" if os_name else client
    return label[:96]


def _valid_ip(raw: str) -> str:
    # Scope IDs are local interface names, not part of a remote client identity.
    if "%" in raw:
        return ""
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError:
        return ""


def _is_trusted_peer(host: str) -> bool:
    if host in {"", "testclient", "localhost"}:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def extract_client_context(
    request: Request | None,
    *,
    settings: Settings | None = None,
) -> dict[str, str]:
    """Extract client IP, User-Agent, and device label safely from a FastAPI Request."""
    if request is None:
        return {"ip_address": "", "user_agent": "", "device_label": ""}
    cfg = settings or get_settings()
    peer_host = request.client.host.strip() if request.client and request.client.host else ""
    ip = peer_host
    if cfg.trust_proxy_headers and _is_trusted_peer(peer_host):
        real = request.headers.getlist("x-real-ip")
        ip = _valid_ip(real[-1]) if real else ""
        if not ip:
            # A proxy appends the observed address after any client-supplied values.
            for header in reversed(request.headers.getlist("x-forwarded-for")):
                for token in reversed(header.split(",")):
                    if ip := _valid_ip(token):
                        break
                if ip:
                    break
    ua = (request.headers.get("user-agent") or "").strip()[:256]
    return {
        "ip_address": (ip or peer_host)[:64],
        "user_agent": ua,
        "device_label": parse_device_label(ua),
    }


def write_login_event(
    db: DuckDBClient,
    *,
    username: str,
    outcome: str,
    user_id: str | None = None,
    failure_reason: str | None = None,
    ip_address: str = "",
    device_label: str = "",
    user_agent: str = "",
    created_at: datetime | None = None,
) -> str:
    """Append an authentication attempt row to `login_events` without crashing primary flow."""
    event_id = str(uuid.uuid4())
    ts = (created_at or datetime.now(UTC)).replace(tzinfo=None)
    try:
        db.execute(
            """
            INSERT INTO login_events (
                event_id, user_id, username, outcome, failure_reason,
                ip_address, device_label, user_agent, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                event_id,
                user_id,
                (username or "").strip()[:64],
                (outcome or "FAILED").strip()[:16],
                (failure_reason or None)[:32] if failure_reason else None,
                (ip_address or "")[:64],
                (device_label or "")[:96],
                (user_agent or "")[:256],
                ts,
            ],
        )
    except Exception as exc:
        logger.warning("Failed to write login_event (%s): %s", outcome, redact_sensitive(exc))
    return event_id


def write_audit_log(
    db: DuckDBClient,
    *,
    category: str,
    action: str,
    actor_user_id: str | None = None,
    actor_username: str = "",
    target_user_id: str | None = None,
    resource_type: str = "",
    resource_id: str = "",
    outcome: str = "SUCCESS",
    ip_address: str = "",
    latency_ms: int | None = None,
    detail: Any = None,
    before: Any = None,
    after: Any = None,
    created_at: datetime | None = None,
    required: bool = False,
) -> str:
    """Persist a redacted structured audit log entry (`auth` / `user_action` / `admin_action`)."""
    log_id = str(uuid.uuid4())
    ts = (created_at or datetime.now(UTC)).replace(tzinfo=None)
    try:
        private = (category or "user_action").strip().lower() == "user_action"
        omit = _PRIVATE_TRADING_FIELDS if private else frozenset()
        detail_json = safe_json_dumps(detail, omit_keys=omit)
        before_json = safe_json_dumps(before, omit_keys=omit)
        after_json = safe_json_dumps(after, omit_keys=omit)
        db.execute(
            """
            INSERT INTO audit_logs (
                log_id, category, action, actor_user_id, actor_username, target_user_id,
                resource_type, resource_id, outcome, ip_address, latency_ms,
                detail_json, before_json, after_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                log_id,
                (category or "user_action").strip()[:24],
                (action or "unknown").strip()[:64],
                actor_user_id,
                (actor_username or "")[:64],
                target_user_id,
                (resource_type or "")[:48],
                (resource_id or "")[:64],
                (outcome or "SUCCESS").strip()[:24],
                (ip_address or "")[:64],
                int(latency_ms) if latency_ms is not None else None,
                detail_json,
                before_json,
                after_json,
                ts,
            ],
        )
    except Exception as exc:
        if required:
            raise RuntimeError("Audit persistence unavailable") from None
        logger.warning("Failed to write audit_log (%s/%s): %s", category, action, redact_sensitive(exc))
    return log_id
