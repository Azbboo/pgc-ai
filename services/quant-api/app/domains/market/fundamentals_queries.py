"""Read-only DuckDB query helpers for stock fundamentals, announcements, and 5-day capital flow."""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market import fundamentals_schemas as fs
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient

_MAX_FLOW_YI = 500.0
_BALANCE_TURNOVER_RATIO = 1.05


def parse_visible_cn_ts(raw: Any) -> datetime | None:
    """Parse DB/ISO visibility timestamps into tz-aware Asia/Shanghai datetime.

    Naive timestamps from DuckDB (`intel_raw_items` / `intel_release_times`) are stored in UTC
    (see `research_sources/base.py:publication_utc`), so naive datetimes and ISO strings with
    time parts are interpreted as UTC before conversion to Asia/Shanghai. Pure dates compare
    on the Shanghai calendar day.
    """
    if raw is None:
        return None
    if isinstance(raw, datetime):
        aware = raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw
        return aware.astimezone(sessions.CN)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day, 0, 0, 0, tzinfo=sessions.CN)
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        if ":" not in txt:
            d = date.fromisoformat(txt[:10])
            return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=sessions.CN)
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
        return aware.astimezone(sessions.CN)
    except ValueError:
        return None


def safe_one(db: DuckDBClient, sql: str, params: list[Any]) -> dict[str, Any] | None:
    try:
        return db.fetchone_dict(sql, params)
    except Exception:
        return None


def query_latest_turnover(db: DuckDBClient, sym: str, cutoff_iso: str) -> tuple[float | None, str | None]:
    """Return (turnover_yi, trade_date) picking the strictly newest date across daily_quotes and snapshot."""
    candidates: list[tuple[str, int, float]] = []
    for priority, (tbl, col) in enumerate((("daily_quotes", "turnover_yi"), ("screener_daily_snapshot", "amount_yi"))):
        row = safe_one(
            db,
            f"SELECT CAST(trade_date AS VARCHAR) AS td, {col} AS amt FROM {tbl} "
            f"WHERE UPPER(symbol)=? AND trade_date<=? AND {col} IS NOT NULL ORDER BY trade_date DESC LIMIT 1",
            [sym, cutoff_iso],
        )
        if not row:
            continue
        td = str(row.get("td") or "")[:10]
        val = observed(row.get("amt"))
        if td and val is not None and val >= 0.0:
            candidates.append((td, -priority, round(val, 4)))
    if not candidates:
        return None, None
    best_td, _, best_val = max(candidates, key=lambda item: (item[0], item[1]))
    return best_val, best_td


def _row_visible_at(row: dict[str, Any], cutoff_ts: datetime) -> bool:
    pub_raw, rel_raw = row.get("published_at"), row.get("released_at")
    pub_ts = parse_visible_cn_ts(pub_raw) if pub_raw is not None else None
    rel_ts = parse_visible_cn_ts(rel_raw) if rel_raw is not None else None
    if pub_ts is None and rel_ts is None:
        return False

    seen_timestamps: list[datetime] = [ts for ts in (pub_ts, rel_ts) if ts is not None]
    for col in ("first_seen", "first_seen_at", "created_at"):
        raw = row.get(col)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        ts = parse_visible_cn_ts(raw)
        if ts is None:
            return False
        seen_timestamps.append(ts)
    if rel_ts is not None:
        fs_raw = row.get("first_seen") if row.get("first_seen") is not None else row.get("first_seen_at")
        fs_ts = parse_visible_cn_ts(fs_raw) if fs_raw is not None else None
        if fs_ts is not None and rel_ts > fs_ts:
            return False
    return max(seen_timestamps) <= cutoff_ts


