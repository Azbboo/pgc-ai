"""Pure OLTP queries shared by rankings, recent feed and stock/author detail."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.domains.kol.accounts import HUMAN_AUTHOR, HUMAN_REVIEW, VISIBLE_REVIEW
from app.domains.kol.review_risk import normalize_verdict
from app.storage.duckdb_client import DuckDBClient

RECENT_REVIEWS_MAX = 150


def list_stock_reviews(
    db: DuckDBClient,
    symbol: str,
    *,
    days: int = 7,
    include_ai: bool = True,
    limit: int = 20,
    anchor_date: str | None = None,
) -> list[dict[str, Any]]:
    base_day = datetime.now(UTC).date()
    if anchor_date:
        try:
            base_day = datetime.fromisoformat(str(anchor_date)[:10]).date()
        except ValueError:
            pass
    cutoff = (base_day - timedelta(days=max(1, days))).isoformat()
    ai_clause = "" if include_ai else " AND is_ai_simulated = FALSE"
    rows = db.fetchall_dicts(
        f"""
        SELECT review_id, trade_date, symbol, stock_name, author_id, author_name,
               author_tier, source_platform, source_url, content_hash, published_at,
               stance, summary_text, key_levels_text, raw_excerpt, is_ai_simulated,
               crosscheck_grade, crosscheck_note, entry_close, t1_close_pct,
               t3_close_pct, outcome_status, created_at
        FROM stock_kol_reviews
        WHERE UPPER(symbol) = ? AND trade_date >= ? AND {VISIBLE_REVIEW}{ai_clause}
        ORDER BY CASE author_tier WHEN 'S' THEN 1 WHEN 'A' THEN 2 WHEN 'B' THEN 3 ELSE 4 END ASC,
                 published_at DESC
        LIMIT ?
        """,
        [symbol.strip().upper(), cutoff, max(1, min(50, limit))],
    )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
        normalize_verdict(r)
        r["published_at"] = str(r.get("published_at") or "")[:19]
        r["created_at"] = str(r.get("created_at") or "")[:19]
        r["is_ai_simulated"] = bool(r.get("is_ai_simulated", False))
    return rows


def count_real_reviews_for_date(db: DuckDBClient, symbol: str, trade_date_iso: str) -> int:
    return int(
        db.fetch_scalar(
            f"""
            SELECT COUNT(*) FROM stock_kol_reviews
            WHERE UPPER(symbol) = ? AND trade_date = ? AND is_ai_simulated = FALSE AND {HUMAN_REVIEW}
            """,
            [symbol.strip().upper(), trade_date_iso[:10]],
        )
        or 0
    )


def list_pending_outcome_reviews(db: DuckDBClient, *, limit: int = 300) -> list[dict[str, Any]]:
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


def get_scorecards_map(db: DuckDBClient) -> dict[str, dict[str, Any]]:
    rows = db.fetchall_dicts(
        f"""
        SELECT author_id, window_days, total_calls, verified_calls, t1_win_rate,
               t1_avg_pct, t3_avg_pct, noodle_rate, reliability_tag, updated_at
        FROM kol_scorecards
        WHERE NOT EXISTS (SELECT 1 FROM kol_authors a WHERE a.author_id = kol_scorecards.author_id
                          AND NOT ({HUMAN_AUTHOR}))
        """
    )
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        r["updated_at"] = str(r.get("updated_at") or "")[:19]
        out[str(r["author_id"])] = r
    return out


def list_author_reviews(
    db: DuckDBClient,
    author_id: str,
    *,
    limit: int = 30,
) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        f"""
        SELECT review_id, trade_date, symbol, stock_name, author_id, author_name,
               author_tier, source_platform, source_url, published_at, stance,
               summary_text, key_levels_text, crosscheck_grade, crosscheck_note,
               entry_close, t1_close_pct, t3_close_pct, outcome_status
        FROM stock_kol_reviews
        WHERE author_id = ? AND is_ai_simulated = FALSE AND {HUMAN_REVIEW}
        ORDER BY published_at DESC, trade_date DESC
        LIMIT ?
        """,
        [author_id, max(1, min(100, limit))],
    )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
        normalize_verdict(r)
        r["published_at"] = str(r.get("published_at") or "")[:19]
    return rows


def list_recent_reviews(
    db: DuckDBClient,
    *,
    limit: int = 30,
    include_ai: bool = False,
) -> list[dict[str, Any]]:
    ai_clause = "" if include_ai else " AND is_ai_simulated = FALSE"
    rows = db.fetchall_dicts(
        f"""
        SELECT review_id, trade_date, symbol, stock_name, author_id, author_name,
               author_tier, source_platform, source_url, published_at, stance,
               summary_text, key_levels_text, is_ai_simulated, crosscheck_grade,
               crosscheck_note, entry_close, t1_close_pct, t3_close_pct, outcome_status
        FROM stock_kol_reviews WHERE {VISIBLE_REVIEW}{ai_clause}
        ORDER BY published_at DESC, trade_date DESC
        LIMIT ?
        """,
        [max(1, min(RECENT_REVIEWS_MAX, limit))],
    )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
        normalize_verdict(r)
        r["published_at"] = str(r.get("published_at") or "")[:19]
        r["is_ai_simulated"] = bool(r.get("is_ai_simulated", False))
    return rows


def get_batch_stock_kol_counts(
    db: DuckDBClient,
    symbols: list[str],
    *,
    days: int = 7,
    anchor_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    clean_syms = list(dict.fromkeys(str(s or "").strip().upper() for s in symbols if str(s or "").strip()))[:100]
    if not clean_syms:
        return {}
    base_day = datetime.now(UTC).date()
    if anchor_date:
        try:
            base_day = datetime.fromisoformat(str(anchor_date)[:10]).date()
        except ValueError:
            pass
    cutoff = (base_day - timedelta(days=max(1, days))).isoformat()
    placeholders = ", ".join("?" for _ in clean_syms)
    rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS symbol, author_tier, stance, is_ai_simulated
        FROM stock_kol_reviews
        WHERE UPPER(symbol) IN ({placeholders}) AND trade_date >= ? AND {VISIBLE_REVIEW}
        """,
        [*clean_syms, cutoff],
    )
    tier_rank = {"S": 1, "A": 2, "B": 3, "AI": 4}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        if not sym:
            continue
        bucket = out.setdefault(
            sym,
            {
                "symbol": sym,
                "real_count": 0,
                "ai_count": 0,
                "bull": 0,
                "pullback": 0,
                "diverge": 0,
                "bear": 0,
                "top_tier": "AI",
            },
        )
        if bool(r.get("is_ai_simulated", False)):
            bucket["ai_count"] += 1
        else:
            bucket["real_count"] += 1
        st = str(r.get("stance") or "DIVERGE").upper()
        if st == "BULL":
            bucket["bull"] += 1
        elif st == "PULLBACK":
            bucket["pullback"] += 1
        elif st == "BEAR":
            bucket["bear"] += 1
        else:
            bucket["diverge"] += 1
        cur_tier = str(r.get("author_tier") or "B").upper()
        if tier_rank.get(cur_tier, 9) < tier_rank.get(str(bucket["top_tier"]), 9):
            bucket["top_tier"] = cur_tier
    return out


