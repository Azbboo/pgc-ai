"""Explicit operations-only reconciliation. Read market observations independently of the ledger."""

from datetime import date
from typing import Any

from app.domains.trading_agent.decision_settlement import (
    _observations,
    _targets,
    exchange_move_matches,
    market_changes,
    outside_reference_range,
    return_mismatch,
)
from app.engines.call_auction.seal_state_machine import board_limit_pct
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _anomalies(db: DuckDBClient, rows: list[dict[str, Any]]) -> list[str]:
    schedule = {day: _targets(day, date.max) for day in {r["trade_date"] for r in rows}}
    keys = {(r["symbol"], d) for r in rows for d in [r["trade_date"], *schedule[r["trade_date"]]]}
    bars, _ = _observations(db, keys)
    invalid = []
    for row in rows:
        sym, day = row["symbol"], row["trade_date"]
        ref = safe_float(row["ref_price"])
        base = bars.get((sym, day), {})
        forward = [bars.get((sym, d), {}) for d in schedule[day]]
        if base:
            _, _, end, third = market_changes(ref, base, forward)
            bad = (
                outside_reference_range(ref, base)
                or return_mismatch(row["t1_close_pct"], end)
                or return_mismatch(row["t3_close_pct"], third)
            )
        else:
            limit = board_limit_pct(sym) + 2.0
            end = safe_float(row["t1_close_pct"])
            first = forward[0] if forward else {}
            bad = abs(safe_float(row["t3_close_pct"])) > 80 or (
                abs(end) > limit and not exchange_move_matches(first, end, limit)
            )
        if bad:
            invalid.append(row["decision_id"])
    return invalid


def invalidate_anomalous_ledger_entries(db: DuckDBClient, *, dry_run: bool = False) -> dict:
    """Return only affected IDs. Do not rewrite a reference price or touch other markets."""
    decisions: list[str] = []
    memories: list[str] = []
    cursor = ""
    while True:
        rows = db.fetchall_dicts(
            """SELECT decision_id,symbol,trade_date,ref_price,t1_close_pct,t3_close_pct
               FROM agent_decision_ledger WHERE market='CN_A' AND COALESCE(audit_status,'') <> 'INVALID_REF'
               AND decision_id > ? ORDER BY decision_id LIMIT 200""",
            [cursor],
        )
        if not rows:
            break
        cursor = rows[-1]["decision_id"]
        ids = _anomalies(db, rows)
        if not ids:
            continue
        marks = ",".join("?" for _ in ids)
        if dry_run:
            decisions.extend(ids)
            active = db.fetchall_dicts(
                f"""SELECT memory_id FROM agent_episodic_memories
                    WHERE is_active AND source_decision_id IN ({marks})""",
                ids,
            )
        else:
            with db.oltp_transaction() as tx:
                updated = tx.execute_returning_dicts(
                    f"""UPDATE agent_decision_ledger SET audit_status='INVALID_REF', verdict_outcome='INVALID',
                        t1_open_pct=NULL,t1_high_pct=NULL,t1_close_pct=NULL,t3_close_pct=NULL,
                        audit_note='历史演示参考价失真，已剔除计分'
                        WHERE decision_id IN ({marks}) AND COALESCE(audit_status,'') <> 'INVALID_REF' RETURNING decision_id""",
                    ids,
                )
                changed = [r["decision_id"] for r in updated]
                if not changed:
                    continue
                decisions.extend(changed)
                marks = ",".join("?" for _ in changed)
                active = tx.execute_returning_dicts(
                    f"""UPDATE agent_episodic_memories SET is_active=FALSE
                        WHERE is_active AND source_decision_id IN ({marks}) RETURNING memory_id""",
                    changed,
                )
        memories.extend(m["memory_id"] for m in active)
    return {"decision_ids": sorted(decisions), "memory_ids": sorted(memories)}
