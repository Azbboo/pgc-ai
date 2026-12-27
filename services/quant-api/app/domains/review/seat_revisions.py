"""Append-only seat identities stored atomically with the editable alias directory."""
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from duckdb import CatalogException

from app.domains.admin.settings_store import get_setting, set_setting
from app.infra.oltp_store import PostgresOLTPStore

KEY = "seat_alias_revisions_v1"
Row = dict[str, Any]
_FIELDS = ("alias_id", "seat_pattern", "normalized_pattern", "trader_name", "tier", "style_tag",
           "shared_branch_risk", "is_active", "source")


def read_revisions(db: Any, *, writing: bool = False) -> list[Row] | None:
    store = getattr(db, "oltp", db)
    if not hasattr(store, "fetchone_dict"):
        return None
    if isinstance(store, PostgresOLTPStore):
        if not store.fetch_scalar("SELECT to_regclass('platform_settings') IS NOT NULL"):
            return None
        if writing:
            # Include the first ever change in the row lock. A missing row cannot be locked.
            store.execute("""INSERT INTO platform_settings(setting_key,value_json) VALUES(?,?)
                           ON CONFLICT(setting_key) DO NOTHING""", [KEY, "[]"])
            store.fetch_scalar("SELECT setting_key FROM platform_settings WHERE setting_key=? FOR UPDATE", [KEY])
    elif not store.fetchone_dict(
        """SELECT 1 AS available FROM information_schema.tables
           WHERE table_catalog=current_database() AND table_schema=current_schema() AND table_name=?""",
        ["platform_settings"],
    ):
        # A failed SELECT against a missing table also aborts the enclosing DuckDB transaction.
        return None
    try:
        rows = get_setting(db, KEY, [])
    except CatalogException:
        return None  # Old standalone snapshot without settings.
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        if writing:
            raise ValueError("席位变更记录无法读取，请核对后重试")
        return None
    return rows


@contextmanager
def alias_change(db: Any):
    with db.oltp_transaction() as tx:
        yield tx, read_revisions(tx, writing=True)


def append_change(db: Any, rows: list[Row] | None, prior: Row | None, current: Row, now: datetime,
                  *, deleted: bool = False) -> None:
    if rows is None:
        return
    if prior:
        before = prior.get("updated_at") or prior.get("created_at")
        # The editable directory exposes timestamps to seconds, the journal retains microseconds.
        if before and not any(r["alias_id"] == prior["alias_id"] and r["effective_at"][:19] <= str(before)[:19]
                              for r in rows):
            rows.append({**{k: prior[k] for k in _FIELDS}, "effective_at": str(before)})
    snapshot = {k: current[k] for k in _FIELDS}
    if deleted:
        snapshot.update(is_active=False, deleted=True)
    rows.append({**snapshot, "effective_at": str(now)})
    set_setting(db, KEY, rows)


def identities_at(current: list[Row], revisions: list[Row], cutoff: str) -> list[Row]:
    """Never backdate edited fields. A recorded deletion retains evidence for earlier closes."""
    ids = {r.get("alias_id") for r in current}
    ids.update(r["alias_id"] for r in revisions if r.get("deleted"))
    known = {}
    for r in revisions:
        aid = r["alias_id"]
        stamp = r["effective_at"].replace("T", " ")
        if aid in ids and stamp < cutoff and (aid not in known or stamp >= known[aid]["effective_at"]):
            known[aid] = {**r, "effective_at": stamp}
    revised = {r["alias_id"] for r in revisions}
    # For each pre-journal alias keep the legacy disable marker: it suppresses
    # archived tags even when the directory was updated after the close.
    unchanged = [r for r in current if r.get("alias_id") not in revised and r.get("created_at")
                 and str(r["created_at"]).replace("T", " ") < cutoff
                 and (not r.get("is_active", True) or not r.get("updated_at")
                      or str(r["updated_at"]).replace("T", " ") < cutoff)]
    # Use the same precedence as list_seat_aliases, at the historical tier and pattern.
    return sorted(unchanged + list(known.values()), key=lambda r: (
        r.get("source") != "ADMIN", {"S": 0, "A": 1}.get(r.get("tier"), 2),
        -len(r.get("normalized_pattern") or ""), r.get("alias_id") or "",
    ))
