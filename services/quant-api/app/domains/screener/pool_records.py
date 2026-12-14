"""Owner-scoped identity and lifecycle guards for the manual research pool."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import HTTPException

from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.sync_service import DEFAULT_AI_SOURCE_TAG
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def version(row: Row) -> str:
    """Use persisted timestamps, not derived quotes which change whenever the page refreshes."""
    values = [row.get(k) for k in ("pool_id", "symbol", "analyzed_at", "stage_updated_at", "meta_updated_at")]
    return hashlib.sha256(json.dumps(values, default=str).encode()).hexdigest()[:24]


def _remove_meta(db: DuckDBClient, owner: str, symbol: str) -> None:
    db.execute("DELETE FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?", [owner, symbol])


def prepare_manual(db: DuckDBClient, owner: str, symbol: str) -> Row | None:
    """Called under the member lock. Only unaccepted auto-suggestions may be replaced."""
    suffix = " FOR UPDATE" if hasattr(db, "oltp") else ""
    meta = db.fetchone_dict(
        "SELECT plan_status,origin_type FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?"
        + suffix,
        [owner, symbol],
    )
    existing = db.fetchall_dicts(
        """SELECT pool_id,source_tag,lifecycle_stage,entry_price FROM user_research_pool
           WHERE user_id=? AND UPPER(symbol)=?"""
        + suffix,
        [owner, symbol],
    )
    if not existing:
        # Legacy removal could leave a plan's allocation and earlier audit attached to
        # the bare ticker. It cannot be inherited by the next observation.
        if meta:
            _remove_meta(db, owner, symbol)
        return None
    if len(existing) != 1:
        raise HTTPException(409, "同一股票有多条观察，请先在作战池核对")
    status = (meta or {}).get("plan_status", "WATCH")
    if status == "AI_PENDING":
        raise HTTPException(409, "这只股票已在作战池待核对，请先检查入选依据并确认是否保留")
    if status != "AI_ARCHIVED":
        return {"existing": True, "plan_status": status}
    item = existing[0]
    if (
        not meta
        or meta["origin_type"] != "AGENT_AUTO"
        or item["source_tag"] != DEFAULT_AI_SOURCE_TAG
        or item["entry_price"] is not None
        or item["lifecycle_stage"] != "WATCHING"
    ):
        raise HTTPException(409, "原有记录已更新，请到作战池核对")
    db.execute("DELETE FROM user_research_pool WHERE user_id=? AND pool_id=?", [owner, item["pool_id"]])
    _remove_meta(db, owner, symbol)
    return None


def current(db: DuckDBClient, owner: str, pool_id: str, expected: str | None) -> Row:
    suffix = " FOR UPDATE" if hasattr(db, "oltp") else ""
    row = db.fetchone_dict(
        """SELECT * FROM user_research_pool
           WHERE user_id=? AND pool_id=?"""
        + suffix,
        [owner, pool_id],
    )
    if not row:
        raise HTTPException(404, "没有找到这条作战池记录")
    sym = row["symbol"].upper()
    meta = (
        db.fetchone_dict(
            """SELECT updated_at AS meta_updated_at,plan_status FROM user_battle_plan_meta
           WHERE user_id=? AND UPPER(symbol)=?"""
            + suffix,
            [owner, sym],
        )
        or {}
    )
    if meta.get("plan_status") in ("AI_PENDING", "AI_ARCHIVED"):
        raise HTTPException(409, "请在参谋候选中核对或忽略这条记录")
    if expected and version({**row, **meta}) != expected:
        raise HTTPException(409, "记录已变化，请核对最新状态后再操作")
    return row


def check_reference(
    tx: DuckDBClient,
    owner: str,
    pool_id: str | None,
    expected: str | None,
    symbol: str,
    entry: float,
    stop: float,
    target: float | None = None,
) -> None:
    """A linked preview is valid only while the member's actual observation still matches."""
    if not pool_id or not expected:
        raise HTTPException(422, "请先确认作战池的最新记录")
    row = current(tx, owner, pool_id, expected)
    low = observed(row.get("strike_low"), positive=True)
    high = observed(row.get("strike_high"), positive=True)
    defense = observed(row.get("trailing_stop"), row.get("stop_price"), positive=True)
    first = observed(row.get("tp1_price"), row.get("target_price"), positive=True)
    if (
        row["symbol"].upper() != symbol
        or row.get("lifecycle_stage") in ("EXITED", "ELIMINATED")
        or row["ai_grade"] == "PENDING"
        or not low
        or not high
        or not defense
        or not first
        or not round(defense, 2) < round(low, 2) <= round(high, 2) < round(first, 2)
        or round(high, 2) != entry
        or round(defense, 2) != stop
        or (target is not None and round(first, 2) != target)
    ):
        raise HTTPException(409, "观察价位有变化，请刷新作战池后重新核对")


def remove_manual(db: DuckDBClient, owner: str, pool_id: str, expected: str | None) -> None:
    sym = current(db, owner, pool_id, expected)["symbol"].upper()
    db.execute("DELETE FROM user_research_pool WHERE pool_id=? AND user_id=?", [pool_id, owner])
    if not db.fetchone_dict(
        "SELECT 1 FROM user_research_pool WHERE user_id=? AND UPPER(symbol)=?", [owner, sym]
    ):
        _remove_meta(db, owner, sym)
