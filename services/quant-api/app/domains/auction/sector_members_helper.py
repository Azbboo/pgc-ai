"""Call-Auction Theme Member Resolver, 47d Sector Backfill, Seal Frame Parser & Tick Pattern Analyzer."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from app.domains.market.directory_service import normalize_symbol
from app.domains.market.industry_history import industries_at
from app.engines.call_auction import compute_sector_strength_v3
from app.engines.strategy_arena.as_of import industries_on
from app.engines.strategy_arena.auction_context import benchmark_regime, is_two_day_zt_reclaim, prior_board
from app.engines.strategy_arena.models import MarketHistoryBundle, _industry_zt_counts_on_date
from app.engines.strategy_arena.signal_prices import prior_return_10d
from app.engines.strategy_arena.stock_dna import compute_stock_dna
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

from .time_rules import now_cn, opening_limit, prior_session


def load_prev_context_map(db: DuckDBClient, td: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """Load strictly prior-day (`< td`) OHLC, 5/10/20d returns, limit-up streaks & 20d counts."""
    prev_td = prior_session(td)
    if not prev_td:
        return "", {}

    bars = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, name, close, prev_close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
        [prev_td],
    )
    ind_map = industries_at(db, prev_td)

    lim_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, limit_type, is_break, limit_times, first_time, open_times FROM limit_pool_history WHERE trade_date = ?",
        [prev_td],
    )
    lim_map = {str(r["symbol"]): r for r in lim_rows}
    sessions = [prev_td]
    while len(sessions) < 40:
        last = prior_session(sessions[-1])
        if not last:
            break
        sessions.append(last)
    history = db.fetchall_tuples(
        f"""
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, close, open, high, low, prev_close, pct_chg
        FROM screener_daily_snapshot
        WHERE trade_date IN ({",".join("?" for _ in sessions)})
        """,
        sessions,
    )
    days = list(reversed(sessions))
    bundle = MarketHistoryBundle(days, {day: i for i, day in enumerate(days)}, {}, {}, {}, ind_map, {}, {}, {})
    for day, sym, close, op, high, low, pc, pct in history:
        bundle.bars_by_sym.setdefault(sym, {})[day] = {
            "close": close, "open": op, "high": high, "low": low, "prev_close": pc, "pct_chg": pct,
        }
    del history
    for row in db.fetchall_dicts(
        "SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, limit_type, is_break, limit_times "
        "FROM limit_pool_history WHERE trade_date BETWEEN ? AND ?", [days[0], prev_td],
    ):
        bundle.limits_by_date.setdefault(row["td"], {})[row["symbol"]] = row
    # Match the dated arena classification. Missing industries cannot assist one another.
    memberships = bundle.symbol_sectors_by_date.setdefault(prev_td, {})
    for sym, code, name in db.fetchall_tuples(
        "SELECT UPPER(symbol), sector_code, sector_name FROM sector_member_map "
        "WHERE trade_date = ? AND level = 'INDUSTRY'", [prev_td],
    ):
        memberships.setdefault(sym, []).append(dict(level="INDUSTRY", sector_code=code, sector_name=name))
    bundle.industry_map = ind_map = industries_on(bundle, prev_td)
    sec_zt_cnt = _industry_zt_counts_on_date(bundle, prev_td)
    for day, close in db.fetchall_tuples(
        "SELECT CAST(trade_date AS VARCHAR), close FROM index_benchmark_daily "
        "WHERE symbol = '000300.SH' AND trade_date BETWEEN ? AND ?", [days[0], prev_td],
    ):
        bundle.benchmark_by_date[day] = {"000300.SH": {"close": close}}
    index_regime, above = benchmark_regime(bundle, len(days))

    zt20_rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS symbol, COUNT(DISTINCT trade_date) AS zt_cnt, MAX(limit_times) AS max_b
        FROM limit_pool_history
        WHERE trade_date IN ({",".join("?" for _ in sessions[:20])}) AND limit_type = 'u' AND is_break = FALSE
        GROUP BY UPPER(symbol)
        """,
        sessions[:20],
    )
    zt20_map = {str(r["symbol"]): r for r in zt20_rows}

    out: dict[str, dict[str, Any]] = {}
    for b in bars:
        sym = str(b["symbol"]).upper()
        lr = lim_map.get(sym, {})
        ind = ind_map.get(sym, "A股")
        prices = bundle.bars_by_sym.get(sym, {})
        closes = []
        for day in sessions[:21]:
            if safe_float(prices.get(day, {}).get("close")) <= 0:
                break
            closes.append(safe_float(prices[day]["close"]))
        c_now = safe_float(b.get("close"), 0.0)
        if c_now <= 0:
            continue
        returns = {n: safe_pct_change(c_now, closes[n]) if len(closes) > n else None for n in (5, 20)}
        returns[10] = prior_return_10d(prices, days)
        zt20 = zt20_map.get(sym, {})
        state = prior_board(bundle, sym, len(days))
        prev_boards = state["prev_boards"]
        out[sym] = {
            "name": str(b.get("name") or sym),
            "industry": ind,
            "prev_amount_yi": safe_float(b.get("amount_yi"), 0.0),
            **state,
            "prev_hs300_above_ma10": above,
            "prev_index_regime": index_regime,
            "prev_first_time": str(lr.get("first_time") or ""),
            "prev_open_times": int(lr.get("open_times") or 0),
            "prev_two_day_zt_reclaim": is_two_day_zt_reclaim(bundle, sym, len(days)),
            "prev_sector_zt": sec_zt_cnt.get(ind, 0),
            "ret_5d": returns[5],
            "ret_10d": returns[10],
            "history_10d": returns[10] is not None,
            "ret_20d": returns[20],
            "zt_count_20d": int(zt20.get("zt_cnt") or 0),
            "max_board_20d": int(zt20.get("max_b") or prev_boards),
        }
        # The hunter also evaluates ordinary stocks without recent limit-up events.
        out[sym]["dna"] = compute_stock_dna(bundle, sym, len(days), scale_mode="auction")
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
            return "09:20 前后回落 · 留意诱多风险", "down"
        if (last_pct - p20_pct) >= 1.5 and last_side == "b":
            return "09:20 后走强 · 疑似抢筹", "up"
        if (p20_pct - last_pct) >= 2.0:
            return "09:20后竞价回落承压", "down"

    if last_pct >= 9.5 and last_side == "b":
        return "高开 · 未匹配买量偏多", "up"
    if last_pct <= -4.0 and last_side == "s":
        return "低开 · 留意未匹配卖量", "down"
    return "竞价走势待观察", "gold"


