"""Read-only startup decision and durable evidence of a complete post-close run."""

import json
import logging
from datetime import date, datetime, time
from typing import Any

from app.domains.market import completed, sessions
from app.domains.strategy.activation import POST_CLOSE, locked_version, summary_object
from app.engines.strategy_arena import BUILTIN_UPGRADES, LIVE_STRATEGY_IDS
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.strategy_evolution")
Row = dict[str, Any]
CLOSE = time(15, 15)


def trading_day(at: datetime) -> bool:
    # Retain weekday scheduling/protection outside calendar coverage. Never
    # infer a completed session for deduplication in an unconfigured year.
    return sessions.session_day(at.date()) if at.year in sessions.CONFIRMED else at.weekday() < 5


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
    if not stamp or stamp["trade_date"] != day.isoformat() or stamp["versions"] != versions:
        return False
    start = datetime.fromisoformat(stamp["started_at"])
    end = datetime.fromisoformat(stamp["verified_at"])
    close = datetime.combine(day, CLOSE, sessions.CN)
    return close <= start <= end <= at and all(
        s.get("end_date") == day.isoformat() and s.get(POST_CLOSE) == stamp for s in summaries
    )


def skip_startup(db: DuckDBClient, now: datetime, *, launched_at: datetime) -> bool:
    at = now.astimezone(sessions.CN)
    # Ingestion and the scheduler's grace period can straddle either boundary.
    for tick in (launched_at.astimezone(sessions.CN), at):
        if time(9, 20) <= tick.time() < CLOSE and trading_day(tick):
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


def _closing_feed(db: DuckDBClient, day: str, started: datetime) -> bool:
    # A failed refresh can leave the last intraday quotes under today's date.
    # Local historical imports predate receipts.
    receipt = db.fetchone_dict(
        """SELECT is_close, accepted, received_at FROM market_feed_receipts WHERE trade_date=?
           ORDER BY received_at DESC, receipt_id DESC LIMIT 1""",
        [day],
    )
    if not receipt:
        return True
    if not receipt["is_close"] or receipt["received_at"] > started or receipt["accepted"] <= 0:
        return False
    return receipt["accepted"] == db.fetch_scalar(
        "SELECT count(*) FROM screener_daily_snapshot WHERE trade_date=?",
        [day],
    )


def record_completion(
    db: DuckDBClient,
    rows: list[Row],
    track_dates: set[str],
    started: datetime,
    sync_info: Row,
) -> None:
    """Certify the whole batch only after both tracks, proposals and audit succeeded."""
    day = completed.expected(started)
    versions = _versions(rows)
    if not day or not versions or track_dates != {day.isoformat()}:
        return
    if day == started.date() and started.time() < CLOSE:
        return
    if sync_info.get("reason") != "local_cache" and (
        not sync_info.get("synced") or sync_info.get("latest_trade_date") != day.isoformat()
    ):
        return
    if not _closing_feed(db, day.isoformat(), started):
        return
    with db.oltp_transaction() as tx:
        # Same primary-key order as lifecycle changes. Never overwrite a promotion
        # or mix summaries from a partial run with a later run.
        locked = [locked_version(tx, vid) for vid in sorted(v[0] for v in versions.values())]
        if _versions([r for r in locked if r]) != versions:
            return
        summaries = {r["version_id"]: summary_object(r["summary_json"]) for r in locked if r}
        if any(s.get("end_date") != day.isoformat() for s in summaries.values()):
            return
        stamp = {
            "trade_date": day.isoformat(),
            "versions": versions,
            "started_at": started.isoformat(),
            "verified_at": sessions.now_cn().isoformat(),
        }
        tx.executemany(
            "UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
            [(json.dumps({**s, POST_CLOSE: stamp}, ensure_ascii=False), vid) for vid, s in summaries.items()],
        )
