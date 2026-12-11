"""Call-Auction Theme Member Resolver, 47d Sector Backfill, Seal Frame Parser & Tick Pattern Analyzer."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from app.domains.market.directory_service import normalize_symbol
from app.engines.call_auction import compute_sector_strength_v3
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change


def load_prev_context_map(db: DuckDBClient, td: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """Load strictly prior-day (`< td`) OHLC, 5/10/20d returns, limit-up streaks & 20d counts."""
    prev_td_raw = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot WHERE trade_date < ?", [td])
    prev_td = str(prev_td_raw)[:10] if prev_td_raw else ""
    if not prev_td:
        return "", {}

    bars = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, name, close, prev_close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
        [prev_td],
    )
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, COALESCE(industry, 'A股') AS industry FROM stock_directory")
    ind_map = {str(r["symbol"]): str(r["industry"]) for r in dir_rows}

    lim_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, limit_type, is_break, limit_times, first_time, open_times FROM limit_pool_history WHERE trade_date = ?",
        [prev_td],
    )
    lim_map = {str(r["symbol"]): r for r in lim_rows}
    sec_zt_cnt: dict[str, int] = {}
    for sym, lr in lim_map.items():
        if lr.get("limit_type") == "u" and not lr.get("is_break"):
            ind = ind_map.get(sym, "A股")
            sec_zt_cnt[ind] = sec_zt_cnt.get(ind, 0) + 1

    win21_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM screener_daily_snapshot WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 21",
        [prev_td],
    )
    win21_dates = [str(r["td"])[:10] for r in win21_rows if r.get("td")]
    min_21d_td = win21_dates[-1] if win21_dates else prev_td
    min_20d_td = win21_dates[min(19, len(win21_dates) - 1)] if win21_dates else prev_td

    hist_bars = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, close
        FROM screener_daily_snapshot
        WHERE trade_date >= ? AND trade_date <= ?
        ORDER BY trade_date DESC
        """,
        [min_21d_td, prev_td],
    )
    by_sym_closes: dict[str, list[float]] = {}
    for hr in hist_bars:
        by_sym_closes.setdefault(str(hr["symbol"]), []).append(safe_float(hr.get("close"), 0.0))

    zt20_rows = db.fetchall_dicts(
        """
        SELECT UPPER(symbol) AS symbol, COUNT(*) AS zt_cnt, MAX(limit_times) AS max_b
        FROM limit_pool_history
        WHERE trade_date >= ? AND trade_date <= ? AND limit_type = 'u' AND is_break = FALSE
        GROUP BY UPPER(symbol)
        """,
        [min_20d_td, prev_td],
    )
    zt20_map = {str(r["symbol"]): r for r in zt20_rows}

    out: dict[str, dict[str, Any]] = {}
    for b in bars:
        sym = str(b["symbol"]).upper()
        lr = lim_map.get(sym, {})
        ind = ind_map.get(sym, "A股")
        closes_desc = by_sym_closes.get(sym, [])
        c_now = safe_float(b.get("close"), 0.0)
        ret_5d = safe_pct_change(c_now, closes_desc[5]) if len(closes_desc) > 5 and closes_desc[5] > 0 else 0.0
        ret_10d = safe_pct_change(c_now, closes_desc[10]) if len(closes_desc) > 10 and closes_desc[10] > 0 else 0.0
        ret_20d = safe_pct_change(c_now, closes_desc[20]) if len(closes_desc) > 20 and closes_desc[20] > 0 else 0.0
        ma5 = sum(closes_desc[:5]) / len(closes_desc[:5]) if closes_desc[:5] else c_now
        zt20 = zt20_map.get(sym, {})
        is_u = lr.get("limit_type") == "u"
        prev_broken = bool(is_u and lr.get("is_break"))
        prev_boards = int(lr.get("limit_times") or 0) if (is_u and not prev_broken) else 0
        out[sym] = {
            "name": str(b.get("name") or sym),
            "industry": ind,
            "prev_amount_yi": safe_float(b.get("amount_yi"), 0.0),
            "prev_boards": prev_boards,
            "prev_is_broken": prev_broken,
            "prev_first_time": str(lr.get("first_time") or ""),
            "prev_open_times": int(lr.get("open_times") or 0),
            "prev_two_day_zt_reclaim": bool(c_now >= ma5 and safe_float(b.get("pct_chg"), 0.0) > 1.5 and int(zt20.get("zt_cnt") or 0) >= 1),
            "prev_sector_zt": sec_zt_cnt.get(ind, 0),
            "ret_5d": round(ret_5d, 2),
            "ret_10d": round(ret_10d, 2),
            "ret_20d": round(ret_20d, 2),
            "zt_count_20d": int(zt20.get("zt_cnt") or 0),
            "max_board_20d": int(zt20.get("max_b") or prev_boards),
        }
    return prev_td, out


