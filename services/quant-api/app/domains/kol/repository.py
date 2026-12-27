"""Pure-OLTP repository for `kol_authors`, `stock_kol_reviews`, and `kol_scorecards`.

All queries strictly touch only OLTP tables so DualLayerStorageClient routes cleanly
without cross-layer joins against DuckDB OLAP tables.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.domains.kol.accounts import HUMAN_AUTHOR, HUMAN_REVIEW
from app.domains.kol.review_queries import (
    count_real_reviews_for_date,
    get_batch_stock_kol_counts,
    get_latest_real_review_trade_date,
    get_scorecards_map,
    list_author_reviews,
    list_pending_outcome_reviews,
    list_real_reviews_in_window,
    list_recent_reviews,
    list_stock_reviews,
)
from app.storage.duckdb_client import DuckDBClient

__all__ = [
    "bind_reviews_to_author",
    "compute_review_content_hash",
    "count_authors",
    "count_real_reviews_for_date",
    "delete_author",
    "find_author_by_name_or_handle",
    "get_author",
    "get_batch_stock_kol_counts",
    "get_latest_real_review_trade_date",
    "get_scorecards_map",
    "insert_review_if_new",
    "list_active_review_counts_by_author",
    "list_author_reviews",
    "list_authors",
    "list_pending_outcome_reviews",
    "list_real_reviews_for_scorecard",
    "list_real_reviews_in_window",
    "list_recent_reviews",
    "list_reviews_for_outcome_backfill",
    "list_stock_reviews",
    "list_unlinked_real_review_authors",
    "update_author_tier_and_active",
    "update_review_outcome",
    "update_reviews_tier_for_author",
    "upsert_author",
    "upsert_scorecard",
]


def compute_review_content_hash(
    *,
    source_platform: str,
    author_name: str,
    symbol: str,
    title_and_excerpt: str,
    trade_date: str,
) -> str:
    """Deterministic per-stock deduplication hash across multi-stock posts."""
    clean_excerpt = "".join(str(title_and_excerpt or "").split())[:160]
    raw = "|".join(
        [
            str(source_platform or "").strip(),
            str(author_name or "").strip(),
            str(symbol or "").strip().upper(),
            clean_excerpt,
            str(trade_date or "")[:10],
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_handles(raw: Any) -> dict[str, str]:
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items() if k and v}
    try:
        parsed = json.loads(str(raw or "{}"))
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items() if k and v}
    except Exception:
        pass
    return {}


def count_authors(db: DuckDBClient, *, active_only: bool = True) -> int:
    sql = "SELECT COUNT(*) FROM kol_authors"
    if active_only:
        sql += " WHERE is_active = TRUE"
    return int(db.fetch_scalar(sql) or 0)


def list_authors(db: DuckDBClient, *, active_only: bool = False) -> list[dict[str, Any]]:
    sql = (
        "SELECT author_id, display_name, tier, school_tag, platform_handles_json, "
        "bio, is_active, created_at, updated_at FROM kol_authors "
        f"WHERE {HUMAN_AUTHOR}"
    )
    if active_only:
        sql += " AND is_active = TRUE"
    sql += " ORDER BY CASE tier WHEN 'S' THEN 1 WHEN 'A' THEN 2 ELSE 3 END, display_name ASC"
    rows = db.fetchall_dicts(sql)
    for r in rows:
        r["platform_handles"] = _parse_handles(r.get("platform_handles_json"))
        r["is_active"] = bool(r.get("is_active", True))
        r["created_at"] = str(r.get("created_at") or "")
        r["updated_at"] = str(r.get("updated_at") or "")
    return rows


def get_author(db: DuckDBClient, author_id: str) -> dict[str, Any] | None:
    row = db.fetchone_dict(
        "SELECT author_id, display_name, tier, school_tag, platform_handles_json, bio, is_active, created_at, updated_at "
        "FROM kol_authors WHERE author_id = ? LIMIT 1",
        [author_id],
    )
    if not row:
        return None
    row["platform_handles"] = _parse_handles(row.get("platform_handles_json"))
    row["is_active"] = bool(row.get("is_active", True))
    row["created_at"] = str(row.get("created_at") or "")
    row["updated_at"] = str(row.get("updated_at") or "")
    return row


def upsert_author(
    db: DuckDBClient,
    *,
    author_id: str | None = None,
    display_name: str,
    tier: str = "A",
    school_tag: str = "",
    platform_handles: dict[str, str] | None = None,
    bio: str = "",
    is_active: bool = True,
) -> dict[str, Any]:
    aid = (author_id or "").strip() or f"kol-{uuid.uuid4().hex[:12]}"
    existing = get_author(db, aid)
    now = datetime.now(UTC).replace(tzinfo=None)
    clean_tier = tier.strip().upper()
    if clean_tier not in ("S", "A", "B"):
        clean_tier = "A"
    handles_json = json.dumps(platform_handles or {}, ensure_ascii=False)
    created_at = existing["created_at"] if existing and existing.get("created_at") else now
    if isinstance(created_at, str):
        try:
            created_at = datetime.fromisoformat(created_at)
        except Exception:
            created_at = now
    db.execute(
        """
        INSERT OR REPLACE INTO kol_authors (
            author_id, display_name, tier, school_tag, platform_handles_json,
            bio, is_active, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            aid,
            display_name.strip()[:64],
            clean_tier,
            school_tag.strip()[:48],
            handles_json,
            bio.strip()[:400],
            bool(is_active),
            created_at,
            now,
        ],
    )
    return get_author(db, aid) or {"author_id": aid, "display_name": display_name}