def query_local_announcements(
    db: DuckDBClient, sym: str, cutoff: date, cutoff_ts: datetime
) -> tuple[list[dict[str, str]], bool]:
    """Return (visible_target_announcements, local_verified) with strict UTC->CN cutoff & Fail-Closed."""
    since_iso, code6, cutoff_iso = (cutoff - timedelta(days=30)).isoformat(), sym.split(".")[0], cutoff.isoformat()
    pat_code = f"%{code6}%"
    rows: list[dict[str, Any]] | None = None
    for sql in (
        "SELECT CAST(i.trade_date AS VARCHAR) AS trade_date, i.published_at, i.created_at, "
        "t.released_at, t.first_seen, i.title, i.summary, i.symbols_json "
        "FROM intel_raw_items i "
        "LEFT JOIN intel_release_times t ON i.item_id=t.item_id AND i.content_hash=t.content_hash "
        "WHERE i.category='ANNOUNCEMENT' AND i.trade_date BETWEEN ? AND ? "
        "AND UPPER(COALESCE(i.symbols_json, '')) LIKE ? "
        "ORDER BY i.trade_date DESC, i.published_at DESC",
        "SELECT CAST(trade_date AS VARCHAR) AS trade_date, published_at, created_at, "
        "NULL AS released_at, NULL AS first_seen, title, summary, symbols_json "
        "FROM intel_raw_items WHERE category='ANNOUNCEMENT' AND trade_date BETWEEN ? AND ? "
        "AND UPPER(COALESCE(symbols_json, '')) LIKE ? "
        "ORDER BY trade_date DESC, published_at DESC",
        "SELECT CAST(trade_date AS VARCHAR) AS trade_date, published_at, NULL AS created_at, "
        "NULL AS released_at, NULL AS first_seen, title, '' AS summary, symbols_json "
        "FROM intel_raw_items WHERE category='ANNOUNCEMENT' AND trade_date BETWEEN ? AND ? "
        "AND UPPER(COALESCE(symbols_json, '')) LIKE ? "
        "ORDER BY trade_date DESC, published_at DESC",
    ):
        try:
            rows = db.fetchall_dicts(sql, [since_iso, cutoff_iso, pat_code])
            break
        except Exception:
            continue
    if rows is None:
        return [], False

    matched: list[dict[str, str]] = []
    has_corrupt_target_row = False
    for row in rows:
        if not _row_visible_at(row, cutoff_ts):
            continue
        raw_syms = str(row.get("symbols_json") or "")
        try:
            syms = json.loads(raw_syms)
        except Exception:
            has_corrupt_target_row = True
            continue
        if not isinstance(syms, list):
            has_corrupt_target_row = True
            continue
        if not any(isinstance(s, str) and s.strip().upper() in (sym, code6) for s in syms):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        summary = str(row.get("summary") or "").strip()
        matched.append({"date": str(row.get("trade_date") or "")[:10], "title": title, "summary": summary})

    # Fail-Closed: only target stock's own visible non-corrupt announcements verify local absence of risk.
    local_verified = bool(matched) and not has_corrupt_target_row
    return matched, local_verified


def _fetch_turnover_map(db: DuckDBClient, sym: str, min_day: str, max_day: str) -> dict[str, float]:
    """Query daily_quotes and screener_daily_snapshot independently so a missing table never blocks the other."""
    dq_map: dict[str, float] = {}
    snap_map: dict[str, float] = {}
    for target, tbl, col in ((dq_map, "daily_quotes", "turnover_yi"), (snap_map, "screener_daily_snapshot", "amount_yi")):
        try:
            qrows = db.fetchall_dicts(
                f"SELECT CAST(trade_date AS VARCHAR) AS td, {col} AS amt FROM {tbl} "
                "WHERE UPPER(symbol)=? AND trade_date BETWEEN ? AND ?",
                [sym, min_day, max_day],
            )
        except Exception:
            continue
        for r in qrows:
            td = str(r.get("td") or "")[:10]
            val = observed(r.get("amt"))
            if td and val is not None and val >= 0.0:
                target[td] = val

    merged: dict[str, float] = {}
    for td in set(dq_map) | set(snap_map):
        dq_v, snap_v = dq_map.get(td), snap_map.get(td)
        if dq_v is not None:
            merged[td] = dq_v
        elif snap_v is not None:
            merged[td] = snap_v
    return merged


def _within_flow_bound(val: float, turnover_bound: float | None) -> bool:
    if not math.isfinite(val) or abs(val) > _MAX_FLOW_YI:
        return False
    if turnover_bound is None or turnover_bound <= 0.0:
        return False
    return abs(val) <= turnover_bound * _BALANCE_TURNOVER_RATIO


