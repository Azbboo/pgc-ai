"""User account provisioning, demo seeding, default membership & risk-book bootstrap."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.auth.session_tokens import AuthUser, hash_password
from app.config import Settings, get_settings
from app.storage.duckdb_client import DuckDBClient

_USERNAME_RE = re.compile(r"[a-z0-9_.-]+")


def _is_unique_error(exc: Exception) -> bool:
    cls_names = {cls.__name__ for cls in type(exc).__mro__}
    if "ConstraintException" in cls_names or "IntegrityError" in cls_names:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("duplicate", "unique constraint", "already exists", "primary key"))


def default_empty_slots() -> list[dict[str, Any]]:
    return [
        {
            "slot_idx": idx,
            "symbol": "",
            "name": "",
            "theme": "",
            "trig": 0.0,
            "stop": 0.0,
            "target": 0.0,
            "planned_pct": 0.0,
            "note": "",
            "status": "EMPTY",
            "locked_at": None,
        }
        for idx in range(5)
    ]


def default_demo_slots() -> list[dict[str, Any]]:
    slots = default_empty_slots()
    slots[0] = {
        "slot_idx": 0,
        "symbol": "600410.SH",
        "name": "华胜天成",
        "theme": "华为智算",
        "trig": 11.45,
        "stop": 10.68,
        "target": 13.80,
        "planned_pct": 20.0,
        "note": "MA5 缩量击球带低吸，破 10.68 无条件止损",
        "status": "WAITING",
        "locked_at": "2026-11-27T15:10:00",
    }
    slots[1] = {
        "slot_idx": 1,
        "symbol": "300502.SZ",
        "name": "新易盛",
        "theme": "光模块算力",
        "trig": 124.50,
        "stop": 118.00,
        "target": 146.00,
        "planned_pct": 15.0,
        "note": "北向+机构 6.28 亿锁仓，5日线分歧低吸",
        "status": "WAITING",
        "locked_at": "2026-11-27T15:12:00",
    }
    return slots


def default_demo_trade_logs() -> list[dict[str, Any]]:
    return [
        {
            "id": "log-01",
            "trade_date": "2026-11-06",
            "symbol": "688256.SH",
            "name": "寒武纪",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 462.0,
            "exit_price": 506.0,
            "pnl_pct": 9.52,
            "note": "缩量回踩 5 日线低吸，主线半导体活口保护",
        },
        {
            "id": "log-02",
            "trade_date": "2026-11-11",
            "symbol": "600839.SH",
            "name": "四川长虹",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 14.85,
            "exit_price": 13.68,
            "pnl_pct": -7.88,
            "note": "午后高潮追跟风后排，次日低开闷杀",
        },
        {
            "id": "log-03",
            "trade_date": "2026-11-14",
            "symbol": "300502.SZ",
            "name": "新易盛",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 116.4,
            "exit_price": 128.2,
            "pnl_pct": 10.14,
            "note": "机构龙虎榜净买后次日早盘分歧低吸",
        },
        {
            "id": "log-04",
            "trade_date": "2026-11-19",
            "symbol": "603366.SH",
            "name": "日出东方",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 13.80,
            "exit_price": 12.15,
            "pnl_pct": -11.96,
            "note": "玄学字辈 3.8x 天量顶盲目接力吃大面",
        },
        {
            "id": "log-05",
            "trade_date": "2026-11-24",
            "symbol": "600410.SH",
            "name": "华胜天成",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 10.92,
            "exit_price": 12.18,
            "pnl_pct": 11.54,
            "note": "首阴缩量 62% 守住 MA5 低吸，次日弱转强板",
        },
        {
            "id": "log-06",
            "trade_date": "2026-11-26",
            "symbol": "300703.SZ",
            "name": "创源股份",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 19.60,
            "exit_price": 18.42,
            "pnl_pct": -6.02,
            "note": "14:20 情绪高潮追午后补涨首板，次日兑现",
        },
    ]


def ensure_user_risk_book(db: DuckDBClient, user_id: str, seed_demo: bool = False) -> None:
    existing = db.fetchone_dict("SELECT user_id FROM user_risk_book WHERE user_id = ?", [user_id])
    if existing:
        return
    slots = default_demo_slots() if seed_demo else default_empty_slots()
    logs = default_demo_trade_logs() if seed_demo else []
    db.execute(
        """
        INSERT INTO user_risk_book (user_id, sop_regime, sop_theme, sop_picks_json, slots_json, trade_logs_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id) DO NOTHING
        """,
        [
            user_id,
            "主升强分歧·去弱留强（控仓<=50%，严禁追午后后排）" if seed_demo else "",
            "芯片半导体 + 华为智算 + CPO光模块" if seed_demo else "",
            json.dumps(["600410.SH", "300502.SZ", "688256.SH"] if seed_demo else [], ensure_ascii=False),
            json.dumps(slots, ensure_ascii=False),
            json.dumps(logs, ensure_ascii=False),
            datetime.now(UTC).replace(tzinfo=None),
        ],
    )


def ensure_default_membership(db: DuckDBClient, user_id: str) -> None:
    """Ensure every user has a baseline `free` row in `user_memberships`."""
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT OR IGNORE INTO user_memberships (
            user_id, plan_code, status, starts_at, expires_at, source, updated_at
        )
        VALUES (?, 'free', 'ACTIVE', ?, NULL, 'DEFAULT', ?)
        """,
        [user_id, now, now],
    )


