"""Read-only, point-in-time projections shared by the timeline and strategy arena."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime

from duckdb import CatalogException
from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.market import sessions
from app.domains.sector.membership import membership_timeline, resolve_sector_def
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy.intraday_timeline import (
    CONFIRM_STREAK,
    FIRST_BOARD_SEALED_CONFIRM,
    after_pct,
    auction_locked,
    is_limit_up,
    live_pct,
    refresh_price,
)
from app.domains.strategy.intraday_timeline_schemas import IntradayTrace, TimelineFilter, TimelineSort
from app.domains.strategy.intraday_timeline_store import (
    Row,
    live_timeline_rows,
    load_timeline_rows_db,
    load_timeline_state,
)
from app.engines.strategy_arena import AUCTION_STRATEGY_IDS, STRATEGY_BY_ID
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_div, safe_float, safe_mean

_EMPTY = "该交易日早于盘中时间轴启用时间或当日无盘中捕获记录，仅保留收盘选股快照"
_SEGMENTS = {
    "AUCTION_0925": "09:25 竞价定格",
    "MORNING_EARLY": "09:30–10:30 早盘主攻",
    "MORNING_LATE": "10:30–11:30 午盘前",
    "AFTERNOON_MAIN": "13:00–14:30 午后异动",
    "TAIL_CLOSE": "14:30–15:00 尾盘博弈",
}
_PRIORITY = {"LIMIT_UP": 2, "ACTIVE": 1, "FADED": 0}


def _segment(at: str) -> str:
    if at < "09:30":
        return "AUCTION_0925"
    if at < "10:30":
        return "MORNING_EARLY"
    if at <= "11:35":
        return "MORNING_LATE"
    if at < "14:30":
        return "AFTERNOON_MAIN"
    return "TAIL_CLOSE"


def _default_trade_date(db: DuckDBClient, now: datetime) -> str:
    today = now.date()
    if now.strftime("%H:%M") >= "09:20" and sessions.session_day(today):
        return today.isoformat()
    latest = db.fetch_scalar(
        "SELECT max(trade_date) FROM screener_daily_snapshot WHERE trade_date <= ? AND close > 0 AND isfinite(close)",
        [today],
    )
    if not latest:
        try:
            latest = db.fetch_scalar(
                "SELECT max(trade_date) FROM strategy_intraday_signals WHERE trade_date <= ?", [today],
            )
        except CatalogException:
            # Published snapshots from before the rollout lack the timeline table.
            if not db.read_only:
                raise
    return str(latest or sessions.closed_through(now).isoformat())


def _live_rows(rows: list[Row], cfg: Settings, td: str, cutoff: datetime) -> list[Row]:
    if not rows:
        return []
    at = cutoff.strftime("%H:%M")
    # Only peek. A cache miss must not create a single-flight lock, fetch upstream or publish a tick.
    bars = live._fetch_live_daily_cached(cfg, td, force_refresh=False, cache_only=True, cutoff_cn=cutoff)
    pool = live._fetch_live_limit_pool_cached(cfg, td, force_refresh=False, cache_only=True, cutoff_cn=cutoff)
    limits = pool.get("limits", {}) if pool and pool.get("trade_date", td) == td else {}
    for r in rows:
        bar = bars.get(r["symbol"]) or {}
        price = safe_float(bar.get("close"))
        if price > 0 and bar.get("trade_date", td) == td and at >= r["last_seen_at"]:
            refresh_price(r, price, live_pct(bar, price), at)
        lp = limits.get(r["symbol"])
        if is_limit_up(lp):
            r.update(status="LIMIT_UP", exited_at="")
        elif lp and r["status"] == "LIMIT_UP":
            active = auction_locked(r["strategy_id"], at) or r["last_seen_at"] == r["last_active_at"]
            r["status"] = "ACTIVE" if active else "FADED"
    return rows


def _aggregate(group: list[Row], *, historical: bool) -> Row:
    group.sort(key=lambda r: (r["first_seen_at"], r["strategy_id"]))
    row = dict(group[0])
    row["strategy_trail"] = [
        {
            "strategy_id": r["strategy_id"],
            "short_name": STRATEGY_BY_ID.get(r["strategy_id"], {}).get("short_name", r["strategy_id"]),
            "first_seen_at": r["first_seen_at"], "first_price": r["first_price"],
            "first_pct_chg": r["first_pct_chg"], "status": r["status"], "score": r["first_score"],
        }
        for r in group
    ]
    if len(group) > 1:
        peak = max(group, key=lambda r: r["peak_price_after"])
        trough = min((r for r in group if r["trough_price_after"] > 0),
                     key=lambda r: r["trough_price_after"], default=row)
        status = max((r["status"] for r in group), key=_PRIORITY.get)
        latest = max(group, key=lambda r: r["last_seen_at"])
        row.update(
            status=status, exited_at=max(r["exited_at"] for r in group) if status == "FADED" else "",
            hit_count=max(r["hit_count"] for r in group), streak_count=max(r["streak_count"] for r in group),
            reentry_count=sum(r["reentry_count"] for r in group), max_score=max(r["max_score"] for r in group),
            peak_price_after=peak["peak_price_after"], peak_at=peak["peak_at"],
            trough_price_after=trough["trough_price_after"], trough_at=trough["trough_at"],
            latest_price=latest["latest_price"], latest_pct_chg=latest["latest_pct_chg"],
            last_seen_at=latest["last_seen_at"], last_active_at=max(r["last_active_at"] for r in group),
            updated_at=max(r["updated_at"] for r in group),
        )
    first = row["first_price"]
    ref = row["close_price"] if historical and safe_float(row["close_price"]) > 0 else row["latest_price"]
    row.update(
        code=row["symbol"].split(".")[0], segment_key=_segment(row["first_seen_at"]),
        after_trigger_pct=after_pct(ref, first), max_gain_after_pct=after_pct(row["peak_price_after"], first),
        max_drawdown_after_pct=after_pct(row["trough_price_after"], first),
        close_after_trigger_pct=after_pct(row["close_price"], first),
    )
    return row


def _in_sector(
    db: DuckDBClient, td: str, rows: list[Row], code: str, level: str,
) -> tuple[list[Row], Row]:
    # Use dated members directly: arena's scoped() also supplements untriggered members.
    definitions = membership_timeline(db, [td], level, named=False)[td]
    _, code, sector = resolve_sector_def({level: definitions}, code, level)
    members = (sector or {}).get("members") or set()
    matched = [r for r in rows if normalize_symbol(r["symbol"]) in members]
    return matched, {
        "sector_code": code, "sector_name": (sector or {}).get("sector_name") or code, "level": level,
        "member_count": len(members), "strategy_matched_count": len(matched), "total_returned": len(matched),
    }


def _flash(row: Row) -> bool:
    if row.get("strategy_id") in AUCTION_STRATEGY_IDS:
        return False
    if any(t.get("strategy_id") in AUCTION_STRATEGY_IDS for t in row.get("strategy_trail") or ()):
        return False
    hits = int(safe_float(row.get("hit_count"), 0))
    if row.get("status") == "LIMIT_UP" and hits >= FIRST_BOARD_SEALED_CONFIRM:
        return False
    return hits < CONFIRM_STREAK


def _summary(rows: list[Row]) -> Row:
    statuses = Counter(r["status"] for r in rows)
    positive = sum(safe_float(r["after_trigger_pct"]) > 0 for r in rows)
    return {
        "total_count": len(rows), "active_count": statuses["ACTIVE"], "limit_up_count": statuses["LIMIT_UP"],
        "faded_count": statuses["FADED"], "flash_count": sum(map(_flash, rows)),
        "positive_after_count": positive, "win_rate_after_pct": round(safe_div(positive, len(rows)) * 100, 2),
        "avg_after_pct": round(safe_mean(r["after_trigger_pct"] for r in rows), 2),
        "avg_peak_pct": round(safe_mean(r["max_gain_after_pct"] for r in rows), 2),
        "limit_up_rate_pct": round(safe_div(statuses["LIMIT_UP"], len(rows)) * 100, 2),
    }


def get_strategy_timeline_payload(
    db: DuckDBClient, strategy_id: str = "opportunities", trade_date: str | None = None, *,
    sector_code: str | None = None, sector_level: str = "CONCEPT", status: TimelineFilter = "ALL",
    hide_flash: bool = False, sort_by: TimelineSort = "latest_first", settings: Settings | None = None,
    cutoff_cn: datetime | None = None, live_only: bool = False,
) -> Row:
    now = cutoff_cn or sessions.now_cn()
    today = now.date().isoformat()
    at = now.strftime("%H:%M")
    td = trade_date or _default_trade_date(db, now)
    try:
        if date.fromisoformat(td).isoformat() != td:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(422, detail="请选择有效交易日") from exc
    current = td == today and at >= "09:20"
    intraday = current and live.is_ashare_intraday_session(now)
    if current:
        # The settled Redis state can lead the published DuckDB snapshot by several minutes.
        cfg = settings or get_settings()
        rows = live_timeline_rows(load_timeline_state(db, cfg, td))
        if intraday:
            rows = [r for r in rows if r["last_seen_at"] <= at and r["updated_at"] <= now.strftime("%Y-%m-%d %H:%M:%S")]
            rows = _live_rows(rows, cfg, td, now)
    else:
        rows = load_timeline_rows_db(db, td)
        if live_only or not trade_date or td == today:
            rows = live_timeline_rows(rows)
    groups: dict[str, dict[str, Row]] = defaultdict(dict)
    for row in rows:
        if strategy_id in ("opportunities", "resonance") or row["strategy_id"] == strategy_id:
            groups[row["symbol"]][row["strategy_id"]] = row
    items = [
        _aggregate(list(group.values()), historical=not intraday or at >= "15:01")
        for group in groups.values() if strategy_id != "resonance" or len(group) >= 2
    ]
    scope = None
    if sector_code and sector_code.strip():
        items, scope = _in_sector(db, td, items, sector_code.strip(), sector_level)
    summary = _summary(items)
    updated_at = max((r["updated_at"] for r in items), default="")
    items = [r for r in items if (status == "ALL" or r["status"] == status) and not (hide_flash and _flash(r))]
    if sort_by == "earliest_first":
        items.sort(key=lambda r: r["first_seen_at"])
    elif sort_by == "latest_first":
        items.sort(key=lambda r: (r["first_seen_at"], safe_float(r["after_trigger_pct"])), reverse=True)
    else:
        field = "after_trigger_pct" if sort_by == "after_pct" else "max_gain_after_pct"
        items.sort(key=lambda r: (r[field] is not None, safe_float(r[field])), reverse=True)
    counts = Counter(r["segment_key"] for r in items)
    if scope:
        scope["total_returned"] = len(items)
    return {
        "trade_date": td, "strategy_id": strategy_id, "has_timeline_data": bool(rows),
        "empty_reason": "" if rows else _EMPTY, "updated_at": updated_at,
        "sector_scope": scope, "summary": summary, "items": items,
        "segments": [{"key": k, "label": label, "count": counts[k]} for k, label in _SEGMENTS.items()],
    }


def arena_timeline(
    db: DuckDBClient, picks: list[Row], td: str, strategy_id: str,
    sector_code: str | None, sector_level: str, settings: Settings | None, cutoff_cn: datetime | None = None,
    *, live_only: bool = False,
) -> Row:
    """Annotate copies. A timeline failure must not affect the independent arena scan."""
    empty = {"has_data": False, "total_triggered": 0, "active_count": 0, "limit_up_count": 0,
             "faded_count": 0, "updated_at": ""}
    fallback = {"items": picks, "intraday_faded_items": [], "intraday_timeline_meta": empty}
    if not td:
        return fallback
    try:
        timeline = get_strategy_timeline_payload(
            db, strategy_id, td, sector_code=sector_code, sector_level=sector_level, settings=settings, cutoff_cn=cutoff_cn,
            live_only=live_only,
        )
        remaining = {r["symbol"]: r for r in timeline["items"]}
        annotated = []
        for pick in picks:
            match = remaining.pop(pick["symbol"], None)
            if match:
                trace = {field: match[field] for field in IntradayTrace.model_fields}
                pick = {**pick, "intraday_trace": trace}
            annotated.append(pick)
        unseen = sorted(remaining.values(), key=lambda r: (r["status"] == "LIMIT_UP", r["first_seen_at"]),
                        reverse=True)
        stats = timeline["summary"]
        return {
            "items": annotated, "intraday_faded_items": unseen[:60],
            "intraday_timeline_meta": {
                "has_data": timeline["has_timeline_data"], "total_triggered": stats["total_count"],
                "active_count": stats["active_count"], "limit_up_count": stats["limit_up_count"],
                "faded_count": stats["faded_count"], "updated_at": timeline["updated_at"],
            },
        }
    except Exception:
        return fallback
