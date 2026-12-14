"""Private per-stock chronology, separate from evidence a member can cite or share."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.domains.account.research_events import boundary, local_day
from app.domains.account.research_history import stored_checks
from app.domains.monitor import trail
from app.domains.monitor.preferences import utcnow
from app.domains.review.case_references import reference_text
from app.domains.review.daily_recap import ALERT, PLAN
from app.storage.duckdb_client import DuckDBClient

Kind = Literal["discovery", "thesis", "plan", "monitor", "execution", "review"]
SOURCE = {"theme": "板块研究", "today": "今日总览", "screener": "选股雷达", "research": "个股研究"}
PERIOD = {"short": "短线", "trend": "趋势", "general": "综合"}
VERDICT = {"yes": "满足", "no": "未满足", "unknown": "待核对"}
DISCIPLINE = {"planned": "按计划执行", "adapted": "依据新信息调整", "unplanned": "计划外操作"}
THESIS = {"valid": "原判断仍成立", "changed": "依据有变", "invalid": "原判断已失效", "unclear": "证据不足"}
MISTAKE = {
    "timing": "时机判断",
    "size": "仓位管理",
    "exit": "退出执行",
    "emotion": "情绪影响",
    "other": "其他偏差",
}
Row = dict[str, Any]


class DecisionMark(BaseModel):
    id: str
    recorded_at: datetime
    kind: Kind
    label: str
    summary: str
    details: list[str]
    revision: int | None = None
    source_day: date | None = None
    note_id: str | None = None
    plan_id: str | None = None
    archived: bool = False
    book_id: str | None = None
    fill: int | None = None
    occurred: str | None = None
    voided: bool = False


class DecisionLog(BaseModel):
    symbol: str
    through: datetime
    counts: dict[str, int]
    total: int
    items: list[DecisionMark]
    undated_checks: int


class _Log:
    def __init__(self, db: DuckDBClient, owner: str, symbol: str, until: datetime):
        self.db = db
        self.owner = owner
        self.symbol = symbol
        self.until = until
        self.scope = [owner, symbol, until]
        self.items: list[DecisionMark] = []
        self.undated_checks = 0

    def record(
        self, ref: str, moment: datetime, kind: Kind, label: str, summary: str, *details: str | None, **links
    ) -> DecisionMark:
        item = DecisionMark(
            id=hashlib.sha256(f"{kind}/{ref}".encode()).hexdigest()[:24],
            kind=kind,
            label=label,
            summary=summary,
            details=[line for line in details if line],
            recorded_at=moment.replace(tzinfo=UTC),
            **links,
        )
        self.items.append(item)
        return item

    def discovery(self):
        for row in self.db.fetchall_dicts(
            """SELECT created_at,log_id FROM audit_logs
               WHERE actor_user_id=? AND resource_id=? AND created_at<=?
                 AND action='watchlist_add' AND resource_type='watchlist'
                 AND category='user_action' AND outcome='SUCCESS' ORDER BY created_at,log_id""",
            self.scope,
        ):
            self.record(
                "watch/" + row["log_id"],
                row["created_at"],
                "discovery",
                "加入自选",
                "记录关注，等待进一步核验",
            )
        # Only the original selection is immutable. Never backdate the latest score or price.
        for row in self.db.fetchall_dicts(
            """SELECT pool_id,added_at,ai_summary_json FROM user_research_pool
               WHERE user_id=? AND symbol=? AND added_at<=?""",
            self.scope,
        ):
            raw = row["ai_summary_json"]
            data = json.loads(raw) if isinstance(raw, str) else raw
            source = (data or {}).get("selection")
            if not source or source.get("source") not in SOURCE:
                continue
            day = date.fromisoformat(source["day"])
            if day > local_day(row["added_at"]):
                continue
            self.record(
                row["pool_id"],
                row["added_at"],
                "discovery",
                "加入观察计划",
                " · ".join(filter(None, [SOURCE[source["source"]], source.get("sector_name")])),
                *_selection(source),
                source_day=day,
                plan_id="pool:" + row["pool_id"],
            )

    def research(self):
        for row in self.db.fetchall_dicts(
            """SELECT n.note_id,v.payload,v.revision,v.reason,v.recorded_at
               FROM user_thesis_versions v JOIN user_research_notes n
               ON v.user_id=n.user_id AND v.note_id=n.note_id
               WHERE v.user_id=? AND n.symbol=? AND v.recorded_at<=?""",
            self.scope,
        ):
            draft = json.loads(row["payload"])["draft"]
            verb = "修订" if row["revision"] > 1 else "记录"
            self.record(
                f"{row['note_id']}/{row['revision']}",
                row["recorded_at"],
                "thesis",
                verb + PERIOD.get(draft.get("horizon"), "综合") + "判断",
                draft["title"],
                draft["thesis"],
                _remark("依据", draft.get("evidence")),
                _remark("反证", draft.get("counter")),
                _remark("修订原因", row["reason"]) if verb == "修订" else None,
                revision=row["revision"],
                note_id=row["note_id"],
            )
        for row in self.db.fetchall_dicts(
            """SELECT note_id,check_history,track_date,track_evidence FROM user_research_notes
               WHERE user_id=? AND symbol=? AND created_at<=?""",
            self.scope,
        ):
            for n, check in enumerate(stored_checks(row)):
                if not check.checked_at or not check.checked_at.tzinfo:
                    self.undated_checks += 1
                    continue
                seen = check.checked_at.astimezone(UTC).replace(tzinfo=None)
                if seen <= self.until and boundary(check.as_of) <= seen:
                    self.record(
                        f"check/{row['note_id']}/{n}",
                        seen,
                        "monitor",
                        "收盘核验",
                        check.evidence,
                        source_day=check.as_of,
                        note_id=row["note_id"],
                    )

    def plans(self, related: set[str] | None = None):
        if related == set():
            return
        past = {}
        for row in self.db.fetchall_dicts(
            """SELECT plan_id,revision,action,payload,recorded_at FROM user_plan_versions
               WHERE user_id=? AND symbol=? AND recorded_at<=? ORDER BY revision DESC,plan_id""",
            self.scope,
        ):
            pid, action = row["plan_id"], row["action"]
            if related is not None and "book:" + pid not in related:
                continue
            data = json.loads(row["payload"])
            terms = data["terms"]
            past.setdefault(pid, action == "archive")
            check = data.get("checked_scenario") if action == "check" else None
            case = terms["scenarios"][check if check is not None else terms["primary"]]
            results = data["checks"][str(check)] if check is not None else {}
            lines = [case["label"] + " · " + case["response"]]
            for i, condition in enumerate(case["conditions"]):
                lines.append(
                    VERDICT[results["results"][i]] + "　" + condition if results else "条件　" + condition
                )
            linked = data.get("note") or {}
            selection = (data.get("origin") or {}).get("selection") or {}
            self.record(
                f"{pid}/{row['revision']}",
                row["recorded_at"],
                "plan",
                PLAN.get(action, "预案变化"),
                terms["goal"],
                *lines,
                _remark("核验笔记", results.get("memo")),
                _remark("失效条件", terms["invalidation"]),
                _remark("依据", linked.get("title")),
                _remark("立项判断", linked.get("thesis")),
                _remark("立项反证", linked.get("counter_evidence")),
                *_selection(selection),
                revision=row["revision"],
                plan_id="book:" + pid,
                note_id=linked.get("note_id"),
                archived=past[pid],
            )

    def alerts(self):
        for point in trail.marks(self.db, self.owner, self.symbol, until=self.until):
            self.record(
                point.ref,
                point.moment,
                "monitor",
                point.action or ALERT.get(point.data.get("priority"), "盯盘提醒"),
                point.summary,
                point.merged,
            )

    def executions(self):
        # Later reviews and reversals identify a fill by its owner/account sequence, never by price.
        refs: dict[int, list[DecisionMark]] = {}
        for row in self.db.fetchall_dicts(
            """SELECT seq,payload,recorded_at FROM user_trade_journal
               WHERE user_id=? AND account='actual' AND recorded_at<=? ORDER BY seq""",
            [self.owner, self.until],
        ):
            event = json.loads(row["payload"])
            kind = event["kind"]
            seq = row["seq"]
            at = row["recorded_at"]
            if kind in {"inventory", "fill"} and event["symbol"] == self.symbol:
                book = event.get("book_id", "main")
                if kind == "inventory":
                    mark = self.record(
                        str(seq),
                        at,
                        "execution",
                        "持仓对账",
                        posting_label(event),
                        event.get("note"),
                        book_id=book,
                        occurred=event["at"],
                    )
                else:
                    plan = event.get("plan_snapshot") or {}
                    verb = "买入" if event["side"] == "buy" else "卖出"
                    title = f"{verb} {event['quantity']:,} 股 × {event['price']} 元"
                    fee = event.get("fee")
                    mark = self.record(
                        str(seq),
                        at,
                        "execution",
                        "登记成交",
                        title,
                        _remark("当时想法", event.get("reason")),
                        "未填费用" if fee is None else f"费用 {fee} 元",
                        _remark("记账时的计划", plan.get("goal"))
                        or ("缺少原计划快照" if event.get("plan") else "未关联计划"),
                        *_selection(plan.get("selection") or {}),
                        book_id=book,
                        fill=seq,
                        occurred=event["at"],
                    )
                refs[seq] = [mark]
            elif kind in {"review", "void", "cancel_inventory"} and event["seq"] in refs:
                chain = refs[event["seq"]]
                original = chain[0]
                if kind == "review":
                    chain.append(
                        self.record(
                            str(seq),
                            at,
                            "review",
                            "逐笔复盘",
                            review_label(event),
                            original.summary,
                            _remark("下次", event.get("lesson")),
                            _remark("错题", MISTAKE.get(event.get("mistake"))),
                            reference_text(event),
                            "收入成功案例" if event.get("success") else None,
                            occurred=original.occurred,
                            book_id=original.book_id,
                            fill=original.fill,
                        )
                    )
                else:
                    for mark in chain:
                        mark.voided = True
                    self.record(
                        str(seq),
                        at,
                        "execution",
                        "撤销成交" if kind == "void" else "撤销对账",
                        original.summary,
                        "已从本组合撤销，保留当时的记录。",
                        occurred=original.occurred,
                    )


def cycle_sources(
    db: DuckDBClient, owner: str, symbol: str, until: datetime, plans: set[str], *, research: bool
) -> list[DecisionMark]:
    log = _Log(db, owner, symbol, until)
    if research:
        log.research()
    log.plans(plans)
    return log.items


def _remark(label: str, value: str | None) -> str | None:
    return label + "　" + value if value else None


def _selection(source: Row) -> list[str | None]:
    if not source:
        return []
    label = SOURCE.get(source.get("source"), "入选依据")
    peers = "、".join(p["name"] for p in source.get("peers", []))
    return [
        f"{label}　{source['day']}" + (" · 盘中观察" if source.get("partial") else ""),
        source.get("basis"),
        _remark("当时对比", peers),
        _remark("个人标注", source.get("reason")),
    ]


def posting_label(event: Row) -> str:
    if event["category"] == "cash":
        return f"现金变动 {event['amount']} 元"
    if event["category"] == "opening":
        return f"期初 {event['quantity']:,} 股 · 总成本 {event['amount']} 元"
    return f"股数调整 {event['previous']:,} 股 → {event['quantity']:,} 股"


def review_label(event: Row) -> str:
    labels = [THESIS.get(event.get("thesis")), DISCIPLINE.get(event.get("discipline")), event.get("note")]
    if any(labels):
        return " · ".join(filter(None, labels))
    if event.get("case_snapshot"):
        return "对照旧案例"
    return (
        "更新复盘标记"
        if (event.get("success") or event.get("mistake") or event.get("lesson"))
        else "清空这笔复盘"
    )


def read_log(
    db: DuckDBClient,
    owner: str,
    symbol: str,
    *,
    day: date | None = None,
    through: datetime | None = None,
    kind: Kind | None = None,
    offset: int = 0,
    limit: int = 32,
) -> DecisionLog:
    now = utcnow()
    if day and not date(1990, 1, 1) <= day <= local_day(now):
        raise HTTPException(422, "请选择今天或过去的日期")
    until = min(now, boundary(day)) if day else now
    if through:
        if through.tzinfo is None or through.year < 1990:
            raise HTTPException(422, "请刷新后重新选择时间")
        until = min(until, through.astimezone(UTC).replace(tzinfo=None))
    log = _Log(db, owner, symbol, until)
    log.discovery()
    log.research()
    log.plans()
    log.alerts()
    log.executions()
    counts = Counter(i.kind for i in log.items)
    items = [item for item in reversed(log.items) if not kind or item.kind == kind]
    items.sort(key=lambda x: x.recorded_at, reverse=True)
    return DecisionLog(
        symbol=symbol,
        through=until.replace(tzinfo=UTC),
        counts=dict(counts),
        total=len(items),
        items=items[offset : offset + limit],
        undated_checks=log.undated_checks,
    )
