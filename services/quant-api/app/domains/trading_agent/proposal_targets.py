"""Member-approved targets. Each action and its receipt share one transaction."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.auth.provisioning import ensure_user_risk_book
from app.domains.monitor.service import active_plain_id, create_user_monitor_rule, toggle_user_monitor_rule
from app.domains.review import book_changes as book
from app.domains.review import plan_versions as plans
from app.schemas import PositionSlot
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _new_plan(tx: DuckDBClient, owner: str, row: Row, value: Row) -> str:
    # A proposal is always a separate first version. Never overwrite a watch, holding or manual plan.
    plan_id = uuid.uuid4().hex
    low, high, stop = (value[k] for k in ("strike_low", "strike_high", "stop_price"))
    pct = value["planned_pct"]
    goal = (f"参谋建议 · {value['as_of']} · 计划 {pct:g}%　" + str(row["rationale"] or ""))[:500]
    terms = plans.PlanTerms(
        symbol=value["symbol"], goal=goal, invalidation=f"跌破防守价 {stop:.2f} 元，或原有依据失效，需重新核对。",
        primary=0, scenarios=[plans.PlanScenario(
            label="观察区间", low=low, high=high, stop=stop, target=value["target_price"],
            conditions=[f"价格进入 {low:.2f} 至 {high:.2f} 元", "已复核当日行情和原有依据"],
            response="逐项核对后由本人决定，未确认不记作成交。",
        )],
    )
    event = plans.SaveTerms(action="save", confirmed=True, terms=terms, plan_id=plan_id, revision=0)
    plans.commit_plan(tx, owner, plans.ChangePlan(event=event), in_transaction=True)
    return "book:" + plan_id


def _book(tx: DuckDBClient, owner: str) -> Row:
    ensure_user_risk_book(tx, owner)
    lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""
    row = tx.fetchone_dict("SELECT * FROM user_risk_book WHERE user_id=?" + lock, [owner])
    if not row:
        raise HTTPException(409, "没有可用的个人计划，请稍后重试")
    return row


def _slot(tx: DuckDBClient, owner: str, row: Row, value: Row, risk: Row, now: datetime) -> tuple[str, Row]:
    state = _book(tx, owner)
    slots = book._read(state["slots_json"])
    if len(slots) > 5 or any(not isinstance(s, dict) for s in slots):
        raise HTTPException(409, "请先核对五格计划现有记录")
    used = sum(float(s.get("planned_pct") or 0) for s in slots if s.get("symbol"))
    if round(used + value["planned_pct"], 2) > risk["position_cap_pct"]:
        raise HTTPException(409, "合计计划比例会超过研究总仓上限，请核对五格计划")
    index = next((i for i, s in enumerate(slots) if not s.get("symbol") and not s.get("locked_at")), len(slots))
    if index >= 5:
        raise HTTPException(409, "五格计划已满，请先释放空位")
    slot = PositionSlot(
        slot_idx=index, symbol=value["symbol"], name=value["name"], theme=value["theme"] or "参谋建议",
        trig=value["strike_low"], stop=value["stop_price"], target=value["target_price"],
        planned_pct=value["planned_pct"], note=str(row["rationale"] or "")[:140],
    )
    op = book.Slot(kind="slot", index=index, expected_symbol="", expected_locked_at=None, value=slot)
    patch = book._edit_slot(tx, state, op, now)
    updated = book._read(patch["slots_json"])[index]
    _save_slot(tx, owner, patch, now)
    return f"slot_{index}", {
        "index": index, "locked_at": updated["locked_at"], "revision": int(state["revision"]) + 1,
        "was_watched": value["symbol"] in book._read(state["sop_picks_json"]),
    }


def _save_slot(tx: DuckDBClient, owner: str, patch: Row, now: datetime) -> None:
    tx.execute(
        """UPDATE user_risk_book SET slots_json=?,sop_picks_json=?,updated_at=?,revision=revision+1
           WHERE user_id=?""", [patch["slots_json"], patch["sop_picks_json"], now, owner],
    )


def apply(tx: DuckDBClient, owner: str, role: str, row: Row, value: Row, risk: Row, now: datetime) -> tuple[str, Row]:
    if row["proposal_type"] == "BATTLE_PLAN_UPSERT":
        return _new_plan(tx, owner, row, value), {"revision": 1}
    if row["proposal_type"] == "RISK_BOOK_PLAN":
        return _slot(tx, owner, row, value, risk, now)
    if row["proposal_type"] != "MONITOR_RULE_CREATE":
        raise HTTPException(422, "不支持此类行动建议")
    existing = active_plain_id(tx, owner, role, value["symbol"], value["rule_type"], value["threshold"])
    if existing:
        return str(existing), {"reused": True}
    rule = create_user_monitor_rule(
        tx, owner, value["symbol"], value["name"], value["rule_type"], value["threshold"],
        note=(value.get("note") or str(row["rationale"] or ""))[:180], role=role, in_transaction=True,
    )
    return rule["rule_id"], {"reused": False}


def reverse(tx: DuckDBClient, owner: str, row: Row, value: Row, receipt: Row, now: datetime) -> None:
    target = str(row["target_ref_id"] or "")
    conflict = HTTPException(409, "原记录已有变化，请在对应页面核对，未覆盖后续修改")
    if not target or not receipt or receipt.get("reused"):
        raise HTTPException(409, "此项未新建记录，无需撤销")
    if row["proposal_type"] == "BATTLE_PLAN_UPSERT" and target.startswith("book:"):
        event = plans.ArchiveTerms(
            plan_id=target[5:], revision=receipt["revision"], confirmed=True, action="archive",
        )
        plans.commit_plan(tx, owner, plans.ChangePlan(event=event), in_transaction=True)
    elif row["proposal_type"] == "RISK_BOOK_PLAN":
        state = _book(tx, owner)
        if receipt["revision"] != state["revision"]:
            raise conflict
        op = book.Slot(kind="slot", index=receipt["index"], expected_symbol=value["symbol"],
                       expected_locked_at=receipt["locked_at"], value=None)
        patch = book._edit_slot(tx, state, op, now)
        patch["sop_picks_json"] = book._picks(state, [], [] if receipt["was_watched"] else [value["symbol"]])
        _save_slot(tx, owner, patch, now)
    elif row["proposal_type"] == "MONITOR_RULE_CREATE":
        lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""
        rule = tx.fetchone_dict(
            """SELECT threshold FROM monitor_rules WHERE user_id=? AND rule_id=? AND market='CN_A'
               AND symbol=? AND rule_type=? AND enabled=TRUE""" + lock,
            [owner, target, value["symbol"], value["rule_type"]],
        )
        if not rule or rule["threshold"] != value["threshold"]:
            raise conflict
        toggle_user_monitor_rule(tx, owner, target, False, in_transaction=True)
    else:
        raise conflict
