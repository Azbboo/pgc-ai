"""Worker-only theme observations. Never stamp a prior membership list with a newer date."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date
from math import prod
from typing import Any

from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.domains.market.theme_observations import symbols
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import (
    session_matches,
    session_matches_or_unlabelled,
    session_symbol,
)

Row = dict[str, Any]
MIN_VALID_THEME_ROWS = 50
logger = logging.getLogger("pgc_ai.theme_hydrator")


def _code(r: Row) -> str:
    return str(r.get("theme_symbol") or r.get("theme_code") or r.get("symbol") or "").strip()


def _net(r: Row) -> float | None:
    amount = observed(r.get("main_net_amount"), r.get("mf_net"), r.get("net_amount"))
    return round(amount / 1e8, 4) if amount is not None else None


def _flow_day(adapter: MeoZAdapter, td: str) -> list[tuple]:
    try:
        daily = adapter.fetch_themedaily_jx(td, task_id=f"wide-tflow-{td}")
    except MeoZError:
        return []
    if not daily:
        return []
    try:
        flows = adapter.fetch_themefundflow_jx(td, task_id=f"wide-tff-{td}")
    except MeoZError:
        flows = []
    nets = {_code(r): val for r in flows if session_matches(r, td) and (val := _net(r)) is not None}
    batch = {}
    for row in daily:
        code = _code(row)
        if not code or not session_matches(row, td):
            continue
        name = str(row.get("theme_name") or row.get("name") or code).strip()
        close = observed(row.get("close"), row.get("index_val"), row.get("idx"), positive=True)
        change = observed(row.get("pct_chg"))
        if change is not None and change <= -100:
            change = None
        net = nets.get(code, _net(row))
        turnover = observed(row.get("amount"), positive=True)
        # up_num is the number of gainers, not the number at their upper limit.
        count = observed(row.get("zt_cnt"), row.get("limit_up_cnt"))
        if all(v is None for v in (change, close, net, turnover, count)):
            continue
        batch[code] = (
            date.fromisoformat(td),
            code,
            name[:120],
            close,
            change,
            net,
            round(turnover / 1e8, 4) if turnover is not None else None,
            int(count) if count is not None and count >= 0 and count.is_integer() else None,
        )
    return list(batch.values())


def hydrate_theme_daily_flow(
    db: DuckDBClient, adapter: MeoZAdapter, missing_dates: list[str], all_trade_dates: list[str]
) -> int:
    if getattr(db, "read_only", False) or not missing_dates:
        return 0
    until = sessions.closed_through(sessions.now_cn())
    processed = []
    written = 0
    for td in sorted(set(missing_dates)):
        day = date.fromisoformat(td)
        if day > until or not sessions.session_day(day):
            continue
        batch = _flow_day(adapter, td)
        if batch:
            db.executemany(
                """INSERT OR REPLACE INTO theme_daily_flow
                (trade_date,theme_code,theme_name,close_idx,pct_chg,mf_net_yi,amount_yi,
                 zt_cnt,above_ma10,cum_5d_pct) VALUES (?,?,?,?,?,?,?,?,NULL,NULL)""",
                batch,
            )
            processed.append(td)
            written += len(batch)
    if processed:
        recompute_theme_daily_flow_indicators(db, target_dates=processed)
    return written


def _moving(returns: list[float], win: int) -> float | None:
    if len(returns) < win:
        return None
    value = observed((prod(returns[-win:]) - 1) * 100)
    return round(value, 2) if value is not None else None


def recompute_theme_daily_flow_indicators(
    db: DuckDBClient,
    *,
    target_dates: list[str] | None = None,
) -> int:
    """Build a normalized index from consecutive observed returns, reset across gaps.

    The moving average uses one consistent rebased series, so mixing upstream
    index levels and return-only rows cannot introduce a fictitious jump.
    """
    if getattr(db, "read_only", False):
        return 0
    by_code = defaultdict(list)
    previous = {}
    for row in db.fetchall_dicts(
        """SELECT trade_date,theme_code,close_idx,pct_chg FROM theme_daily_flow
           WHERE trade_date<=? ORDER BY theme_code,trade_date""",
        [sessions.closed_through(sessions.now_cn())],
    ):
        day = row["trade_date"]
        td = str(day)
        if td not in previous:
            previous[td] = sessions.prior_session(td) if sessions.session_day(day) else False
        if previous[td] is not False:
            by_code[row["theme_code"]].append(row)
    targets = set(target_dates or [])
    updates = []
    for code, series in by_code.items():
        prices: list[float] = []
        returns: list[float] = []
        prev_td = None
        affected = 0
        for row in series:
            day = row["trade_date"]
            td = str(day)
            if targets and td in targets:
                # Backfilling a missing session can repair all subsequent ten-day windows.
                affected = 10
            change = observed(row["pct_chg"])
            if prev_td != previous[td] or change is None or change <= -100:
                prices.clear()
                returns.clear()
            prev_td = td
            idx = None
            if change is not None and change > -100:
                factor = 1 + change / 100
                idx = observed((prices[-1] if prices else 1000) * factor, positive=True)
                if idx is None:
                    prices.clear()
                    returns.clear()
                else:
                    prices.append(idx)
                    returns.append(factor)
            if targets and not affected:
                continue
            above = None
            if len(prices) >= 10:
                above = prices[-1] >= sum(p / 10 for p in prices[-10:])
            close = observed(row["close_idx"], positive=True)
            if close is None and idx is not None:
                close = round(idx, 4)
            updates.append((close, above, _moving(returns, 5), day, code))
            affected = max(0, affected - 1)
    if updates:
        db.executemany(
            """UPDATE theme_daily_flow SET close_idx=?,above_ma10=?,cum_5d_pct=?
               WHERE trade_date=? AND theme_code=?""",
            updates,
        )
    return len(updates)


def hydrate_theme_kpl_members(db: DuckDBClient, adapter: MeoZAdapter, latest_td: str) -> int:
    """Use a same-session membership cache or explicitly dated upstream rows."""
    if getattr(db, "read_only", False) or not latest_td:
        return 0
    day = date.fromisoformat(latest_td)
    if day > sessions.now_cn().date() or not sessions.session_day(day):
        return 0
    existing = db.fetch_scalar("SELECT COUNT(*) FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date = ?", [day])
    if existing:
        return int(existing)
    names = {
        r["theme_code"]: r["theme_name"]
        for r in db.fetchall_dicts(
            """SELECT theme_code,arg_max(theme_name,trade_date) AS theme_name FROM theme_daily_flow
           WHERE trade_date <= ? AND theme_name != '' GROUP BY theme_code""",
            [day],
        )
    }
    batch: dict[tuple[str, str], tuple] = {}

    def add(code: str, name: str, raw: Any, source: str) -> None:
        symbol = session_symbol({"symbol": raw, "tradedate": latest_td}, latest_td)
        if code and symbol:
            batch[(code, symbol)] = (day, code, symbol, (name or code)[:120], source)

    cache = db.fetchall_dicts(
        "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date=?", [day]
    )
    for row in cache:
        code = _code(row)
        for raw in symbols(row["symbols_json"]):
            add(code, names.get(code, code), raw, "jx_cache")
    if not batch:
        try:
            rows = adapter.fetch_thememembers_jx(latest_td, task_id="wide-jx-members")
        except MeoZError:
            rows = []
        valid_themes: set[str] = set()
        for r in rows:
            if not session_matches_or_unlabelled(r, latest_td):
                continue
            code = str(r.get("theme_symbol") or r.get("theme_code") or "").strip()
            name = str(r.get("theme_name") or names.get(code) or code).strip()
            raw = r.get("symbols") or r.get("stocks")
            before = len(batch)
            for item in raw if isinstance(raw, list) else []:
                if isinstance(item, dict) and not session_matches_or_unlabelled(item, latest_td):
                    continue
                add(code, name, item.get("symbol") if isinstance(item, dict) else item, "jx")
            if code and len(batch) > before:
                valid_themes.add(code)
        if len(valid_themes) < MIN_VALID_THEME_ROWS:
            if rows:
                logger.warning(
                    "Skipped theme_kpl_members write for %s: only %d valid themes (< %d)",
                    latest_td, len(valid_themes), MIN_VALID_THEME_ROWS,
                )
            batch.clear()
    if batch:
        db.executemany(
            """INSERT OR REPLACE INTO theme_kpl_members (trade_date,theme_code,symbol,theme_name,source)
               VALUES (?,?,?,?,?)""",
            list(batch.values()),
        )
    return len(batch)
