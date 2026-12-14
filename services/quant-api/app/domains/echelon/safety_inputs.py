"""Dated, contiguous input windows for the A-share scenario explorer."""

from collections import defaultdict
from datetime import date
from typing import Any

from app.domains.market import completed, sessions
from app.domains.market.pulse_fields import local_pulses, observed
from app.engines.anomaly_space_engine import detect_board_spec
from app.services.market_data_service import fmt_hhmm
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
BENCHMARKS = {"sh": "上证指数", "cy": "创业板指", "kc50": "科创50"}


def target_day(db: DuckDBClient, requested: str | None) -> str:
    if requested:
        try:
            day = date.fromisoformat(requested)
        except ValueError:
            return ""
        if day > sessions.closed_through(sessions.now_cn()) or not sessions.session_day(day):
            return ""
        return day.isoformat()
    latest = completed.latest(db)
    if latest:
        return str(latest)
    cached = db.fetchall_dicts(
        """SELECT DISTINCT trade_date FROM kline_cache WHERE period='day' AND trade_date<=?
           ORDER BY trade_date DESC LIMIT 24""",
        [sessions.closed_through(sessions.now_cn())],
    )
    return next((str(r["trade_date"]) for r in cached if sessions.session_day(r["trade_date"])), "")


def _days(day: str) -> list[str]:
    if not day:
        return []
    result = [day]
    for _ in range(30):
        previous = sessions.prior_session(result[-1])
        if not previous:
            return []
        result.append(previous)
    return list(reversed(result))


def _danger_symbols(db: DuckDBClient, day: str) -> list[str]:
    days = _days(day)
    if not days:
        return []
    # A missing print invalidates that return window only. The matrix still
    # requires all 31 closes and reports missing histories separately.
    rows = db.fetchall_dicts(
        """WITH moves AS (
               SELECT upper(symbol) AS sym, trade_date, name,
                      CASE WHEN close>0 AND prev_close>0 AND isfinite(close) AND isfinite(prev_close)
                           THEN close / nullif(prev_close, 0) END AS gross
               FROM screener_daily_snapshot WHERE trade_date IN (SELECT unnest(?::DATE[]))
           ), returns AS (
               SELECT sym, max(name) FILTER (WHERE trade_date=?) AS name,
                      CASE WHEN count(gross) FILTER (WHERE trade_date>=?)=2
                           THEN product(gross) FILTER (WHERE trade_date>=?) END AS two,
                      CASE WHEN count(gross) FILTER (WHERE trade_date>=?)=10
                           THEN product(gross) FILTER (WHERE trade_date>=?) END AS ten,
                      CASE WHEN count(gross)=30 THEN product(gross) END AS thirty
               FROM moves GROUP BY sym
           ), ladder AS (
               SELECT upper(symbol) AS sym, name, limit_times AS boards FROM limit_pool_history
               WHERE trade_date=? AND limit_type='u' AND is_break=FALSE AND limit_times>=2
                 AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
           )
           SELECT sym, coalesce(r.name,l.name) AS name, coalesce(boards,0) AS boards,
                  round(coalesce(two,0), 10) AS two_day, round(coalesce(ten,0), 10) AS ten_day,
                  round(coalesce(thirty,0), 10) AS thirty_day
             FROM returns r FULL JOIN ladder l USING (sym)
             WHERE upper(coalesce(r.name,l.name)) NOT LIKE '%ST%' AND coalesce(r.name,l.name) NOT LIKE '%退%'
               AND (boards>=2 OR two_day>=1.13 OR ten_day>=1.45 OR thirty_day>=1.95)""",
        [days[1:], day, days[-2], days[-2], days[-10], days[-10], day],
    )
    ranked: dict[str, tuple[float, int, float, float, float]] = {}
    for r in rows:
        sym = r["sym"]
        if sym.startswith(("200", "900")):
            continue
        two, ten, thirty, boards = r["two_day"], r["ten_day"], r["thirty_day"], r["boards"]
        threshold = 1.13 if detect_board_spec(sym, r["name"]).board_kind == "MAIN" else 1.22
        if boards < 2 and two < threshold and ten < 1.45 and thirty < 1.95:
            continue
        priority = max(two / threshold, ten / 1.45, thirty / 1.95, 1 + (boards - 2) * 0.05)
        ranked[sym] = (-priority, -boards, -two, -ten, -thirty)
    return sorted(ranked, key=lambda sym: (ranked[sym], sym))[:65]