def resolve_channel_series(
    rows: list[dict[str, Any]],
    flag: str,
    bal_col: str,
    net_col: str,
    valid_bounds: list[float | None],
) -> tuple[list[float | None], list[float | None], list[bool], float | None]:
    n = len(rows)
    bals: list[float | None] = [None] * n
    raw_nets: list[float | None] = [None] * n
    dirties: list[bool] = [False] * n
    flags_per_row: list[set[str]] = []

    for idx, row in enumerate(rows):
        flags = {tok.strip().lower() for tok in str(row.get("source_flags") or "").split(",") if tok.strip()}
        flags_per_row.append(flags)
        b_obs = observed(row.get(bal_col), positive=True)
        bals[idx] = round(b_obs, 4) if b_obs is not None else None
        raw_v = row.get(net_col)
        if raw_v is not None:
            try:
                fv = float(raw_v)
            except (TypeError, ValueError, OverflowError):
                dirties[idx] = True
                continue
            if not math.isfinite(fv) or abs(fv) > _MAX_FLOW_YI:
                dirties[idx] = True
            else:
                raw_nets[idx] = round(fv, 4)

    if any(v is not None and v != 0.0 for v in raw_nets):
        nets: list[float | None] = [None] * n
        for i, v in enumerate(raw_nets):
            if v is None:
                continue
            if v == 0.0 and bals[i] is None and flag not in flags_per_row[i]:
                continue
            if v != 0.0 and not _within_flow_bound(v, valid_bounds[i]):
                dirties[i] = True
                continue
            nets[i] = v
        valid = [v for v in nets if v is not None]
        return bals, nets, dirties, (round(sum(valid), 4) if valid else None)

    valid_bal_pts = [(i, b) for i, b in enumerate(bals) if b is not None]
    if len(valid_bal_pts) >= 2:
        nets = [None] * n
        for k in range(1, len(valid_bal_pts)):
            cur_idx, cur_b = valid_bal_pts[k]
            _, prev_b = valid_bal_pts[k - 1]
            delta = round(cur_b - prev_b, 4)
            if not _within_flow_bound(delta, valid_bounds[cur_idx]):
                dirties[cur_idx] = True
                continue
            nets[cur_idx] = delta
        valid = [v for v in nets if v is not None]
        return bals, nets, dirties, (round(sum(valid), 4) if valid else None)

    return bals, [None] * n, dirties, None


def query_capital_flow_5d(db: DuckDBClient, sym: str, cutoff_iso: str) -> fs.CapitalFlow5dSummary | None:
    try:
        rows = db.fetchall_dicts(
            "SELECT CAST(trade_date AS VARCHAR) AS trade_date, main_net_yi, super_large_net_yi, large_net_yi, "
            "main_net_pct, northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags "
            "FROM stock_capital_flow_daily WHERE UPPER(symbol)=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 5",
            [sym, cutoff_iso],
        )
    except Exception:
        return None
    if not rows:
        return None

    ordered = list(reversed(rows))
    dates = [str(r.get("trade_date") or "")[:10] for r in ordered]
    turnover_map = _fetch_turnover_map(db, sym, dates[0], dates[-1])
    valid_bounds = [
        turnover_map[td] if (td in turnover_map and turnover_map[td] > 0.0) else None
        for td in dates
    ]

    nb_bals, nb_nets, nb_dirties, nb_5d = resolve_channel_series(
        ordered, "nb", "northbound_hold_yi", "northbound_net_yi", valid_bounds
    )
    mg_bals, mg_nets, mg_dirties, mg_5d = resolve_channel_series(
        ordered, "margin", "margin_balance_yi", "margin_net_buy_yi", valid_bounds
    )

    days: list[fs.CapitalFlowDayPoint] = []
    sanitized_days = 0
    for idx, row in enumerate(ordered):
        flags = {tok.strip().lower() for tok in str(row.get("source_flags") or "").split(",") if tok.strip()}
        valid_bound = valid_bounds[idx]
        raw_main = row.get("main_net_yi")
        has_main = "l2" in flags or "kp" in flags or (raw_main is not None and (not flags or raw_main != 0.0))
        sanitized, cleaned = False, {}
        for col in ("main_net_yi", "super_large_net_yi", "large_net_yi"):
            raw_v = row.get(col)
            if has_main and raw_v is not None:
                v = sanitize_main_net_yi(raw_v, valid_bound) if valid_bound is not None else None
                sanitized = sanitized or (v is None)
                cleaned[col] = round(v, 4) if v is not None else None
            else:
                cleaned[col] = None
        raw_pct = observed(row.get("main_net_pct"))
        clean_pct = round(raw_pct, 3) if (cleaned["main_net_yi"] is not None and raw_pct is not None) else None
        sanitized = sanitized or nb_dirties[idx] or mg_dirties[idx]
        sanitized_days += int(sanitized)
        days.append(fs.CapitalFlowDayPoint(
            trade_date=dates[idx],
            main_net_yi=cleaned["main_net_yi"],
            super_large_net_yi=cleaned["super_large_net_yi"],
            large_net_yi=cleaned["large_net_yi"],
            main_net_pct=clean_pct,
            northbound_hold_yi=nb_bals[idx],
            northbound_net_yi=nb_nets[idx],
            margin_balance_yi=mg_bals[idx],
            margin_net_buy_yi=mg_nets[idx],
            sanitized=sanitized,
        ))
    v_main = [d.main_net_yi for d in days if d.main_net_yi is not None]
    return fs.CapitalFlow5dSummary(
        days=days,
        main_net_5d_yi=round(sum(v_main), 4) if v_main else None,
        margin_net_5d_yi=mg_5d,
        northbound_chg_5d=nb_5d,
        sanitized_days=sanitized_days,
        trade_date_latest=days[-1].trade_date if days else None,
    )
