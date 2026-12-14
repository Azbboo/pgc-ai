"""Apply one member's chosen order to both the worker and interactive rule views."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.monitor.plan_rules import annotate_rules
from app.domains.monitor.preferences import Market, preferences
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def inactive(item: Row, market: Market, at: datetime | None = None) -> str | None:
    if not item.get("enabled", True):
        return "已手动暂停"
    if item.get("plan_stale"):
        return "预案已变化"
    if market == "US" and (contract := parse_occ_symbol(item["symbol"])):
        today = (at or datetime.now(UTC)).astimezone(ZoneInfo("America/New_York")).date()
        if contract[1] < today.isoformat():
            return "合约已到期"
    return None


def rules(db: DuckDBClient, owner: str, market: Market, *, enabled_only: bool = False) -> list[Row]:
    records = db.fetchall_dicts(
        """SELECT rule_id, symbol, name, rule_type, threshold, enabled, created_at, meta_json
           FROM monitor_rules WHERE user_id=? AND COALESCE(market,'CN_A')=?"""
        + (" AND enabled=TRUE" if enabled_only else "")
        + " ORDER BY created_at,rule_id",
        [owner, market],
    )
    if market == "CN_A":
        annotate_rules(db, owner, records)
    return records


def used(db: DuckDBClient, owner: str, market: Market) -> int:
    return sum(inactive(item, market) is None for item in rules(db, owner, market, enabled_only=True))


def limit(ent: Row) -> int | None:
    return None if ent.get("is_admin_bypass") else max(0, int(ent["quotas"].get("max_monitor_rules", 5)))


def ordered(rows: list[Row], policy: Row) -> list[Row]:
    rank = {key: n for n, key in enumerate(policy.get("rule_order", []))}
    return sorted(
        rows, key=lambda r: (rank.get(r["rule_id"], len(rank)), str(r.get("created_at") or ""), r["rule_id"])
    )


def selected(
    db: DuckDBClient, owner: str, market: Market, rows: list[Row], ent: Row, at: datetime | None = None
) -> list[Row]:
    candidates = [row for row in rows if not inactive(row, market, at)]
    cap = limit(ent)
    if cap is None or cap >= len(candidates):
        return candidates
    if cap == 0:
        return []
    return ordered(candidates, preferences(db, owner, market))[:cap]


def active_symbols(db: DuckDBClient, owner: str) -> set[str]:
    from app.domains.membership.entitlement import get_user_entitlement

    candidates = rules(db, owner, "CN_A", enabled_only=True)
    if not candidates:
        return set()
    ent = get_user_entitlement(db, owner)
    return {str(r["symbol"]).upper() for r in selected(db, owner, "CN_A", candidates, ent)}
