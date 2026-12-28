"""Post-market T+1 / T+3 KOL outcome backfill, live-author enrollment & 30-day scorecards."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.kol.accounts import is_automated_kol_account
from app.domains.kol.repository import (
    bind_reviews_to_author,
    find_author_by_name_or_handle,
    list_active_review_counts_by_author,
    list_authors,
    list_real_reviews_for_scorecard,
    list_reviews_for_outcome_backfill,
    list_unlinked_real_review_authors,
    update_author_tier_and_active,
    update_review_outcome,
    update_reviews_tier_for_author,
    upsert_author,
    upsert_scorecard,
)
from app.domains.kol.seed_authors import (
    LEGACY_SEED_AUTHOR_IDS,
    ensure_seed_kol_authors,
    make_live_author_id,
)
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

CN_TZ = ZoneInfo("Asia/Shanghai")


def _parse_iso_date(val: Any) -> date | None:
    raw = str(val or "").strip()[:10]
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _lookup_entry_and_future_closes(
    db: DuckDBClient,
    symbol: str,
    trade_date_iso: str,
) -> tuple[float | None, list[float]]:
    """Read entry close and up to 3 subsequent trading days' closes from OLAP DuckDB tables."""
    sym = normalize_symbol(symbol)
    review_dt = _parse_iso_date(trade_date_iso)
    entry_close: float | None = None
    future_closes: list[float] = []

    for tbl, extra_where in (
        ("screener_daily_snapshot", ""),
        ("daily_quotes", ""),
        ("kline_cache", " AND period = 'day'"),
    ):
        tbl_entry: float | None = None
        tbl_futures: list[float] = []

        entry_row = db.fetchone_dict(
            f"SELECT trade_date, close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date <= ?{extra_where} "
            "ORDER BY trade_date DESC LIMIT 1",
            [sym, trade_date_iso],
        )
        if entry_row:
            num = safe_float(entry_row.get("close"), 0.0)
            e_dt = _parse_iso_date(entry_row.get("trade_date"))
            gap_ok = review_dt is None or e_dt is None or 0 <= (review_dt - e_dt).days <= 5
            if num > 0 and math.isfinite(num) and gap_ok:
                tbl_entry = round(num, 2)

        rows = db.fetchall_dicts(
            f"SELECT trade_date, close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date > ?{extra_where} "
            "ORDER BY trade_date ASC LIMIT 5",
            [sym, trade_date_iso],
        )
        valid_pairs: list[tuple[date | None, float]] = []
        for r in rows:
            num = safe_float(r.get("close"), 0.0)
            f_dt = _parse_iso_date(r.get("trade_date"))
            if num <= 0 or not math.isfinite(num):
                continue
            if review_dt is not None and f_dt is not None:
                delta_days = (f_dt - review_dt).days
                if delta_days < 1 or delta_days > 14:
                    continue
            valid_pairs.append((f_dt, round(num, 2)))

        if valid_pairs:
            first_dt = valid_pairs[0][0]
            if review_dt is None or first_dt is None or (first_dt - review_dt).days <= 7:
                tbl_futures = [p[1] for p in valid_pairs[:3]]

        if tbl_entry is not None and tbl_futures:
            return tbl_entry, tbl_futures
        if entry_close is None and tbl_entry is not None:
            entry_close = tbl_entry
        if not future_closes and tbl_futures:
            future_closes = tbl_futures

    return entry_close, future_closes


def _is_directional_win(stance: str, t1_pct: float) -> bool:
    st = str(stance or "").upper()
    if st == "BEAR":
        return t1_pct <= 0.0
    return t1_pct > 0.0


def _classify_reliability_tag(
    *,
    verified_calls: int,
    t1_win_rate: float,
    t1_avg_pct: float,
    noodle_rate: float,
) -> str:
    if verified_calls < 3:
        return "样本积累中"
    if verified_calls >= 5 and (t1_win_rate < 38.0 or noodle_rate >= 45.0 or t1_avg_pct <= -2.0):
        return "反向明灯"
    if verified_calls >= 5 and t1_win_rate >= 60.0 and t1_avg_pct >= 1.5 and noodle_rate < 20.0:
        return "实盘强手"
    if t1_win_rate >= 48.0 and t1_avg_pct >= 0.0:
        return "稳健观察"
    return "谨慎参考"


