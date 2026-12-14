"""Revocable member statements. Nothing is learned from page views or unconfirmed text."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from app.domains.account.theses import preferences
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.research.library import Symbol, audit, conflict, missing
from app.domains.strategy.experiments import Input
from app.domains.strategy.notebook import Key, Revision
from app.storage.duckdb_client import DuckDBClient

Layer = Literal["preference", "stock", "plan", "decision", "outcome", "mistake", "learning", "principle"]


class Statement(Input):
    key: Key
    revision: Revision = 0
    category: Layer
    symbol: Symbol | None = None
    content: str = Field(min_length=1, max_length=1200, pattern=r"^[^\x00]+$")
    evidence_kind: Literal["member", "observation", "hypothesis"] = "member"


class Action(Input):
    key: Key
    revision: int = Field(ge=1, lt=2**31 - 1)
    action: Literal["confirm", "disable", "delete"]
    confirmed: Literal[True]


def _item(r: Row) -> Row:
    return {
        "key": r["memory_id"],
        "revision": r["revision"],
        "category": r["category"],
        "symbol": r["symbol"],
        "content": r["content"],
        "evidence_kind": r["evidence_kind"],
        "enabled": r["enabled"],
        "confirmed_at": stamp(r["confirmed_at"]),
        "recorded_at": stamp(r["recorded_at"]),
    }


def entries(db: DuckDBClient, owner: str) -> list[Row]:
    return [
        _item(r)
        for r in db.fetchall_dicts(
            "SELECT * FROM user_research_memories WHERE user_id=? ORDER BY recorded_at DESC,memory_id",
            [owner],
        )
    ]


def relevant(db: DuckDBClient, owner: str, symbols: list[str], *, principles: bool = False) -> list[Row]:
    prefs = preferences(db, owner)
    if not (prefs.discipline if principles else prefs.memory):
        return []
    return [
        r
        for r in entries(db, owner)
        if r["enabled"]
        and r["confirmed_at"]
        and (not r["symbol"] or r["symbol"] in symbols)
        and (r["category"] == "principle") == principles
    ]


def apply(db: DuckDBClient, owner: str, change: Statement | Action) -> list[Row]:
    now = utcnow()
    verb = "save"
    current = db.fetchone_dict(
        "SELECT * FROM user_research_memories WHERE user_id=? AND memory_id=?",
        [owner, change.key],
    )
    if not current and change.revision:
        raise missing()
    if current and current["revision"] != change.revision:
        raise conflict()
    identity = [owner, change.key, change.revision]
    if isinstance(change, Statement):
        if change.category == "stock" and not change.symbol:
            raise HTTPException(422, "请指定记忆所属股票")
        if change.category == "principle" and change.evidence_kind != "member":
            raise HTTPException(422, "纪律原则须由本人明确提出")
        args = [change.category, change.symbol, change.content, change.evidence_kind, now]
        if current:
            # An edit invalidates the confirmation of the previous exact wording.
            result = db.execute_returning_one(
                """UPDATE user_research_memories SET category=?,symbol=?,content=?,evidence_kind=?,
                     recorded_at=?,revision=revision+1,confirmed_at=NULL,enabled=FALSE
                   WHERE user_id=? AND memory_id=? AND revision=? RETURNING revision""",
                [*args, *identity],
            )
        else:
            # A recurring task addresses the exact (key, revision) the member approved.
            # Reissuing even a deleted key could make a new statement match that consent.
            with db.oltp_transaction() as tx:
                if not tx.execute_returning_one(
                    """INSERT INTO user_issued_memory_keys(user_id,memory_id)
                         VALUES (?,?) ON CONFLICT DO NOTHING RETURNING memory_id""",
                    [owner, change.key],
                ):
                    raise conflict()
                result = tx.execute_returning_one(
                    """INSERT INTO user_research_memories
                      (user_id,memory_id,revision,category,symbol,content,evidence_kind,recorded_at)
                      VALUES (?,?,1,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING revision""",
                    [owner, change.key, *args],
                )
                if not result:
                    raise conflict()
    else:
        verb = change.action
        if verb == "delete":
            result = db.execute_returning_one(
                """DELETE FROM user_research_memories WHERE user_id=? AND memory_id=? AND revision=?
                   RETURNING revision""",
                identity,
            )
        else:
            enabled = verb == "confirm"
            assert current
            if enabled and current["evidence_kind"] == "hypothesis":
                raise HTTPException(422, "待核实推测不能直接启用，请核对后改写为本人陈述")
            result = db.execute_returning_one(
                """UPDATE user_research_memories SET enabled=?,confirmed_at=?,recorded_at=?,revision=revision+1
                   WHERE user_id=? AND memory_id=? AND revision=? RETURNING revision""",
                [enabled, now if enabled else current["confirmed_at"], now, *identity],
            )
    if not result:
        raise conflict()
    audit(db, owner, change.key, "memory_" + verb)
    return entries(db, owner)
