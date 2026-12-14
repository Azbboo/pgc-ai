"""Catch up on new, timestamped releases while a thesis is explicitly being tracked."""

from datetime import UTC, datetime, timedelta

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.account.research_events import public_events  # noqa: E402
from app.domains.monitor.history import record_alert  # noqa: E402
from app.domains.monitor.preferences import from_stamp  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def check_releases(db: DuckDBClient, now: datetime | None = None, limit: int = 300) -> int:
    until = (now or datetime.now(UTC)).astimezone(UTC).replace(tzinfo=None)
    # Rows from before explicit tracking timestamps existed start at the first poll, without backfill.
    rows = db.fetchall_dicts(
        """SELECT n.user_id,n.note_id,n.symbol,n.tracking_since,n.news_checked_at,n.track_generation
             FROM user_research_notes n JOIN users u ON u.user_id=n.user_id
            WHERE n.tracking AND u.status='active' AND n.user_id<>'user-demo-trader'
              AND (news_checked_at IS NULL OR news_checked_at<?)
            ORDER BY news_checked_at NULLS FIRST,n.note_id LIMIT ?""",
        [until, limit],
    )
    if not rows:
        return 0
    for row in rows:
        since = row["tracking_since"] or until
        # Recheck a small overlap for late commits. The alert identity is tied to the event, not the poll.
        row["start"] = max(since, (row["news_checked_at"] or since) - timedelta(minutes=10))
    start = min(r["start"] for r in rows)
    items = public_events(db, start, until, {r["symbol"] for r in rows}) if start <= until else []
    count = 0
    with db.oltp_transaction() as tx:
        for r in rows:
            saved = tx.execute_returning_one(
                """UPDATE user_research_notes SET news_checked_at=?,tracking_since=COALESCE(tracking_since,?)
                   WHERE user_id=? AND note_id=? AND tracking AND COALESCE(track_generation,0)=?
                     AND user_id IN (SELECT user_id FROM users WHERE status='active')
                     AND (news_checked_at IS NULL OR news_checked_at<?) RETURNING note_id""",
                [until, until, r["user_id"], r["note_id"], r["track_generation"] or 0, until],
            )
            if not saved:
                continue
            for item in items:
                if item["symbol"] != r["symbol"]:
                    continue
                seen = from_stamp(item["first_seen"])
                if not seen or seen < r["start"]:
                    continue
                payload = {
                    "priority": 3,
                    "source": "research",
                    "rule_type": "review_evidence",
                    "subject": item["id"],
                    "symbol": r["symbol"],
                    "name": r["symbol"][:6] + " · " + item["kind"],
                    "message": item["title"] + "。请对照原判断和失效条件复核。",
                    "released_at": item["released_at"],
                    "first_seen": item["first_seen"],
                }
                if record_alert(tx, r["user_id"], "CN_A", payload, at=seen.replace(tzinfo=UTC)):
                    count += 1
    return count