def _dynamic_live_tier(reliability_tag: str, total_calls: int) -> str:
    if reliability_tag == "实盘强手":
        return "S"
    if reliability_tag == "稳健观察" or total_calls >= 5:
        return "A"
    return "B"


def auto_enroll_active_review_authors(db: DuckDBClient) -> dict[str, int]:
    """Auto-enroll active real forum bloggers into `kol_authors` & deactivate zero-post legacy seeds."""
    ensure_seed_kol_authors(db)
    unlinked = list_unlinked_real_review_authors(db)

    enrolled = 0
    rebound_reviews = 0
    skipped_system = 0

    for row in unlinked:
        name = str(row.get("author_name") or "").strip()
        platform = str(row.get("source_platform") or "").strip() or "公开社区"
        if is_automated_kol_account(name, platform):
            skipped_system += 1
            continue

        existing = find_author_by_name_or_handle(db, name, platform=platform)
        if existing is None:
            aid = make_live_author_id(name)
            tier = "A" if int(row.get("review_count") or 0) >= 5 else "B"
            created = upsert_author(
                db,
                author_id=aid,
                display_name=name,
                tier=tier,
                school_tag=f"{platform}实战博主",
                platform_handles={platform: name},
                bio=(
                    f"活跃于{platform}的公开实盘复盘博主，"
                    "系统持续跟踪其近30日个股观点与盘后次日验真表现。"
                ),
                is_active=True,
            )
            aid = str(created["author_id"])
            enrolled += 1
        else:
            aid = str(existing["author_id"])
            tier = str(existing.get("tier") or "A")
            if not bool(existing.get("is_active", True)):
                update_author_tier_and_active(db, aid, is_active=True)

        rebound_reviews += bind_reviews_to_author(db, name, aid, author_tier=tier)

    # Deactivate legacy opaque seed authors that have zero real posts (keep records intact if pasted later)
    counts_by_id = list_active_review_counts_by_author(db)
    deactivated_legacy = 0
    for author in list_authors(db, active_only=False):
        aid = str(author.get("author_id") or "")
        if aid in LEGACY_SEED_AUTHOR_IDS:
            has_posts = counts_by_id.get(aid, 0) > 0
            is_act = bool(author.get("is_active", True))
            if not has_posts and is_act:
                update_author_tier_and_active(db, aid, is_active=False)
                deactivated_legacy += 1
            elif has_posts and not is_act:
                update_author_tier_and_active(db, aid, is_active=True)

    return {
        "enrolled_authors": enrolled,
        "rebound_reviews": rebound_reviews,
        "skipped_system": skipped_system,
        "deactivated_legacy": deactivated_legacy,
    }