def parse_fd_seal_amounts(fr: dict[str, Any]) -> tuple[float, float]:
    """Extract `(ztwme_0920, ztwme_0925)` from MeoZ `daily_auc_fd` or `auc_kp` rows."""
    s20 = safe_float(
        fr.get("fa_0920f")
        or fr.get("fa_0920")
        or fr.get("ztwme20")
        or fr.get("ztwme_0920")
        or fr.get("fa_0919")
        or 0.0,
        0.0,
    )
    s25 = safe_float(
        fr.get("fa_0925l")
        or fr.get("fa_0925")
        or fr.get("ztwme")
        or fr.get("ztwme_0925")
        or fr.get("fd_amount")
        or 0.0,
        0.0,
    )
    return s20, s25


def extract_fd_minute_timeline(fr: dict[str, Any]) -> list[dict[str, Any]]:
    """Build 09:15~09:25 minute seal-amount frames from a `daily_auc_fd` row."""
    slots = [
        ("09:15", "fa_0915"),
        ("09:16", "fa_0916"),
        ("09:17", "fa_0917"),
        ("09:18", "fa_0918"),
        ("09:19", "fa_0919"),
        ("09:20", "fa_0920"),
        ("09:21", "fa_0921"),
        ("09:22", "fa_0922"),
        ("09:23", "fa_0923"),
        ("09:24", "fa_0924"),
        ("09:25", "fa_0925"),
    ]
    out: list[dict[str, Any]] = []
    for label, col in slots:
        raw = fr.get(col)
        if col == "fa_0920" and raw is None:
            raw = fr.get("fa_0920f")
        if col == "fa_0925" and raw is None:
            raw = fr.get("fa_0925l")
        amt = safe_float(raw, 0.0)
        if amt > 0:
            out.append({"time": label, "seal_wan": round(amt / 1e4, 1)})
    return out


def analyze_auction_tick_pattern(ticks: list[dict[str, Any]]) -> tuple[str, str]:
    """Classify 09:15-09:25 call-auction tick trajectory into `(label, tone)` in pure Chinese."""
    if not ticks:
        return "暂无逐笔分时", "neutral"
    pre = [t for t in ticks if str(t.get("time") or "") < "09:20:00"]
    post = [t for t in ticks if str(t.get("time") or "") >= "09:20:00"]
    last = ticks[-1]
    last_pct = safe_float(last.get("auc_pct_chg"), 0.0)
    last_side = str(last.get("um_side") or "")

    if pre and post:
        max_pre_pct = max(safe_float(t.get("auc_pct_chg"), 0.0) for t in pre)
        p20_pct = safe_float(post[0].get("auc_pct_chg"), 0.0)
        if max_pre_pct >= 5.0 and (max_pre_pct - p20_pct) >= 2.5:
            return "09:20撤单回落·警惕诱多", "down"
        if (last_pct - p20_pct) >= 1.5 and last_side != "s":
            return "09:20后放量抢筹走强", "up"
        if (p20_pct - last_pct) >= 2.0:
            return "09:20后竞价回落承压", "down"

    if last_pct >= 9.5 and last_side == "b":
        return "涨停封单稳固承接", "up"
    if last_pct <= -4.0 and last_side == "s":
        return "竞价砸盘抛压偏重", "down"
    return "全段竞价平稳承接", "gold"


def _build_code_to_symbol_map(db: DuckDBClient) -> dict[str, str]:
    rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol FROM stock_directory")
    return {str(r["symbol"]).split(".")[0]: str(r["symbol"]) for r in rows if r.get("symbol")}


def _build_theme_name_map(db: DuckDBClient) -> dict[str, str]:
    rows = db.fetchall_dicts(
        """
        SELECT theme_code, theme_name
        FROM theme_daily_flow
        WHERE theme_name IS NOT NULL AND theme_name != ''
        ORDER BY trade_date DESC
        """
    )
    out: dict[str, str] = {}
    for r in rows:
        tc = str(r.get("theme_code") or "").strip()
        if tc and tc not in out:
            out[tc] = str(r["theme_name"]).strip()
    return out


