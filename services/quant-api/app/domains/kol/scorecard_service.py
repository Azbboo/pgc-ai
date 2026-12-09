"""Post-market T+1 / T+3 KOL outcome backfill & rolling 30-day scorecard aggregation."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.kol.repository import (
    list_pending_outcome_reviews,
    list_real_reviews_for_scorecard,
    update_review_outcome,
    upsert_scorecard,
)
from app.domains.kol.seed_authors import ensure_seed_kol_authors
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

CN_TZ = ZoneInfo("Asia/Shanghai")


def _lookup_entry_and_future_closes(
    db: DuckDBClient,
    symbol: str,
    trade_date_iso: str,
) -> tuple[float | None, list[float]]:
    """Read entry close and up to 3 subsequent trading days' closes from OLAP DuckDB tables."""
    sym = normalize_symbol(symbol)
    entry_close: float | None = None
    future_closes: list[float] = []

    for tbl, extra_where in (
        ("screener_daily_snapshot", ""),
        ("daily_quotes", ""),
        ("kline_cache", " AND period = 'day'"),
    ):
        if entry_close is None:
            val = db.fetch_scalar(
                f"SELECT close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date <= ?{extra_where} "
                "ORDER BY trade_date DESC LIMIT 1",
                [sym, trade_date_iso],
            )
            num = safe_float(val, 0.0)
            if num > 0 and math.isfinite(num):
                entry_close = round(num, 2)

        if not future_closes:
            rows = db.fetchall_dicts(
                f"SELECT trade_date, close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date > ?{extra_where} "
                "ORDER BY trade_date ASC LIMIT 3",
                [sym, trade_date_iso],
            )
            cleaned = [
                round(safe_float(r.get("close"), 0.0), 2)
                for r in rows
                if safe_float(r.get("close"), 0.0) > 0 and math.isfinite(safe_float(r.get("close"), 0.0))
            ]
            if cleaned:
                future_closes = cleaned

        if entry_close is not None and future_closes:
            break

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


def backfill_kol_outcomes_and_scorecards(
    db: DuckDBClient,
    *,
    window_days: int = 30,
) -> dict[str, Any]:
    """Backfill T+1/T+3 realized returns on KOL calls and recompute 30-day scorecards."""
    ensure_seed_kol_authors(db)
    pending = list_pending_outcome_reviews(db, limit=400)
    updated_reviews = 0

    for item in pending:
        sym = str(item["symbol"])
        td = str(item["trade_date"])[:10]
        looked_entry, future_closes = _lookup_entry_and_future_closes(db, sym, td)
        entry_close = safe_float(item.get("entry_close"), 0.0)
        if entry_close <= 0 and looked_entry and looked_entry > 0:
            entry_close = looked_entry

        if entry_close <= 0 or not future_closes:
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

    latest_td = _latest_db_trade_date(db) or datetime.now(CN_TZ).date().isoformat()
    try:
        base_dt = datetime.fromisoformat(latest_td[:10]).date()
    except ValueError:
        base_dt = datetime.now(CN_TZ).date()
    since_td = (base_dt - timedelta(days=max(1, window_days))).isoformat()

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
        updated_cards += 1

    return {
        "updated_reviews": updated_reviews,
        "updated_scorecards": updated_cards,
        "window_days": window_days,
    }
