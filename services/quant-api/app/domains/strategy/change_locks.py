"""Order PostgreSQL lifecycle locks by table, then by primary key."""

from app.infra.oltp_store import PostgresOLTPStore


def _postgres(tx) -> bool:
    return isinstance(getattr(tx, "oltp", tx), PostgresOLTPStore)


def _ordered_rows(tx, proposal_filter, version_filter, params, *, details=False, dry_run=False):
    lock = " FOR UPDATE" if _postgres(tx) and not dry_run else ""
    proposals = tx.fetchall_dicts(
        f"""SELECT proposal_id FROM strategy_evolution_proposals
            WHERE {proposal_filter} ORDER BY proposal_id{lock}""", params,
    )
    fields = "version_id, status, created_at, promoted_at, summary_json" if details else "version_id"
    versions = tx.fetchall_dicts(
        f"""SELECT {fields} FROM strategy_versions
            WHERE {version_filter} ORDER BY version_id{lock}""", params,
    )
    return proposals, versions


def retirement_rows(tx, strategy_ids: list[str], *, dry_run: bool):
    scope = "strategy_id IN (" + ",".join("?" for _ in strategy_ids) + ")"
    return _ordered_rows(
        tx, scope + " AND status IN ('PROPOSED','SHADOW')", scope + " AND status IN ('ACTIVE','SHADOW')",
        strategy_ids, details=True, dry_run=dry_run,
    )


def lock_manual_change(tx, ref: str, *, proposal: bool = False) -> None:
    """Lock the related proposal(s) before touching either the target or its current sibling."""
    if not _postgres(tx):
        return  # DuckDB already serializes the transaction.
    if proposal:
        match = "proposal_id=?"
        owner = "SELECT strategy_id FROM strategy_evolution_proposals WHERE proposal_id=?"
    else:
        match = "shadow_version_id=? AND status='SHADOW'"
        owner = "SELECT strategy_id FROM strategy_versions WHERE version_id=?"
    _ordered_rows(tx, match, f"strategy_id=({owner})", [ref])
