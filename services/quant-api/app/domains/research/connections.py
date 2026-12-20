"""A member may authorize exactly one provisioned research destination. No credential enters OLTP."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.membership.activation import lock_owner
from app.domains.monitor.preferences import Row, utcnow
from app.domains.research.spec import fingerprint
from app.storage.duckdb_client import DuckDBClient

Provider = Literal["personal", "private", "platform"]


@dataclass(repr=False, frozen=True)
class Route:
    base: str
    model: str
    secret: str
    kind: Provider = "platform"
    permission: int = 0
    protocol: str = "openai"

    def signature(self) -> str:
        if self.kind == "platform":
            return fingerprint([self.base, self.model] + ([self.protocol] if self.protocol != "openai" else []))
        return fingerprint([self.base, self.model, self.kind, self.permission])


class ServiceAccess(BaseModel):
    kind: Literal["personal", "private"] | None
    state: Literal["authorized", "unavailable", "unconfirmed", "revoked", "changed"]
    version: str
    can_revoke: bool
    active_tasks: int


class Permission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    allow: bool
    confirmed: bool


def provisioned(owner: str) -> Route | None:
    secret = get_settings().personal_research_routes
    if not secret or not owner or owner == "user-demo-trader":
        return None
    try:
        item = json.loads(secret.get_secret_value())[owner]
        base, model, key = [
            str(item[k]).strip() if isinstance(item[k], str) else "" for k in ("base_url", "model", "api_key")
        ]
        kind = item.get("kind", "personal")
        url = urlsplit(base)
        if (
            kind not in ("private", "personal")
            or url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or not key
            or not model
            or url.port == 0
            or any(c in base + key + model for c in "\r\n")
        ):
            return None
    except (TypeError, LookupError, ValueError, AttributeError):
        return None
    return Route(base.rstrip("/"), model, key, kind)


def _latest(db: DuckDBClient, owner: str) -> Row:
    return (
        db.fetchone_dict(
            """SELECT revision,enabled,route_fingerprint,service_type
        FROM user_research_access WHERE user_id=? ORDER BY revision DESC LIMIT 1""",
            [owner],
        )
        or {}
    )


def personal_route(db: DuckDBClient, owner: str) -> Route | None:
    service = provisioned(owner)
    if not service:
        return None
    saved = _latest(db, owner)
    if not saved.get("enabled") or saved.get("route_fingerprint") != service.signature():
        return None
    return Route(service.base, service.model, service.secret, service.kind, saved["revision"])


def _active(db: DuckDBClient, owner: str) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT * FROM user_research_jobs
        WHERE user_id=? AND status IN ('queued','running') ORDER BY job_id""",
        [owner],
    )
    return [r for r in rows if json.loads(r["spec"])["scope"]["provider"] == "personal"]


def status(db: DuckDBClient, owner: str) -> ServiceAccess:
    saved = _latest(db, owner)
    service = provisioned(owner)
    signature = service.signature() if service else None
    active = _active(db, owner)
    version = fingerprint(
        [owner, saved.get("revision"), signature, [(r["job_id"], r["revision"]) for r in active]]
    )
    return ServiceAccess(
        kind=service.kind if service else None,
        state="unavailable"
        if not service
        else "unconfirmed"
        if not saved
        else "revoked"
        if not saved["enabled"]
        else "changed"
        if signature != saved["route_fingerprint"]
        else "authorized",
        version=version,
        active_tasks=len(active),
        can_revoke=bool(saved.get("enabled") or active),
    )


def update(db: DuckDBClient, owner: str, change: Permission) -> ServiceAccess:
    from app.domains.research import billing, workspace

    if not change.confirmed:
        raise HTTPException(422, "请核对研究服务和受影响的任务后再确认")
    with db.oltp_transaction() as tx:
        lock_owner(tx, owner)
        before = status(tx, owner)
        if before.version != change.version:
            raise HTTPException(409, "服务或任务状态有变，请刷新后核对")
        service = provisioned(owner)
        if change.allow and not service:
            raise HTTPException(409, "尚无可授权的个人服务")
        if change.allow and before.state == "authorized":
            return before
        now = utcnow()
        rev = _latest(tx, owner).get("revision", 0) + 1
        active = _active(tx, owner)
        if not tx.execute_returning_one(
            """INSERT INTO user_research_access(user_id,revision,enabled,service_type,route_fingerprint,recorded_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(user_id,revision) DO NOTHING RETURNING revision""",
            [
                owner,
                rev,
                change.allow,
                service.kind if service else "personal",
                service.signature() if change.allow and service else None,
                now,
            ],
        ):
            raise HTTPException(409, "已有新的选择，请刷新后核对")
        # Never transfer a previously authorized recurring task to a different instance.
        for row in active:
            workspace.change(tx, row, "pause", now, status="paused", issue="owner_paused")
            billing.refund(tx, row, "owner_paused", now)
        write_audit_log(
            tx,
            category="user_action",
            action="research_authorization",
            actor_user_id=owner,
            resource_type="research_service",
            resource_id=owner,
            detail={"enabled": change.allow, "paused": len(active), "revision": rev},
        )
    return status(db, owner)
