"""Refresh opt-in private research evidence only from dated A-share closing snapshots."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.account.research_history import CloseCheck, checks_adapter, stored_checks  # noqa: E402
from app.domains.market.pulse_fields import observed  # noqa: E402
from app.domains.market.sessions import closed_through, session_day  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")
DEFAULT_BATCH_SIZE = 100


def _pending(
    db: DuckDBClient, day: date | None, batch_size: int = DEFAULT_BATCH_SIZE
) -> list[dict[str, Any]]:
    """Pick one bounded batch. A holding is a scheduling signal, never a risk verdict."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    bounds = [day, day] if day else []
    due = "OR n.track_date < ? OR (n.track_date = ? AND n.track_status='waiting')" if day else ""
    rows = db.fetchall_dicts(
        f"""SELECT n.note_id,n.user_id,n.symbol,n.horizon,n.deadline,n.created_at,n.checked_at,
                   n.check_day,n.check_issue,n.track_generation
              FROM user_research_notes n JOIN users u ON n.user_id = u.user_id
             WHERE n.tracking AND u.status='active' AND (n.track_date IS NULL {due})
             ORDER BY n.deadline NULLS LAST,n.checked_at NULLS FIRST,n.created_at,n.note_id""",
        bounds,
    )
    if not rows:
        return []
    # Read the session once on the analytics connection. Never join account rows to market tables.
    quotes = (
        {
            s: (close, prev)
            for s, close, prev in db.fetchall_tuples(
                """SELECT symbol, CASE WHEN vol>0 AND isfinite(vol) THEN close END, prev_close
                   FROM screener_daily_snapshot WHERE trade_date=?""",
                [day],
            )
        }
        if day
        else {}
    )
    eligible = []
    for r in rows:
        sym = r["symbol"]
        close, prev = quotes.get(sym, (None, None))
        gap = (
            "no_snapshot"
            if day is None
            else "missing_stock"
            if sym not in quotes
            else "invalid_close"
            if observed(close, positive=True) is None
            else None
        )
        if gap and r["check_day"] == day and r["check_issue"] == gap:
            continue
        bad_history = r["check_issue"] == "history_unavailable" and r["check_day"] == day
        r.update(
            quote_symbol=sym if sym in quotes else None,
            close=close,
            prev_close=prev,
            deferred=1 if gap else 2 if bad_history else 0,
        )
        eligible.append(r)
    if not eligible:
        return []
    served = dict(
        db.fetchall_tuples(
            """SELECT user_id,MAX(checked_at) FROM user_research_notes
           WHERE check_day IS NOT DISTINCT FROM CAST(? AS DATE) GROUP BY user_id""",
            [day],
        )
    )
    held = _inventory(db) if quotes else set()
    turns: Counter = Counter()

    def priority(row):
        owner, sym = row["user_id"], row["symbol"]
        deadline = row["deadline"]
        rank = (
            0
            if (owner, sym) in held
            else 1
            if deadline and day and deadline <= day
            else 2
            if deadline and day and deadline <= day + timedelta(days=7)
            else 3
            if row["horizon"] == "short"
            else 4
        )
        bucket = row["deferred"], rank, owner
        turns[bucket] += 1
        return row["deferred"], rank, turns[bucket], served.get(owner) or datetime.min

    # Stable sorting preserves the per-owner order above. Load the expensive history for this batch only.
    batch = sorted(eligible, key=priority)[:batch_size]
    keys = [r["note_id"] for r in batch]
    params = ",".join("?" for _ in keys)
    history = {
        r["note_id"]: r
        for r in db.fetchall_dicts(
            f"""SELECT note_id,user_id,track_generation,track_date,track_evidence,check_history,check_count
              FROM user_research_notes WHERE note_id IN ({params}) AND tracking""",
            keys,
        )
    }
    return [
        {**r, **history[r["note_id"]]}
        for r in batch
        if r["note_id"] in history
        and r["track_generation"] == history[r["note_id"]]["track_generation"]
        and r["user_id"] == history[r["note_id"]]["user_id"]
    ]


def _inventory(db: DuckDBClient) -> set[tuple[str, str]]:
    # Only aggregate owner/symbol pairs leave transactional storage.
    rows = db.fetchall_tuples("""
        SELECT f.user_id, (CAST(f.payload AS JSON)->>'symbol') AS symbol
          FROM user_trade_journal f
         WHERE f.account='actual' AND (CAST(f.payload AS JSON)->>'kind')='fill'
           AND f.user_id IN (SELECT user_id FROM user_research_notes WHERE tracking)
           AND NOT EXISTS (
              SELECT 1 FROM user_trade_journal v
               WHERE v.user_id=f.user_id AND v.account=f.account
                 AND (CAST(v.payload AS JSON)->>'kind')='void'
                 AND (CAST(v.payload AS JSON)->>'seq')=CAST(f.seq AS VARCHAR)
           )
         GROUP BY f.user_id,(CAST(f.payload AS JSON)->>'symbol')
        HAVING SUM(CASE (CAST(f.payload AS JSON)->>'side') WHEN 'buy' THEN 1 WHEN 'sell' THEN -1 END
               * CAST((CAST(f.payload AS JSON)->>'quantity') AS BIGINT))>0""")
    return set(rows)


