"""Admin Audit Logs Query & Formula-Safe CSV Export Service (Feature #23)."""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import AuthUser
from app.domains.audit.logger import write_audit_log
from app.domains.audit.redaction import redact_sensitive
from app.domains.membership.entitlement import _parse_dt
from app.storage.duckdb_client import DuckDBClient

_PLAIN_NEG_NUM_RE = re.compile(r"^-\d+(?:\.\d+)?$")

# All admin readers share this projection, including exports and legacy rows.
ADMIN_LOG_COLUMNS = """
    log_id, created_at, category, action, outcome, actor_user_id, actor_username,
    target_user_id, resource_type, ip_address, latency_ms,
    CASE WHEN lower(trim(category)) = 'user_action' THEN '' ELSE resource_id END AS resource_id,
    CASE WHEN lower(trim(category)) = 'user_action' THEN NULL ELSE detail_json END AS detail_json,
    CASE WHEN lower(trim(category)) = 'user_action' THEN NULL ELSE before_json END AS before_json,
    CASE WHEN lower(trim(category)) = 'user_action' THEN NULL ELSE after_json END AS after_json
"""

_CSV_COLUMNS: tuple[str, ...] = (
    "log_id",
    "created_at",
    "category",
    "action",
    "outcome",
    "actor_user_id",
    "actor_username",
    "target_user_id",
    "resource_type",
    "resource_id",
    "ip_address",
    "latency_ms",
    "detail_json",
    "before_json",
    "after_json",
)


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


def _parse_bound_dt(raw: str | None, field_name: str) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    parsed = _parse_dt(raw)
    if parsed is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{field_name} 时间格式无效")
    return parsed


def sanitize_csv_cell(val: Any) -> str:
    """Neutralize spreadsheet formula-injection prefixes while preserving plain negative numbers."""
    if val is None:
        return ""
    s = str(val)
    if not s:
        return ""
    if s[0] in ("\t", "\r", "\n"):
        return "'" + s
    stripped = s.lstrip("\t\r\n ")
    if stripped.startswith(("=", "+", "@")) or (
        stripped.startswith("-") and not _PLAIN_NEG_NUM_RE.match(stripped)
    ):
        return "'" + s
    return s


def _build_log_filters(
    *,
    category: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    actor_user_id: str | None = None,
    target_user_id: str | None = None,
    outcome: str | None = None,
    q: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if category and category.strip():
        clauses.append("LOWER(category) = ?")
        params.append(category.strip().lower())
    if action and action.strip():
        clauses.append("LOWER(action) = ?")
        params.append(action.strip().lower())
    if actor and actor.strip():
        clean_actor = actor.strip()
        clauses.append(
            "(LOWER(actor_username) = ? OR actor_user_id = ? "
            "OR actor_user_id IN (SELECT user_id FROM users WHERE LOWER(username) = ?))"
        )
        params.extend([clean_actor.lower(), clean_actor, clean_actor.lower()])
    if actor_user_id and actor_user_id.strip():
        clauses.append("actor_user_id = ?")
        params.append(actor_user_id.strip())
    if target_user_id and target_user_id.strip():
        clauses.append("target_user_id = ?")
        params.append(target_user_id.strip())
    if outcome and outcome.strip():
        clauses.append("UPPER(outcome) = ?")
        params.append(outcome.strip().upper())

    start_dt = _parse_bound_dt(start_at, "start_at")
    if start_dt is not None:
        clauses.append("created_at >= ?")
        params.append(start_dt)

    end_dt = _parse_bound_dt(end_at, "end_at")
    if end_dt is not None:
        clauses.append("created_at <= ?")
        params.append(end_dt)

    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append(
            "("
            "LOWER(COALESCE(action, '')) LIKE ? OR "
            "LOWER(COALESCE(actor_username, '')) LIKE ? OR "
            "LOWER(COALESCE(resource_type, '')) LIKE ? OR "
            "(LOWER(TRIM(category)) <> 'user_action' AND ("
            "LOWER(COALESCE(resource_id, '')) LIKE ? OR "
            "LOWER(COALESCE(detail_json, '')) LIKE ? OR "
            "LOWER(COALESCE(before_json, '')) LIKE ? OR "
            "LOWER(COALESCE(after_json, '')) LIKE ?))"
            ")"
        )
        params.extend([like, like, like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def query_audit_logs(
    db: DuckDBClient,
    *,
    category: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    actor_user_id: str | None = None,
    target_user_id: str | None = None,
    outcome: str | None = None,
    q: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    where_sql, params = _build_log_filters(
        category=category,
        action=action,
        actor=actor,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        outcome=outcome,
        q=q,
        start_at=start_at,
        end_at=end_at,
    )
    total = int(db.fetch_scalar(f"SELECT COUNT(*) FROM audit_logs {where_sql}", params or None) or 0)
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))

    rows = db.fetchall_dicts(
        f"""
        SELECT {ADMIN_LOG_COLUMNS}
        FROM audit_logs
        {where_sql}
        ORDER BY created_at DESC, log_id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, safe_limit, safe_offset],
    )
    user_rows = db.fetchall_dicts("SELECT user_id, username FROM users")
    uname_map = {str(u["user_id"]): str(u["username"]) for u in user_rows if u.get("user_id")}
    for r in rows:
        if not r.get("actor_username") and r.get("actor_user_id"):
            r["actor_username"] = uname_map.get(str(r["actor_user_id"]), "")
        r["created_at"] = _iso(r.get("created_at"))
    return {"items": rows, "logs": rows, "total": total, "limit": safe_limit, "offset": safe_offset}


def export_audit_logs_csv(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    category: str | None = None,
    action: str | None = None,
    actor_filter: str | None = None,
    actor_user_id: str | None = None,
    target_user_id: str | None = None,
    outcome: str | None = None,
    q: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
    limit: int = 5000,
    ip_address: str = "",
) -> tuple[bytes, str]:
    where_sql, params = _build_log_filters(
        category=category,
        action=action,
        actor=actor_filter,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        outcome=outcome,
        q=q,
        start_at=start_at,
        end_at=end_at,
    )
    safe_limit = max(1, min(20000, int(limit)))
    rows = db.fetchall_dicts(
        f"""
        SELECT {ADMIN_LOG_COLUMNS}
        FROM audit_logs
        {where_sql}
        ORDER BY created_at DESC, log_id DESC
        LIMIT ?
        """,
        [*params, safe_limit],
    )

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(_CSV_COLUMNS)
    for r in rows:
        row_cells: list[str] = []
        for col in _CSV_COLUMNS:
            val = _iso(r.get(col)) if col == "created_at" else r.get(col)
            if col in ("detail_json", "before_json", "after_json") and isinstance(val, str):
                val = redact_sensitive(val, max_str_len=32768)
            row_cells.append(sanitize_csv_cell(val))
        writer.writerow(row_cells)

    write_audit_log(
        db,
        category="admin_action",
        action="audit_logs_export",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="audit_logs",
        resource_id="csv_export",
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"exported_rows": 0},
        after={
            "exported_rows": len(rows),
            "filters": {
                "category": category,
                "action": action,
                "actor": actor_filter,
                "outcome": outcome,
                "q": q,
            },
        },
    )

    ts_tag = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"audit_logs_{ts_tag}.csv"
    payload = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return payload, filename
