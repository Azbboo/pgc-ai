"""Minute observations for the strategy arena. Never infer an excursion from a daily range."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from math import isfinite

from app.config import Settings, get_settings
from app.domains.market import sessions
from app.domains.strategy.intraday_timeline_store import (
    Row,
    decode_row,
    live_timeline_rows,
    load_timeline_rows_db,
    save_timeline_rows_redis,
    upsert_timeline_rows_db,
)
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    LIVE_STRATEGY_IDS,
    STRATEGY_BY_ID,
    get_strategy_track,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

MIN_LIVE_BARS = 100
CONFIRM_STREAK = 3
FIRST_BOARD_SEALED_CONFIRM = 2


def is_confirmed_signal(
    row: Row,
    *,
    auctions: frozenset[str] = AUCTION_STRATEGY_IDS,
) -> bool:
    """Return True once an intraday signal satisfies confirmation hysteresis.

    - Auction strategies (`AUCTION_STRATEGY_IDS`): one-shot at 09:25, confirmed at 1 hit.
    - `first_board` when sealed (`status == "LIMIT_UP"`): confirmed at `hit_count >= 2`.
    - All other continuous intraday strategies: confirmed at `hit_count >= 3`.
    """
    sid = str(row.get("strategy_id") or "")
    if sid in auctions:
        return True
    hits = int(safe_float(row.get("hit_count"), 0))
    if sid == "first_board" and row.get("status") == "LIMIT_UP" and hits >= FIRST_BOARD_SEALED_CONFIRM:
        return True
    return hits >= CONFIRM_STREAK


def capture_window(hhmm: str) -> bool:
    return "09:25" <= hhmm <= "11:31" or "13:00" <= hhmm <= "15:01"


def opening_ids(versions: dict[str, Row]) -> frozenset[str]:
    """Rolled-back versions may still use the close of the signal day."""
    return frozenset(
        sid for sid, version in versions.items()
        if sid in LIVE_STRATEGY_IDS and version.get("status") == "ACTIVE"
        and (sid in AUCTION_STRATEGY_IDS or
             (version.get("params") or STRATEGY_BY_ID[sid]["default_params"]).get("entry_mode") == "AUCTION_OPEN")
    )


def can_enter(sid: str, hhmm: str, auctions: frozenset[str] = AUCTION_STRATEGY_IDS) -> bool:
    if sid in auctions:
        return "09:25" <= hhmm <= "09:35"
    return hhmm >= "09:30" and capture_window(hhmm)


def auction_locked(sid: str, hhmm: str, auctions: frozenset[str] = AUCTION_STRATEGY_IDS) -> bool:
    """After the auction scan closes, a missing hit is no evidence of an exit."""
    return sid in auctions and not can_enter(sid, hhmm, auctions)


def after_pct(price: float | None, first: float) -> float | None:
    if safe_float(price) <= 0 or safe_float(first) <= 0:
        return None
    return round(safe_float(safe_div(safe_float(price) - first, first) * 100), 2)


def is_limit_up(lp: Row | None) -> bool:
    return bool(lp and str(lp.get("limit_type") or "").lower() == "u" and not bool(lp.get("is_break")))


def update_extremes(row: Row, price: float, at: str) -> None:
    if price > row["peak_price_after"]:
        row.update(peak_price_after=price, peak_at=at)
    if row["trough_price_after"] <= 0 or price < row["trough_price_after"]:
        row.update(trough_price_after=price, trough_at=at)


def refresh_price(row: Row, price: float, pct: float, at: str) -> None:
    row.update(latest_price=price, latest_pct_chg=pct)
    update_extremes(row, price, at)


def live_pct(bar: Row, price: float) -> float:
    change = after_pct(price, safe_float(bar.get("prev_close")))
    return safe_float(bar.get("pct_chg"), change or 0.0)


def _event(row: Row, kind: str, at: str) -> None:
    event = {"type": kind, "at": at, "price": row["latest_price"], "pct_chg": row["latest_pct_chg"]}
    events = [*row["events"], event]
    row["events"] = events[:1] + events[-7:] if len(events) > 8 else events


def _first_hit(td: str, at: str, sid: str, sym: str, hit: Row, bar: Row, sealed: bool, auctions: frozenset[str]) -> Row | None:
    price = safe_float(bar.get("close"))
    if price <= 0 and sid in auctions:
        price = safe_float(bar.get("open"))
    if price <= 0:
        return None
    pct = live_pct(bar, price)
    score = safe_float(hit.get("score"))
    row = {
        "trade_date": td, "strategy_id": sid, "symbol": sym,
        "name": str(hit.get("name") or bar.get("name") or sym)[:64],
        "industry": str(hit.get("industry") or "")[:64], "strategy_track": get_strategy_track(sid),
        "first_seen_at": at, "first_price": price, "first_pct_chg": pct, "first_score": score,
        "first_grade": str(hit.get("grade") or "B")[:8],
        "first_signal_tag": str(hit.get("signal_tag") or "")[:64],
        "first_reason": str(hit.get("reason_brief") or "")[:256],
        "last_seen_at": at, "last_active_at": at, "exited_at": "",
        "hit_count": 1, "streak_count": 1, "reentry_count": 0,
        "status": "LIMIT_UP" if sealed else "ACTIVE",
        "latest_price": price, "latest_pct_chg": pct,
        "peak_price_after": price, "peak_at": at, "trough_price_after": price, "trough_at": at,
        "max_score": score, "close_price": None, "close_pct_chg": None,
        "t1_close_price": None, "t1_after_trigger_pct": None,
        "events": [], "updated_at": f"{td} {at}",
    }
    _event(row, "FIRST_HIT", at)
    return row


def _observe(row: Row, at: str, bar: Row, sealed: bool, hit: Row | None, auctions: frozenset[str]) -> None:
    price = safe_float(bar.get("close"))
    if price <= 0 or at < row["last_seen_at"]:
        return
    previous = row["status"]
    new_minute = at != row["last_seen_at"]
    refresh_price(row, price, live_pct(bar, price), at)
    row.update(last_seen_at=at, updated_at=f"{row['trade_date']} {at}")
    if hit is not None:
        if new_minute:
            row["hit_count"] += 1
            row["streak_count"] += 1
        row.update(last_active_at=at, max_score=max(row["max_score"], safe_float(hit.get("score"))))
    if sealed:
        row.update(status="LIMIT_UP", exited_at="")
        if previous != "LIMIT_UP":
            _event(row, "LIMIT_UP", at)
    elif auction_locked(row["strategy_id"], at, auctions):
        row.update(status="ACTIVE", exited_at="")
    elif hit is not None:
        row.update(status="ACTIVE", exited_at="")
        if previous == "FADED":
            row["reentry_count"] += 1
            row["streak_count"] = 1
            _event(row, "REENTRY", at)
    else:
        row.update(status="FADED", streak_count=0)
        if previous != "FADED":
            row["exited_at"] = at
            _event(row, "FADED", at)


def apply_intraday_timeline_tick(
    rows: list[Row], *, trade_date: str, tick_hhmm: str, bars_map: dict[str, Row],
    limits_map: dict[str, Row], picks_by_sid: dict[str, list[Row]], min_bars: int = MIN_LIVE_BARS,
    auctions: frozenset[str] = AUCTION_STRATEGY_IDS,
) -> Row:
    """Apply a single real observation to the daily state, leaving skipped inputs untouched."""
    if (not capture_window(tick_hhmm) or not sessions.session_day(date.fromisoformat(trade_date))
            or not bars_map or len(bars_map) < min_bars):
        return {"skipped": True, "rows": rows}
    state = {(r["strategy_id"], r["symbol"]): dict(r) for r in live_timeline_rows(rows) if r["trade_date"] == trade_date}
    hits = {
        (sid, str(hit["symbol"]).upper()): hit
        for sid, picks in picks_by_sid.items() if sid in LIVE_STRATEGY_IDS and can_enter(sid, tick_hhmm, auctions)
        for hit in picks if hit.get("symbol")
    }
    for (sid, sym), row in state.items():
        bar = bars_map.get(sym)
        if bar and bar.get("trade_date", trade_date) == trade_date:
            _observe(row, tick_hhmm, bar, is_limit_up(limits_map.get(sym)), hits.pop((sid, sym), None), auctions)
    for (sid, sym), hit in hits.items():
        bar = bars_map.get(sym)
        if not bar or bar.get("trade_date", trade_date) != trade_date:
            continue
        row = _first_hit(trade_date, tick_hhmm, sid, sym, hit, bar, is_limit_up(limits_map.get(sym)), auctions)
        if row:
            state[sid, sym] = row
    return {"skipped": False, "rows": list(state.values())}


def settle_intraday_timeline_outcomes(
    db: DuckDBClient, settings: Settings | None = None, *, now_cn: datetime | None = None,
) -> Row:
    """Freeze actual closing quotes. T+1 is the next market session, never a later resumption."""
    if db.read_only:
        return {"skipped": True}
    now = now_cn or sessions.now_cn()
    today = now.date().isoformat()
    cutoff = now.date() - timedelta(days=int(now.strftime("%H:%M") < "15:01"))
    days = db.fetchall_tuples(
        "SELECT DISTINCT trade_date FROM strategy_intraday_signals WHERE trade_date <= ?", [cutoff],
    )
    if not days:
        return {"skipped": False, "closed": 0, "t1_closed": 0}
    pairs = ",".join("(?,?)" for _ in days)
    schedule = [value for (day,) in days for value in (day, sessions.domestic_day(day))]
    pending = db.fetchall_dicts(
        f"""
        WITH next_day(trade_date, next_td) AS (VALUES {pairs})
        SELECT s.*, q.close AS official_price, q.pct_chg AS official_pct, n.close AS next_price,
               n.prev_close AS next_prev_close
        FROM strategy_intraday_signals s
        JOIN next_day d ON d.trade_date = s.trade_date
        LEFT JOIN screener_daily_snapshot q ON q.trade_date = s.trade_date AND q.symbol = s.symbol
             AND q.close > 0 AND isfinite(q.close)
        LEFT JOIN screener_daily_snapshot n ON n.trade_date = d.next_td AND n.symbol = s.symbol
             AND n.trade_date <= ? AND n.close > 0 AND isfinite(n.close)
        WHERE s.close_price IS NULL OR q.close <> s.close_price OR q.pct_chg <> s.close_pct_chg
           OR (q.close > 0 AND n.prev_close > 0 AND s.first_price > 0 AND
               (s.t1_close_price IS DISTINCT FROM n.close OR s.t1_after_trigger_pct IS NULL OR
                abs(s.t1_after_trigger_pct - (q.close / s.first_price * (n.close / n.prev_close) - 1) * 100) > .005))
        """, [*schedule, cutoff],
    )
    changed = []
    closed = next_closed = 0
    for raw in pending:
        row = decode_row(raw)
        price, pct = safe_float(row.pop("official_price")), safe_float(row.pop("official_pct"))
        official = price
        t1 = safe_float(row.pop("next_price"))
        previous = safe_float(row.pop("next_prev_close"))
        # A morning outage must never turn the last morning print into an official close.
        if price <= 0 and row["last_seen_at"] >= "15:00":
            price, pct = row["latest_price"], row["latest_pct_chg"]
        amended = False
        if price > 0 and (price != row["close_price"] or pct != row["close_pct_chg"]):
            row.update(close_price=price, close_pct_chg=pct)
            # Daily quotes have no observation minute. Do not invent an intraday timestamp.
            update_extremes(row, price, "")
            closed += 1
            amended = True
        first = safe_float(row["first_price"])
        if min(official, first, t1, previous) > 0:
            change = round(((official / first) * (t1 / previous) - 1) * 100, 2)
            stored = row["t1_after_trigger_pct"]
            if isfinite(change) and (row["t1_close_price"] != t1 or stored is None or abs(stored - change) > .010000001):
                row.update(t1_close_price=t1, t1_after_trigger_pct=change)
                next_closed += 1
                amended = True
        if amended:
            row["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
            changed.append(row)
    upsert_timeline_rows_db(db, changed)
    if any(r["trade_date"] == today for r in changed):
        save_timeline_rows_redis(settings or get_settings(), today, live_timeline_rows(load_timeline_rows_db(db, today)))
    return {"skipped": False, "closed": closed, "t1_closed": next_closed}
