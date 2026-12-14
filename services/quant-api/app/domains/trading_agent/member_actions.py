"""A research result only changes the named member's explicitly selected observation destination."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.market import sessions
from app.domains.membership.entitlement import get_user_quota_lock
from app.domains.screener.pool_records import prepare_manual
from app.domains.trading_agent.profile_service import lock_member
from app.domains.trading_agent.sync_service import (
    DEFAULT_AI_SOURCE_TAG,
    DEFAULT_AI_WATCHLIST_GROUP,
    _upsert_sync_log,
)
from app.domains.watchlist.service import upsert_watchlist_symbol
from app.services.market_data_service import normalize_symbol
from app.services.research_pool_service import add_and_analyze_pool
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _watch(db: DuckDBClient, uid: str, sym: str, group: str, role: str) -> Row:
    existing = db.fetchone_dict(
        """SELECT group_name, origin_type FROM user_watchlists
           WHERE user_id=? AND market='CN_A' AND UPPER(symbol)=?""",
        [uid, sym],
    )
    if existing and existing["origin_type"] != "AGENT_AUTO":
        return {"existing": True, "group_name": existing["group_name"]}
    group = group.strip()[:32] or DEFAULT_AI_WATCHLIST_GROUP
    upsert_watchlist_symbol(db, uid, sym, group, role=role, refresh=False)
    if existing:
        db.execute(
            """UPDATE user_agent_sync_log SET status='CONFIRMED', updated_at=?
               WHERE user_id=? AND symbol=? AND target_module='WATCHLIST' AND status='ACTIVE'""",
            [datetime.now(UTC).replace(tzinfo=None), uid, sym],
        )
    return {"existing": False, "group_name": group, "retained": bool(existing)}


def _pool(db: DuckDBClient, uid: str, sym: str) -> Row:
    existing = prepare_manual(db, uid, sym)
    if existing:
        return existing
    add_and_analyze_pool(
        db,
        uid,
        [sym],
        source_tag="研究观察",
        planned_pct=0,
        refresh_list=False,
        observation=True,
        member_locked=True,
    )
    return {"existing": False, "plan_status": "WATCH", "planned_pct": 0}


def _observe(db: DuckDBClient, uid: str, action: str, symbol: str, group: str, role: str) -> Row:
    sym = normalize_symbol(symbol)
    if not sym or not db.fetchone_dict("SELECT symbol FROM stock_directory WHERE UPPER(symbol)=?", [sym]):
        raise HTTPException(422, "未找到对应的沪深京股票，请重新选择")
    if action == "ADD_WATCHLIST":
        result = _watch(db, uid, sym, group, role)
    elif action == "ADD_RESEARCH_POOL":
        result = _pool(db, uid, sym)
    else:
        raise HTTPException(400, "请选择自选或作战池")
    return {"ok": True, "action": action, "symbol": sym, **result}


def observe_stock(db: DuckDBClient, *, user_id: str, action: str, symbol: str, role: str = "trader") -> Row:
    uid = user_id.strip()
    with get_user_quota_lock(uid), db.oltp_transaction() as tx:
        lock_member(tx, uid)
        return _observe(tx, uid, action, symbol, DEFAULT_AI_WATCHLIST_GROUP, role)


def _keep(db: DuckDBClient, uid: str, row: Row, now: datetime) -> Row:
    sym, day, pid = row["symbol"], row["trade_date"], row["pick_id"]
    suffix = " FOR UPDATE" if hasattr(db, "oltp") else ""
    params = [uid, sym, day, pid]
    meta = db.fetchone_dict(
        """SELECT origin_type,plan_status FROM user_battle_plan_meta
           WHERE user_id=? AND symbol=? AND added_trade_date=? AND agent_pick_id=?"""
        + suffix,
        params,
    )
    delivery = db.fetchone_dict(
        """SELECT sync_id,status FROM user_agent_sync_log
           WHERE user_id=? AND symbol=? AND trade_date=? AND pick_id=? AND target_module='RESEARCH_POOL'""",
        params,
    )
    if not meta or not delivery:
        raise HTTPException(409, "这项候选已失效，请刷新作战池")
    if delivery["status"] == "CONFIRMED" and meta["origin_type"] == "MANUAL":
        return {"existing": True, "plan_status": meta["plan_status"]}
    if (
        meta["origin_type"] != "AGENT_AUTO"
        or meta["plan_status"] != "AI_PENDING"
        or delivery["status"] != "ACTIVE"
    ):
        raise HTTPException(409, "这项候选已变更，请刷新后重新核对")
    pool = db.fetchone_dict(
        """SELECT pool_id FROM user_research_pool WHERE user_id=? AND symbol=? AND source_tag=?
           AND entry_price IS NULL AND lifecycle_stage='WATCHING'"""
        + suffix,
        [uid, sym, DEFAULT_AI_SOURCE_TAG],
    )
    if not pool:
        raise HTTPException(409, "观察记录已变更，请刷新后重新核对")
    db.execute(
        """UPDATE user_battle_plan_meta SET plan_status='WATCH',origin_type='MANUAL',planned_pct=0,updated_at=?
           WHERE user_id=? AND symbol=? AND added_trade_date=? AND agent_pick_id=?""",
        [now, *params],
    )
    db.execute(
        "UPDATE user_agent_sync_log SET status='CONFIRMED',updated_at=? WHERE sync_id=?",
        [now, delivery["sync_id"]],
    )
    db.execute(
        "UPDATE user_research_pool SET pattern_label='已核对观察' WHERE pool_id=? AND user_id=?",
        [pool["pool_id"], uid],
    )
    return {"plan_status": "WATCH", "planned_pct": 0}


def _hide(db: DuckDBClient, uid: str, row: Row, now: datetime, restore: bool) -> Row:
    sym, day = row["symbol"], row["trade_date"]
    if restore:
        db.execute(
            """UPDATE user_agent_sync_log SET status='RESTORED',updated_at=?
               WHERE user_id=? AND trade_date=? AND symbol=? AND status='DISMISSED'""",
            [now, uid, day, sym],
        )
        # Restoring display never silently re-adds a removed list entry.
        return {"dismissed": False}
    for mod in ("WATCHLIST", "RESEARCH_POOL", "REVIEW_PLAN"):
        _upsert_sync_log(db, uid, day, row["run_id"], row["pick_id"], sym, mod, "DISMISSED", now)
    db.execute(
        """DELETE FROM user_watchlists WHERE user_id=? AND market='CN_A' AND symbol=?
           AND origin_type='AGENT_AUTO' AND added_trade_date=? AND group_name=?""",
        [uid, sym, day, DEFAULT_AI_WATCHLIST_GROUP],
    )
    db.execute(
        """UPDATE user_battle_plan_meta SET plan_status='AI_ARCHIVED', updated_at=?
           WHERE user_id=? AND symbol=? AND added_trade_date=?
           AND origin_type='AGENT_AUTO' AND plan_status='AI_PENDING'""",
        [now, uid, sym, day],
    )
    return {"dismissed": True}


def hidden_picks(db: DuckDBClient, user_id: str, offset: int = 0, limit: int = 30) -> list[Row]:
    """One item per member, day and symbol. Restore only changes visibility."""
    rows = db.fetchall_dicts(
        """SELECT p.symbol,p.name,p.trade_date,p.pick_id FROM user_agent_sync_log s
           JOIN intel_agent_picks p ON p.pick_id=s.pick_id AND p.run_id=s.run_id AND p.trade_date=s.trade_date
           JOIN agent_runs r ON r.run_id=p.run_id AND r.trade_date=p.trade_date AND r.market=p.market
           WHERE s.user_id=? AND s.target_module='REVIEW_PLAN' AND s.status='DISMISSED'
             AND p.market='CN_A' AND p.trade_date<=? AND r.status='COMPLETED'
             AND (r.owner_user_id='' OR r.owner_user_id=?)
           ORDER BY s.updated_at DESC,p.pick_id LIMIT ? OFFSET ?""",
        [user_id, sessions.now_cn().date(), user_id, limit, offset],
    )
    return [{**row, "trade_date": str(row["trade_date"])} for row in rows]


def handle_pick_user_action(
    db: DuckDBClient,
    *,
    user_id: str,
    pick_id: str,
    action: str,
    group_name: str = DEFAULT_AI_WATCHLIST_GROUP,
    planned_pct: int | None = None,
    role: str = "trader",
) -> Row:
    uid = user_id.strip()
    with get_user_quota_lock(uid), db.oltp_transaction() as tx:
        lock_member(tx, uid)
        row = tx.fetchone_dict(
            """SELECT p.pick_id,p.run_id,p.trade_date,UPPER(p.symbol) AS symbol FROM intel_agent_picks p
               JOIN agent_runs r ON r.run_id=p.run_id AND r.trade_date=p.trade_date AND r.market=p.market
               WHERE p.pick_id=? AND p.market='CN_A' AND p.trade_date<=? AND r.status='COMPLETED'
                 AND (r.owner_user_id='' OR r.owner_user_id=?)""",
            [pick_id, sessions.now_cn().date(), uid],
        )
        if not row:
            raise HTTPException(404, "未找到可操作的研判记录")
        sym = row["symbol"]
        if planned_pct not in (None, 0):
            raise HTTPException(422, "加入观察时不会分配仓位，请在预案中单独设置")
        if action in {"ADD_WATCHLIST", "ADD_RESEARCH_POOL"}:
            return _observe(tx, uid, action, sym, group_name, role)
        now = datetime.now(UTC).replace(tzinfo=None)
        if action == "CONFIRM_PENDING":
            result = _keep(tx, uid, row, now)
        elif action in {"DISMISS", "RESTORE"}:
            result = _hide(tx, uid, row, now, action == "RESTORE")
        else:
            raise HTTPException(400, "请选择支持的操作")
        if not result.get("existing"):
            write_audit_log(
                tx,
                category="user_action",
                action="advisor_pick",
                actor_user_id=uid,
                resource_type="advisor_pick",
                resource_id=pick_id,
                detail={"op": action},
            )
        return {"ok": True, "action": action, "symbol": sym, **result}
