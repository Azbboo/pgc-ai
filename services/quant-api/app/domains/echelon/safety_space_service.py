"""Domain service for A-share 10-day anomaly safety space matrix & interactive simulation."""

from __future__ import annotations

from typing import Any

from app.engines.anomaly_space_engine import (
    SafetyMode,
    compute_safety_space,
    detect_board_spec,
    next_cn_trading_dates,
)
from app.services.market_data_service import fmt_hhmm, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

POOL_LABELS: dict[str, str] = {
    "limit_10": "10%涨停池",
    "limit_20": "20%双创池",
    "limit_30": "30%北交所",
    "ladder_2plus": "连板高标池",
    "hot_10d": "近10日牛股池",
    "watchlist": "我的自选/作战池",
}


def _resolve_target_trade_date(db: DuckDBClient, req_date: str | None) -> str:
    if req_date:
        clean = str(req_date)[:10]
        hit = db.fetch_scalar(
            "SELECT MAX(CAST(trade_date AS VARCHAR)) FROM screener_daily_snapshot WHERE CAST(trade_date AS VARCHAR) <= ?",
            [clean],
        )
        if hit:
            return str(hit)[:10]
    latest = db.fetch_scalar("SELECT MAX(CAST(trade_date AS VARCHAR)) FROM screener_daily_snapshot")
    if latest:
        return str(latest)[:10]
    pulse_td = db.fetch_scalar("SELECT MAX(CAST(trade_date AS VARCHAR)) FROM market_pulse_daily")
    if pulse_td:
        return str(pulse_td)[:10]
    kline_td = db.fetch_scalar("SELECT MAX(CAST(trade_date AS VARCHAR)) FROM kline_cache WHERE period = 'day'")
    return str(kline_td)[:10] if kline_td else "2026-12-04"


def _load_index_pct_map(db: DuckDBClient, target_td: str, lookback_days: int = 55) -> dict[str, dict[str, float]]:
    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, sh_pct, cy_pct, kc50_pct
        FROM market_pulse_daily
        WHERE CAST(trade_date AS VARCHAR) <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [target_td, lookback_days],
    )
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        td = str(r["td"])[:10]
        out[td] = {
            "sh": safe_float(r.get("sh_pct"), 0.0),
            "cy": safe_float(r.get("cy_pct"), 0.0),
            "kc50": safe_float(r.get("kc50_pct"), 0.0),
        }
    return out


