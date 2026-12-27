"""Read-only DuckDB query helpers for stock fundamentals, announcements, and 5-day capital flow."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from typing import Any

from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market import fundamentals_schemas as fs
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient

_MAX_FLOW_YI = 500.0


def parse_cn_timestamp(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.astimezone(sessions.CN).replace(tzinfo=None) if raw.tzinfo else raw
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt.astimezone(sessions.CN).replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        return None


def safe_one(db: DuckDBClient, sql: str, params: list[Any]) -> dict[str, Any] | None:
    try:
        return db.fetchone_dict(sql, params)
    except Exception:
        return None


def query_latest_turnover_yi(db: DuckDBClient, sym: str, cutoff_iso: str) -> float | None:
    for tbl, col in (("daily_quotes", "turnover_yi"), ("screener_daily_snapshot", "amount_yi")):
        row = safe_one(
            db,
            f"SELECT {col} AS amt, close FROM {tbl} "
            "WHERE UPPER(symbol)=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 1",
            [sym, cutoff_iso],
        )
        if not row:
            continue
        val = observed(row.get("amt"))
        if val is not None and val >= 0.0:
            return round(val, 4)
    return None


def query_local_announcements(
    db: DuckDBClient, sym: str, cutoff: date, cutoff_ts: datetime
) -> tuple[list[dict[str, str]], bool]:
    since_iso, code6, cutoff_iso = (cutoff - timedelta(days=30)).isoformat(), sym.split(".")[0], cutoff.isoformat()
    pat_sym, pat_code = f'%"{sym}"%', f'%"{code6}"%'
    rows: list[dict[str, Any]] | None = None
    for sql in (
        "SELECT CAST(i.trade_date AS VARCHAR) AS trade_date, i.published_at, t.released_at, i.title, i.symbols_json "
        "FROM intel_raw_items i "
        "LEFT JOIN intel_release_times t ON i.item_id=t.item_id AND i.content_hash=t.content_hash "
        "WHERE i.category='ANNOUNCEMENT' AND i.trade_date BETWEEN ? AND ? "
        "AND (UPPER(i.symbols_json) LIKE ? OR UPPER(i.symbols_json) LIKE ?) "
        "ORDER BY i.trade_date DESC, i.published_at DESC",
        "SELECT CAST(trade_date AS VARCHAR) AS trade_date, published_at, NULL AS released_at, title, symbols_json "
        "FROM intel_raw_items WHERE category='ANNOUNCEMENT' AND trade_date BETWEEN ? AND ? "
        "AND (UPPER(symbols_json) LIKE ? OR UPPER(symbols_json) LIKE ?) "
        "ORDER BY trade_date DESC, published_at DESC",
    ):
        try:
            rows = db.fetchall_dicts(sql, [since_iso, cutoff_iso, pat_sym, pat_code])
            break
        except Exception:
            continue
    if rows is None:
        return [], False

    matched: list[dict[str, str]] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        pub_ts, rel_ts = parse_cn_timestamp(row.get("published_at")), parse_cn_timestamp(row.get("released_at"))
        vis_ts = max(t for t in (pub_ts, rel_ts) if t is not None) if (pub_ts or rel_ts) else None
        if vis_ts is None or vis_ts > cutoff_ts:
            continue
        try:
            syms = json.loads(str(row.get("symbols_json") or "[]"))
        except Exception:
            syms = []
        if not isinstance(syms, list):
            continue
        if any(isinstance(s, str) and s.strip().upper() in (sym, code6) for s in syms):
            matched.append({"date": str(row.get("trade_date") or "")[:10], "title": title[:140]})

    has_cov = bool(matched)
    if not has_cov:
        try:
            cov_rows = db.fetchall_dicts(
                "SELECT published_at FROM intel_raw_items WHERE category='ANNOUNCEMENT' "
                "AND trade_date BETWEEN ? AND ? AND symbols_json LIKE '[%\"%]' "
                "AND published_at IS NOT NULL ORDER BY trade_date DESC LIMIT 20",
                [since_iso, cutoff_iso],
            )
            has_cov = any(
                (ts := parse_cn_timestamp(r.get("published_at"))) is not None and ts <= cutoff_ts
                for r in cov_rows
            )
        except Exception:
            has_cov = False
    return matched, has_cov


def resolve_channel_series(
    rows: list[dict[str, Any]], flag: str, bal_col: str, net_col: str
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
        nets = [
            v if (v is not None and (v != 0.0 or bals[i] is not None or flag in flags_per_row[i])) else None
            for i, v in enumerate(raw_nets)
        ]
        valid = [v for v in nets if v is not None]
        return bals, nets, dirties, (round(sum(valid), 4) if valid else None)

    valid_bal_pts = [(i, b) for i, b in enumerate(bals) if b is not None]
    if len(valid_bal_pts) >= 2:
        nets = [None] * n
        for k in range(1, len(valid_bal_pts)):
            cur_idx, cur_b = valid_bal_pts[k]
            _, prev_b = valid_bal_pts[k - 1]
            nets[cur_idx] = round(cur_b - prev_b, 4)
        return bals, nets, dirties, round(valid_bal_pts[-1][1] - valid_bal_pts[0][1], 4)

    return bals, [None] * n, dirties, None


def query_capital_flow_5d(db: DuckDBClient, sym: str, cutoff_iso: str) -> fs.CapitalFlow5dSummary | None:
    rows: list[dict[str, Any]] | None = None
    for sql in (
        "SELECT CAST(f.trade_date AS VARCHAR) AS trade_date, f.main_net_yi, f.super_large_net_yi, f.large_net_yi, "
        "f.main_net_pct, f.northbound_hold_yi, f.northbound_net_yi, f.margin_balance_yi, f.margin_net_buy_yi, "
        "f.source_flags, q.turnover_yi AS dq_amt, s.amount_yi AS snap_amt FROM stock_capital_flow_daily f "
        "LEFT JOIN daily_quotes q ON UPPER(q.symbol)=UPPER(f.symbol) AND q.trade_date=f.trade_date "
        "LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol)=UPPER(f.symbol) AND s.trade_date=f.trade_date "
        "WHERE UPPER(f.symbol)=? AND f.trade_date<=? ORDER BY f.trade_date DESC LIMIT 5",
        "SELECT CAST(f.trade_date AS VARCHAR) AS trade_date, f.main_net_yi, f.super_large_net_yi, f.large_net_yi, "
        "f.main_net_pct, f.northbound_hold_yi, f.northbound_net_yi, f.margin_balance_yi, f.margin_net_buy_yi, "
        "f.source_flags, NULL AS dq_amt, s.amount_yi AS snap_amt FROM stock_capital_flow_daily f "
        "LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol)=UPPER(f.symbol) AND s.trade_date=f.trade_date "
        "WHERE UPPER(f.symbol)=? AND f.trade_date<=? ORDER BY f.trade_date DESC LIMIT 5",
        "SELECT CAST(trade_date AS VARCHAR) AS trade_date, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct, "
        "northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags, "
        "NULL AS dq_amt, NULL AS snap_amt FROM stock_capital_flow_daily "
        "WHERE UPPER(symbol)=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 5",
    ):
        try:
            rows = db.fetchall_dicts(sql, [sym, cutoff_iso])
            break
        except Exception:
            continue
    if not rows:
        return None

    ordered = list(reversed(rows))
    nb_bals, nb_nets, nb_dirties, nb_5d = resolve_channel_series(ordered, "nb", "northbound_hold_yi", "northbound_net_yi")
    mg_bals, mg_nets, mg_dirties, mg_5d = resolve_channel_series(ordered, "margin", "margin_balance_yi", "margin_net_buy_yi")

    days: list[fs.CapitalFlowDayPoint] = []
    sanitized_days = 0
    for idx, row in enumerate(ordered):
        flags = {tok.strip().lower() for tok in str(row.get("source_flags") or "").split(",") if tok.strip()}
        dq_v, snap_v = observed(row.get("dq_amt")), observed(row.get("snap_amt"))
        bound = dq_v if dq_v is not None else snap_v
        valid_bound = bound if (bound is not None and bound > 0.0) else None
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
            trade_date=str(row.get("trade_date") or "")[:10],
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