def load_theme_members_for_date(
    db: DuckDBClient,
    td: str,
    *,
    code_to_sym: dict[str, str] | None = None,
    theme_name_map: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Resolve concept theme -> constituent stock rows for `td` with zero future lookahead.

    Resolution priority:
    1. `theme_kpl_members` on `td` (or latest date `<= td`).
    2. `theme_members_cache` (latest date `<= td`, fallback earliest cached date if all `> td`)
       joined with `theme_daily_flow` Chinese names.
    3. `stock_directory.industry` fallback (for minimal offline seed databases).
    """
    kpl_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_kpl_members WHERE trade_date <= ?", [td])
    if kpl_td:
        rows = db.fetchall_dicts(
            "SELECT theme_code, theme_name, UPPER(symbol) AS symbol FROM theme_kpl_members WHERE trade_date = ?",
            [str(kpl_td)[:10]],
        )
        if rows:
            return [
                {
                    "theme_code": str(r["theme_code"]),
                    "theme_name": str(r["theme_name"]),
                    "symbol": str(r["symbol"]).upper(),
                }
                for r in rows
                if r.get("theme_code") and r.get("symbol")
            ]

    cache_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache WHERE trade_date <= ?", [td])
    if not cache_td:
        cache_td = db.fetch_scalar("SELECT MIN(trade_date) FROM theme_members_cache")
    if cache_td:
        c_map = code_to_sym if code_to_sym is not None else _build_code_to_symbol_map(db)
        n_map = theme_name_map if theme_name_map is not None else _build_theme_name_map(db)
        tmc_rows = db.fetchall_dicts(
            "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
            [str(cache_td)[:10]],
        )
        members: list[dict[str, str]] = []
        for tr in tmc_rows:
            tcode = str(tr.get("theme_symbol") or "").strip()
            tname = n_map.get(tcode, "")
            if not tcode or not tname:
                continue
            try:
                raw_syms = json.loads(str(tr.get("symbols_json") or "[]"))
            except Exception:
                raw_syms = []
            for rs in raw_syms:
                code6 = str(rs or "").strip().upper().split(".")[0]
                sym = c_map.get(code6) or normalize_symbol(str(rs or ""))
                if sym:
                    members.append({"theme_code": tcode, "theme_name": tname, "symbol": sym})
        if members:
            return members

    # Offline seed fallback: group by stock_directory industry
    ind_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, industry FROM stock_directory WHERE industry IS NOT NULL AND industry != '' AND industry != 'A股'"
    )
    return [
        {
            "theme_code": f"IND_{str(r['industry']).strip()}",
            "theme_name": str(r["industry"]).strip(),
            "symbol": str(r["symbol"]).upper(),
        }
        for r in ind_rows
    ]


def backfill_theme_auction_daily(db: DuckDBClient, *, max_days: int = 60) -> dict[str, Any]:
    """Compute and persist `theme_auction_daily` offline across recent `daily_auction` dates."""
    if getattr(db, "read_only", False):
        return {"backfilled_days": 0, "reason": "read_only"}

    date_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM daily_auction
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [max(1, min(120, int(max_days)))],
    )
    all_dates = [str(r["td"])[:10] for r in date_rows if r.get("td")]
    if not all_dates:
        return {"backfilled_days": 0, "total_dates": 0}

    existing_rows = db.fetchall_dicts("SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM theme_auction_daily")
    existing_set = {str(r["td"])[:10] for r in existing_rows if r.get("td")}
    missing = [d for d in all_dates if d not in existing_set]
    if not missing:
        return {"backfilled_days": 0, "total_dates": len(all_dates)}

    code_map = _build_code_to_symbol_map(db)
    name_map = _build_theme_name_map(db)
    cached_members: list[dict[str, str]] | None = None
    backfilled = 0
    total_rows = 0

    for td in missing:
        auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])
        if not auc_rows:
            continue
        members = load_theme_members_for_date(db, td, code_to_sym=code_map, theme_name_map=name_map)
        if not members:
            if cached_members is None:
                cached_members = []
            continue
        sec_res = compute_sector_strength_v3(auc_rows, members, is_live_today=False)
        themes = sec_res.get("themes") or []
        if not themes:
            continue
        d_obj = date.fromisoformat(td)
        db.executemany(
            """
            INSERT OR REPLACE INTO theme_auction_daily
            (trade_date, theme_code, theme_name, stock_count, strong_cnt, strong_ratio,
             auc_net, auc_buy, auc_sell, bs_ratio, out_ratio, avg_vr, avg_chg,
             sector_score, is_emerging_small, is_fake_strong)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    d_obj,
                    t["theme_code"],
                    str(t["theme_name"])[:120],
                    int(t["stock_count"]),
                    int(t["strong_cnt"]),
                    safe_float(t["strong_ratio"]),
                    safe_float(t["auc_net"]),
                    safe_float(t["auc_buy"]),
                    safe_float(t["auc_sell"]),
                    safe_float(t["bs_ratio"]),
                    safe_float(t["out_ratio"]),
                    safe_float(t["avg_vr"]),
                    safe_float(t["avg_chg"]),
                    int(t["sector_score"]),
                    bool(t["is_emerging_small"]),
                    bool(t["is_fake_strong"]),
                )
                for t in themes
            ],
        )
        backfilled += 1
        total_rows += len(themes)

    return {"backfilled_days": backfilled, "rows_written": total_rows, "total_dates": len(all_dates)}
