"""Resolve confirmed entry points without overwriting the underlying watch or research record."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException

from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def group_by_entry(plans: list[Row]) -> dict[tuple[str, str, str], Row]:
    """The ticker alone cannot identify an intent. A reused slot must not inherit a previous link."""
    index: dict[tuple[str, str, str], Row] = {}
    ambiguous: set[tuple[str, str, str]] = set()
    for plan in plans:
        book = plan.get("book")
        if not book or book.get("action") == "archive":
            continue
        for item in book.get("entries", []):
            key = (item["id"], item["version"], plan["symbol"])
            if key in index:
                ambiguous.add(key)
            index[key] = plan
    return {k: v for k, v in index.items() if k not in ambiguous}


def workspace_plans(books: list[Row], sources: list[Row], *, include_sources: bool = False) -> list[Row]:
    """Active sources collapse into their confirmed plan. The editor can request both sides."""
    linked = group_by_entry(books)
    effective: dict[str, list[Row]] = {}
    independent = []
    for source in sources:
        plan = linked.get((source["id"], source["version"], source["symbol"]))
        if not plan:
            independent.append(source)
            continue
        effective.setdefault(plan["id"], []).append({k: source[k] for k in ("id", "version", "source")})
        if include_sources:
            independent.append({**source, "bound_to": plan["id"]})
    return [{**plan, "shared_entries": effective.get(plan["id"], [])} for plan in books] + independent


def confirm_entries(
    db: DuckDBClient,
    owner: str,
    plan_id: str,
    symbol: str,
    requested: list[tuple[str, str]],
) -> list[Row]:
    """Run inside the plan revision transaction. Serialize claims on the same user's entrances."""
    if len(set(k for k, _ in requested)) != len(requested):
        raise HTTPException(422, "请勿重复选择同一入口")
    if not requested:
        return []
    if hasattr(db, "oltp"):
        if not db.fetch_scalar("SELECT user_id FROM users WHERE user_id = ? FOR UPDATE", [owner]):
            raise HTTPException(401, "请重新登录")
        if any(k.startswith("slot:") for k, _ in requested):
            db.fetch_scalar("SELECT user_id FROM user_risk_book WHERE user_id = ? FOR UPDATE", [owner])
        if any(k.startswith("pool:") for k, _ in requested):
            db.fetchall_dicts(
                "SELECT pool_id FROM user_research_pool WHERE user_id = ? AND symbol = ? FOR UPDATE",
                [owner, symbol],
            )

    from .plan_facade import legacy_plans

    available = {(p["id"], p["version"]): p for p in legacy_plans(db, owner) if p["symbol"] == symbol}
    if any(key not in available for key in requested):
        raise HTTPException(409, "原入口已变化，请重新核对股票与价位")
    rows = db.fetchall_dicts(
        """SELECT payload FROM (
            SELECT action,payload,ROW_NUMBER() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS pos
            FROM user_plan_versions WHERE user_id = ? AND symbol = ? AND plan_id <> ?
           ) latest WHERE pos = 1 AND action <> 'archive'""",
        [owner, symbol, plan_id],
    )
    for row in rows:
        for entry in json.loads(row["payload"]).get("entries", []):
            if (entry["id"], entry["version"]) in requested:
                raise HTTPException(409, "这个入口已关联其他预案，请先解除原关联")
    return [{k: available[key][k] for k in ("id", "version", "source")} for key in requested]
