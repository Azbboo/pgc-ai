"""Read-only startup decision and durable evidence of a complete post-close run."""

import json
import logging
from datetime import UTC, date, datetime, time
from typing import Any

from app.domains.market import completed, sessions
from app.domains.strategy.activation import POST_CLOSE, locked_version, summary_object
from app.engines.strategy_arena import BUILTIN_UPGRADES, LIVE_STRATEGY_IDS
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.strategy_evolution")
Row = dict[str, Any]
CLOSE = time(15, 15)
REQUIRED_DAYS = 45


def trading_day(at: datetime) -> bool:
    # Retain weekday scheduling/protection outside calendar coverage. Never
    # infer a completed session for deduplication in an unconfigured year.
    return sessions.session_day(at.date()) if at.year in sessions.CONFIRMED else at.weekday() < 5


def _intraday(at: datetime) -> bool:
    return time(9, 20) <= at.time() < CLOSE and trading_day(at)


def _full_batch(days: Any, run_evolution: Any) -> bool:
    return isinstance(days, int) and days >= REQUIRED_DAYS and run_evolution is True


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
    for summary in summaries:
        evidence = summary.get(POST_CLOSE)
        if not isinstance(evidence, dict) or evidence != stamp or summary.get("end_date") != day.isoformat():
            return False
        if not _full_batch(evidence.get("window_days"), evidence.get("run_evolution")):
            return False
    if stamp["trade_date"] != day.isoformat() or stamp["versions"] != versions:
        return False
    start = datetime.fromisoformat(stamp["started_at"])
    end = datetime.fromisoformat(stamp["verified_at"])
    close = datetime.combine(day, CLOSE, sessions.CN)
    return close <= start <= end <= at and _feed_matches(db, stamp)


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


def _closing_feed(db: DuckDBClient, day: str, started: datetime) -> Row | None:
    # Read one OLAP snapshot. A later intraday/partial batch can replace closing
    # quotes. Count receipts too, since a delayed commit may have an older timestamp.
    row = db.fetchone_dict(
        """SELECT * FROM (SELECT count(*) AS quotes FROM screener_daily_snapshot WHERE trade_date=?) q
           LEFT JOIN (SELECT receipt_id, received_at, is_close, accepted, count(*) OVER () AS receipts
                      FROM market_feed_receipts WHERE trade_date=?
                      ORDER BY received_at DESC, receipt_id DESC LIMIT 1) r ON TRUE""",
        [day, day],
    )
    if not row or not row["quotes"]:
        return None
    if not row["receipts"]:  # Local historical imports predate receipts.
        return {"feed_receipt_id": None, "feed_received_at": None, "feed_receipt_count": 0}
    if not row["is_close"] or row["received_at"] > started or row["accepted"] != row["quotes"]:
        return None
    return {
        "feed_receipt_id": row["receipt_id"],
        "feed_received_at": row["received_at"].astimezone(UTC).isoformat(),
        "feed_receipt_count": row["receipts"],
    }


def _feed_matches(db: DuckDBClient, batch: Row) -> bool:
    feed = _closing_feed(db, batch["trade_date"], datetime.fromisoformat(batch["started_at"]))
    return feed is not None and all(k in batch and batch[k] == v for k, v in feed.items())


def begin_batch(
    db: DuckDBClient, requested: datetime, days: int, run_evolution: bool, sync_info: Row
) -> Row | None:
    """Freeze the closing receipt after hydration, before either track reads prices."""
    started = sessions.now_cn()
    if not _full_batch(days, run_evolution) or _intraday(requested) or _intraday(started):
        return None
    day = completed.expected(started)
    if not day or (day == started.date() and started.time() < CLOSE):
        return None
    if sync_info.get("reason") != "local_cache" and (
        not sync_info.get("synced") or sync_info.get("latest_trade_date") != day.isoformat()
    ):
        return None
    try:
        feed = _closing_feed(db, day.isoformat(), started)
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


def record_completion(db: DuckDBClient, rows: list[Row], day: str, batch: Row | None) -> None:
    """Certify the whole batch only after both tracks, proposals and audit succeeded."""
    if batch is None or batch["trade_date"] != day:
        return
    try:
        versions = _versions(rows)
        if versions and _feed_matches(db, batch):
            _store_batch(db, versions, batch)
    except Exception:
        # A failed marker transaction must not replay a successful manual command.
        logger.warning("Could not record post-close verification; startup may repeat it")


def _store_batch(db: DuckDBClient, versions: dict[str, list[str]], batch: Row) -> None:
    with db.oltp_transaction() as tx:
        # Same primary-key order as lifecycle changes. Never overwrite a promotion
        # or mix summaries from a partial run with a later run.
        locked = [locked_version(tx, vid) for vid in sorted(v[0] for v in versions.values())]
        if _versions([r for r in locked if r]) != versions:
            return
        summaries = {r["version_id"]: summary_object(r["summary_json"]) for r in locked if r}
        finished = sessions.now_cn()
        if _intraday(finished) or any(s.get("end_date") != batch["trade_date"] for s in summaries.values()):
            return
        stamp = {**batch, "versions": versions, "verified_at": finished.isoformat()}
        tx.executemany(
            "UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
            [(json.dumps({**s, POST_CLOSE: stamp}, ensure_ascii=False), vid) for vid, s in summaries.items()],
        )
