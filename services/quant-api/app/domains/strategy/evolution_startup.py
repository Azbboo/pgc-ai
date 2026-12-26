"""Read-only startup decision and durable evidence of a complete post-close run."""

import json
import logging
from datetime import UTC, date, datetime, time
from typing import Any

from app.domains.market import completed, sessions
from app.domains.strategy.activation import POST_CLOSE, locked_version, summary_object
from app.engines.strategy_arena import BUILTIN_UPGRADES, LIVE_STRATEGY_IDS, get_strategy_track
from app.engines.strategy_arena.evolution import track_eval_days, track_history_days
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.strategy_evolution")
Row = dict[str, Any]
CLOSE = time(15, 15)
REQUIRED_DAYS = 45
EVOLUTION_EXTRA_DAYS = 25


def trading_day(at: datetime) -> bool:
    # Retain weekday scheduling/protection outside calendar coverage. Never
    # infer a completed session for deduplication in an unconfigured year.
    return sessions.session_day(at.date()) if at.year in sessions.CONFIRMED else at.weekday() < 5


def _intraday(at: datetime) -> bool:
    return time(9, 20) <= at.time() < CLOSE and trading_day(at)


def _full_batch(days: Any, run_evolution: Any) -> bool:
    return isinstance(days, int) and days >= REQUIRED_DAYS and run_evolution is True


def expected_close(at: datetime) -> str | None:
    """Pre-open bootstrap remains independent of the post-close scheduler."""
    if trading_day(at):
        return at.date().isoformat() if at.time() >= CLOSE else None
    day = completed.expected(at)
    return day.isoformat() if day else None


def _verified_window(summary: Row, sid: str, batch: Row) -> bool:
    # Individual summaries describe the actual strategy horizon (120 days for trend).
    dates = batch.get("history_dates")
    if not dates:
        return False
    count = min(len(dates), track_eval_days(get_strategy_track(sid), batch["window_days"]))
    return (
        summary.get("history_days") == count
        and summary.get("start_date") == dates[-count]
        and summary.get("end_date") == batch["trade_date"]
    )


def _versions(rows: list[Row]) -> dict[str, list[str]] | None:
    active = [r for r in rows if r["status"] == "ACTIVE" and r["strategy_id"] in LIVE_STRATEGY_IDS]
    if len(active) != len(LIVE_STRATEGY_IDS) or {r["strategy_id"] for r in active} != LIVE_STRATEGY_IDS:
        return None
    # A rollback can reuse a version ID. A new built-in release may not have
    # been seeded yet because the seed itself runs inside the verifier.
    return {
        r["strategy_id"]: [
            r["version_id"],
            str(r["promoted_at"] or r["created_at"]),
            BUILTIN_UPGRADES.get(r["strategy_id"], {}).get("version_tag", "v1.0"),
        ]
        for r in active
    }


def _covered(db: DuckDBClient, day: date, at: datetime) -> bool:
    # One OLTP snapshot. Picks can be empty or intraday and have no run time.
    rows = db.fetchall_dicts(
        """SELECT strategy_id,version_id,status,created_at,promoted_at,summary_json
           FROM strategy_versions WHERE status='ACTIVE'"""
    )
    active = [r for r in rows if r["strategy_id"] in LIVE_STRATEGY_IDS]
    versions = _versions(active)
    if not versions:
        return False
    summaries = [summary_object(r["summary_json"]) for r in active]
    stamp = summaries[0].get(POST_CLOSE)
    for row, summary in zip(active, summaries, strict=True):
        evidence = summary.get(POST_CLOSE)
        if not isinstance(evidence, dict) or evidence != stamp:
            return False
        if not _full_batch(evidence.get("window_days"), evidence.get("run_evolution")):
            return False
        if not _verified_window(summary, row["strategy_id"], evidence):
            return False
    if stamp["trade_date"] != day.isoformat() or stamp["versions"] != versions:
        return False
    start = datetime.fromisoformat(stamp["started_at"])
    end = datetime.fromisoformat(stamp["verified_at"])
    close = datetime.combine(day, CLOSE, sessions.CN)
    return close <= start <= end <= at and feed_matches(db, stamp)


def skip_startup(db: DuckDBClient, now: datetime, *, launched_at: datetime) -> bool:
    at = now.astimezone(sessions.CN)
    # Ingestion and the scheduler's grace period can straddle either boundary.
    for tick in (launched_at.astimezone(sessions.CN), at):
        if _intraday(tick):
            logger.info(
                "Skipping startup evolution during intraday protection at %s; scheduled for 15:25", tick
            )
            return True
    if trading_day(at) and at.time() < CLOSE:
        return False
    if at.year not in sessions.CONFIRMED:
        return False
    day = completed.expected(at)
    try:
        if day and _covered(db, day, at):
            logger.info("Skipping startup evolution: all active versions verified after close for %s", day)
            return True
    except Exception:
        logger.warning("Could not confirm post-close verification; running startup evolution")
    return False