def find_author_by_name_or_handle(
    db: DuckDBClient,
    author_name: str,
    *,
    platform: str = "",
    handle: str = "",
) -> dict[str, Any] | None:
    clean_name = str(author_name or "").strip()
    clean_handle = str(handle or "").strip()
    clean_plat = str(platform or "").strip()
    if not clean_name and not clean_handle:
        return None
    for a in list_authors(db, active_only=False):
        disp = str(a.get("display_name") or "").strip()
        if disp and (disp == clean_name or (clean_handle and disp == clean_handle)):
            return a
        handles = a.get("platform_handles") or {}
        if isinstance(handles, dict):
            if clean_plat:
                bound = str(handles.get(clean_plat) or "").strip()
                if bound and (bound == clean_name or (clean_handle and bound == clean_handle)):
                    return a
            for val in handles.values():
                v = str(val or "").strip()
                if v and (v == clean_name or (clean_handle and v == clean_handle)):
                    return a
    return None


def update_author_tier_and_active(
    db: DuckDBClient,
    author_id: str,
    *,
    tier: str | None = None,
    is_active: bool | None = None,
) -> None:
    sets: list[str] = []
    params: list[Any] = []
    if tier is not None:
        clean_tier = tier.strip().upper()
        if clean_tier in ("S", "A", "B"):
            sets.append("tier = ?")
            params.append(clean_tier)
    if is_active is not None:
        sets.append("is_active = ?")
        params.append(bool(is_active))
    if not sets:
        return
    sets.append("updated_at = ?")
    params.append(datetime.now(UTC).replace(tzinfo=None))
    params.append(author_id)
    db.execute(
        f"UPDATE kol_authors SET {', '.join(sets)} WHERE author_id = ?",
        params,
    )


def bind_reviews_to_author(
    db: DuckDBClient,
    author_name: str,
    author_id: str,
    *,
    author_tier: str | None = None,
) -> int:
    clean_name = str(author_name or "").strip()
    if not clean_name or not author_id:
        return 0
    cnt = int(
        db.fetch_scalar(
            """
            SELECT COUNT(*) FROM stock_kol_reviews
            WHERE author_name = ? AND (author_id IS NULL OR author_id = '') AND is_ai_simulated = FALSE
            """,
            [clean_name],
        )
        or 0
    )
    if cnt == 0:
        return 0
    if author_tier and author_tier.strip().upper() in ("S", "A", "B"):
        db.execute(
            """
            UPDATE stock_kol_reviews
            SET author_id = ?, author_tier = ?
            WHERE author_name = ? AND (author_id IS NULL OR author_id = '') AND is_ai_simulated = FALSE
            """,
            [author_id, author_tier.strip().upper(), clean_name],
        )
    else:
        db.execute(
            """
            UPDATE stock_kol_reviews
            SET author_id = ?
            WHERE author_name = ? AND (author_id IS NULL OR author_id = '') AND is_ai_simulated = FALSE
            """,
            [author_id, clean_name],
        )
    return cnt


def update_reviews_tier_for_author(
    db: DuckDBClient,
    author_id: str,
    author_tier: str,
) -> None:
    clean_tier = str(author_tier or "").strip().upper()
    if not author_id or clean_tier not in ("S", "A", "B"):
        return
    db.execute(
        "UPDATE stock_kol_reviews SET author_tier = ? WHERE author_id = ? AND is_ai_simulated = FALSE",
        [clean_tier, author_id],
    )


def list_unlinked_real_review_authors(db: DuckDBClient) -> list[dict[str, Any]]:
    return db.fetchall_dicts(
        """
        SELECT author_name,
               MAX(source_platform) AS source_platform,
               COUNT(*) AS review_count
        FROM stock_kol_reviews
        WHERE is_ai_simulated = FALSE
          AND (author_id IS NULL OR author_id = '')
          AND author_name IS NOT NULL
          AND author_name <> ''
        GROUP BY author_name
        ORDER BY COUNT(*) DESC, author_name ASC
        """
    )


def list_active_review_counts_by_author(db: DuckDBClient) -> dict[str, int]:
    rows = db.fetchall_dicts(
        f"""
        SELECT author_id, COUNT(*) AS cnt
        FROM stock_kol_reviews
        WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW}
          AND author_id IS NOT NULL
          AND author_id <> ''
        GROUP BY author_id
        """
    )
    return {str(r["author_id"]): int(r["cnt"] or 0) for r in rows if r.get("author_id")}


