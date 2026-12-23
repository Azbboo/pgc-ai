"""Single read policy for research statements and ADR-005 reference cases.

user_research_memories owns exact, confirmed wording. user_issued_memory_keys
reserves the identity forever, including after deletion. Neither an inactive
statement nor a tombstone may fall back to a legacy case with the same ID.
Research uses explicit references only. Personal ADR-005 cards are a read-only
archive, never implicit prompt material. Public cases require consent in member
prompts. The separate discipline switch controls the manual principles view.
"""

from datetime import date

from app.domains.account.theses import preferences
from app.domains.monitor.preferences import Row, stamp
from app.storage.duckdb_client import DuckDBClient


def _item(r: Row) -> Row:
    return {
        "key": r["memory_id"],
        "revision": r["revision"],
        "category": r["category"],
        "symbol": r["symbol"],
        "content": r["content"],
        "evidence_kind": r["evidence_kind"],
        "enabled": r["enabled"],
        "confirmed_at": stamp(r["confirmed_at"]),
        "recorded_at": stamp(r["recorded_at"]),
    }


def entries(db: DuckDBClient, owner: str) -> list[Row]:
    return [
        _item(r)
        for r in db.fetchall_dicts(
            "SELECT * FROM user_research_memories WHERE user_id=? ORDER BY recorded_at DESC,memory_id",
            [owner],
        )
    ]


def relevant(db: DuckDBClient, owner: str, symbols: list[str], *, principles: bool = False) -> list[Row]:
    prefs = preferences(db, owner)
    if not (prefs.discipline if principles else prefs.memory):
        return []
    return [
        r
        for r in entries(db, owner)
        if r["enabled"]
        and r["confirmed_at"]
        and (not r["symbol"] or r["symbol"] in symbols)
        and (r["category"] == "principle") == principles
    ]


def legacy_archive(db: DuckDBClient, owner: str) -> list[Row]:
    """Member-only history. Never pass this result to an advisor or research job."""
    if not owner or not preferences(db, owner).memory:
        return []
    return db.fetchall_dicts(
        """SELECT m.memory_id,m.title,m.lesson_text,m.trade_date,m.emotion_stage
           FROM agent_episodic_memories m
           WHERE m.scope='USER' AND m.user_id=? AND m.is_active=TRUE
             AND NOT EXISTS (SELECT 1 FROM agent_decision_ledger l
                             WHERE l.decision_id=m.source_decision_id AND l.audit_status='INVALID_REF')
             AND NOT EXISTS (SELECT 1 FROM user_issued_memory_keys k
                             WHERE k.user_id=m.user_id AND k.memory_id=m.memory_id)
           ORDER BY m.created_at DESC,m.memory_id""",
        [owner],
    )


def public_cases(db: DuckDBClient, owner: str | None, stage: str, today: date, *, exact: bool) -> list[Row]:
    """None is the platform-only reader. Member calls always supply a user ID."""
    if owner is not None and (not owner or not preferences(db, owner).memory):
        return []
    return db.fetchall_dicts(
        """SELECT m.memory_id,m.scope,m.lesson_type,m.emotion_stage,m.persona_id,m.title,m.lesson_text,m.weight
           FROM agent_episodic_memories m
           WHERE m.is_active=TRUE AND m.market='CN_A' AND m.scope='PLATFORM' AND m.user_id=''
             AND m.trade_date<=? AND (NOT ? OR m.emotion_stage=?)
             AND NOT EXISTS (SELECT 1 FROM agent_decision_ledger l
                             WHERE l.decision_id=m.source_decision_id AND l.audit_status='INVALID_REF')
             AND NOT EXISTS (SELECT 1 FROM user_issued_memory_keys k
                             WHERE k.user_id=? AND k.memory_id=m.memory_id)
             AND NOT EXISTS (SELECT 1 FROM agent_decision_ledger d
                             WHERE d.decision_id=m.source_decision_id AND d.user_id<>'')
           ORDER BY CASE WHEN m.emotion_stage=? THEN 0 ELSE 1 END,m.weight DESC,m.created_at DESC
           LIMIT ?""",
        [today, exact, stage, owner or "", stage, 4 if exact else 2],
    )