def pool_symbols(db: DuckDBClient, day: str, pool: str, user: str) -> list[str]:
    if not day:
        return []
    if pool == "all_danger":
        return _danger_symbols(db, day)
    if pool == "watchlist":
        if not user or user == "user-demo-trader":
            return []
        watch = db.fetchall_dicts(
            """SELECT UPPER(symbol) AS sym FROM user_watchlists
               WHERE user_id=? AND COALESCE(market, 'CN_A')='CN_A'
               ORDER BY sort_order,created_at DESC LIMIT 40""",
            [user],
        )
        plans = db.fetchall_dicts(
            """SELECT UPPER(symbol) AS sym FROM user_research_pool p
               WHERE user_id=? AND COALESCE(lifecycle_stage,'') NOT IN ('EXITED','ELIMINATED')
                 AND NOT EXISTS (SELECT 1 FROM user_battle_plan_meta m WHERE m.user_id=p.user_id
                   AND m.symbol=p.symbol AND m.plan_status IN ('AI_PENDING','AI_ARCHIVED'))
               ORDER BY added_at DESC LIMIT 40""",
            [user],
        )
        return list(dict.fromkeys(r["sym"] for r in [*watch, *plans]))[:40]
    if pool == "hot_10d":
        days = _days(day)
        if not days:
            return []
        # Ten and thirty complete returns. A corporate action changes the reference close.
        rows = db.fetchall_dicts(
            """WITH moves AS (
                  SELECT symbol, trade_date, close / NULLIF(prev_close,0) AS gross
                  FROM screener_daily_snapshot
                  WHERE trade_date IN (SELECT unnest(?::DATE[])) AND close>0 AND prev_close>0
                    AND isfinite(close) AND isfinite(prev_close)
                    AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
               )
               SELECT symbol, product(gross) FILTER (WHERE trade_date>=?) AS ten, product(gross) AS thirty
               FROM moves GROUP BY symbol
               HAVING COUNT(*)=30 AND (ten >=1.4 OR thirty >=1.9)
               ORDER BY ten DESC, thirty DESC,symbol LIMIT 35""",
            [days[1:], days[-10]],
        )
        return [r["symbol"] for r in rows]
    board = {"limit_10": {"MAIN"}, "limit_20": {"CHINEXT", "STAR"}, "limit_30": {"BSE"}}.get(pool)
    rows = db.fetchall_dicts(
        """SELECT symbol,name,limit_times FROM limit_pool_history
           WHERE trade_date=? AND limit_type='u' AND is_break=FALSE
            AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
           ORDER BY limit_times DESC, first_time ASC, fd_amount_yi DESC,symbol""",
        [day],
    )
    return [
        r["symbol"]
        for r in rows
        if (
            detect_board_spec(r["symbol"], r["name"]).board_kind in board
            if board
            else (r["limit_times"] or 0) >= 2
        )
    ][:40]


def _series(db: DuckDBClient, days: list[str], symbols: list[str]) -> dict[str, dict[str, Row]]:
    # Do not mix bar sources, adjustment policies or dates within one path.
    series: dict[str, dict[str, Row]] = defaultdict(dict)
    for table, period in (("screener_daily_snapshot", ""), ("kline_cache", "AND period='day'")):
        wanted = [s for s in symbols if not series[s]]
        if not wanted:
            break
        rows = db.fetchall_dicts(
            f"""SELECT symbol,trade_date,close,prev_close,pct_chg,amount_yi,
                 {"name" if not period else "NULL AS name"} FROM {table}
                 WHERE symbol IN (SELECT unnest(?::VARCHAR[]))
                 AND trade_date IN (SELECT unnest(?::DATE[])) {period}""",
            [wanted, days],
        )
        for row in rows:
            series[row["symbol"]][str(row["trade_date"])] = row
    return series


