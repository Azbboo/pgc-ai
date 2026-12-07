"""Announcements & In-App Notifications Service (Feature #25, pure-OLTP)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import AuthUser
from app.domains.announcements.helpers import (
    VALID_KINDS,
    VALID_SEVERITIES,
    VALID_STATUSES,
    iso_str,
    now_utc_naive,
    parse_plans_json,
    parse_schedule_bound,
    serialize_admin_row,
    validate_schedule_window,
)
from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import _parse_dt, get_user_entitlement
from app.storage.duckdb_client import DuckDBClient


def list_active_announcements(
    db: DuckDBClient,
    *,
    user: AuthUser | None,
    kind: str | None = None,
) -> dict[str, Any]:
    now = now_utc_naive()
    clauses = [
        "status = 'PUBLISHED'",
        "(starts_at IS NULL OR starts_at <= ?)",
        "(ends_at IS NULL OR ends_at > ?)",
    ]
    params: list[Any] = [now, now]
    if kind and kind.strip():
        clauses.append("UPPER(kind) = ?")
        params.append(kind.strip().upper())

    rows = db.fetchall_dicts(
        f"""
        SELECT announcement_id, title, content, kind, severity, target_plans_json,
               status, starts_at, ends_at, created_at, updated_at
        FROM announcements
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at DESC, announcement_id DESC
        """,
        params,
    )

    caller_plan: str | None = None
    reads_by_ann: dict[str, str | None] = {}
    if user is not None:
        ent = get_user_entitlement(db, user.user_id, role=user.role)
        caller_plan = str(ent.get("plan_code") or "free").strip().lower()
        read_rows = db.fetchall_dicts(
            "SELECT announcement_id, read_at FROM announcement_reads WHERE user_id = ?",
            [user.user_id],
        )
        for rr in read_rows:
            aid = str(rr.get("announcement_id") or "")
            if aid:
                reads_by_ann[aid] = iso_str(rr.get("read_at"))

    items: list[dict[str, Any]] = []
    unread_count = 0
    for r in rows:
        target_plans = parse_plans_json(r.get("target_plans_json"))
        if target_plans and (caller_plan is None or caller_plan not in target_plans):
            continue
        aid = str(r["announcement_id"])
        is_read = aid in reads_by_ann
        if not is_read:
            unread_count += 1
        items.append(
            {
                "announcement_id": aid,
                "title": str(r.get("title") or ""),
                "content": str(r.get("content") or ""),
                "kind": str(r.get("kind") or "INBOX").upper(),
                "severity": str(r.get("severity") or "INFO").upper(),
                "target_plans": target_plans,
                "status": str(r.get("status") or "PUBLISHED").upper(),
                "starts_at": iso_str(r.get("starts_at")),
                "ends_at": iso_str(r.get("ends_at")),
                "is_read": is_read,
                "read_at": reads_by_ann.get(aid),
                "created_at": iso_str(r.get("created_at")),
                "updated_at": iso_str(r.get("updated_at")),
            }
        )

    return {"items": items, "announcements": items, "unread_count": unread_count}


def mark_announcement_read(
    db: DuckDBClient,
    *,
    user_id: str,
    announcement_id: str,
) -> dict[str, Any]:
    existing = db.fetchone_dict(
        "SELECT announcement_id FROM announcements WHERE announcement_id = ?",
        [announcement_id],
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="公告不存在")

    now = now_utc_naive()
    db.execute(
        """
        INSERT OR REPLACE INTO announcement_reads (user_id, announcement_id, read_at)
        VALUES (?, ?, ?)
        """,
        [user_id, announcement_id, now],
    )
    return {
        "status": "ok",
        "announcement_id": announcement_id,
        "is_read": True,
        "read_at": now.isoformat(),
    }


def admin_list_announcements(
    db: DuckDBClient,
    *,
    status_filter: str | None = None,
    kind: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if status_filter and status_filter.strip():
        clauses.append("UPPER(status) = ?")
        params.append(status_filter.strip().upper())
    if kind and kind.strip():
        clauses.append("UPPER(kind) = ?")
        params.append(kind.strip().upper())
    if q and q.strip():
        pat = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(title) LIKE ? OR LOWER(content) LIKE ?)")
        params.extend([pat, pat])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(db.fetch_scalar(f"SELECT COUNT(*) FROM announcements {where_sql}", params) or 0)
    rows = db.fetchall_dicts(
        f"""
        SELECT announcement_id, title, content, kind, severity, target_plans_json,
               status, starts_at, ends_at, created_by, created_at, updated_at
        FROM announcements
        {where_sql}
        ORDER BY created_at DESC, announcement_id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, int(limit), int(offset)],
    )

    read_counts: dict[str, int] = {}
    if rows:
        aids = [str(r["announcement_id"]) for r in rows]
        placeholders = ", ".join("?" for _ in aids)
        rc_rows = db.fetchall_dicts(
            f"SELECT announcement_id, COUNT(*) AS cnt FROM announcement_reads WHERE announcement_id IN ({placeholders}) GROUP BY announcement_id",
            aids,
        )
        read_counts = {str(r["announcement_id"]): int(r.get("cnt") or 0) for r in rc_rows}

    items = [
        serialize_admin_row(r, read_count=read_counts.get(str(r["announcement_id"]), 0))
        for r in rows
    ]
    return {
        "items": items,
        "announcements": items,
        "total": total,
        "limit": int(limit),
        "offset": int(offset),
    }