def get_latest_real_review_trade_date(db: DuckDBClient) -> str | None:
    """Return latest trade_date present in real (non-AI) KOL reviews."""
    val = db.fetch_scalar(f"SELECT MAX(trade_date) FROM stock_kol_reviews WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW}")
    return str(val)[:10] if val else None


def list_real_reviews_in_window(
    db: DuckDBClient, *, since_trade_date: str, limit: int = 1200
) -> list[dict[str, Any]]:
    """Return real (non-AI) reviews since `since_trade_date` for consensus ranking."""
    rows = db.fetchall_dicts(
        f"""
        SELECT review_id, trade_date, symbol, stock_name, author_id, author_name,
               author_tier, source_platform, source_url, published_at, stance,
               summary_text, key_levels_text, raw_excerpt, crosscheck_grade, crosscheck_note
        FROM stock_kol_reviews
        WHERE is_ai_simulated = FALSE AND {HUMAN_REVIEW} AND trade_date >= ?
        ORDER BY published_at DESC, trade_date DESC
        LIMIT ?
        """,
        [str(since_trade_date or "")[:10], max(1, min(2000, limit))],
    )
    for r in rows:
        r["trade_date"] = str(r.get("trade_date") or "")[:10]
        normalize_verdict(r)
        r["published_at"] = str(r.get("published_at") or "")[:19]
    return rows
