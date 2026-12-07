"""3-Tier Membership Plans repository & idempotent startup seed service."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.storage.duckdb_client import DuckDBClient

DEFAULT_PLANS: tuple[dict[str, Any], ...] = (
    {
        "plan_code": "free",
        "name": "免费版",
        "tier_rank": 1,
        "description": "A股基础看盘、公开复盘与入门配额",
        "quotas": {
            "ai_calls_per_hour": 15,
            "ai_calls_per_day": 60,
            "max_monitor_rules": 5,
            "max_watchlist": 30,
            "research_pool_monthly": 20,
            "clips_monthly": 30,
        },
        "features": {
            "ashare_basic": True,
            "public_review": True,
            "advanced_screener": False,
            "us_options_basic": False,
            "us_options_full": False,
            "priority_compute": False,
        },
    },
    {
        "plan_code": "pro",
        "name": "专业版",
        "tier_rank": 2,
        "description": "高阶选股、扩展盯盘与美股期权基础工作台",
        "quotas": {
            "ai_calls_per_hour": 60,
            "ai_calls_per_day": 300,
            "max_monitor_rules": 30,
            "max_watchlist": 200,
            "research_pool_monthly": 100,
            "clips_monthly": 200,
        },
        "features": {
            "ashare_basic": True,
            "public_review": True,
            "advanced_screener": True,
            "us_options_basic": True,
            "us_options_full": False,
            "priority_compute": False,
        },
    },
    {
        "plan_code": "vip",
        "name": "旗舰版",
        "tier_rank": 3,
        "description": "全市场高阶策略、优先算力与美股期权全功能",
        "quotas": {
            "ai_calls_per_hour": 200,
            "ai_calls_per_day": 1200,
            "max_monitor_rules": 100,
            "max_watchlist": 500,
            "research_pool_monthly": 500,
            "clips_monthly": 1000,
        },
        "features": {
            "ashare_basic": True,
            "public_review": True,
            "advanced_screener": True,
            "us_options_basic": True,
            "us_options_full": True,
            "priority_compute": True,
        },
    },
)

DEFAULT_PLANS_BY_CODE: dict[str, dict[str, Any]] = {
    str(item["plan_code"]): item for item in DEFAULT_PLANS
}


def _safe_parse_dict(raw: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return dict(fallback)


def _format_plan_row(row: dict[str, Any]) -> dict[str, Any]:
    code = str(row.get("plan_code") or "free").strip().lower()
    fallback = DEFAULT_PLANS_BY_CODE.get(code, DEFAULT_PLANS_BY_CODE["free"])
    raw_quotas = _safe_parse_dict(row.get("quotas_json"), fallback["quotas"])
    quotas: dict[str, int] = {}
    for k, default_v in fallback["quotas"].items():
        try:
            quotas[k] = max(0, int(raw_quotas.get(k, default_v)))
        except Exception:
            quotas[k] = int(default_v)
    for k, v in raw_quotas.items():
        if k not in quotas:
            try:
                quotas[str(k)] = max(0, int(v))
            except Exception:
                continue

    raw_features = _safe_parse_dict(row.get("features_json"), fallback["features"])
    features = {k: bool(raw_features.get(k, default_v)) for k, default_v in fallback["features"].items()}
    for k, v in raw_features.items():
        if k not in features:
            features[str(k)] = bool(v)

    updated = row.get("updated_at")
    return {
        "plan_code": code,
        "name": str(row.get("name") or fallback["name"]),
        "tier_rank": int(row.get("tier_rank") if row.get("tier_rank") is not None else fallback["tier_rank"]),
        "description": str(row.get("description") or ""),
        "quotas": quotas,
        "features": features,
        "enabled": bool(row.get("enabled", True)),
        "updated_at": updated.isoformat() if isinstance(updated, datetime) else (str(updated) if updated else None),
    }


def ensure_default_plans_seeded(db: DuckDBClient) -> None:
    """Idempotently seed Free/Pro/VIP rows into `membership_plans` without overwriting admin edits."""
    now = datetime.now(UTC).replace(tzinfo=None)
    for plan in DEFAULT_PLANS:
        db.execute(
            """
            INSERT OR IGNORE INTO membership_plans (
                plan_code, name, tier_rank, description, quotas_json, features_json, enabled, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, TRUE, ?)
            """,
            [
                plan["plan_code"],
                plan["name"],
                int(plan["tier_rank"]),
                plan["description"],
                json.dumps(plan["quotas"], ensure_ascii=False),
                json.dumps(plan["features"], ensure_ascii=False),
                now,
            ],
        )


ensure_default_membership_plans = ensure_default_plans_seeded


def list_plans(db: DuckDBClient, *, include_disabled: bool = True) -> list[dict[str, Any]]:
    where = "" if include_disabled else "WHERE enabled = TRUE"
    rows = db.fetchall_dicts(
        f"""
        SELECT plan_code, name, tier_rank, description, quotas_json, features_json, enabled, updated_at
        FROM membership_plans
        {where}
        ORDER BY tier_rank ASC, plan_code ASC
        """
    )
    return [_format_plan_row(r) for r in rows]


def get_plan(db: DuckDBClient, plan_code: str) -> dict[str, Any] | None:
    clean = (plan_code or "").strip().lower()
    if not clean:
        return None
    row = db.fetchone_dict(
        """
        SELECT plan_code, name, tier_rank, description, quotas_json, features_json, enabled, updated_at
        FROM membership_plans
        WHERE plan_code = ?
        """,
        [clean],
    )
    if not row:
        return None
    return _format_plan_row(row)


def get_plan_or_default(db: DuckDBClient, plan_code: str) -> dict[str, Any]:
    plan = get_plan(db, plan_code)
    if plan is not None:
        return plan
    fallback = DEFAULT_PLANS_BY_CODE.get((plan_code or "").strip().lower(), DEFAULT_PLANS_BY_CODE["free"])
    return {
        "plan_code": str(fallback["plan_code"]),
        "name": str(fallback["name"]),
        "tier_rank": int(fallback["tier_rank"]),
        "description": str(fallback["description"]),
        "quotas": dict(fallback["quotas"]),
        "features": dict(fallback["features"]),
        "enabled": True,
        "updated_at": None,
    }
