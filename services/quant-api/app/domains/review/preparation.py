"""An evidence-bound, read-only list. Only a confirmed plan version can retain its source."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, time
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.market import completed, sessions
from app.domains.review.preparation_sources import PreparationFact, Row, Sources
from app.storage.duckdb_client import DuckDBClient


class PreparationRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: date
    receipt: str = Field(pattern="^[a-f0-9]{64}$")


class PreparationLink(BaseModel):
    id: str
    version: str
    revision: int | None
    prepared: bool


class PreparationItem(BaseModel):
    symbol: str
    name: str
    category: Literal["risk", "plan", "position", "idea"]
    links: list[PreparationLink]
    facts: list[PreparationFact]
    omitted: int
    question: str
    missing: bool
    close: float | None
    change_pct: float | None
    receipt: str


class Preparation(BaseModel):
    as_of: datetime
    since: date
    expected: date | None
    close_day: date | None
    target: date | None
    items: list[PreparationItem]


def _price(value: float | None) -> float | None:
    return float(value) if value and math.isfinite(value) and value > 0 else None


def _quotes(db: DuckDBClient, symbols: list[str], day: date | None) -> dict[str, Row]:
    if not symbols:
        return {}
    marks = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"""SELECT d.symbol,d.name,s.close,s.prev_close FROM stock_directory d
            LEFT JOIN screener_daily_snapshot s ON s.symbol=d.symbol AND s.trade_date=?
            WHERE d.symbol IN ({marks})""",
        [day, *symbols],
    )
    return {r["symbol"]: r for r in rows}


def _linked(plans: list[Row], target: date | None) -> list[PreparationLink]:
    result = []
    for p in plans:
        b = p.get("book") or {}
        info = b.get("preparation") or {}
        result.append(
            PreparationLink(
                id=p["id"],
                version=p["version"],
                revision=b.get("revision"),
                prepared=bool(target and info.get("target") == target.isoformat()),
            )
        )
    return result


def _question(category: str, missing: bool, stale: bool, kinds: set[str]) -> str:
    if category == "risk":
        return "这条风险的依据是否仍成立，原判断是否需要调整？"
    if stale or missing:
        return (
            "补齐最近交易日的收盘记录后，原有判断还成立吗？"
            if category != "idea"
            else "最近交易日的行情和公开材料能否相互印证？"
        )
    if category == "plan":
        return "收盘价与原计划有哪些偏差，次日还需要核对哪些条件？"
    if category == "position":
        return "当前持仓依据是否仍成立，哪些变化会让判断失效？"
    if kinds & {"note", "discovery", "alert"}:
        return "线索能否得到独立证据支持，是否出现相反材料？"
    return "自选股的价格变化是否有可核对的公开依据？"


def _build(src: Sources, symbol: str, row: Row, board: Preparation) -> PreparationItem:
    plans = src.plans[symbol]
    links = _linked(plans, board.target)
    kinds = {f.kind for f in src.facts[symbol]}
    close = _price(row.get("close"))
    prev = _price(row.get("prev_close"))
    stale = not board.close_day or board.close_day != board.expected
    daily = 100 * (close / prev - 1) if close and prev else None
    if daily is not None and not math.isfinite(daily):
        daily = None
    if close and board.close_day:
        delta = f" · 较昨收 {daily:+.2f}%" if daily is not None and math.isfinite(daily) else ""
        text = f"收盘 {close:.2f} 元{delta}"
        if stale:
            text = "历史" + text
        src.add(symbol, "close", board.close_day.isoformat(), board.close_day, text)
        for p in plans:
            stop = _price(p.get("stop"))
            if stop and close <= stop and not stale:
                src.add(
                    symbol,
                    "risk",
                    p["id"],
                    board.close_day,
                    f"收盘价不高于现行{p['source']}防守价 {stop:g} 元，仅作价位对照",
                    True,
                )
    else:
        src.add(symbol, "close", "missing", board.close_day or board.expected, "缺少对应日有效收盘价")
    facts = src.facts[symbol]
    category = (
        "risk"
        if any(f.risk for f in facts)
        else "plan"
        if links
        else "position"
        if "holding" in kinds
        else "idea"
    )
    order = {
        "close": 0,
        "holding": 1,
        "plan": 2,
        "alert": 3,
        "fill": 4,
        "note": 5,
        "discovery": 6,
        "watch": 7,
    }
    facts.sort(key=lambda f: (not f.risk, order.get(f.kind, 0), -(f.day or date.min).toordinal(), f.ref))
    question = _question(category, not close, stale, kinds)
    name = row.get("name") or symbol[:6]
    encoded = json.dumps(
        [
            src.owner,
            symbol,
            name,
            board.since,
            board.expected,
            board.target,
            board.close_day,
            close,
            daily,
            [f.model_dump() for f in facts],
            [link.model_dump() for link in links],
            question,
        ],
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return PreparationItem(
        symbol=symbol,
        name=name,
        category=category,
        links=links,
        facts=facts[:16],
        omitted=max(len(facts) - 16, 0),
        question=question,
        missing=not close,
        close=close,
        change_pct=daily,
        receipt=hashlib.sha256(encoded.encode()).hexdigest(),
    )


def prepare(db: DuckDBClient, owner: str) -> Preparation:
    from .personal_trades import load_journal

    now = sessions.now_cn()
    expected = completed.expected(now)
    active = now.time() >= time(9, 15) and sessions.session_day(now.date())
    since = now.date() if active or not expected else expected
    board = Preparation(
        as_of=now,
        since=since,
        expected=expected,
        close_day=completed.latest(db, now),
        target=sessions.after_overnight(now),
        items=[],
    )
    src = Sources(db, owner, now, since)
    src.ledger(load_journal(db, owner, "actual"))
    src.notifications()
    src.discoveries()
    src.research()
    src.watch()
    quotes = _quotes(db, list(src.facts), board.close_day)
    order = {"risk": 0, "plan": 1, "position": 2, "idea": 3}
    for symbol in src.facts:
        board.items.append(_build(src, symbol, quotes.get(symbol, {}), board))
    board.items.sort(
        key=lambda item: (
            order[item.category],
            any(link.prepared for link in item.links),
            not any(f.kind in {"alert", "note", "discovery", "fill"} for f in item.facts),
            item.symbol,
        )
    )
    return board


def capture(db: DuckDBClient, owner: str, symbol: str, ref: PreparationRef, origin: str | None) -> Row:
    current = prepare(db, owner)
    source = next((i for i in current.items if i.symbol == symbol), None)
    if (
        not source
        or current.target != ref.target
        or source.receipt != ref.receipt
        or (source.links and origin not in {link.id for link in source.links})
    ):
        raise HTTPException(409, "尾盘清单或原计划已更新，请重新核对")
    return {
        "target": ref.target.isoformat(),
        "since": str(current.since),
        "as_of": current.as_of.isoformat(),
        "question": source.question,
        "omitted": source.omitted,
        "facts": [f.model_dump(mode="json") for f in source.facts],
    }
