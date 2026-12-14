"""Append-only personal US executions. The simulation ledger has no write path here."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings
from app.domains.account.books import require_book
from app.domains.audit.logger import write_audit_log
from app.domains.us_options.execution_inputs import JournalChange
from app.domains.us_options.execution_replay import replay
from app.domains.us_options.marks import QuoteBook
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def rows(db: DuckDBClient, owner: str, book_id: str) -> dict[int, Row]:
    return {
        r["seq"]: json.loads(r["payload"])
        for r in db.fetchall_dicts(
            "SELECT seq,payload FROM user_us_journal WHERE user_id=? AND book_id=? ORDER BY seq",
            [owner, book_id],
        )
    }


def enabled_symbols(db: DuckDBClient) -> set[str]:
    return {
        r["symbol"] for r in db.fetchall_dicts("SELECT symbol FROM us_universe_symbols WHERE enabled=TRUE")
    }


def state(
    db: DuckDBClient, owner: str, book_id: str, cfg: Settings, body: JournalChange | None = None
) -> Row:
    require_book(db, owner, "US", book_id)
    current = rows(db, owner, book_id)
    revision = max(current, default=0)
    race = HTTPException(409, "记录已发生变化，请重新读取并核对")
    if body:
        if body.revision != revision or body.book_id != book_id:
            raise race
        event = body.event.model_dump(mode="json")
        encoded = json.dumps(event, ensure_ascii=False, sort_keys=True, allow_nan=False)
        receipt = hashlib.sha256(json.dumps([owner, book_id, revision, encoded]).encode()).hexdigest()
        current[revision + 1] = event
    data = replay(current, QuoteBook(db, cfg), enabled_symbols(db))
    result = dict(**data, revision=revision, currency="USD", book_id=book_id)
    if not body:
        return result
    if body.action == "preview":
        return {**result, "receipt": receipt, "change": event, "committed": False}
    if not hmac.compare_digest(body.receipt, receipt):
        raise HTTPException(409, "核对后内容已变化，请重新预览")
    if not db.execute_returning_one(
        """
        INSERT INTO user_us_journal(user_id,book_id,seq,payload,recorded_at) VALUES (?,?,?,?,?)
        ON CONFLICT(user_id,book_id,seq) DO NOTHING RETURNING seq""",
        [owner, book_id, revision + 1, encoded, datetime.now(UTC).replace(tzinfo=None)],
    ):
        raise race
    write_audit_log(
        db,
        category="user_action",
        action="us_journal_" + event["kind"],
        actor_user_id=owner,
        resource_type="us_journal",
        resource_id=f"{book_id}-{revision + 1}",
    )
    result.update(revision=revision + 1, committed=True)
    return result