def ensure_demo_user(db: DuckDBClient) -> AuthUser:
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role, status, must_change_password, email, phone FROM users WHERE username = ?",
        ["trader"],
    )
    if row:
        ensure_user_risk_book(db, row["user_id"], seed_demo=True)
        ensure_default_membership(db, row["user_id"])
        return AuthUser(
            user_id=str(row["user_id"]),
            username=str(row["username"]),
            display_name=str(row["display_name"]),
            role=str(row.get("role") or "trader"),
            status=str(row.get("status") or "active"),
            must_change_password=bool(row.get("must_change_password") or False),
            email=row.get("email"),
            phone=row.get("phone"),
            plan_code="free",
        )

    uid = "user-demo-trader"
    db.execute(
        """
        INSERT INTO users (user_id, username, display_name, password_hash, role, status, token_version, must_change_password)
        VALUES (?, ?, ?, ?, ?, 'active', 1, FALSE)
        """,
        [uid, "trader", "主线交易员(演示)", hash_password("pgc2026"), "trader"],
    )
    ensure_user_risk_book(db, uid, seed_demo=True)
    ensure_default_membership(db, uid)
    return AuthUser(user_id=uid, username="trader", display_name="主线交易员(演示)", role="trader")


def create_user_account(
    db: DuckDBClient, username: str, password: str, display_name: str | None = None
) -> AuthUser:
    clean_user = username.strip().lower()
    if len(clean_user) < 3 or len(clean_user) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需在 3~32 位之间")
    if not _USERNAME_RE.fullmatch(clean_user):
        raise HTTPException(status_code=400, detail="用户名仅支持英文字母、数字、下划线或点号")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="密码长度至少 6 位")
    existing = db.fetchone_dict("SELECT user_id FROM users WHERE username = ?", [clean_user])
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在")

    uid = str(uuid.uuid4())
    dn = (display_name or clean_user).strip()[:32]
    try:
        db.execute(
            """
            INSERT INTO users (user_id, username, display_name, password_hash, role, status, token_version, must_change_password)
            VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE)
            """,
            [uid, clean_user, dn, hash_password(password)],
        )
    except Exception as exc:
        if _is_unique_error(exc):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在") from exc
        raise
    try:
        ensure_user_risk_book(db, uid, seed_demo=False)
        ensure_default_membership(db, uid)
    except Exception:
        for tbl in ("user_memberships", "user_risk_book", "users"):
            try:
                db.execute(f"DELETE FROM {tbl} WHERE user_id = ?", [uid])
            except Exception:
                pass
        raise
    return AuthUser(
        user_id=uid,
        username=clean_user,
        display_name=dn,
        role="trader",
        status="active",
        must_change_password=False,
        plan_code="free",
    )


def ensure_bootstrap_admin(db: DuckDBClient, settings: Settings | None = None) -> AuthUser | None:
    """Create or promote a configured platform admin account without ever logging passwords."""
    cfg = settings or get_settings()
    uname = cfg.admin_bootstrap_username.strip().lower()
    raw_pwd = cfg.admin_bootstrap_password.get_secret_value().strip() if cfg.admin_bootstrap_password else ""
    if not uname or len(raw_pwd) < 8:
        return None
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role, status, must_change_password, email, phone FROM users WHERE username = ?",
        [uname],
    )
    if row:
        if row.get("role") != "admin":
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [row["user_id"]])
            row["role"] = "admin"
        ensure_user_risk_book(db, str(row["user_id"]), seed_demo=False)
        ensure_default_membership(db, str(row["user_id"]))
        return AuthUser(
            user_id=str(row["user_id"]),
            username=str(row["username"]),
            display_name=str(row["display_name"]),
            role=str(row.get("role") or "admin"),
            status=str(row.get("status") or "active"),
            must_change_password=bool(row.get("must_change_password") or False),
            email=row.get("email"),
            phone=row.get("phone"),
            plan_code="free",
        )

    uid = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO users (user_id, username, display_name, password_hash, role, status, token_version, must_change_password)
        VALUES (?, ?, ?, ?, 'admin', 'active', 1, FALSE)
        """,
        [uid, uname, "平台管理员", hash_password(raw_pwd)],
    )
    ensure_user_risk_book(db, uid, seed_demo=False)
    ensure_default_membership(db, uid)
    return AuthUser(user_id=uid, username=uname, display_name="平台管理员", role="admin")
