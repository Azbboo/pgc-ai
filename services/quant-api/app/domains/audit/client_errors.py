"""Authenticated frontend diagnostics stored in the existing audit ledger."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.auth.security import AuthUser
from app.domains.audit.logger import write_audit_log
from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

ClientErrorSource = Literal["error_boundary", "window_error", "unhandled_rejection"]
_ACTION = "client_runtime_error"
_JWT = re.compile(r"eyJ[\w.-]+")
_BEARER = re.compile(r"(?i)\bbearer\s+[^\s,;&]+")
_HOOK = re.compile(r"(?i)(/hooks?/)[^\s?#]+")
_URL_QUERY = re.compile(r"""((?:https?://|/)[^\s?#'"]*)[?#][^\s'"]*""")


class ClientErrorReportRequest(BaseModel):
    route: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=300)
    stack_summary: str = Field(default="", max_length=600)
    source: ClientErrorSource = "error_boundary"
    app_version: str = Field(default="", max_length=40)


class ClientErrorReportResponse(BaseModel):
    accepted: bool


class ClientErrorItem(BaseModel):
    event_id: str
    created_at: str
    username: str
    route: str
    source: ClientErrorSource
    message: str
    stack_summary: str
    device_label: str
    app_version: str


class ClientErrorListResponse(BaseModel):
    total_24h: int
    items: list[ClientErrorItem]


def _clean(value: str) -> str:
    text = _BEARER.sub(REDACTED_VALUE, value.replace("\x00", ""))
    text = _URL_QUERY.sub(r"\1", text)
    text = _HOOK.sub(r"\1" + REDACTED_VALUE, text)
    return redact_sensitive(_JWT.sub(REDACTED_VALUE, text))


def report_client_error(
    db: DuckDBClient, user: AuthUser, body: ClientErrorReportRequest, *, device_label: str
) -> ClientErrorReportResponse:
    allowed, _, retry = get_redis_runtime().consume_sliding_window(
        f"pgc:telemetry:client-error:{user.user_id}",
        limit=10,
        window_seconds=300,
    )
    if not allowed:
        raise HTTPException(429, "上报过于频繁，请稍后再试", headers={"Retry-After": str(retry)})

    route = _clean(body.route.split("?", 1)[0].split("#", 1)[0].strip()) or "/"
    # resource_id is capped at 64 characters by the shared audit writer.
    detail = {
        "route": route,
        "source": body.source,
        "message": _clean(body.message),
        "stack_summary": _clean(body.stack_summary),
        "app_version": _clean(body.app_version),
        "device_label": _clean(device_label),
    }
    try:
        write_audit_log(
            db,
            category="user_action",
            action=_ACTION,
            actor_user_id=user.user_id,
            actor_username=user.username,
            resource_type="frontend",
            resource_id=route,
            detail=detail,
            required=True,
        )
    except RuntimeError:
        raise HTTPException(503, "暂时无法记录上报") from None
    return ClientErrorReportResponse(accepted=True)


def count_recent_client_errors(db: DuckDBClient) -> int:
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=24)
    return int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM audit_logs WHERE action = ? AND created_at >= ?", [_ACTION, cutoff]
        )
        or 0
    )


def _item(row: dict[str, Any]) -> ClientErrorItem:
    detail = row["detail_json"]
    if isinstance(detail, str):
        detail = json.loads(detail)
    created = row["created_at"]
    if isinstance(created, datetime):
        created = created.replace(tzinfo=UTC).isoformat()
    return ClientErrorItem(
        event_id=str(row["log_id"]),
        created_at=str(created),
        username=row["actor_username"] or "",
        route=detail.get("route") or row["resource_id"],
        source=detail["source"],
        message=detail["message"],
        stack_summary=detail.get("stack_summary", ""),
        device_label=detail.get("device_label", ""),
        app_version=detail.get("app_version", ""),
    )


def list_client_errors(db: DuckDBClient, limit: int) -> ClientErrorListResponse:
    rows = db.fetchall_dicts(
        """SELECT log_id, created_at, actor_username, resource_id, detail_json
           FROM audit_logs WHERE action = ? ORDER BY created_at DESC, log_id DESC LIMIT ?""",
        [_ACTION, limit],
    )
    return ClientErrorListResponse(total_24h=count_recent_client_errors(db), items=[_item(r) for r in rows])