def list_reviews_for_outcome_backfill(
    db: DuckDBClient,
    *,
    since_trade_date: str | None = None,
    recompute_all: bool = False,
    limit: int = 500,
) -> list[dict[str, Any]]:
    if recompute_all and since_trade_date:
        rows = db.fetchall_dicts(
            f"""
            SELECT review_id, trade_date, symbol, author_id, author_name, stance,
                   entry_close, t1_close_pct, t3_close_pct, outcome_status
            FROM stock_kol_reviews
            WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW} AND trade_date >= ?
            ORDER BY trade_date ASC
            LIMIT ?
            """,
            [str(since_trade_date)[:10], max(1, limit)],
        )
    else:
        rows = db.fetchall_dicts(
            f"""
            SELECT review_id, trade_date, symbol, author_id, author_name, stance,
                   entry_close, t1_close_pct, t3_close_pct, outcome_status
            FROM stock_kol_reviews
            WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW} AND outcome_status IN ('PENDING', 'PARTIAL')
            ORDER BY trade_date ASC
            LIMIT ?
            """,
            [max(1, limit)],
        )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
    return rows


def delete_author(db: DuckDBClient, author_id: str) -> bool:
    existing = get_author(db, author_id)
    if not existing:
        return False
    db.execute("DELETE FROM kol_scorecards WHERE author_id = ?", [author_id])
    db.execute("DELETE FROM kol_authors WHERE author_id = ?", [author_id])
    return True


def insert_review_if_new(db: DuckDBClient, record: dict[str, Any]) -> bool:
    """Insert a KOL review row if its `content_hash` has not yet been saved."""
    c_hash = str(record["content_hash"])
    existing = db.fetch_scalar(
        "SELECT review_id FROM stock_kol_reviews WHERE content_hash = ? LIMIT 1",
        [c_hash],
    )
    if existing:
        return False
    review_id = str(record.get("review_id") or uuid.uuid4())
    now = datetime.now(UTC).replace(tzinfo=None)
    pub_at = record.get("published_at") or now
    if isinstance(pub_at, str):
        try:
            pub_at = datetime.fromisoformat(pub_at.replace(" ", "T"))
        except Exception:
            pub_at = now
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name,
            author_tier, source_platform, source_url, content_hash, published_at,
            stance, summary_text, key_levels_text, raw_excerpt, is_ai_simulated,
            crosscheck_grade, crosscheck_note, entry_close, t1_close_pct,
            t3_close_pct, outcome_status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            review_id,
            str(record["trade_date"])[:10],
            str(record["symbol"]).upper()[:32],
            str(record.get("stock_name") or "")[:32],
            record.get("author_id"),
            str(record["author_name"])[:64],
            str(record.get("author_tier") or "B")[:8],
            str(record.get("source_platform") or "")[:32],
            str(record.get("source_url") or "")[:512],
            c_hash[:64],
            pub_at,
            str(record.get("stance") or "DIVERGE")[:16],
            str(record.get("summary_text") or "")[:600],
            str(record.get("key_levels_text") or "")[:240],
            str(record.get("raw_excerpt") or "")[:1200],
            bool(record.get("is_ai_simulated", False)),
            str(record.get("crosscheck_grade") or "")[:24],
            str(record.get("crosscheck_note") or "")[:300],
            record.get("entry_close"),
            record.get("t1_close_pct"),
            record.get("t3_close_pct"),
            str(record.get("outcome_status") or "PENDING")[:16],
            now,
        ],
    )
    return True


def update_review_outcome(
    db: DuckDBClient,
    review_id: str,
    *,
    entry_close: float | None,
    t1_close_pct: float | None,
    t3_close_pct: float | None,
    outcome_status: str,
) -> None:
    db.execute(
        """
        UPDATE stock_kol_reviews
        SET entry_close = ?, t1_close_pct = ?, t3_close_pct = ?, outcome_status = ?
        WHERE review_id = ?
        """,
        [entry_close, t1_close_pct, t3_close_pct, outcome_status, review_id],
    )


def list_real_reviews_for_scorecard(
    db: DuckDBClient,
    *,
    since_trade_date: str,
) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        f"""
        SELECT review_id, trade_date, author_id, stance, t1_close_pct, t3_close_pct, outcome_status
        FROM stock_kol_reviews
        WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW}
          AND author_id IS NOT NULL
          AND author_id <> ''
          AND trade_date >= ?
        """,
        [since_trade_date[:10]],
    )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
    return rows


def upsert_scorecard(db: DuckDBClient, card: dict[str, Any]) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT OR REPLACE INTO kol_scorecards (
            author_id, window_days, total_calls, verified_calls, t1_win_rate,
            t1_avg_pct, t3_avg_pct, noodle_rate, reliability_tag, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            str(card["author_id"]),
            int(card.get("window_days") or 30),
            int(card.get("total_calls") or 0),
            int(card.get("verified_calls") or 0),
            float(card.get("t1_win_rate") or 0.0),
            float(card.get("t1_avg_pct") or 0.0),
            float(card.get("t3_avg_pct") or 0.0),
            float(card.get("noodle_rate") or 0.0),
            str(card.get("reliability_tag") or "样本积累中")[:24],
            now,
        ],
    )
