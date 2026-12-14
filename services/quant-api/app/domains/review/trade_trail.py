"""One uninterrupted position. Event time, entry time and later reflections remain distinct."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from app.domains.account import decision_log, research_events
from app.domains.monitor import trail
from app.domains.monitor.preferences import Row, from_stamp, utcnow
from app.domains.review import inventory
from app.domains.review import personal_trades as journal
from app.domains.review.case_references import reference_text
from app.domains.review.daily_recap import ALERT
from app.domains.review.trade_cycles import Holding, holding_cycle
from app.storage.duckdb_client import DuckDBClient

Kind = Literal[
    "plan", "fill", "inventory", "review", "thesis", "check", "report", "alert", "feedback", "news"
]


class TrailPoint(BaseModel):
    id: str
    at: datetime
    kind: Kind
    label: str
    summary: str
    details: list[str] = Field(default_factory=list)
    linked: bool = False
    entered_at: datetime | None = None
    observed_at: datetime | None = None
    snooze_until: datetime | None = None
    fill: int | None = None
    revision: int | None = None
    job_id: str | None = None
    url: str | None = None


class TradeTrail(BaseModel):
    account: journal.Account
    book_id: str
    revision: int
    symbol: str
    holding_seq: int
    opened_at: datetime
    closed_at: datetime | None
    items: list[TrailPoint]


def _moment(row: Row) -> datetime:
    return datetime.fromisoformat(row["at"]).replace(tzinfo=journal.SHANGHAI).astimezone(UTC)


def _entries(rows: list[Row]) -> list[TrailPoint]:
    items = []
    for row in rows:
        seq = row["seq"]
        if "category" in row:
            items.append(
                TrailPoint(
                    id=f"inventory/{seq}",
                    at=_moment(row),
                    entered_at=row["entered_at"],
                    kind="inventory",
                    label="期初持仓" if row["category"] == "opening" else "调整数量",
                    summary=decision_log.posting_label(row),
                    details=[row["note"]] if row.get("note") else [],
                    linked=True,
                )
            )
            continue
        side = "买入" if row["side"] == "buy" else "卖出"
        if row["position_after"] == 0:
            side = "卖出清仓"
        details = [f"成交后持有 {row['position_after']:,} 股"]
        if row.get("reason"):
            details.append("记账时的想法　" + row["reason"])
        items.append(
            TrailPoint(
                id=f"fill/{seq}",
                kind="fill",
                at=_moment(row),
                label=side,
                entered_at=row["entered_at"],
                fill=seq,
                linked=True,
                summary=f"{row['quantity']:,} 股 × {row['price']} 元",
                details=details,
            )
        )
        for review in row.get("review_history", []):
            notes = [row["at"].replace("T", " ") + f" · {side} {row['quantity']:,} 股"]
            if review.get("lesson"):
                notes.append("下次　" + review["lesson"])
            if name := decision_log.MISTAKE.get(review.get("mistake")):
                notes.append("错题　" + name)
            if citation := reference_text(review):
                notes.append(citation)
            if review.get("success"):
                notes.append("收入成功案例")
            items.append(
                TrailPoint(
                    id=f"review/{review['review_seq']}",
                    at=review["reviewed_at"],
                    kind="review",
                    label="逐笔复盘",
                    summary=decision_log.review_label(review),
                    linked=True,
                    fill=seq,
                    details=notes,
                )
            )
    return items


def _plan_refs(rows: list[Row]) -> dict[str, set[int]]:
    refs: dict[str, set[int]] = {}
    for row in rows:
        snapshot = row.get("plan_snapshot") or {}
        book = snapshot.get("book") or {}
        key = row.get("plan")
        if (
            not key
            or key != snapshot.get("id")
            or snapshot.get("symbol") != row["symbol"]
            or key != "book:" + str(book.get("plan_id"))
            or not snapshot.get("version")
            or row.get("plan_version") != snapshot["version"]
            or book.get("version") != snapshot["version"]
        ):
            continue
        # generation is when the terms were confirmed; revision can be a later check.
        refs.setdefault(key, set()).update(n for n in (book.get("generation"), book.get("revision")) if n)
    return refs


def _analysis(
    db: DuckDBClient,
    owner: str,
    symbol: str,
    start: datetime,
    end: datetime,
    now: datetime,
    refs: dict[str, set[int]],
    actual: bool,
) -> list[TrailPoint]:
    items = []
    for mark in decision_log.cycle_sources(db, owner, symbol, now, set(refs), research=actual):
        seen = mark.recorded_at.replace(tzinfo=None)
        attached = mark.plan_id in refs and mark.revision in refs[mark.plan_id]
        # Include exact terms even if attached during retrospective bookkeeping. Do not use
        # an unrelated plan for this stock, or subsequent revisions from another position.
        if not attached and not (actual and start <= seen <= end):
            continue
        items.append(
            TrailPoint(
                id=mark.id,
                at=mark.recorded_at,
                kind="check" if mark.kind == "monitor" else mark.kind,
                label=mark.label,
                summary=mark.summary,
                details=mark.details,
                revision=mark.revision,
                linked=attached,
            )
        )
    if not actual:
        return items
    for row in db.fetchall_dicts(
        """SELECT job_id,revision,payload,recorded_at FROM user_research_reports
           WHERE user_id=? AND recorded_at BETWEEN ? AND ? AND payload LIKE ?""",
        [owner, start, end, "%" + symbol + "%"],
    ):
        scope = json.loads(row["payload"]).get("scope") or {}
        if symbol not in scope.get("symbols", []):
            continue
        items.append(
            TrailPoint(
                id=f"report/{row['job_id']}/{row['revision']}",
                at=row["recorded_at"].replace(tzinfo=UTC),
                kind="report",
                label="研究报告",
                summary=scope.get("question") or "查看当时报告",
                revision=row["revision"],
                job_id=row["job_id"],
            )
        )
    return items


def _notifications(
    db: DuckDBClient,
    owner: str,
    symbol: str,
    start: datetime,
    end: datetime,
    now: datetime,
    refs: dict[str, set[int]],
    holding: Holding,
) -> list[TrailPoint]:
    items = []
    # Only a frozen plan version can link an alert from before entry. A previous round
    # has first claim on its own observations, even when both share the same plan.
    floor = start
    versions: dict[tuple[str, str], datetime] = {}
    for fill in holding.fills:
        if fill.get("plan") in refs and fill.get("plan_version"):
            book = (fill.get("plan_snapshot") or {}).get("book") or {}
            created = from_stamp(book.get("terms_at") or book.get("recorded_at"))
            if created:
                floor = min(floor, created)
                versions[(fill["plan"], fill["plan_version"])] = created
    if holding.prior_exit:
        previous = _moment(holding.prior_exit).replace(tzinfo=None)
        floor = max(floor, previous + timedelta(microseconds=1))
    for mark in trail.marks(db, owner, symbol, until=now, start=floor, end=end):
        data = mark.data
        key = data.get("plan_id")
        version_at = versions.get(("book:" + key, data.get("plan_version"))) if key else None
        linked = version_at is not None and version_at <= mark.observed
        if not linked and (key or mark.observed < start):
            continue
        # Portfolio discipline can cover several books. It cannot be attributed to one position.
        if data.get("source") not in ("rule", "research_job", "research"):
            continue
        if not mark.action and data.get("source") == "research_job" and data.get("report_revision"):
            continue  # the actual report is already dated by delivery
        items.append(
            TrailPoint(
                id=mark.ref,
                at=mark.moment.replace(tzinfo=UTC),
                kind="feedback" if mark.action else "alert",
                label=mark.action or ALERT.get(data.get("priority"), "盯盘提醒"),
                summary=mark.summary,
                details=[mark.merged] if mark.merged else [],
                observed_at=mark.observed.replace(tzinfo=UTC) if mark.action else None,
                snooze_until=mark.until.replace(tzinfo=UTC) if mark.until else None,
                linked=linked,
                job_id=data.get("job_id") if data.get("report_revision") else None,
                revision=data.get("report_revision"),
            )
        )
    return items


def trade_trail(
    db: DuckDBClient, owner: str, account: journal.Account, book_id: str, revision: int, seq: int
) -> TradeTrail:
    holding = holding_cycle(db, owner, account, revision, seq, book_id)
    fill, fills = holding.selected, holding.fills
    rows = sorted([*fills, *holding.postings], key=inventory.order)
    opened = _moment(rows[0])
    closed = _moment(fills[-1]) if fills[-1]["position_after"] == 0 else None
    now = utcnow()
    start = opened.replace(tzinfo=None)
    # At minute precision, do not infer what a member could have seen later in that minute.
    end = min(now, closed.replace(tzinfo=None)) if closed else now
    symbol, refs = fill["symbol"], _plan_refs(fills)
    points = _entries(rows)
    points.extend(_analysis(db, owner, symbol, start, end, now, refs, account == "actual"))
    if account == "actual":
        points.extend(_notifications(db, owner, symbol, start, end, now, refs, holding))
    for event in research_events.public_events(db, start, end, {symbol}):
        points.append(
            TrailPoint(
                id=event["id"],
                at=event["first_seen"],
                kind="news",
                label=event["kind"],
                summary=event["title"],
                url=event["url"],
                details=[event["source"]],
                observed_at=event["released_at"],
            )
        )
    # Stable ordering preserves the journal sequence of trades sharing a minute.
    points.sort(key=lambda p: p.at)
    return TradeTrail(
        symbol=symbol,
        account=account,
        book_id=book_id,
        revision=revision,
        holding_seq=fill["holding_seq"],
        opened_at=opened,
        closed_at=closed,
        items=points,
    )