def _closing_feed(db: DuckDBClient, day: str, started: datetime, days: int) -> Row | None:
    # Read one OLAP snapshot. A later intraday/partial batch can replace closing
    # quotes. Count receipts too, since a delayed commit may have an older timestamp.
    limit = max(track_history_days(t, days) for t in ("SHORT_TERM", "TREND_ROTATION")) + EVOLUTION_EXTRA_DAYS
    row = db.fetchone_dict(
        """WITH history AS (
               SELECT trade_date, count(*) AS n FROM screener_daily_snapshot
               WHERE trade_date<=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT ?
           )
           SELECT * FROM (SELECT max(n) FILTER (WHERE trade_date=?) AS quotes,
                          list(CAST(trade_date AS VARCHAR) ORDER BY trade_date) AS dates FROM history) q
           LEFT JOIN (SELECT receipt_id, received_at, is_close, accepted, count(*) OVER () AS receipts
                      FROM market_feed_receipts WHERE trade_date=?
                      ORDER BY received_at DESC, receipt_id DESC LIMIT 1) r ON TRUE""",
        [day, limit, day, day],
    )
    if not row or not row["quotes"]:
        return None
    if row["receipts"] and (
        not row["is_close"] or row["received_at"] > started or row["accepted"] != row["quotes"]
    ):
        return None
    # Keep the exact sequence read by both tracks, including warmup. Backfills
    # can change an interior day while the count and endpoints remain unchanged.
    dates = row["dates"]
    actual = min(days, len(dates))
    return {
        "history_dates": dates,
        "actual_days": actual,
        "start_date": dates[-actual],
        "feed_receipt_id": row["receipt_id"],
        "feed_received_at": row["received_at"].astimezone(UTC).isoformat() if row["receipts"] else None,
        "feed_receipt_count": row["receipts"] or 0,
    }


def feed_matches(db: DuckDBClient, batch: Row) -> bool:
    feed = _closing_feed(
        db, batch["trade_date"], datetime.fromisoformat(batch["started_at"]), batch["window_days"]
    )
    return feed is not None and all(k in batch and batch[k] == v for k, v in feed.items())


def begin_batch(
    db: DuckDBClient, requested: datetime, days: int, run_evolution: bool, remote_sync: Row | None
) -> Row | None:
    """Freeze the closing receipt after hydration, before either track reads prices."""
    started = sessions.now_cn()
    if not _full_batch(days, run_evolution) or _intraday(requested) or _intraday(started):
        return None
    day = completed.expected(started)
    if not day or (day == started.date() and started.time() < CLOSE):
        return None
    if remote_sync is not None and (
        remote_sync.get("synced") is not True or remote_sync.get("latest_trade_date") != day.isoformat()
    ):
        return None
    try:
        feed = _closing_feed(db, day.isoformat(), started, days)
    except Exception:
        logger.warning("Could not confirm closing feed; continuing without a post-close marker")
        return None
    if feed is None:
        return None
    return {
        "trade_date": day.isoformat(),
        "started_at": started.isoformat(),
        "window_days": days,
        "run_evolution": run_evolution,
        **feed,
    }


def ready_for_close(batch: Row | None, expected_day: str) -> bool:
    """Require a real closing receipt for scheduled runs. Legacy local imports still support manual runs."""
    return bool(batch and batch["trade_date"] == expected_day and batch["feed_receipt_id"])


def track_ready(db: DuckDBClient, batch: Row | None, track: str, dates: list[str]) -> bool:
    """Reject stale or incomplete loaded inputs before scanning and writing picks."""
    if batch is None:
        return bool(dates)
    limit = track_history_days(track, batch["window_days"]) + EVOLUTION_EXTRA_DAYS
    return dates == batch["history_dates"][-limit:] and feed_matches(db, batch)


def record_completion(db: DuckDBClient, rows: list[Row], day: str, batch: Row | None) -> bool:
    """Certify the whole batch only after both tracks, proposals and audit succeeded."""
    if batch is None or batch["trade_date"] != day:
        return False
    try:
        versions = _versions(rows)
        if versions and feed_matches(db, batch) and _store_batch(db, versions, batch):
            # The receipt lives in OLAP, independently of the OLTP marker commit.
            return _covered(db, date.fromisoformat(day), sessions.now_cn())
    except Exception:
        # A failed marker transaction must not replay a successful manual command.
        logger.warning("Could not record post-close verification; startup may repeat it")
    return False


def _store_batch(db: DuckDBClient, versions: dict[str, list[str]], batch: Row) -> bool:
    with db.oltp_transaction() as tx:
        # Same primary-key order as lifecycle changes. Never overwrite a promotion
        # or mix summaries from a partial run with a later run.
        locked = [locked_version(tx, vid) for vid in sorted(v[0] for v in versions.values())]
        if _versions([r for r in locked if r]) != versions:
            return False
        summaries = {r["version_id"]: summary_object(r["summary_json"]) for r in locked if r}
        finished = sessions.now_cn()
        if _intraday(finished) or not all(
            _verified_window(summaries[v[0]], sid, batch) for sid, v in versions.items()
        ):
            return False
        stamp = {**batch, "versions": versions, "verified_at": finished.isoformat()}
        tx.executemany(
            "UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
            [(json.dumps({**s, POST_CLOSE: stamp}, ensure_ascii=False), vid) for vid, s in summaries.items()],
        )
    return True