def backfill_kol_outcomes_and_scorecards(
    db: DuckDBClient,
    *,
    window_days: int = 30,
    recompute_all: bool = False,
) -> dict[str, Any]:
    """Enroll active authors, backfill T+1/T+3 realized returns, and recompute 30d scorecards."""
    enroll_stats = auto_enroll_active_review_authors(db)

    latest_td = _latest_db_trade_date(db) or datetime.now(CN_TZ).date().isoformat()
    try:
        base_dt = datetime.fromisoformat(latest_td[:10]).date()
    except ValueError:
        base_dt = datetime.now(CN_TZ).date()
    since_td = (base_dt - timedelta(days=max(1, window_days))).isoformat()

    pending = list_reviews_for_outcome_backfill(
        db,
        since_trade_date=since_td,
        recompute_all=recompute_all,
        limit=600,
    )
    updated_reviews = 0

    for item in pending:
        sym = str(item["symbol"])
        td = str(item["trade_date"])[:10]
        looked_entry, future_closes = _lookup_entry_and_future_closes(db, sym, td)
        stored_entry = safe_float(item.get("entry_close"), 0.0)

        entry_close = stored_entry
        if entry_close <= 0 and looked_entry and looked_entry > 0:
            entry_close = looked_entry
        elif future_closes and looked_entry and looked_entry > 0:
            # Repair intraday-contaminated entry_close or recompute mode using true trade_date close
            if recompute_all or (
                abs(stored_entry - future_closes[0]) < 1e-4
                and abs(looked_entry - future_closes[0]) >= 1e-4
            ):
                entry_close = looked_entry

        if entry_close <= 0 or not future_closes:
            if recompute_all and item.get("outcome_status") != "PENDING":
                update_review_outcome(
                    db,
                    str(item["review_id"]),
                    entry_close=round(entry_close, 2) if entry_close > 0 else None,
                    t1_close_pct=None,
                    t3_close_pct=None,
                    outcome_status="PENDING",
                )
            continue

        t1_pct = round(safe_pct_change(future_closes[0], entry_close, 0.0), 2)
        t3_pct: float | None = None
        status = "PARTIAL"
        if len(future_closes) >= 3:
            t3_pct = round(safe_pct_change(future_closes[2], entry_close, 0.0), 2)
            status = "COMPLETE"

        update_review_outcome(
            db,
            str(item["review_id"]),
            entry_close=round(entry_close, 2),
            t1_close_pct=t1_pct if math.isfinite(t1_pct) else None,
            t3_close_pct=t3_pct if (t3_pct is not None and math.isfinite(t3_pct)) else None,
            outcome_status=status,
        )
        updated_reviews += 1

    recent_rows = list_real_reviews_for_scorecard(db, since_trade_date=since_td)
    by_author: dict[str, list[dict[str, Any]]] = {}
    for row in recent_rows:
        aid = str(row.get("author_id") or "").strip()
        if aid:
            by_author.setdefault(aid, []).append(row)

    updated_cards = 0
    for aid, calls in by_author.items():
        total_calls = len(calls)
        verified_t1: list[tuple[str, float]] = []
        t3_vals: list[float] = []
        bullish_verified: list[float] = []

        for c in calls:
            raw_t1 = c.get("t1_close_pct")
            raw_t3 = c.get("t3_close_pct")
            stance = str(c.get("stance") or "DIVERGE").upper()
            if raw_t1 is not None:
                t1_f = safe_float(raw_t1, 0.0)
                if math.isfinite(t1_f):
                    verified_t1.append((stance, t1_f))
                    if stance in ("BULL", "PULLBACK"):
                        bullish_verified.append(t1_f)
            if raw_t3 is not None:
                t3_f = safe_float(raw_t3, 0.0)
                if math.isfinite(t3_f):
                    t3_vals.append(t3_f)

        v_cnt = len(verified_t1)
        win_cnt = sum(1 for st, val in verified_t1 if _is_directional_win(st, val))
        t1_win_rate = round((win_cnt / v_cnt) * 100.0, 1) if v_cnt > 0 else 0.0
        t1_avg_pct = round(sum(val for _, val in verified_t1) / v_cnt, 2) if v_cnt > 0 else 0.0
        t3_avg_pct = round(sum(t3_vals) / len(t3_vals), 2) if t3_vals else 0.0
        noodle_cnt = sum(1 for val in bullish_verified if val <= -4.0)
        noodle_rate = round((noodle_cnt / len(bullish_verified)) * 100.0, 1) if bullish_verified else 0.0

        tag = _classify_reliability_tag(
            verified_calls=v_cnt,
            t1_win_rate=t1_win_rate,
            t1_avg_pct=t1_avg_pct,
            noodle_rate=noodle_rate,
        )
        upsert_scorecard(
            db,
            {
                "author_id": aid,
                "window_days": window_days,
                "total_calls": total_calls,
                "verified_calls": v_cnt,
                "t1_win_rate": t1_win_rate,
                "t1_avg_pct": t1_avg_pct,
                "t3_avg_pct": t3_avg_pct,
                "noodle_rate": noodle_rate,
                "reliability_tag": tag,
            },
        )
        if aid.startswith("kol-live-"):
            dyn_tier = _dynamic_live_tier(tag, total_calls)
            update_author_tier_and_active(db, aid, tier=dyn_tier, is_active=True)
            update_reviews_tier_for_author(db, aid, dyn_tier)
        updated_cards += 1

    return {
        "updated_reviews": updated_reviews,
        "updated_scorecards": updated_cards,
        "window_days": window_days,
        **enroll_stats,
    }