def _bars(rows: dict[str, Row], days: list[str]) -> list[Row]:
    if len(rows) != 31:
        return []
    close = observed(rows[days[-1]]["close"], positive=True)
    bars = []
    for td in reversed(days):
        if close is None:
            return []
        row = rows[td]
        px = observed(row["close"], positive=True)
        prev = observed(row["prev_close"], positive=True)
        if not px or (not prev and td != days[0]):
            return []
        bars.append({"trade_date": td, "close": close})
        # Rebase older closes on each session's reference, keeping the current quote unchanged.
        if prev:
            close = observed(close / px * prev, positive=True)
    return list(reversed(bars))


def load_inputs(
    db: DuckDBClient, symbols: list[str], day: str, *, use_index: bool
) -> tuple[dict[str, tuple[list[Row], Row]], dict[str, list[str]]]:
    result = {}
    missing: dict[str, list[str]] = {"history": [], "index": []}
    days = _days(day)
    if not days or not symbols:
        missing["history"].extend(symbols)
        return result, missing
    series = _series(db, days, symbols)
    indices = (
        {
            p["iso"]: {"sh": p["shPct"], "cy": p["cyPct"], "kc50": p["kcPct"]}
            for p in local_pulses(db, 65, until=day)
        }
        if use_index
        else {}
    )
    directory = {
        r["symbol"]: r
        for r in db.fetchall_dicts(
            "SELECT symbol,name,industry FROM stock_directory WHERE symbol IN (SELECT unnest(?::VARCHAR[]))",
            [symbols],
        )
    }
    limits = {
        r["symbol"]: r
        for r in db.fetchall_dicts(
            """SELECT symbol,limit_type,is_break,limit_times,fd_amount_yi,first_time,amount_yi
           FROM limit_pool_history WHERE trade_date=? AND symbol IN (SELECT unnest(?::VARCHAR[]))""",
            [day, symbols],
        )
    }
    for sym in symbols:
        bars = _bars(series[sym], days)
        if not bars:
            missing["history"].append(sym)
            continue
        latest = series[sym][day]
        company = directory.get(sym, {})
        limit = limits.get(sym, {})
        name = latest.get("name") or company.get("name") or sym.split(".")[0]
        spec = detect_board_spec(sym, name)
        if use_index:
            # First close is the base. Its own one-day percentage is outside the comparison.
            for bar in bars[1:]:
                bar["bench_pct"] = indices.get(bar["trade_date"], {}).get(spec.bench_key)
            if any(bar["bench_pct"] is None or bar["bench_pct"] <= -100 for bar in bars[1:]):
                missing["index"].append(sym)
                continue
        boards = (
            limit.get("limit_times")
            if limit.get("limit_type") == "u" and limit.get("is_break") is False
            else None
        )
        result[sym] = (
            bars,
            {
                "name": name,
                "code": sym.split(".")[0],
                "industry": company.get("industry") or "—",
                "reference": BENCHMARKS[spec.bench_key] if use_index else "",
                "pct_chg": observed(latest.get("pct_chg")),
                "amount_yi": observed(latest.get("amount_yi"), limit.get("amount_yi"), positive=True),
                "boards": int(boards or 0),
                "is_break": bool(limit.get("is_break")),
                "seal_time": fmt_hhmm(str(limit.get("first_time") or "")) or "—",
                "fd_amount_yi": observed(limit.get("fd_amount_yi"), positive=True),
            },
        )
    return result, missing