def _write(db: DuckDBClient, task: dict[str, Any], fields: str, values: list[Any]) -> bool:
    # An owner stop/restart, simultaneous worker or disabled account must invalidate a stale run.
    return bool(
        db.execute_returning_one(
            f"""
        UPDATE user_research_notes
        SET {fields},track_generation = COALESCE(track_generation,0) + 1
        WHERE note_id = ? AND user_id = ? AND tracking = TRUE
          AND COALESCE(track_generation,0) = ?
          AND user_id IN (SELECT user_id FROM users WHERE status = 'active')
        RETURNING note_id
        """,
            [*values, task["note_id"], task["user_id"], task["track_generation"] or 0],
        )
    )


def _check(db: DuckDBClient, task: dict[str, Any], day: date | None, now: datetime) -> bool:
    checked_at = now.astimezone(UTC).replace(tzinfo=None)

    def pending(reason: str) -> bool:
        # One record per distinct gap. The next pass admits a repaired or changed quote.
        if task["check_day"] != day or task["check_issue"] != reason:
            _write(db, task, "check_day = ?,checked_at = ?,check_issue = ?", [day, checked_at, reason])
        return False

    if not day:
        return pending("no_snapshot")
    if not task["quote_symbol"]:
        return pending("missing_stock")
    close = observed(task["close"], positive=True)
    if close is None:
        return pending("invalid_close")

    prev = observed(task["prev_close"], positive=True)
    change = observed((close / prev - 1) * 100) if prev else None
    evidence = f"收盘 {close:.2f} 元"
    if change is not None:
        evidence += f"，较前收盘 {change:+.2f}%"
    due = task["deadline"] is not None and task["deadline"] <= day
    if due:
        evidence += "。已到核验日，请复查原论点和反证。"
    observation = CloseCheck(
        as_of=day,
        checked_at=now.astimezone(UTC),
        status="due" if due else "updated",
        evidence=evidence,
        close=close,
        prev_close=prev,
        change_pct=change,
    )
    try:
        history = stored_checks(task)
    except ValueError:
        return pending("history_unavailable")
    # An intentional restart may revisit the same session. Keep corrections but skip exact duplicates.
    if not history or history[-1].model_copy(update={"checked_at": observation.checked_at}) != observation:
        history.append(observation)
    return _write(
        db,
        task,
        """track_date = ?,track_evidence = ?,track_status = ?,check_history = ?,check_count = ?,
           check_day = ?,checked_at = ?,check_issue = NULL""",
        [
            day,
            evidence,
            observation.status,
            checks_adapter.dump_json(history).decode(),
            len(history),
            day,
            checked_at,
        ],
    )


def evaluate_research_tracking(
    db: DuckDBClient, *, batch_size: int = DEFAULT_BATCH_SIZE, now_cn: datetime | None = None
) -> dict[str, str | int | None]:
    """Idempotent for the completed session. Neither inference nor a quote fallback is used."""
    now = now_cn or datetime.now(SHANGHAI)
    available = db.fetchall_tuples(
        "SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 40",
        [closed_through(now)],
    )
    day = next((d for (d,) in available if session_day(d)), None)
    tasks = _pending(db, day, batch_size)
    updated = sum(_check(db, task, day, now) for task in tasks)
    return {"as_of": str(day) if day else None, "updated": updated}


def _run_local_once() -> None:
    """Run a single offline pass on an explicitly selected local workspace."""
    import argparse
    from pathlib import Path

    from app.config import DEFAULT_SCHEMA_PATH

    parser = argparse.ArgumentParser(
        description="Run only private research checks on an offline local database"
    )
    parser.add_argument(
        "--local-db",
        required=True,
        type=Path,
        help="Existing isolated DuckDB file, closed by other processes",
    )
    path = parser.parse_args().local_db.resolve(strict=True)
    if not path.is_file() or path.suffix != ".duckdb":
        parser.error("Expected an existing .duckdb file")
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    try:
        print(evaluate_research_tracking(db))
    finally:
        db.close()


if __name__ == "__main__":
    _run_local_once()
