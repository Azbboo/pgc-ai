"""Morning plan desk. All mutations are private OLTP transactions."""

import json
import re
from datetime import UTC, date, datetime
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from app.domains.market import sessions
from app.domains.membership import entitlement
from app.domains.trading_agent.profile_service import lock_member
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

from . import today_desk_sources as sources
from .plan_versions import ArchiveTerms, ChangePlan, commit_plan
from .today_desk_quotes import hydrate, phase_label, target_day
from .today_desk_schemas import (
    Decision,
    TodayPlanDeskPayload,
    TodayPlanItem,
    TodayPlanLevels,
    TodayPlanMutationReceipt,
    TodayPlanQuickAdd,
    TodayPlanSummary,
)


def load_today_plan_desk(db: DuckDBClient, owner: str, day: date | None = None) -> TodayPlanDeskPayload:
    at = sessions.now_cn()
    getattr(db, "olap", db).check_published_snapshot(force=True)
    day = target_day(db, at, day)
    phase, label = phase_label(day, at)
    rows = sources.collect(db, owner)
    hydrate(db, rows, day, at)
    items = [TodayPlanItem.model_validate(r) for r in rows.values()]
    summary = TodayPlanSummary(
        total=len(items),
        formal_count=sum(i.tier == "formal" for i in items),
        watch_count=sum(i.tier == "watch" for i in items),
        ai_pending_count=sum(i.tier == "ai_pending" for i in items),
        auction_ready_count=sum(i.m_price is not None for i in items),
        alert_count=sum(i.alerts_mounted for i in items),
    )
    return TodayPlanDeskPayload(
        trade_date=day.isoformat(),
        auction_phase=phase,
        auction_phase_label=label,
        summary=summary,
        items=items,
    )


def _symbol(raw: str) -> str:
    s = raw.strip().upper()
    if not re.fullmatch(r"[0-9]{6}(?:\.(?:SH|SZ|BJ))?", s) or ("." in s and normalize_symbol(s[:6]) != s):
        raise HTTPException(422, "请填写有效的六位股票代码，可带交易所后缀")
    return normalize_symbol(s)


def _directory(db: DuckDBClient, symbols: list[str]) -> dict[str, str]:
    ph = ",".join("?" for _ in symbols)
    names = {
        r["symbol"].upper(): r["name"]
        for r in db.fetchall_dicts(
            f"SELECT symbol,name FROM stock_directory WHERE UPPER(symbol) IN ({ph})", symbols
        )
    }
    missing = [s for s in symbols if s not in names]
    if missing:
        raise HTTPException(422, "证券名录中查不到 " + "、".join(missing))
    return names


def _sync_decision(tx, owner, sym, meta, status, now):
    if meta.get("agent_pick_id"):
        tx.execute(
            """UPDATE user_agent_sync_log SET status=?, updated_at=?
               WHERE user_id=? AND UPPER(symbol)=? AND pick_id=? AND target_module='RESEARCH_POOL'""",
            ["CONFIRMED" if status == "WATCH" else "DISMISSED", now, owner, sym, meta["agent_pick_id"]],
        )


