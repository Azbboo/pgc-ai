"""Read-only query helpers for stock fundamentals, announcements, and 5-day capital flow."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import duckdb
from sqlalchemy.exc import ProgrammingError

from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market import fundamentals_schemas as fs
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient

_MAX_FLOW_YI = 500.0
_BALANCE_TURNOVER_RATIO = 1.05
_VISIBILITY_COLUMNS = ("published_at", "released_at", "first_seen", "first_seen_at", "created_at")
_STORE_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:[.,][0-9]+)?)?"
    r"(?:Z|[+-][0-9]{2}(?::?[0-5][0-9])?)?"
)


def parse_visible_cn_ts(raw: Any) -> datetime | None:
    """Naive store timestamps are UTC. The caller rejects every unparseable nonempty value."""
    try:
        if isinstance(raw, datetime):
            dt = raw
        elif isinstance(raw, date):
            return datetime(raw.year, raw.month, raw.day, tzinfo=sessions.CN)
        else:
            txt = str(raw).strip()
            if ":" not in txt:
                day = date.fromisoformat(txt)
                return datetime(day.year, day.month, day.day, tzinfo=sessions.CN)
            # fromisoformat alone accepts arbitrary separators and normalizes e.g. +01:99.
            if not _STORE_TIMESTAMP.fullmatch(txt):
                return None
            dt = datetime.fromisoformat(txt)
        aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
        return aware.astimezone(sessions.CN)
    except (ValueError, TypeError, OverflowError):
        return None


def safe_one(db: DuckDBClient, sql: str, params: list[Any]) -> dict[str, Any] | None:
    try:
        return db.fetchone_dict(sql, params)
    except Exception:
        return None


def _table_columns(
    db: DuckDBClient, table: Literal["intel_raw_items", "intel_release_times"]
) -> set[str] | None:
    """Return None only for a confirmed missing relation. Other failures propagate to the caller."""
    # The facade exposes row dictionaries, not cursor.description. A false outer join yields
    # one all-NULL row even on empty tables, and routes by the same table name as the data read.
    try:
        row = db.fetchone_dict(f"SELECT t.* FROM (SELECT 1) AS seed LEFT JOIN {table} AS t ON FALSE")
    except duckdb.CatalogException as exc:
        if str(exc).startswith(f"Catalog Error: Table with name {table} does not exist!"):
            return None
        raise
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) == "42P01":  # PostgreSQL undefined_table
            return None
        raise
    if not row:
        raise ValueError("Missing column metadata")
    return {name.lower() for name in row}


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
    published = False
    releases: list[datetime] = []
    sightings: list[datetime] = []
    for alias in ("i", "t"):
        for column in _VISIBILITY_COLUMNS:
            raw = row.get(f"{alias}_{column}")
            if raw is None or raw == "":
                continue
            ts = parse_visible_cn_ts(raw)
            if ts is None or ts > cutoff_ts:
                return False
            if column == "published_at":
                published = True
            elif column == "released_at":
                releases.append(ts)
            elif column in ("first_seen", "first_seen_at"):
                sightings.append(ts)
    if releases and sightings and max(releases) > max(sightings):
        return False
    return published or bool(releases)


def _clock_fields(alias: str, columns: set[str]) -> list[str]:
    return [
        f"CAST({alias}.{column} AS VARCHAR) AS {alias}_{column}"
        for column in _VISIBILITY_COLUMNS
        if column in columns
    ]


def query_local_announcements(
    db: DuckDBClient, sym: str, cutoff: date, cutoff_ts: datetime
) -> tuple[list[dict[str, str]], bool]:
    """Return visible announcements and whether local evidence verifies this symbol."""
    try:
        raw_cols = _table_columns(db, "intel_raw_items")
        if not raw_cols or not {"trade_date", "title", "symbols_json", "category"}.issubset(raw_cols):
            return [], False
        rel_cols = _table_columns(db, "intel_release_times")
    except Exception:
        return [], False

    select_parts = [
        "CAST(i.trade_date AS VARCHAR) AS trade_date",
        "i.title AS title",
        "i.summary AS summary" if "summary" in raw_cols else "'' AS summary",
        "i.symbols_json AS symbols_json",
        *_clock_fields("i", raw_cols),
    ]
    from_clause = "FROM intel_raw_items i"
    if rel_cols is not None:
        if not {"item_id", "content_hash"}.issubset(raw_cols & rel_cols):
            return [], False
        select_parts.extend(_clock_fields("t", rel_cols))
        from_clause += " LEFT JOIN intel_release_times t ON i.item_id=t.item_id AND i.content_hash=t.content_hash"

    order_pub = ", i.published_at DESC" if "published_at" in raw_cols else ""
    sql = (
        f"SELECT {', '.join(select_parts)} {from_clause} "
        "WHERE i.category='ANNOUNCEMENT' AND i.trade_date BETWEEN ? AND ? "
        "AND UPPER(COALESCE(i.symbols_json, '')) LIKE ? "
        f"ORDER BY i.trade_date DESC{order_pub}"
    )
    since_iso, code6, cutoff_iso = (cutoff - timedelta(days=30)).isoformat(), sym.split(".")[0], cutoff.isoformat()
    try:
        rows = db.fetchall_dicts(sql, [since_iso, cutoff_iso, f"%{code6}%"])
    except Exception:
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
    """Strip physically invalid net values FIRST, then select explicit-net vs balance-delta channel."""
    n = len(rows)
    bals: list[float | None] = [None] * n
    clean_nonzero_nets: list[float | None] = [None] * n
    zero_net_rows: list[bool] = [False] * n
    dirties: list[bool] = [False] * n
    flags_per_row: list[set[str]] = []

    for idx, row in enumerate(rows):
        flags = {tok.strip().lower() for tok in str(row.get("source_flags") or "").split(",") if tok.strip()}
        flags_per_row.append(flags)
        b_obs = observed(row.get(bal_col), positive=True)
        bals[idx] = round(b_obs, 4) if b_obs is not None else None
        raw_v = row.get(net_col)
        if raw_v is None:
            continue
        try:
            fv = float(raw_v)
        except (TypeError, ValueError, OverflowError):
            dirties[idx] = True
            continue
        if not math.isfinite(fv) or abs(fv) > _MAX_FLOW_YI:
            dirties[idx] = True
            continue
        if fv == 0.0:
            zero_net_rows[idx] = True
        elif _within_flow_bound(fv, valid_bounds[idx]):
            clean_nonzero_nets[idx] = round(fv, 4)
        else:
            dirties[idx] = True

    if any(v is not None for v in clean_nonzero_nets):
        nets: list[float | None] = [None] * n
        for i in range(n):
            if clean_nonzero_nets[i] is not None:
                nets[i] = clean_nonzero_nets[i]
            elif (
                zero_net_rows[i]
                and not dirties[i]
                and valid_bounds[i] is not None
                and (bals[i] is not None or flag in flags_per_row[i])
            ):
                nets[i] = 0.0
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
