"""Verify one full-market response before accepting its rows for alerts and charts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float, safe_pct_change


@dataclass(frozen=True)
class DailyBatch:
    day: date
    submitted: int
    rows: list[tuple]
    conflicts: set[str]
    incomplete: int

    @property
    def verified(self) -> set[str]:
        return {r[1] for r in self.rows}


def matching_day(row: dict, day: str) -> bool:
    reported = str(row.get("tradedate") or row.get("trade_date") or "")[:10].replace("-", "")
    return reported == day.replace("-", "")


def daily_batch(day: str, observations: list[dict[str, Any]]) -> DailyBatch:
    """A conflicting pair of exchange aliases must never be settled by input order."""
    dated = date.fromisoformat(day)
    unique = {}
    conflicts: set[str] = set()
    incomplete = set()
    for r in observations:
        if not matching_day(r, day):
            continue
        symbol = normalize_symbol(r.get("symbol", ""))
        close = safe_float(r.get("close"))
        if close <= 0 or not re.fullmatch(r"[0-9]{6}[.](?:SZ|SH|BJ)", symbol):
            continue
        pre = safe_float(r.get("pre_close") or r.get("preclose"))
        o, h, low = (safe_float(r.get(k)) for k in ("open", "high", "low"))
        amount, vol = (safe_float(r.get(k)) for k in ("amount", "vol"))
        if min(o, h, low, pre, amount, vol) <= 0:
            incomplete.add(symbol)
        if (
            (h > 0 and h < max(close, o))
            or (low > 0 and low > min(close, o or close))
            or min(o, h, low, amount, vol) < 0
        ):
            conflicts.add(symbol)
            continue
        row = (
            dated,
            symbol,
            str(r.get("name") or symbol)[:32],
            o,
            h,
            low,
            close,
            pre,
            round(safe_float(r.get("pct_chg"), safe_pct_change(close, pre)), 2),
            vol,
            round(amount / 1e8, 3),
        )
        if symbol in unique and row[3:] != unique[symbol][3:]:
            conflicts.add(symbol)
        unique[symbol] = row
    accepted = unique.keys() - conflicts
    return DailyBatch(
        dated, len(observations), [unique[s] for s in sorted(accepted)], conflicts, len(accepted & incomplete)
    )


def save_batch(
    db: DuckDBClient,
    batch: DailyBatch,
    *,
    started: float,
    received: float,
    is_close: bool,
) -> str:
    """Return the receipt committed with this batch, preserving old rows and adjustment factors."""
    receipt_id = str(uuid4())
    history = getattr(db, "olap", db)
    with history.oltp_transaction() as tx:
        if batch.rows:
            tx.executemany(
                """INSERT INTO screener_daily_snapshot
                (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (trade_date, symbol) DO UPDATE SET
                   name=excluded.name, open=excluded.open, high=excluded.high, low=excluded.low,
                   close=excluded.close, prev_close=excluded.prev_close, pct_chg=excluded.pct_chg,
                   vol=excluded.vol, amount_yi=excluded.amount_yi""",
                batch.rows,
            )
        tx.execute(
            """INSERT INTO market_feed_receipts
              (receipt_id, trade_date, requested_at, received_at, is_close, submitted,
               accepted, rejected, conflicts, missing_fields, examples)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                receipt_id,
                batch.day,
                datetime.fromtimestamp(started, UTC),
                datetime.fromtimestamp(received, UTC),
                is_close,
                batch.submitted,
                len(batch.rows),
                batch.submitted - len(batch.rows),
                len(batch.conflicts),
                batch.incomplete,
                json.dumps(sorted(batch.conflicts)[:10]),
            ],
        )
    return receipt_id