def _select_pool_symbols(
    db: DuckDBClient,
    *,
    target_td: str,
    pool: str,
    user_id: str,
) -> tuple[list[str], bool]:
    """Return (candidate_symbols, requires_login)."""
    if pool == "watchlist":
        if not user_id:
            return [], True
        wl_rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym FROM user_watchlists
            WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
            ORDER BY sort_order ASC, created_at DESC
            """,
            [user_id],
        )
        rp_rows = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS sym FROM user_research_pool WHERE user_id = ? ORDER BY added_at DESC",
            [user_id],
        )
        merged = list(dict.fromkeys([str(r["sym"]) for r in [*wl_rows, *rp_rows] if r.get("sym")]))
        return merged[:40], False

    if pool == "limit_10":
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym
            FROM limit_pool_history
            WHERE CAST(trade_date AS VARCHAR) = ?
              AND limit_type = 'u'
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
              AND SUBSTR(symbol, 1, 3) NOT IN ('300', '301', '688', '689')
              AND SUBSTR(symbol, 1, 2) != '92'
              AND SUBSTR(symbol, 1, 1) NOT IN ('8', '4')
              AND UPPER(symbol) NOT LIKE '%.BJ'
            ORDER BY is_break ASC, limit_times DESC, first_time ASC, fd_amount_yi DESC
            LIMIT 40
            """,
            [target_td],
        )
        syms = [str(r["sym"]) for r in rows]
        if len(syms) < 10:
            extra = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym
                FROM screener_daily_snapshot
                WHERE CAST(trade_date AS VARCHAR) = ?
                  AND pct_chg >= 9.5
                  AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                  AND SUBSTR(symbol, 1, 3) NOT IN ('300', '301', '688', '689')
                  AND SUBSTR(symbol, 1, 2) != '92'
                  AND SUBSTR(symbol, 1, 1) NOT IN ('8', '4')
                  AND UPPER(symbol) NOT LIKE '%.BJ'
                ORDER BY pct_chg DESC, amount_yi DESC
                LIMIT 30
                """,
                [target_td],
            )
            syms = list(dict.fromkeys([*syms, *[str(r["sym"]) for r in extra]]))
        return syms[:40], False

    if pool == "limit_20":
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym
            FROM limit_pool_history
            WHERE CAST(trade_date AS VARCHAR) = ?
              AND limit_type = 'u'
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
              AND SUBSTR(symbol, 1, 3) IN ('300', '301', '688', '689')
            ORDER BY is_break ASC, limit_times DESC, first_time ASC, fd_amount_yi DESC
            LIMIT 35
            """,
            [target_td],
        )
        syms = [str(r["sym"]) for r in rows]
        if len(syms) < 15:
            extra = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym
                FROM screener_daily_snapshot
                WHERE CAST(trade_date AS VARCHAR) = ?
                  AND pct_chg >= 10.0
                  AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                  AND SUBSTR(symbol, 1, 3) IN ('300', '301', '688', '689')
                ORDER BY pct_chg DESC, amount_yi DESC
                LIMIT 30
                """,
                [target_td],
            )
            syms = list(dict.fromkeys([*syms, *[str(r["sym"]) for r in extra]]))
        return syms[:35], False

    if pool == "limit_30":
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym
            FROM limit_pool_history
            WHERE CAST(trade_date AS VARCHAR) = ?
              AND limit_type = 'u'
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
              AND (UPPER(symbol) LIKE '%.BJ' OR SUBSTR(symbol, 1, 2) = '92' OR SUBSTR(symbol, 1, 1) IN ('8', '4'))
            ORDER BY is_break ASC, limit_times DESC, first_time ASC, fd_amount_yi DESC
            LIMIT 30
            """,
            [target_td],
        )
        syms = [str(r["sym"]) for r in rows]
        if len(syms) < 10:
            extra = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym
                FROM screener_daily_snapshot
                WHERE CAST(trade_date AS VARCHAR) = ?
                  AND pct_chg >= 12.0
                  AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                  AND (UPPER(symbol) LIKE '%.BJ' OR SUBSTR(symbol, 1, 2) = '92' OR SUBSTR(symbol, 1, 1) IN ('8', '4'))
                ORDER BY pct_chg DESC, amount_yi DESC
                LIMIT 25
                """,
                [target_td],
            )
            syms = list(dict.fromkeys([*syms, *[str(r["sym"]) for r in extra]]))
        return syms[:30], False

    if pool == "ladder_2plus":
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym
            FROM limit_pool_history
            WHERE CAST(trade_date AS VARCHAR) = ?
              AND limit_type = 'u' AND limit_times >= 2
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
            ORDER BY limit_times DESC, is_break ASC, fd_amount_yi DESC
            LIMIT 35
            """,
            [target_td],
        )
        syms = [str(r["sym"]) for r in rows]
        if len(syms) < 10:
            recent = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym, MAX(limit_times) AS max_b
                FROM limit_pool_history
                WHERE CAST(trade_date AS VARCHAR) <= ?
                  AND limit_type = 'u' AND limit_times >= 2
                  AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                GROUP BY UPPER(symbol)
                ORDER BY MAX(trade_date) DESC, max_b DESC
                LIMIT 30
                """,
                [target_td],
            )
            syms = list(dict.fromkeys([*syms, *[str(r["sym"]) for r in recent]]))
        return syms[:35], False

    # Default / "hot_10d": full-market surging stocks over trailing 10/30 trading days
    td_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot
        WHERE CAST(trade_date AS VARCHAR) <= ?
        ORDER BY trade_date DESC
        LIMIT 31
        """,
        [target_td],
    )
    tds = [str(r["td"])[:10] for r in td_rows]
    if not tds:
        return [], False
    td_10_cut = tds[min(9, len(tds) - 1)]
    td_30_cut = tds[-1]
    hot_rows = db.fetchall_dicts(
        """
        WITH cur AS (
            SELECT UPPER(symbol) AS sym, name, close, pct_chg
            FROM screener_daily_snapshot
            WHERE CAST(trade_date AS VARCHAR) = ?
              AND close > 0
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
        ),
        win10 AS (
            SELECT UPPER(symbol) AS sym, MIN(close) AS min10
            FROM screener_daily_snapshot
            WHERE CAST(trade_date AS VARCHAR) BETWEEN ? AND ? AND close > 0
            GROUP BY UPPER(symbol)
        ),
        win30 AS (
            SELECT UPPER(symbol) AS sym, MIN(close) AS min30
            FROM screener_daily_snapshot
            WHERE CAST(trade_date AS VARCHAR) BETWEEN ? AND ? AND close > 0
            GROUP BY UPPER(symbol)
        )
        SELECT cur.sym,
               (cur.close / NULLIF(w10.min10, 0) - 1.0) * 100.0 AS gain10,
               (cur.close / NULLIF(w30.min30, 0) - 1.0) * 100.0 AS gain30
        FROM cur
        JOIN win10 w10 ON w10.sym = cur.sym
        LEFT JOIN win30 w30 ON w30.sym = cur.sym
        WHERE (cur.close / NULLIF(w10.min10, 0) - 1.0) * 100.0 >= 40.0
           OR (cur.close / NULLIF(w30.min30, 0) - 1.0) * 100.0 >= 90.0
        ORDER BY gain10 DESC, gain30 DESC
        LIMIT 35
        """,
        [target_td, td_10_cut, target_td, td_30_cut, target_td],
    )
    return [str(r["sym"]) for r in hot_rows], False


