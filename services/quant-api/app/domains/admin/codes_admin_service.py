"""Admin Redemption Codes & Membership Ledger Service (Feature #22)."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import AuthUser
from app.domains.audit.logger import write_audit_log
from app.domains.membership.codes_service import hash_code, normalize_code
from app.domains.membership.entitlement import _parse_dt
from app.domains.membership.plans_service import get_plan
from app.storage.duckdb_client import DuckDBClient

_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _now_utc_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


def parse_iso_dt_strict(raw: str | None, field_name: str) -> datetime | None:
    if raw is None or not str(raw).strip():
        return None
    parsed = _parse_dt(raw)
    if parsed is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{field_name} 时间格式无效")
    return parsed


def _rand_group(length: int = 4) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))


def _format_code_row(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    raw_status = str(row.get("status") or "ACTIVE").strip().upper()
    exp = _parse_dt(row.get("expires_at"))
    eff_status = "EXPIRED" if (raw_status == "ACTIVE" and exp is not None and exp <= now) else raw_status
    return {
        "code_id": str(row["code_id"]),
        "code_prefix": str(row.get("code_prefix") or ""),
        "code_display": str(row.get("code_display") or ""),
        "code_type": str(row.get("code_type") or ""),
        "batch_no": str(row.get("batch_no") or ""),
        "plan_code": row.get("plan_code"),
        "duration_days": int(row["duration_days"]) if row.get("duration_days") is not None else None,
        "max_uses": int(row.get("max_uses") or 1),
        "used_count": int(row.get("used_count") or 0),
        "status": eff_status,
        "expires_at": exp.isoformat() if exp is not None else None,
        "created_by": row.get("created_by"),
        "note": str(row.get("note") or ""),
        "created_at": _iso(row.get("created_at")),
    }


def list_membership_ledger(
    db: DuckDBClient,
    *,
    user_id: str | None = None,
    source: str | None = None,
    action: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if user_id and user_id.strip():
        clauses.append("user_id = ?")
        params.append(user_id.strip())
    if source and source.strip():
        clauses.append("UPPER(source) = ?")
        params.append(source.strip().upper())
    if action and action.strip():
        clauses.append("UPPER(action) = ?")
        params.append(action.strip().upper())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    total = int(
        db.fetch_scalar(f"SELECT COUNT(*) FROM membership_ledger {where}", params or None) or 0
    )
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))
    rows = db.fetchall_dicts(
        f"""
        SELECT ledger_id, user_id, action, from_plan, to_plan, delta_days, expires_after,
               source, ref_code_id, order_id, payment_channel, amount_cents,
               operator_user_id, note, created_at
        FROM membership_ledger
        {where}
        ORDER BY created_at DESC
        LIMIT ? OFFSET ?
        """,
        [*params, safe_limit, safe_offset],
    )
    user_rows = db.fetchall_dicts("SELECT user_id, username FROM users")
    uname_map = {str(u["user_id"]): str(u["username"]) for u in user_rows if u.get("user_id")}
    for r in rows:
        r["username"] = uname_map.get(str(r.get("user_id") or ""), "")
        r["operator_username"] = uname_map.get(str(r.get("operator_user_id") or ""), "")
        r["expires_after"] = _iso(r.get("expires_after"))
        r["created_at"] = _iso(r.get("created_at"))
    return {"items": rows, "ledger": rows, "total": total, "limit": safe_limit, "offset": safe_offset}


def list_redemption_codes(
    db: DuckDBClient,
    *,
    code_type: str | None = None,
    status_filter: str | None = None,
    batch_no: str | None = None,
    plan_code: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    now = _now_utc_naive()
    rows = db.fetchall_dicts(
        """
        SELECT code_id, code_prefix, code_display, code_type, batch_no, plan_code,
               duration_days, max_uses, used_count, status, expires_at,
               created_by, note, created_at
        FROM redemption_codes
        ORDER BY created_at DESC
        """
    )
    ct_clean = (code_type or "").strip().upper()
    st_clean = (status_filter or "").strip().upper()
    batch_clean = (batch_no or "").strip()
    plan_clean = (plan_code or "").strip().lower()
    q_clean = (q or "").strip().lower()

    items: list[dict[str, Any]] = []
    for r in rows:
        item = _format_code_row(r, now)
        if ct_clean and item["code_type"].upper() != ct_clean:
            continue
        if st_clean and item["status"].upper() != st_clean:
            continue
        if batch_clean and item["batch_no"] != batch_clean:
            continue
        if plan_clean and str(item.get("plan_code") or "").lower() != plan_clean:
            continue
        if q_clean:
            hay = " ".join(
                str(item.get(k) or "").lower()
                for k in ("code_id", "code_prefix", "code_display", "batch_no", "note")
            )
            if q_clean not in hay:
                continue
        items.append(item)

    total = len(items)
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))
    page = items[safe_offset : safe_offset + safe_limit]
    return {"items": page, "codes": page, "total": total, "limit": safe_limit, "offset": safe_offset}


def create_batch_redemption_codes(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    code_type: str,
    count: int = 1,
    plan_code: str | None = None,
    duration_days: int | None = None,
    max_uses: int = 1,
    expires_at: str | None = None,
    batch_no: str | None = None,
    note: str = "",
    ip_address: str = "",
) -> dict[str, Any]:
    ct = (code_type or "").strip().upper()
    if ct not in ("INVITE", "MEMBERSHIP"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="兑换码类型仅支持 INVITE 或 MEMBERSHIP")
    if count < 1 or count > 200:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="单批次生成数量需在 1~200 之间")
    if max_uses < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="最大使用次数至少为 1")

    clean_plan: str | None = None
    clean_days: int = 0
    if ct == "MEMBERSHIP":
        clean_plan = (plan_code or "").strip().lower()
        plan_obj = get_plan(db, clean_plan) if clean_plan else None
        if not clean_plan or clean_plan == "free" or plan_obj is None or not plan_obj.get("enabled", True):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="会员激活码必须关联有效的付费套餐")
        if duration_days is None or int(duration_days) <= 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="会员激活码有效天数必须大于 0")
        clean_days = int(duration_days)

    exp_dt = parse_iso_dt_strict(expires_at, "expires_at")
    now = _now_utc_naive()
    batch = (batch_no or "").strip()[:48] or f"B{now.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2).upper()}"
    clean_note = (note or "").strip()[:256]
    prefix_tag = "INV" if ct == "INVITE" else (clean_plan or "VIP").upper()[:3]

    plaintext_codes: list[str] = []
    items: list[dict[str, Any]] = []
    created_ids: list[str] = []
    created_prefixes: list[str] = []

    for _ in range(count):
        raw_code = f"{prefix_tag}-{_rand_group(4)}-{_rand_group(4)}-{_rand_group(4)}"
        norm = normalize_code(raw_code)
        code_id = str(uuid.uuid4())
        code_h = hash_code(norm)
        code_prefix = norm[:8]
        code_display = f"{norm[:4]}****{norm[-4:]}"
        db.execute(
            """
            INSERT INTO redemption_codes (
                code_id, code_hash, code_prefix, code_display, code_type, batch_no,
                plan_code, duration_days, max_uses, used_count, status, expires_at,
                created_by, note, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'ACTIVE', ?, ?, ?, ?)
            """,
            [
                code_id,
                code_h,
                code_prefix,
                code_display,
                ct,
                batch,
                clean_plan,
                clean_days,
                int(max_uses),
                exp_dt,
                actor.user_id,
                clean_note,
                now,
            ],
        )
        plaintext_codes.append(norm)
        created_ids.append(code_id)
        created_prefixes.append(code_prefix)
        items.append(
            {
                "code_id": code_id,
                "code": norm,
                "code_prefix": code_prefix,
                "code_display": code_display,
                "code_type": ct,
                "batch_no": batch,
                "plan_code": clean_plan,
                "duration_days": clean_days,
                "max_uses": int(max_uses),
                "used_count": 0,
                "status": "EXPIRED" if (exp_dt is not None and exp_dt <= now) else "ACTIVE",
                "expires_at": _iso(exp_dt),
                "created_at": now.isoformat(),
            }
        )

    write_audit_log(
        db,
        category="admin_action",
        action="code_batch_create",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="redemption_code_batch",
        resource_id=batch,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"batch_no": batch, "count": 0},
        after={
            "batch_no": batch,
            "code_type": ct,
            "count": count,
            "plan_code": clean_plan,
            "duration_days": clean_days,
            "max_uses": int(max_uses),
            "code_ids": created_ids,
            "code_prefixes": created_prefixes,
        },
    )
    return {
        "batch_no": batch,
        "code_type": ct,
        "count": count,
        "codes": plaintext_codes,
        "items": items,
    }


def void_redemption_code(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    code_id: str,
    ip_address: str = "",
) -> dict[str, Any]:
    row = db.fetchone_dict(
        """
        SELECT code_id, code_prefix, code_display, code_type, batch_no, plan_code,
               duration_days, max_uses, used_count, status, expires_at,
               created_by, note, created_at
        FROM redemption_codes
        WHERE code_id = ?
        """,
        [code_id],
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="兑换码不存在")

    now = _now_utc_naive()
    cur_status = str(row.get("status") or "ACTIVE").strip().upper()
    used_cnt = int(row.get("used_count") or 0)
    max_uses = int(row.get("max_uses") or 1)

    if cur_status == "USED" or (used_cnt >= max_uses and cur_status != "VOID"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该兑换码已被核销使用，不可作废")
    if cur_status == "VOID":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该兑换码已处于作废状态")

    before = _format_code_row(row, now)
    db.execute("UPDATE redemption_codes SET status = 'VOID' WHERE code_id = ?", [code_id])
    row["status"] = "VOID"
    after = _format_code_row(row, now)
    write_audit_log(
        db,
        category="admin_action",
        action="code_void",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="redemption_code",
        resource_id=code_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return after
