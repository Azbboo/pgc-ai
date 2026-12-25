"""Explicit catalog cutover. Never invoked by startup, seeding or daily verification."""

from __future__ import annotations

import argparse
import json
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from app.config import get_settings
from app.domains.strategy.activation import summary_object, utc_timestamp
from app.engines.strategy_arena import RETIRED_STRATEGY_IDS
from app.infra.oltp_store import PostgresOLTPStore

_IDS = sorted(RETIRED_STRATEGY_IDS)
_SCOPE = "strategy_id IN (" + ",".join("?" for _ in _IDS) + ")"


def _closed_summary(row: dict[str, Any], end: str) -> str:
    summary = summary_object(row["summary_json"])
    windows = summary.get("activation_windows")
    if not windows:
        start = utc_timestamp(row["promoted_at"] or row["created_at"])
        windows = [{"from": start.isoformat() + "Z", "to": end}]
    elif not windows[-1].get("to"):
        windows[-1]["to"] = end
    # A never-promoted shadow also has a monitoring interval. Keep its role explicit.
    summary.update(activation_windows=windows, retired_at=end, retired_from=row["status"])
    return json.dumps(summary, ensure_ascii=False)


def apply_catalog_retirements(db, retired_at: str | None = None, *, dry_run: bool = False) -> dict[str, int]:
    """Close only live rows. Timestamps follow activation's UTC storage convention."""
    now = datetime.now(UTC).replace(tzinfo=None)
    end = (utc_timestamp(retired_at) if retired_at is not None else now).isoformat() + "Z"
    with db.oltp_transaction() as tx:
        postgres = isinstance(getattr(tx, "oltp", tx), PostgresOLTPStore)
        lock = " FOR UPDATE" if postgres and not dry_run else ""
        # Lock proposals before versions, matching the promotion path.
        proposals = tx.fetchall_dicts(
            f"""SELECT proposal_id FROM strategy_evolution_proposals
                WHERE {_SCOPE} AND status IN ('PROPOSED','SHADOW') ORDER BY proposal_id{lock}""", _IDS,
        )
        versions = tx.fetchall_dicts(
            f"""SELECT version_id, status, created_at, promoted_at, summary_json FROM strategy_versions
                WHERE {_SCOPE} AND status IN ('ACTIVE','SHADOW') ORDER BY version_id{lock}""", _IDS,
        )
        for row in versions:
            summary = _closed_summary(row, end)
            if not dry_run:
                tx.execute(
                    """UPDATE strategy_versions SET status='RETIRED', summary_json=?
                       WHERE version_id=? AND status=?""", [summary, row["version_id"], row["status"]],
                )
        if not dry_run:
            for proposal in proposals:
                tx.execute(
                    """UPDATE strategy_evolution_proposals SET status='DISMISSED', resolved_at=?
                       WHERE proposal_id=? AND status IN ('PROPOSED','SHADOW')""",
                    [now, proposal["proposal_id"]],
                )
    return {"versions": len(versions), "proposals": len(proposals)}


class _ExistingDuckFile:
    """Use an existing file directly. The normal client bootstraps schema or a placeholder."""

    def __init__(self, path: Path, dry_run: bool):
        if not path.is_file():
            raise FileNotFoundError(path)
        self.conn = duckdb.connect(str(path), read_only=dry_run)

    def close(self):
        self.conn.close()

    @contextmanager
    def oltp_transaction(self):
        self.conn.begin()
        try:
            yield self
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def execute(self, sql, params):
        return self.conn.execute(sql, params)

    def fetchall_dicts(self, sql, params):
        cursor = self.execute(sql, params)
        columns = [c[0] for c in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Only count eligible versions and proposals")
    args = parser.parse_args()
    settings = get_settings()
    url = settings.database_url.strip()
    store = PostgresOLTPStore(url) if url else _ExistingDuckFile(settings.resolved_duckdb_path(), args.dry_run)
    with closing(store) as db:
        counts = apply_catalog_retirements(db, dry_run=args.dry_run)
    print(json.dumps({"dry_run": args.dry_run, **counts}))


if __name__ == "__main__":
    main()
