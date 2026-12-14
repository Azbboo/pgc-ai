"""Bounded cross-sections at domestic closes. No directory or realtime quote fallback."""
from __future__ import annotations

from datetime import date, datetime
from typing import NamedTuple

from app.domains.market import sessions
from app.domains.market.pulse_fields import local_pulses, observed
from app.domains.sector.style import MarketStyle, MarketStylePoint, Observation, above_average, split
from app.storage.duckdb_client import DuckDBClient


class Quote(NamedTuple):
    factor: float
    amount: float | None
    net: float | None
    cap: float | None


def _prices(db: DuckDBClient, days: list[str]) -> dict[str, dict[str, Quote]]:
    quotes: dict[str, dict[str, Quote]] = {d: {} for d in days}
    tables = {r[0] for r in db.fetchall_tuples(
        "SELECT table_name FROM information_schema.tables WHERE table_name IN ('stock_capital_flow_daily','daily_valuation')"
    )}
    flow, cap, joins = "NULL", "NULL", ""
    if "daily_valuation" in tables:
        cap = "v.circ_mv_yi"
        joins += " LEFT JOIN daily_valuation v USING(trade_date,symbol)"
    if "stock_capital_flow_daily" in tables:
        flow = "c.main_net_yi"
        joins += " LEFT JOIN stock_capital_flow_daily c USING(trade_date,symbol)"
    rows = db.fetchall_tuples(
        f"""SELECT cast(q.trade_date AS VARCHAR), upper(q.symbol), q.close/q.prev_close, q.amount_yi, {flow}, {cap}
            FROM screener_daily_snapshot q {joins}
            WHERE q.trade_date BETWEEN ? AND ? AND upper(q.name) NOT LIKE '%ST%' AND q.name NOT LIKE '%退%'
              AND isfinite(q.vol) AND q.vol>0 AND isfinite(q.close) AND q.close>0
              AND isfinite(q.prev_close) AND q.prev_close>0 AND isfinite(q.close/q.prev_close)
            ORDER BY q.trade_date, q.symbol""",
        [days[0], days[-1]],
    )
    for day, symbol, factor, amount, net, cap in rows:
        if day not in quotes or factor <= 0:
            continue
        amount = observed(amount, positive=True)
        net = observed(net)
        if not amount or net is None or abs(net) > amount:
            net = None
        quotes[day][symbol] = Quote(factor, amount, net, observed(cap, positive=True))
    return quotes


def _point(
    days: list[str], quotes: dict[str, dict[str, Quote]], pulse: dict, at: datetime | None,
) -> MarketStylePoint | None:
    day = days[-1]
    rows = quotes[day]
    if not rows:
        return None
    sample = []
    for symbol, quote in rows.items():
        recent = [quotes[d].get(symbol) for d in days[-20:]]
        prior = recent[-2] if len(recent) > 1 else None
        past = [r.amount for r in recent[-6:-1] if r and r.amount]
        trend = None
        if len(recent) == 20 and recent[0] is not None:
            trend = above_average([r.factor if r else None for r in recent[1:]])
        sample.append(Observation(
            change=quote.factor-1, amount=quote.amount, prior=prior.amount if prior else None,
            trend=trend, turnover=sum(past)/5 if len(past) == 5 else None,
            capitalization=prior.cap if prior else None, net=quote.net,
        ))

    def count(key: str) -> int | None:
        value = pulse.get(key)
        return int(value) if value is not None and value >= 0 and value == int(value) else None

    return MarketStylePoint(
        day=day, archived=at is not None, published_at=at.isoformat() if at else None,
        size=len(sample), advancing=sum(x.change>0 for x in sample), declining=sum(x.change<0 for x in sample),
        tested=sum(x.trend is not None for x in sample), above=sum(x.trend is True for x in sample),
        limit_up=count("zt"), limit_down=count("dt"), boards=count("ceil"),
        turnover=split(sample, "turnover"), capitalization=split(sample, "capitalization"),
    )


def _rebuild(
    db: DuckDBClient, requested: list[str], *, at: datetime | None = None,
) -> dict[str, MarketStylePoint | None]:
    if not requested:
        return {}
    days = sessions.recent_sessions(requested[-1], 29 if len(requested) > 1 else 20)
    quotes = _prices(db, days)
    pulses = {p["iso"]: p for p in local_pulses(db, 32, until=days[-1])}
    return {day: _point(days[:i+1], quotes, pulses.get(day, {}), at) for i, day in enumerate(days) if day in requested}


def style_at_close(db: DuckDBClient, at: datetime) -> dict | None:
    day = at.date().isoformat()
    point = _rebuild(db, [day], at=at)[day]
    return point.model_dump() if point else None


def market_style(db: DuckDBClient, day: date) -> MarketStyle:
    from app.domains.sector.archive import _read

    iso = day.isoformat()
    result = MarketStyle(day=iso, state="unknown", points=[], days=[])
    if day.year not in sessions.CONFIRMED:
        return result
    if not sessions.session_day(day):
        result.state = "closed"
        return result
    if day > sessions.closed_through(sessions.now_cn()):
        result.state = "pending"
        return result
    result.days = sessions.recent_sessions(iso, 10)
    archive = _read(db, result.days[0], iso, "STYLE")
    records = _rebuild(db, [d for d in result.days if d not in archive])
    for td in result.days:
        data = archive.get(td)
        item = records.get(td)
        if data and data.get("day") == td and data.get("archived") is True:
            item = MarketStylePoint.model_validate(data)
        result.points.append(item)
    result.state = "ready" if result.points[-1] else "missing"
    return result
