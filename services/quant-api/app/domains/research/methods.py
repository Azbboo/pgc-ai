"""Opt-in personal screening methods. A saved experiment is not an active method."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.research import library
from app.domains.strategy.experiments import Input, Study, run
from app.domains.strategy.notebook import Key, Revision
from app.storage.duckdb_client import DuckDBClient


class Proposal(Input):
    source: library.Ref
    study: Study
    confirmed: Literal[True]


class Adopt(Proposal):
    key: Key
    revision: Revision
    title: library.Title
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    accept: Literal[True]


class Disable(library.Ref):
    action: Literal["disable"]
    confirmed: Literal[True]


def verify(db: DuckDBClient, owner: str, proposal: Proposal) -> Row:
    library.usable(db, owner, proposal.source)
    return run(db, proposal.study)


def _entry(r: Row, full: bool = False) -> Row:
    result = json.loads(r["payload"])
    return {
        "key": r["method_id"],
        "revision": r["revision"],
        "title": r["title"],
        "active": r["active"],
        "source": {"key": r["material_id"], "revision": r["material_revision"]},
        "recorded_at": stamp(r["recorded_at"]),
        "study": result["study"],
        "digest": result["digest"],
        "summary": result["summary"],
        **({"result": result} if full else {}),
    }


def history(db: DuckDBClient, owner: str, key: str | None = None) -> list[Row]:
    if key:
        rows = db.fetchall_dicts(
            """SELECT * FROM user_method_versions WHERE user_id=? AND method_id=?
               ORDER BY revision DESC LIMIT 60""",
            [owner, key],
        )
    else:
        rows = db.fetchall_dicts(
            """SELECT * FROM (
                SELECT *,row_number() OVER(PARTITION BY method_id ORDER BY revision DESC) AS n
                  FROM user_method_versions WHERE user_id=?
                ) current_methods WHERE n=1 ORDER BY recorded_at DESC""",
            [owner],
        )
    return [_entry(r) for r in rows]


def read(db: DuckDBClient, owner: str, ref: library.Ref, *, enabled: bool = False) -> Row:
    current = db.fetchone_dict(
        """SELECT * FROM user_method_versions WHERE user_id=? AND method_id=? AND revision=?""",
        [owner, ref.key, ref.revision],
    )
    if not current:
        raise library.missing()
    if enabled:
        latest = db.fetch_scalar(
            "SELECT MAX(revision) FROM user_method_versions WHERE user_id=? AND method_id=?",
            [owner, ref.key],
        )
        if latest != ref.revision or not current["active"]:
            raise library.conflict()
    return _entry(current, True)


def record(db: DuckDBClient, owner: str, change: Adopt | Disable) -> Row:
    if isinstance(change, Adopt):
        result = verify(db, owner, change)
        if result["digest"] != change.digest:
            raise HTTPException(409, "样本或规则发生变化，请重新验证")
        if not result["summary"]["samples"]:
            raise HTTPException(422, "没有完整观察样本，请调整后重新验证")
        active = True
        title = change.title
        ref = change.source
    else:
        item = read(db, owner, change, enabled=True)
        result = item["result"]
        title = item["title"]
        ref = library.Ref(**item["source"])
        active = False
    with db.oltp_transaction() as tx:
        revision = tx.fetch_scalar(
            "SELECT MAX(revision) FROM user_method_versions WHERE user_id=? AND method_id=?",
            [owner, change.key],
        )
        if (revision or 0) != change.revision:
            raise library.conflict()
        if active:
            library.usable(tx, owner, ref)
        if not tx.execute_returning_one(
            """INSERT INTO user_method_versions
             (user_id,method_id,revision,title,material_id,material_revision,active,payload,recorded_at)
             VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING revision""",
            [
                owner,
                change.key,
                change.revision + 1,
                title,
                ref.key,
                ref.revision,
                active,
                json.dumps(result, ensure_ascii=False, allow_nan=False),
                utcnow(),
            ],
        ):
            raise library.conflict()
    library.audit(db, owner, change.key, "method_adopt" if active else "method_disable")
    return history(db, owner, change.key)[0]
