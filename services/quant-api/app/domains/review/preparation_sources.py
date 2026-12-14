"""Read-only, member-scoped evidence for an upcoming domestic session."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime, time
from typing import Any, Literal

from pydantic import BaseModel

from app.domains.account.research_notes import notebook
from app.domains.market.sessions import CN
from app.domains.monitor.discipline import findings
from app.domains.monitor.preferences import preferences
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Source = Literal["holding", "fill", "risk", "alert", "plan", "note", "discovery", "watch", "close"]
AlertLabel = {1: "个人风险", 2: "计划提醒", 3: "主线变化", 4: "一般动态"}
StateLabel = {"refuted": "判断被证伪", "weaker": "依据减弱", "diverged": "出现分歧"}


class PreparationFact(BaseModel):
    kind: Source
    ref: str
    day: date | None
    text: str
    risk: bool = False


def local_day(value: str | datetime | None) -> date | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value) if isinstance(value, str) else value
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(CN).date()


def caption(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 180 else text[:179] + "…"


class Sources:
    def __init__(self, db: DuckDBClient, owner: str, now: datetime, day: date):
        self.db, self.owner = db, owner
        self.now, self.day = now, day
        self.start = datetime.combine(day, time(), tzinfo=CN).astimezone(UTC).replace(tzinfo=None)
        self.until = now.astimezone(UTC).replace(tzinfo=None)
        self.facts: dict[str, list[PreparationFact]] = defaultdict(list)
        self.plans: dict[str, list[Row]] = defaultdict(list)

    def add(
        self, symbol: str, kind: Source, ref: str, day: date | None, text: str, risk: bool = False
    ) -> None:
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol or ""):
            return
        self.facts[symbol].append(PreparationFact(kind=kind, ref=ref, day=day, text=caption(text), risk=risk))

    def ledger(self, journal: Row) -> None:
        latest = {}
        for f in journal["fills"]:
            sym = f["symbol"]
            at = datetime.fromisoformat(f["at"])
            latest[sym] = f
            if at.date() >= self.day and at.replace(tzinfo=CN) <= self.now:
                direction = "买入" if f["side"] == "buy" else "卖出"
                self.add(
                    sym,
                    "fill",
                    str(f["seq"]),
                    at.date(),
                    f"{at:%H:%M} {direction} {f['quantity']} 股 · 成交 {f['price']:g} 元",
                )
        for change in journal.get("adjustments", []):
            if change["category"] == "cash":
                continue
            sym = change["symbol"]
            if sym not in latest or change["at"] > latest[sym]["at"]:
                latest[sym] = change
        for hold in journal["positions"]:
            sym = hold["symbol"]
            f = latest[sym]
            source = {"opening": "期初带入", "shares": "股数调整"}.get(f.get("category"), "最近成交")
            self.add(
                sym,
                "holding",
                str(f["seq"]),
                date.fromisoformat(f["at"][:10]),
                f"{source}后合计持有 {hold['quantity']} 股 · 成本均价 {hold['average']:.4f} 元",
            )
        for alert in findings(journal, preferences(self.db, self.owner)["settings"]):
            symbols = [alert["symbol"]]
            if alert["rule_type"] == "industry_limit":
                symbols = [
                    pos["symbol"] for pos in journal["positions"] if pos["industry"] == alert["subject"]
                ]
            for sym in symbols:
                self.add(sym, "risk", alert["rule_type"], self.now.date(), alert["message"], True)
        for plan in journal["plans"]:
            book = plan.get("book") or {}
            when = local_day(book.get("recorded_at") or plan.get("saved_at"))
            version = f" · 第 {book['generation']} 条" if book else ""
            self.plans[plan["symbol"]].append(plan)
            self.add(
                plan["symbol"],
                "plan",
                plan["id"],
                when,
                f"{plan['source']}{version} · {plan['goal'] or '原判断待补'}",
            )

    def research(self) -> None:
        for n in notebook(self.db, self.owner, include_shared=False)["notes"]:
            t = n["tracking"] or {}
            when = local_day(n["updated_at"])
            if not t.get("active") and (not when or when < self.day) and n["symbol"] not in self.facts:
                continue
            status = StateLabel.get(n["state"], "")
            text = f"{status} · {n['title']}" if status else n["title"]
            self.add(
                n["symbol"],
                "note",
                n["id"] + "/" + str(n["revision"]),
                when,
                text,
                n["state"] == "refuted" and bool(t.get("active")),
            )
            if (
                t.get("active")
                and t.get("as_of")
                and t.get("evidence")
                and not (n.get("last_attempt") or {}).get("issue")
            ):
                at = date.fromisoformat(str(t["as_of"])[:10])
                if at <= self.now.date():
                    self.add(
                        n["symbol"],
                        "note",
                        n["id"] + "/check",
                        at,
                        ("到期核对 · " if t.get("status") == "due" else "跟踪 · ") + t["evidence"],
                    )

    def notifications(self) -> None:
        rows = self.db.fetchall_dicts(
            """SELECT symbol,event_id,last_at,priority,payload,hits FROM user_alert_history
                WHERE user_id=? AND market='CN_A' AND last_at BETWEEN ? AND ?
                ORDER BY priority,last_at DESC,event_id""",
            [self.owner, self.start, self.until],
        )
        for r in rows:
            data = json.loads(r["payload"])
            label = AlertLabel.get(r["priority"], "提醒")
            at = r["last_at"].replace(tzinfo=UTC).astimezone(CN)
            hits = f" · {r['hits']} 次" if r["hits"] > 1 else ""
            message = ("延时 · " if data.get("is_delayed") else "") + str(
                data.get("message") or "查看提醒记录"
            )
            self.add(
                r["symbol"],
                "alert",
                r["event_id"],
                at.date(),
                f"{at:%H:%M} {label}{hits} · {message}",
                r["priority"] == 1,
            )

    def discoveries(self) -> None:
        rows = self.db.fetchall_dicts(
            """SELECT * FROM (
                 SELECT *,row_number() OVER (PARTITION BY event_id ORDER BY revision DESC) AS pos
                 FROM user_discovery_decisions
                 WHERE user_id=? AND market='CN_A' AND recorded_at BETWEEN ? AND ?
              ) s WHERE pos=1 AND choice IN ('follow','wait') ORDER BY recorded_at DESC,event_id""",
            [self.owner, self.start, self.until],
        )
        for r in rows:
            item = json.loads(r["snapshot"])
            title = str(item.get("title") or "待核对线索")
            text = "继续跟踪" if r["choice"] == "follow" else "等待验证"
            if r["comment_text"]:
                title += " · " + r["comment_text"]
            for sym in item.get("symbols", [])[:5]:
                self.add(sym, "discovery", r["event_id"], local_day(r["recorded_at"]), text + " · " + title)

    def watch(self) -> None:
        rows = self.db.fetchall_dicts(
            """SELECT symbol,created_at,group_name,origin_type FROM user_watchlists
               WHERE user_id=? AND market='CN_A' AND asset_class='EQUITY'
               AND COALESCE(origin_type,'MANUAL') <> 'STARTER'
               ORDER BY sort_order, created_at DESC, symbol LIMIT 20""",
            [self.owner],
        )
        for row in rows:
            self.add(
                row["symbol"],
                "watch",
                row["symbol"],
                local_day(row["created_at"]),
                ("自动跟踪 · " if row["origin_type"] == "AGENT_AUTO" else "已加入")
                + (row["group_name"] or "自选"),
            )