def admin_create_announcement(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    title: str,
    content: str,
    kind: str = "INBOX",
    severity: str = "INFO",
    target_plans: list[str] | None = None,
    ann_status: str = "DRAFT",
    starts_at: str | None = None,
    ends_at: str | None = None,
    ip_address: str = "",
) -> dict[str, Any]:
    clean_title = title.strip()[:160]
    clean_content = content.strip()
    if not clean_title or not clean_content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="公告标题与正文不能为空")

    clean_kind = kind.strip().upper()
    clean_sev = severity.strip().upper()
    clean_status = ann_status.strip().upper()
    if clean_kind not in VALID_KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效公告类型: {kind}")
    if clean_sev not in VALID_SEVERITIES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效严重级别: {severity}")
    if clean_status not in VALID_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效公告状态: {ann_status}")

    start_dt = parse_schedule_bound(starts_at, "starts_at")
    end_dt = parse_schedule_bound(ends_at, "ends_at")
    validate_schedule_window(start_dt, end_dt)

    plans = parse_plans_json(target_plans or [])
    ann_id = f"ann-{uuid.uuid4().hex[:12]}"
    now = now_utc_naive()

    db.execute(
        """
        INSERT INTO announcements (
            announcement_id, title, content, kind, severity, target_plans_json,
            status, starts_at, ends_at, created_by, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ann_id,
            clean_title,
            clean_content,
            clean_kind,
            clean_sev,
            json.dumps(plans, ensure_ascii=False),
            clean_status,
            start_dt,
            end_dt,
            actor.user_id,
            now,
            now,
        ],
    )

    row = db.fetchone_dict("SELECT * FROM announcements WHERE announcement_id = ?", [ann_id])
    assert row is not None
    created = serialize_admin_row(row, read_count=0)
    audit_action = "announcement_publish" if clean_status == "PUBLISHED" else "announcement_create"
    write_audit_log(
        db,
        category="admin_action",
        action=audit_action,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="announcement",
        resource_id=ann_id,
        ip_address=ip_address,
        before={},
        after=created,
    )
    return created


def admin_update_announcement(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    announcement_id: str,
    fields: dict[str, Any],
    ip_address: str = "",
) -> dict[str, Any]:
    cur_row = db.fetchone_dict(
        "SELECT * FROM announcements WHERE announcement_id = ?",
        [announcement_id],
    )
    if cur_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="公告不存在")

    prev_read_cnt = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM announcement_reads WHERE announcement_id = ?",
            [announcement_id],
        )
        or 0
    )
    before_item = serialize_admin_row(cur_row, read_count=prev_read_cnt)

    next_title = str(cur_row["title"])
    if "title" in fields and fields["title"] is not None:
        next_title = str(fields["title"]).strip()[:160]
        if not next_title:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="公告标题不能为空")

    next_content = str(cur_row["content"])
    if "content" in fields and fields["content"] is not None:
        next_content = str(fields["content"]).strip()
        if not next_content:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="公告正文不能为空")

    next_kind = str(cur_row["kind"]).upper()
    if "kind" in fields and fields["kind"] is not None:
        next_kind = str(fields["kind"]).strip().upper()
        if next_kind not in VALID_KINDS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效公告类型: {next_kind}")

    next_sev = str(cur_row["severity"]).upper()
    if "severity" in fields and fields["severity"] is not None:
        next_sev = str(fields["severity"]).strip().upper()
        if next_sev not in VALID_SEVERITIES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效严重级别: {next_sev}")

    prev_status = str(cur_row["status"]).upper()
    next_status = prev_status
    if "status" in fields and fields["status"] is not None:
        next_status = str(fields["status"]).strip().upper()
        if next_status not in VALID_STATUSES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"无效公告状态: {next_status}")

    next_plans = parse_plans_json(cur_row.get("target_plans_json"))
    if "target_plans" in fields and fields["target_plans"] is not None:
        next_plans = parse_plans_json(fields["target_plans"])

    next_starts = _parse_dt(cur_row.get("starts_at"))
    if "starts_at" in fields:
        next_starts = parse_schedule_bound(fields["starts_at"], "starts_at")

    next_ends = _parse_dt(cur_row.get("ends_at"))
    if "ends_at" in fields:
        next_ends = parse_schedule_bound(fields["ends_at"], "ends_at")

    validate_schedule_window(next_starts, next_ends)
    now = now_utc_naive()

    db.execute(
        """
        UPDATE announcements
        SET title = ?, content = ?, kind = ?, severity = ?, target_plans_json = ?,
            status = ?, starts_at = ?, ends_at = ?, updated_at = ?
        WHERE announcement_id = ?
        """,
        [
            next_title,
            next_content,
            next_kind,
            next_sev,
            json.dumps(next_plans, ensure_ascii=False),
            next_status,
            next_starts,
            next_ends,
            now,
            announcement_id,
        ],
    )

    updated_row = db.fetchone_dict(
        "SELECT * FROM announcements WHERE announcement_id = ?",
        [announcement_id],
    )
    assert updated_row is not None
    after_item = serialize_admin_row(updated_row, read_count=prev_read_cnt)
    audit_action = (
        "announcement_publish"
        if prev_status != "PUBLISHED" and next_status == "PUBLISHED"
        else "announcement_update"
    )
    write_audit_log(
        db,
        category="admin_action",
        action=audit_action,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="announcement",
        resource_id=announcement_id,
        ip_address=ip_address,
        before=before_item,
        after=after_item,
    )
    return after_item


def admin_delete_announcement(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    announcement_id: str,
    ip_address: str = "",
) -> dict[str, Any]:
    cur_row = db.fetchone_dict(
        "SELECT * FROM announcements WHERE announcement_id = ?",
        [announcement_id],
    )
    if cur_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="公告不存在")

    prev_read_cnt = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM announcement_reads WHERE announcement_id = ?",
            [announcement_id],
        )
        or 0
    )
    before_item = serialize_admin_row(cur_row, read_count=prev_read_cnt)

    db.execute("DELETE FROM announcement_reads WHERE announcement_id = ?", [announcement_id])
    db.execute("DELETE FROM announcements WHERE announcement_id = ?", [announcement_id])

    write_audit_log(
        db,
        category="admin_action",
        action="announcement_delete",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="announcement",
        resource_id=announcement_id,
        ip_address=ip_address,
        before=before_item,
        after={},
    )
    return {"deleted": True, "announcement_id": announcement_id}
