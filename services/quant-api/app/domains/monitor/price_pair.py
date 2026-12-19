"""Create both thresholds (and optionally a watchlist entry) in one owner transaction."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.audit.logger import write_audit_log
from app.domains.membership.activation import lock_owner
from app.domains.membership.entitlement import get_user_entitlement, get_user_quota_lock
from app.domains.monitor.quota_order import inactive, limit, rules, selected
from app.domains.monitor.service import plain_duplicate
from app.domains.screener.pool_records import check_reference
from app.domains.watchlist.service import fetch_enriched_watchlist, upsert_watchlist_symbol
from app.services.monitor_service import create_monitor_rule, list_monitor_rules
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol


class PricePair(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(min_length=6, max_length=12)
    name: str = Field(max_length=32)
    entry_rule_type: Literal["PRICE_BELOW", "PRICE_ABOVE"] = "PRICE_BELOW"
    entry: float = Field(ge=0.01, le=999999, multiple_of=0.01)
    stop: float = Field(ge=0.01, le=999999, multiple_of=0.01)
    source: Literal["sandbox", "pool"]
    pool_id: str | None = Field(default=None, min_length=1, max_length=64)
    version: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")


def save_price_pair(
    db: DuckDBClient, owner: str, body: PricePair, *, role: str | None = None
) -> dict[str, Any]:
    symbol = normalize_symbol(body.symbol)
    if len(symbol) != 9 or not symbol[:6].isdigit() or normalize_symbol(symbol[:6]) != symbol:
        raise HTTPException(422, "请核对股票代码")
    if body.stop >= body.entry:
        raise HTTPException(422, "防守价需低于观察价")
    add_watch = body.source == "pool"
    label = "研选" if add_watch else "沙盘"
    with get_user_quota_lock(owner), db.oltp_transaction() as tx:
        lock_owner(tx, owner)
        if body.pool_id or body.version:
            check_reference(tx, owner, body.pool_id, body.version, symbol, body.entry, body.stop)
        ent = get_user_entitlement(tx, owner, role=role)
        rows = rules(tx, owner, "CN_A", enabled_only=True)
        active = selected(tx, owner, "CN_A", rows, ent)
        existing = {
            (r["rule_type"], r["threshold"])
            for r in active
            if r["symbol"] == symbol and not r.get("meta_json")
        }
        missing = [
            (kind, price, role_name)
            for kind, price, role_name in (
                (
                    body.entry_rule_type,
                    body.entry,
                    "突破观察价" if body.entry_rule_type == "PRICE_ABOVE" else "观察价",
                ),
                ("STOP_LOSS", body.stop, "防守价"),
            )
            if (kind, price) not in existing
        ]
        for kind, price, _ in missing:
            if plain_duplicate(tx, owner, symbol, kind, price):
                raise HTTPException(409, "相同价位的提醒已暂停，请在盯盘中核对。本次未作更改。")
        cap = limit(ent)
        used = sum(inactive(r, "CN_A") is None for r in rows)
        if missing and cap is not None and used + len(missing) > cap:
            raise HTTPException(
                403, f"需新增 {len(missing)} 条提醒，目前可用 {max(0, cap - used)} 条。本次未作更改。"
            )
        if add_watch:
            # Adding alerts does not move a manually organised symbol out of its group.
            grouped = tx.fetch_scalar(
                """SELECT COUNT(*) FROM user_watchlists
                   WHERE user_id=? AND COALESCE(market,'CN_A')='CN_A' AND UPPER(symbol)=?
                     AND COALESCE(origin_type,'MANUAL')='MANUAL'""",
                [owner, symbol],
            )
            if not grouped:
                upsert_watchlist_symbol(tx, owner, symbol, "今日作战", role=role, refresh=False)
        for kind, price, role_name in missing:
            saved = create_monitor_rule(
                tx, owner, symbol, body.name, kind, price, note=f"{label} · {role_name}", refresh=False
            )
            write_audit_log(
                tx,
                category="user_action",
                action="monitor_rule_create",
                actor_user_id=owner,
                resource_type="monitor_rule",
                resource_id=saved["rule_id"],
                detail=None,
            )
    return {
        "created": len(missing),
        "rules": list_monitor_rules(db, owner),
        "watchlist": fetch_enriched_watchlist(db, owner) if add_watch else None,
    }
