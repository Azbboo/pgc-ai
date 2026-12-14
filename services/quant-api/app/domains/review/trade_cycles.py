"""Match effective fills and unit movements by owner, account, book and uninterrupted holding."""

from dataclasses import dataclass

from fastapi import HTTPException

from app.domains.review import personal_trades as journal
from app.domains.review.inventory import Row, positions
from app.storage.duckdb_client import DuckDBClient


@dataclass(frozen=True)
class Holding:
    selected: Row
    fills: list[Row]
    postings: list[Row]
    prior_exit: Row | None


def holding_cycle(
    db: DuckDBClient,
    owner: str,
    account: journal.Account,
    revision: int,
    seq: int,
    book_id: str | None = None,
) -> Holding:
    latest, active, _, adjustments = journal.active_records(db, owner, account, book_id, with_times=True)
    if latest != revision:
        raise HTTPException(409, "账本已变化，请刷新后重试")
    f = active.get(seq)
    if not f:
        raise HTTPException(404, "未找到对应成交")
    symbol = f["symbol"]
    rows = sorted(
        (
            i
            for i in active.values()
            if i["symbol"] == symbol and i.get("book_id", "main") == f.get("book_id", "main")
        ),
        key=lambda i: (i["at"], i["seq"]),
    )
    postings = [
        p for p in adjustments.values() if p["symbol"] == symbol and p["book_id"] == f.get("book_id", "main")
    ]
    positions(rows, postings)
    cycle = [r for r in rows if r["holding_seq"] == f["holding_seq"]]
    changes = [p for p in postings if p.get("holding_seq") == f["holding_seq"]]
    start = rows.index(cycle[0])
    return Holding(f, cycle, changes, rows[start - 1] if start else None)
