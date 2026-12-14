"""Small projections for the bell. Only a matching, active observation may be marked read."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import Field

from app.domains.account.theses import Payload
from app.storage.duckdb_client import DuckDBClient

MAX_NOTICES = 30
# Pre-history imports can have one dated evidence line and an initial zero check_count.
NUMBER = "GREATEST(1,COALESCE(check_count,0))"
PENDING = f"""user_id=? AND tracking AND track_status IN ('updated','due')
              AND track_date IS NOT NULL AND COALESCE(track_evidence,'')<>'' AND check_issue IS NULL
              AND COALESCE(check_read_count,0)<{NUMBER}"""


class Observation(Payload):
    id: str = Field(min_length=1, max_length=64)
    as_of: date
    count: int = Field(strict=True, ge=1, le=2**31 - 1)
    generation: int = Field(strict=True, ge=0, le=2**31 - 1)
    status: Literal["due", "updated"]


class Receipt(Payload):
    observations: list[Observation] = Field(min_length=1, max_length=MAX_NOTICES)


class Notice(Observation):
    title: str
    symbol: str
    updated_at: datetime
    evidence: str


class Updates(Payload):
    total: int
    items: list[Notice]


def pending(db: DuckDBClient, owner: str, *, count_only: bool) -> Updates:
    if count_only:
        total = db.fetch_scalar("SELECT COUNT(*) FROM user_research_notes WHERE " + PENDING, [owner])
        return Updates(total=total, items=[])
    rows = db.fetchall_dicts(
        f"""SELECT n.note_id,n.symbol,n.title,n.track_evidence,n.track_date,n.track_status,
                   COALESCE(v.last_revision,n.created_at) AS modified,
                   COALESCE(n.track_generation,0) AS generation,{NUMBER} AS sequence_no,
                   COUNT(*) OVER() AS total
            FROM user_research_notes n LEFT JOIN (
                SELECT note_id,MAX(recorded_at) AS last_revision FROM user_thesis_versions
                WHERE user_id=? GROUP BY note_id
            ) v ON n.note_id=v.note_id
            WHERE {PENDING}
            ORDER BY CASE WHEN track_status='due' THEN 0 ELSE 1 END, deadline NULLS LAST,
                     track_date DESC,n.note_id LIMIT ?""",
        [owner, owner, MAX_NOTICES],
    )
    items = [
        Notice(
            id=r["note_id"],
            symbol=r["symbol"],
            title=r["title"],
            evidence=r["track_evidence"],
            as_of=r["track_date"],
            status=r["track_status"],
            count=r["sequence_no"],
            generation=r["generation"],
            updated_at=r["modified"].replace(tzinfo=UTC),
        )
        for r in rows
    ]
    return Updates(total=rows[0]["total"] if rows else 0, items=items)


def acknowledge(db: DuckDBClient, owner: str, receipt: Receipt) -> dict[str, int]:
    params = [owner]
    for row in receipt.observations:
        params.extend([row.id, row.as_of, row.count, row.generation, row.status])
    placeholders = ",".join("(?,CAST(? AS DATE),?,?,?)" for _ in receipt.observations)
    rows = db.execute_returning_dicts(
        f"""UPDATE user_research_notes SET check_read_count={NUMBER} WHERE {PENDING}
            AND (note_id,track_date,{NUMBER},COALESCE(track_generation,0),track_status)
            IN ({placeholders}) RETURNING note_id""",
        params,
    )
    return {"affected": len(rows)}