def _build_code_to_symbol_map(db: DuckDBClient) -> dict[str, str]:
    rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol FROM stock_directory")
    return {str(r["symbol"]).split(".")[0]: str(r["symbol"]) for r in rows if r.get("symbol")}


def _build_theme_name_map(db: DuckDBClient, td: str) -> dict[str, str]:
    rows = db.fetchall_dicts(
        """
        SELECT theme_code, theme_name
        FROM theme_daily_flow
        WHERE theme_name IS NOT NULL AND theme_name != '' AND trade_date<=?
        ORDER BY trade_date DESC
        """,
        [td],
    )
    out: dict[str, str] = {}
    for r in rows:
        tc = str(r.get("theme_code") or "").strip()
        if tc and tc not in out:
            out[tc] = str(r["theme_name"]).strip()
    return out


def venue_symbol(raw, mapping=None):
    """Preserve even inconsistent explicit exchanges for the V6 historical cross-check."""
    value = str(raw or "").strip().upper()
    if len(value) == 8 and value[:2] in ("SH", "SZ", "BJ") and value[2:].isdigit():
        return value[2:] + "." + value[:2]
    if len(value) == 6 and value.isdigit():
        return (mapping or {}).get(value) or normalize_symbol(value)
    return value if value[:6].isdigit() and value[6:7] == "." else ""


def load_theme_members_for_date(
    db: DuckDBClient,
    td: str,
    *,
    code_to_sym: dict[str, str] | None = None,
    preserve_venue: bool = False,
) -> list[dict[str, str]]:
    """Resolve concept theme -> constituent stock rows for `td` with zero future lookahead.

    Resolution priority:
    1. `theme_kpl_members` on `td` (or latest date `<= td`).
    2. Dated membership cache with name evidence available on or before the target date.
    """
    kpl_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date <= ?", [td])
    if kpl_td:
        rows = db.fetchall_dicts(
            "SELECT theme_code, theme_name, UPPER(symbol) AS symbol FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date = ?",
            [str(kpl_td)[:10]],
        )
        if rows:
            return [
                {
                    "theme_code": str(r["theme_code"]),
                    "theme_name": str(r["theme_name"]),
                    "symbol": venue_symbol(r["symbol"], code_to_sym) if preserve_venue else str(r["symbol"]).upper(),
                }
                for r in rows
                if r.get("theme_code") and r.get("symbol")
            ]

    cache_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache WHERE trade_date <= ?", [td])
    if cache_td:
        c_map = code_to_sym if code_to_sym is not None else _build_code_to_symbol_map(db)
        n_map = _build_theme_name_map(db, td)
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
                sym = (venue_symbol(rs, c_map) if preserve_venue
                       else c_map.get(code6) or normalize_symbol(str(rs or "")))
                if sym:
                    members.append({"theme_code": tcode, "theme_name": tname, "symbol": sym})
        if members:
            return members

    return []


def backfill_theme_auction_daily(db: DuckDBClient, *, max_days: int = 60) -> dict[str, Any]:
    """Compute and persist `theme_auction_daily` offline across recent `daily_auction` dates."""
    if getattr(db, "read_only", False):
        return {"backfilled_days": 0, "reason": "read_only"}

    date_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM daily_auction WHERE trade_date<=? AND m_price>0 AND auc_vol>0 AND auc_amt>0
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [opening_limit(now_cn()), max(1, min(120, int(max_days)))],
    )
    all_dates = [str(r["td"])[:10] for r in date_rows if r.get("td")]
    if not all_dates:
        return {"backfilled_days": 0, "total_dates": 0}

    existing_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM theme_auction_daily"
    )
    existing_set = {str(r["td"])[:10] for r in existing_rows if r.get("td")}
    missing = [d for d in all_dates if d not in existing_set]
    if not missing:
        return {"backfilled_days": 0, "total_dates": len(all_dates)}

    code_map = _build_code_to_symbol_map(db)
    backfilled = 0
    total_rows = 0

    for td in missing:
        auc_rows = db.fetchall_dicts(
            "SELECT * FROM daily_auction WHERE trade_date = ? AND m_price>0 AND auc_vol>0 AND auc_amt>0", [td]
        )
        if not auc_rows:
            continue
        prev_td = prior_session(td)
        if not prev_td:
            continue
        members = load_theme_members_for_date(db, prev_td, code_to_sym=code_map)
        if not members:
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
