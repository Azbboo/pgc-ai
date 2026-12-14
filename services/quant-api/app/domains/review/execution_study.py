"""A retrospective close-price comparison, never a trade, order or return estimate."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from math import isfinite
from typing import Any

from fastapi import HTTPException

from app.domains.market import completed, sessions
from app.domains.review import personal_trades as journal
from app.domains.review.trade_cycles import holding_cycle
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _positive(value: Any) -> float | None:
    if value is not None and isfinite(float(value)) and float(value) > 0:
        return float(value)
    return None


def _previous(db: DuckDBClient, symbol: str, day: date, through: date) -> Row | None:
    rows = db.fetchall_dicts(
        """SELECT trade_date,close FROM screener_daily_snapshot WHERE symbol = ?
           AND trade_date < ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 24""",
        [symbol, day, through],
    )
    return next((r for r in rows if sessions.session_day(r["trade_date"])), None)


def _bars(db: DuckDBClient, symbol: str, first: date, through: date) -> list[Row]:
    days = sessions.confirmed_between(first, through)
    if not days:
        return []
    rows = db.fetchall_dicts(
        """SELECT s.trade_date,s.close,s.high,s.low,s.vol,s.amount_yi,s.adj_factor,b.close AS benchmark
           FROM screener_daily_snapshot s
           LEFT JOIN index_benchmark_daily b ON b.trade_date=s.trade_date AND b.symbol='000300.SH'
           WHERE s.symbol=? AND s.trade_date BETWEEN ? AND ?""",
        [symbol, days[0], days[-1]],
    )
    found = {r["trade_date"]: r for r in rows}
    # Retain missing sessions, including whole-market holes in a snapshot import.
    return [{"day": d.isoformat(), **found.get(d, {})} for d in days]


def _gap(f: Row, rows: list[Row]) -> str | None:
    """A delayed purchase must precede any subsequent sale relying on those shares."""
    if f["side"] != "buy":
        return None
    balance = 0
    for later in rows:
        if later["seq"] == f["seq"]:
            continue
        balance += later["quantity"] * (1 if later["side"] == "buy" else -1)
        if balance < 0:
            return later["at"]
    return None


def _available(row: Row, factor: float | None) -> str:
    close = _positive(row.get("close"))
    if not close:
        return "缺少收盘价"
    if not _positive(row.get("vol")) and not _positive(row.get("amount_yi")):
        return "没有可核实的成交量"
    if not factor or not _positive(row.get("adj_factor")):
        return "复权信息缺失"
    if abs(float(row["adj_factor"]) / factor - 1) > 1e-7:
        return "期间有除权变化"
    lower, upper = _positive(row.get("low")), _positive(row.get("high"))
    if not lower or not upper or not lower <= close <= upper:
        return "当日价格范围异常"
    if lower == upper:
        return "全天单一价位，无法核实成交条件"
    return ""


def _marks(cycle: list[Row], bars: list[Row]) -> Row:
    """Closing marked P&L for this cycle, including previous partial sales, until the last held day."""
    cash = Decimal(0)
    index = qty = missing = 0
    observations: list[Row] = []
    initial = _positive(bars[0].get("adj_factor")) if bars and bars[0]["day"] == cycle[0]["at"][:10] else None
    for bar in bars:
        while index < len(cycle) and cycle[index]["at"] <= bar["day"] + "T15:00:00":
            row = cycle[index]
            quantity = row["quantity"] if row["side"] == "buy" else -row["quantity"]
            qty += quantity
            cash -= Decimal(str(row["price"])) * quantity + Decimal(str(row["fee"] or 0))
            index += 1
        if not qty and index == len(cycle):
            break
        if not qty:
            continue
        if _available(bar, initial):
            missing += 1
            continue
        pnl = cash + Decimal(str(bar["close"])) * qty
        observations.append({"day": bar["day"], "value": journal._money(pnl)})
    return {
        "observations": len(observations),
        "missing": missing,
        "unknown_fees": sum(f["fee"] is None for f in cycle),
        "high": max(observations, key=lambda o: o["value"], default=None),
        "low": min(observations, key=lambda o: o["value"], default=None),
    }


def execution_study(db: DuckDBClient, owner: str, account: journal.Account, revision: int, seq: int) -> Row:
    holding = holding_cycle(db, owner, account, revision, seq)
    f, cycle = holding.selected, holding.fills
    symbol = f["symbol"]
    if holding.postings:
        raise HTTPException(400, "该轮含期初或股数调整，缺少可比的连续成交口径，暂不作替代测算")
    limit = _gap(f, cycle)
    day = f["at"][:10]
    through = completed.latest(db)
    previous = _previous(db, symbol, date.fromisoformat(day), through) if through else None
    bars = _bars(db, symbol, date.fromisoformat(cycle[0]["at"][:10]), through) if through else []
    anchor = next((b for b in bars if b["day"] == day), {})
    factor, reference = _positive(anchor.get("adj_factor")), _positive(anchor.get("benchmark"))
    alternatives = []
    for b in bars:
        stamp = b["day"] + "T15:00:00"
        if b["day"] < day or (b["day"] == day and f["at"][11:] >= "15:00"):
            continue
        issue = _available(b, factor)
        if limit and stamp[:16] >= limit[:16]:
            issue = "会造成后续卖出时持股不足"
        benchmark = _positive(b.get("benchmark"))
        delta = (benchmark / reference - 1) * 100 if reference and benchmark else None
        alternatives.append(
            {
                "day": b["day"],
                "close": _positive(b.get("close")),
                "issue": issue,
                "benchmark": round(delta, 2) if delta is not None and isfinite(delta) else None,
            }
        )
        if len(alternatives) == 120:
            break
    return {
        "symbol": symbol,
        "through": through.isoformat() if through else None,
        "previous": (
            {"day": str(previous["trade_date"])[:10], "close": _positive(previous["close"])}
            if previous and _positive(previous["close"])
            else None
        ),
        "alternatives": alternatives,
        "cycle": _marks(cycle, bars),
    }