def _save(tx, owner, sym, name, existing, meta, body, origin, slot):
    now = datetime.now(UTC).replace(tzinfo=None)
    expired = existing.get("lifecycle_stage") in ("EXITED", "ELIMINATED")
    if expired:
        # An explicit new observation must not inherit a previous holding's prices or audit.
        tx.execute(
            "DELETE FROM user_research_pool WHERE user_id=? AND pool_id=?", [owner, existing["pool_id"]]
        )
        tx.execute("DELETE FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?", [owner, sym])
        existing, meta = {}, {}
    summary = sources.decode(existing.get("ai_summary_json"), {})
    fields = sources.pool_levels({**existing, **meta}) if existing else sources.slot_levels(slot)
    if not existing and fields.get("planned_pct") is not None:
        legacy_pct = fields["planned_pct"]
        fields["planned_pct"] = int(legacy_pct) if legacy_pct.is_integer() else None
    changes = body.model_dump(exclude_unset=True, include=set(TodayPlanLevels.model_fields))
    # A held stock's trailing stop can move above the original entry. Only revalidate
    # that range when changing prices, not when adding a source or editing a note.
    if existing and not changes.keys() & {"low", "high", "stop", "target"}:
        fields = {"planned_pct": fields["planned_pct"]}
    fields.update(changes)
    try:
        levels = TodayPlanLevels.model_validate(fields)
    except ValidationError as exc:
        raise HTTPException(422, str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from None
    if "note" in body.model_fields_set:
        summary["desk_note"] = levels.note
    elif not existing:
        summary["desk_note"] = slot.get("note") or slot.get("theme") or ""
    source = existing.get("source_tag") or origin
    status = meta.get("plan_status")
    activate = status in ("AI_PENDING", "AI_ARCHIVED")
    if isinstance(body, TodayPlanQuickAdd) and existing:
        history = [sources.label(source), *(summary.get("desk_sources") or []), origin]
        normalized = list(dict.fromkeys(history))
        if not changes and not activate and meta and normalized == list(dict.fromkeys(history[:-1])):
            return
        summary["desk_sources"] = normalized[:32]
        if activate:
            source = origin
    values = [
        levels.low or 0,
        levels.high or 0,
        levels.stop or 0,
        levels.target or 0,
        levels.stop or 0,
        levels.target or 0,
    ]
    raw = json.dumps(summary, ensure_ascii=False, allow_nan=False)
    if existing:
        # A duplicate import or note edit must never replace a holding's original stop with its trailing stop.
        updates = {"ai_summary_json": raw, "source_tag": source, "stage_updated_at": now}
        for field, columns in (
            ("low", ("strike_low",)),
            ("high", ("strike_high",)),
            ("stop", ("stop_price", "trailing_stop")),
            ("target", ("target_price", "tp1_price")),
        ):
            if field in changes:
                updates.update({column: changes[field] or 0 for column in columns})
        setters = ", ".join(f"{column}=?" for column in updates)
        tx.execute(
            f"UPDATE user_research_pool SET {setters} WHERE user_id=? AND pool_id=?",
            [*updates.values(), owner, existing["pool_id"]],
        )
    else:
        tx.execute(
            """INSERT INTO user_research_pool
               (pool_id,user_id,symbol,name,ai_grade,ai_summary_json,source_tag,strike_low,strike_high,
                stop_price,target_price,trailing_stop,tp1_price,added_at,analyzed_at)
               VALUES (?,?,?,?,'PENDING',?,?,?,?,?,?,?,?,?,?)""",
            [str(uuid4()), owner, sym, name, raw, source, *values, now, now],
        )
    if meta:
        if activate:
            _sync_decision(tx, owner, sym, meta, "WATCH", now)
        tx.execute(
            """UPDATE user_battle_plan_meta SET planned_pct=?,plan_status=?,origin_type='MANUAL',updated_at=?
               WHERE user_id=? AND UPPER(symbol)=?""",
            [levels.planned_pct, "WATCH" if activate or not existing else status or "WATCH", now, owner, sym],
        )
    else:
        tx.execute(
            """INSERT INTO user_battle_plan_meta
               (user_id,symbol,plan_status,planned_pct,source_strategy,updated_at)
               VALUES (?,?,'WATCH',?,?,?)""",
            [owner, sym, levels.planned_pct, source, now],
        )


def _write(tx, owner, names, body, origin):
    symbols = list(names)
    ph = ",".join("?" for _ in symbols)
    lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""

    def read(table):
        rows = tx.fetchall_dicts(
            f"SELECT * FROM {table} WHERE user_id=? AND UPPER(symbol) IN ({ph})" + lock, [owner, *symbols]
        )
        mapped = {r["symbol"].upper(): r for r in rows}
        if len(mapped) != len(rows):
            raise HTTPException(409, "同一股票有多条观察，请先到作战池核对")
        return mapped

    meta = read("user_battle_plan_meta")
    pool = read("user_research_pool")
    missing = {
        sym
        for sym in symbols
        if sym not in pool or pool[sym].get("lifecycle_stage") in ("EXITED", "ELIMINATED")
    }
    if missing:
        entitlement.enforce_monthly_quota(
            tx,
            owner,
            used_count=entitlement.get_monthly_research_pool_count(tx, owner),
            requested_units=len(missing),
            quota_key="research_pool_monthly",
            item_label="研选池入池",
        )
    slots, picks = sources.risk_lists(tx, owner) if missing else ([], [])
    observed = {normalize_symbol(s) for s in picks if isinstance(s, str)}
    for sym in symbols:
        slot = next(
            (s for s in slots if isinstance(s, dict) and normalize_symbol(s.get("symbol")) == sym), {}
        )
        source = origin or ("核心计划" if slot else "复盘观察" if sym in observed else "手动秒加")
        _save(tx, owner, sym, names[sym], pool.get(sym, {}), meta.get(sym, {}), body, source, slot)


def quick_add_today_plan(db: DuckDBClient, owner: str, body: TodayPlanQuickAdd) -> TodayPlanMutationReceipt:
    symbols = list(dict.fromkeys(_symbol(raw) for raw in body.symbols))
    names = _directory(db, symbols)
    with entitlement.get_user_quota_lock(owner), db.oltp_transaction() as tx:
        lock_member(tx, owner)
        _write(tx, owner, names, body, sources.label(body.origin_tag or "手动秒加"))
    return TodayPlanMutationReceipt(symbols=symbols, message=f"已加入今日预案，共 {len(symbols)} 只")


def update_today_plan_levels(
    db: DuckDBClient, owner: str, symbol: str, body: TodayPlanLevels
) -> TodayPlanMutationReceipt:
    sym = _symbol(symbol)
    with entitlement.get_user_quota_lock(owner), db.oltp_transaction() as tx:
        lock_member(tx, owner)
        if plans := sources.books(tx, owner, sym):
            return TodayPlanMutationReceipt(
                symbols=[sym],
                has_formal_plan=True,
                formal_plan_id="book:" + plans[0]["plan_id"],
                message="已有正式条件单，请在修改正式预案中确认新版本",
            )
        _write(tx, owner, _directory(tx, [sym]), body, None)
    return TodayPlanMutationReceipt(symbols=[sym], message="已保存观察价位与备注")


def remove_today_plan(
    db: DuckDBClient, owner: str, symbol: str, archive_formal: bool = False
) -> TodayPlanMutationReceipt:
    sym = _symbol(symbol)
    with db.oltp_transaction() as tx:
        lock_member(tx, owner)
        plans = sources.books(tx, owner, sym)
        if archive_formal:
            for plan in plans:
                event = ArchiveTerms(
                    action="archive", confirmed=True, plan_id=plan["plan_id"], revision=plan["revision"]
                )
                commit_plan(tx, owner, ChangePlan(event=event), in_transaction=True)
        # Prevent a rerun of the same recommendation from re-inserting a removed candidate.
        tx.execute(
            """UPDATE user_agent_sync_log SET status='DISMISSED',updated_at=?
               WHERE user_id=? AND UPPER(symbol)=? AND target_module='RESEARCH_POOL'
               AND status IN ('ACTIVE','CONFIRMED') AND pick_id IN (
                   SELECT agent_pick_id FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?
               )""",
            [datetime.now(UTC).replace(tzinfo=None), owner, sym, owner, sym],
        )
        tx.execute("DELETE FROM user_research_pool WHERE user_id=? AND UPPER(symbol)=?", [owner, sym])
        tx.execute("DELETE FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?", [owner, sym])
        slots, picks = sources.risk_lists(tx, owner, lock=True)
        remaining = [p for p in picks if not isinstance(p, str) or normalize_symbol(p) != sym]
        cleared = [
            {"slot_idx": i, "symbol": "", "status": "EMPTY"}
            if isinstance(s, dict) and normalize_symbol(s.get("symbol")) == sym
            else s
            for i, s in enumerate(slots)
        ]
        if remaining != picks or cleared != slots:
            tx.execute(
                """UPDATE user_risk_book SET slots_json=?,sop_picks_json=?,revision=revision+1,updated_at=?
                   WHERE user_id=?""",
                [json.dumps(cleared), json.dumps(remaining), datetime.now(UTC).replace(tzinfo=None), owner],
            )
    kept = bool(plans) and not archive_formal
    return TodayPlanMutationReceipt(
        symbols=[sym],
        has_formal_plan=kept,
        formal_plan_id="book:" + plans[0]["plan_id"] if kept else None,
        message="已移出观察，正式预案仍保留" if kept else "已移出今日预案",
    )


def resolve_ai_pending_today_plan(
    db: DuckDBClient, owner: str, symbol: str, decision: Decision
) -> TodayPlanMutationReceipt:
    sym = _symbol(symbol)
    status = "WATCH" if decision == "confirm" else "AI_ARCHIVED"
    with db.oltp_transaction() as tx:
        lock_member(tx, owner)
        suffix = " FOR UPDATE" if hasattr(tx, "oltp") else ""
        meta = tx.fetchone_dict(
            "SELECT plan_status,agent_pick_id FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?"
            + suffix,
            [owner, sym],
        )
        if not meta or meta["plan_status"] not in ("AI_PENDING", status):
            raise HTTPException(409, "候选已变化，请刷新后重新核对")
        if meta["plan_status"] == "AI_PENDING":
            now = datetime.now(UTC).replace(tzinfo=None)
            tx.execute(
                """UPDATE user_battle_plan_meta SET plan_status=?, updated_at=?,
                   origin_type=CASE WHEN ?='WATCH' THEN 'MANUAL' ELSE origin_type END
                   WHERE user_id=? AND UPPER(symbol)=?""",
                [status, now, status, owner, sym],
            )
            _sync_decision(tx, owner, sym, meta, status, now)
    return TodayPlanMutationReceipt(
        symbols=[sym], plan_status=status, message="已保留观察" if status == "WATCH" else "已忽略候选"
    )