def _load_histories_and_meta(
    db: DuckDBClient,
    symbols: list[str],
    target_td: str,
    idx_map: dict[str, dict[str, float]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    if not symbols:
        return {}, {}
    ph = ",".join(["?"] * len(symbols))

    td_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot
        WHERE CAST(trade_date AS VARCHAR) <= ?
        ORDER BY trade_date DESC
        LIMIT 42
        """,
        [target_td],
    )
    start_td = str(td_rows[-1]["td"])[:10] if td_rows else "1990-01-01"

    hist_rows = db.fetchall_dicts(
        f"""
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS sym, close
        FROM screener_daily_snapshot
        WHERE CAST(trade_date AS VARCHAR) BETWEEN ? AND ?
          AND UPPER(symbol) IN ({ph})
          AND close > 0
        ORDER BY trade_date ASC
        """,
        [start_td, target_td, *symbols],
    )

    dir_rows = db.fetchall_dicts(
        f"SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory WHERE UPPER(symbol) IN ({ph})",
        symbols,
    )
    dir_map = {str(r["sym"]): r for r in dir_rows}

    snap_rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS sym, name, close, pct_chg, amount_yi
        FROM screener_daily_snapshot
        WHERE CAST(trade_date AS VARCHAR) = ? AND UPPER(symbol) IN ({ph})
        """,
        [target_td, *symbols],
    )
    snap_map = {str(r["sym"]): r for r in snap_rows}

    lp_rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS sym, limit_type, is_break, limit_times, fd_amount_yi, first_time, amount_yi
        FROM limit_pool_history
        WHERE CAST(trade_date AS VARCHAR) = ? AND UPPER(symbol) IN ({ph})
        """,
        [target_td, *symbols],
    )
    lp_map = {str(r["sym"]): r for r in lp_rows}

    raw_by_sym: dict[str, list[tuple[str, float]]] = {s: [] for s in symbols}
    for r in hist_rows:
        sym = str(r["sym"])
        raw_by_sym.setdefault(sym, []).append((str(r["td"])[:10], safe_float(r["close"], 0.0)))

    # Fallback to kline_cache for any symbol lacking sufficient screener history
    for sym in symbols:
        if len(raw_by_sym.get(sym, [])) < 5:
            krows = db.fetchall_dicts(
                """
                SELECT CAST(trade_date AS VARCHAR) AS td, close
                FROM kline_cache
                WHERE UPPER(symbol) = ? AND period = 'day' AND CAST(trade_date AS VARCHAR) <= ? AND close > 0
                ORDER BY trade_date DESC
                LIMIT 42
                """,
                [sym, target_td],
            )
            if krows:
                raw_by_sym[sym] = [(str(r["td"])[:10], safe_float(r["close"], 0.0)) for r in reversed(krows)]

    histories: dict[str, list[dict[str, Any]]] = {}
    meta_map: dict[str, dict[str, Any]] = {}
    for sym in symbols:
        d_info = dir_map.get(sym, {})
        s_info = snap_map.get(sym, {})
        l_info = lp_map.get(sym, {})
        name = str(s_info.get("name") or d_info.get("name") or sym.split(".")[0])
        spec = detect_board_spec(sym, name)
        bars: list[dict[str, Any]] = []
        for td, px in raw_by_sym.get(sym, []):
            bench = idx_map.get(td, {}).get(spec.bench_key, 0.0)
            bars.append({"trade_date": td, "close": px, "bench_pct": bench})
        histories[sym] = bars

        boards = 0
        if l_info and str(l_info.get("limit_type")) == "u" and not bool(l_info.get("is_break")):
            boards = int(l_info.get("limit_times") or 1)
        meta_map[sym] = {
            "name": name,
            "code": sym.split(".")[0],
            "industry": str(d_info.get("industry") or "综合板块"),
            "pct_chg": round(safe_float(s_info.get("pct_chg"), 0.0), 2),
            "amount_yi": round(safe_float(s_info.get("amount_yi") or l_info.get("amount_yi"), 0.0), 2),
            "boards": boards,
            "is_break": bool(l_info.get("is_break")) if l_info else False,
            "seal_time": fmt_hhmm(str(l_info.get("first_time") or "")) or "—" if l_info else "—",
            "fd_amount_yi": round(safe_float(l_info.get("fd_amount_yi"), 0.0), 2) if l_info else 0.0,
        }
    return histories, meta_map


def build_safety_space_matrix(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    pool: str = "limit_10",
    mode: SafetyMode = "EXACT",
    assumed_index_pct: float = 0.0,
    sort_by: str = "cum_10d",
    filter_mode: str = "all",
    extra_symbols: str = "",
    limit: int = 30,
    user_id: str = "",
) -> dict[str, Any]:
    """Build full future-10-day safety space matrix payload."""
    clean_pool = pool if pool in POOL_LABELS else "limit_10"
    clean_mode: SafetyMode = "SIMPLE" if str(mode).upper() == "SIMPLE" else "EXACT"
    target_td = _resolve_target_trade_date(db, trade_date)
    future_dates = next_cn_trading_dates(target_td, 10)

    pool_syms, requires_login = _select_pool_symbols(db, target_td=target_td, pool=clean_pool, user_id=user_id)
    pinned_list: list[str] = []
    if extra_symbols:
        for raw in extra_symbols.split(","):
            tok = raw.strip()
            if not tok:
                continue
            ns = normalize_symbol(tok)
            if len(ns) >= 6 and ns not in pinned_list:
                pinned_list.append(ns)
        pinned_list = pinned_list[:15]

    pinned_set = set(pinned_list)
    all_syms = list(dict.fromkeys([*pinned_list, *pool_syms]))
    if not all_syms:
        return {
            "trade_date": target_td,
            "pool": clean_pool,
            "pool_label": POOL_LABELS[clean_pool],
            "mode": clean_mode,
            "assumed_index_pct": round(safe_float(assumed_index_pct, 0.0), 2),
            "requires_login": requires_login,
            "future_dates": future_dates,
            "summary": {
                "total_count": 0,
                "t1_limit_up_count": 0,
                "near_redline_count": 0,
                "avg_cum_10d_pct": 0.0,
            },
            "rows": [],
        }

    idx_map = _load_index_pct_map(db, target_td)
    histories, meta_map = _load_histories_and_meta(db, all_syms, target_td, idx_map)

    computed: list[dict[str, Any]] = []
    for sym in all_syms:
        bars = histories.get(sym, [])
        if not bars:
            continue
        meta = meta_map[sym]
        sim = compute_safety_space(
            symbol=sym,
            name=meta["name"],
            history_bars=bars,
            mode=clean_mode,
            assumed_index_pct=assumed_index_pct,
        )
        row = {
            **sim,
            **meta,
            "is_pinned": sym in pinned_set,
        }
        computed.append(row)

    # Filter while preserving explicitly pinned comparison stocks
    if filter_mode == "t1_limit_up":
        filtered = [r for r in computed if r["is_pinned"] or r["t1_status"] == "LIMIT_UP"]
    elif filter_mode == "near_redline":
        filtered = [r for r in computed if r["is_pinned"] or r["risk_level"] in ("DANGER", "WATCH")]
    else:
        filtered = computed

    if sort_by == "t1_pct":
        filtered.sort(key=lambda r: (not r["is_pinned"], -r["t1_max_safe_pct"], -r["cum_10d_pct"], -r["boards"]))
    elif sort_by == "consec_limit":
        filtered.sort(key=lambda r: (not r["is_pinned"], -r["consec_safe_limit_days"], -r["cum_10d_pct"], -r["boards"]))
    elif sort_by == "boards":
        filtered.sort(key=lambda r: (not r["is_pinned"], -r["boards"], -r["cum_10d_pct"], -r["pct_chg"]))
    elif sort_by == "danger_first":
        filtered.sort(key=lambda r: (not r["is_pinned"], r["room_to_trigger_pct"], -r["dev_10d_pct"], -r["boards"]))
    else:
        filtered.sort(key=lambda r: (not r["is_pinned"], -r["cum_10d_pct"], -r["consec_safe_limit_days"], -r["boards"]))

    cap = max(5, min(60, int(limit or 30)))
    pinned_rows = [r for r in filtered if r["is_pinned"]]
    pool_rows = [r for r in filtered if not r["is_pinned"]][:cap]
    final_rows = [*pinned_rows, *pool_rows]

    t1_lu_cnt = sum(1 for r in final_rows if r["t1_status"] == "LIMIT_UP")
    near_cnt = sum(1 for r in final_rows if r["risk_level"] in ("DANGER", "WATCH"))
    avg_cum = round(sum(r["cum_10d_pct"] for r in final_rows) / len(final_rows), 2) if final_rows else 0.0

    return {
        "trade_date": target_td,
        "pool": clean_pool,
        "pool_label": POOL_LABELS[clean_pool],
        "mode": clean_mode,
        "assumed_index_pct": round(safe_float(assumed_index_pct, 0.0), 2),
        "requires_login": requires_login,
        "future_dates": future_dates,
        "summary": {
            "total_count": len(final_rows),
            "t1_limit_up_count": t1_lu_cnt,
            "near_redline_count": near_cnt,
            "avg_cum_10d_pct": avg_cum,
        },
        "rows": final_rows,
    }


def compute_single_stock_safety(
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str | None = None,
    mode: SafetyMode = "EXACT",
    assumed_index_pct: float = 0.0,
    custom_overrides: dict[int, float] | None = None,
) -> dict[str, Any]:
    """Compute baseline + custom-override 10-day safety space simulation for a single stock."""
    sym = normalize_symbol(symbol)
    target_td = _resolve_target_trade_date(db, trade_date)
    clean_mode: SafetyMode = "SIMPLE" if str(mode).upper() == "SIMPLE" else "EXACT"
    idx_map = _load_index_pct_map(db, target_td)
    histories, meta_map = _load_histories_and_meta(db, [sym], target_td, idx_map)
    bars = histories.get(sym, [])
    meta = meta_map.get(sym, {"name": sym.split(".")[0], "code": sym.split(".")[0], "industry": "综合板块", "pct_chg": 0.0, "amount_yi": 0.0, "boards": 0, "is_break": False, "seal_time": "—", "fd_amount_yi": 0.0})

    baseline = compute_safety_space(
        symbol=sym,
        name=meta["name"],
        history_bars=bars,
        mode=clean_mode,
        assumed_index_pct=assumed_index_pct,
        custom_overrides=None,
    )
    if custom_overrides:
        simulated = compute_safety_space(
            symbol=sym,
            name=meta["name"],
            history_bars=bars,
            mode=clean_mode,
            assumed_index_pct=assumed_index_pct,
            custom_overrides=custom_overrides,
        )
    else:
        simulated = baseline

    return {
        "trade_date": target_td,
        "mode": clean_mode,
        "assumed_index_pct": round(safe_float(assumed_index_pct, 0.0), 2),
        "baseline_cum_10d_pct": baseline["cum_10d_pct"],
        "baseline_consec_limit_days": baseline["consec_safe_limit_days"],
        "delta_cum_10d_pct": round(simulated["cum_10d_pct"] - baseline["cum_10d_pct"], 2),
        "row": {**simulated, **meta, "is_pinned": False},
    }
