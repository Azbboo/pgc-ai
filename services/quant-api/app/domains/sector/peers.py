"""A dated peer basket, aligned on confirmed sessions and its own public evidence."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, time
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.domains.market import sessions
from app.domains.monitor.preferences import stamp
from app.domains.sector.archive import archived_stocks, read_closes, read_minutes, role_changes
from app.domains.sector.connections import linked_ids, source_link
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.domains.sector.minutes import imported_returns
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]


class Bulletin(BaseModel):
    title: str
    source: str
    url: str
    published: str
    first_seen: str
    symbols: list[str]


class PeerPoint(BaseModel):
    change: float | None = None
    cumulative: float | None = None
    shifts: list[str] = Field(default_factory=list)


class PeerRow(BaseModel):
    label: str
    archived: bool
    changes_known: bool
    prices: dict[str, PeerPoint]
    bulletins: list[Bulletin] = Field(default_factory=list)


class PeerHistory(BaseModel):
    trade_date: str
    sector_code: str
    level: str
    symbols: list[str]
    intraday: bool
    observations: list[PeerRow]


def _bulletins(db: DuckDBClient, days: list[str], symbols: list[str]) -> dict[str, list[Bulletin]]:
    """A release after close can first be seen in the following session."""
    events: dict[str, list[Bulletin]] = defaultdict(list)
    if not db.fetch_scalar("SELECT count(*) FROM information_schema.tables WHERE table_name='intel_release_times'"):
        return events
    closes = [datetime.combine(date.fromisoformat(d), time(7)) for d in days]  # UTC
    where = " OR ".join("contains(i.symbols_json, ?)" for _ in symbols)
    records = db.fetchall_dicts(
        f"""SELECT i.title, i.source_name, i.url, i.symbols_json, i.trade_date, t.first_seen, t.released_at
            FROM intel_raw_items i JOIN intel_release_times t
              ON i.item_id=t.item_id AND i.content_hash=t.content_hash
            WHERE i.market='CN_A' AND i.source_tier='PUBLIC_FEED' AND i.trade_date<=?
              AND t.first_seen>=t.released_at AND t.first_seen>? AND t.first_seen<=? AND ({where})
            ORDER BY t.first_seen DESC,i.item_id""", [days[-1], closes[0], closes[-1], *(s[:6] for s in symbols)],
    )
    group = set(symbols)
    for item in records:
        i = max(bisect_left(closes, item["first_seen"]), bisect_left(days, str(item["trade_date"])))
        if not 1 <= i < len(days) or len(events[days[i]]) >= 8:
            continue
        shared = group & {normalize_symbol(s) for s in linked_ids(item["symbols_json"])}
        if shared:
            events[days[i]].append(Bulletin(
                title=item["title"], source=item["source_name"] or "公开消息", url=source_link(item["url"]),
                first_seen=stamp(item["first_seen"]), published=stamp(item["released_at"]), symbols=sorted(shared),
            ))
    return events


def _factors(db: DuckDBClient, dates: list[str], symbols: list[str]) -> dict[str, dict[str, float]]:
    raw = defaultdict(dict)
    for td, sym, value in db.fetchall_tuples(
        """SELECT trade_date, symbol, close/prev_close FROM screener_daily_snapshot
           WHERE trade_date BETWEEN ? AND ? AND symbol IN (SELECT unnest(?))
             AND close>0 AND prev_close>0 AND vol>0 AND isfinite(vol)
             AND isfinite(close) AND isfinite(prev_close) AND isfinite(close/prev_close)""",
        [dates[0], dates[-1], symbols],
    ):
        raw[str(td)][sym] = value
    return raw


def _changes(before: Row | None, today: Row | None) -> dict[str, list[str]] | None:
    if not before or not today or today["decision"]["version"] != before["decision"]["version"]:
        return None
    changes: dict[str, list[str]] = defaultdict(list)
    for trend, label in [(False, "短线"), (True, "趋势")]:
        for item in role_changes(today, before, trend=trend):
            changes[item["symbol"]].append(item["change"] + label + "前五")
    return changes


def _daily(
    db: DuckDBClient, td: str, level: str, code: str, symbols: list[str], window: int,
) -> list[PeerRow]:
    dates = sessions.recent_sessions(td, window)
    prior = sessions.prior_session(dates[0])
    inputs = [prior, *dates] if prior else dates
    books = archived_stocks(db, dates, symbols)
    sectors = read_closes(db, inputs[0], td, level, only=code)
    factors = _factors(db, dates, symbols)
    stories = _bulletins(db, inputs, symbols)
    running: dict[str, float | None] = dict.fromkeys(symbols, 1.0)
    observations = []
    for i, day in enumerate(dates):
        previous = dates[i-1] if i else prior
        changes = _changes(sectors.get(previous or "", {}).get(code), sectors.get(day, {}).get(code))
        points = {}
        for s in symbols:
            factor = (books[day].get(s) or {}).get("return_factor") if day in books else factors[day].get(s)
            valid = factor is not None and factor > 0 and math.isfinite(factor*100)
            value = running[s]
            if not valid:
                value = None
            elif value is not None and i:
                value *= factor
                if not math.isfinite(value*100):
                    value = None
            running[s] = value
            points[s] = PeerPoint(
                change=round(100*(factor-1), 2) if valid else None,
                cumulative=round(100*(value-1), 2) if value is not None else None,
                shifts=(changes or {}).get(s, []),
            )
        observations.append(PeerRow(
            label=day, archived=day in books, changes_known=changes is not None, prices=points,
            bulletins=stories.get(day, []),
        ))
    return observations


def _intraday(db: DuckDBClient, td: str, symbols: list[str], archived: bool) -> list[PeerRow]:
    book = read_minutes(db, td) if archived else imported_returns(db, td, set(symbols))
    labels = sorted({mm for s in symbols for mm in book.get(s, {})})
    return [PeerRow(
        label=t, archived=archived, changes_known=False,
        prices={s: PeerPoint(change=book.get(s, {}).get(t)) for s in symbols},
    ) for t in labels]


def peer_history(
    db: DuckDBClient, level: str, code: str, target: date, symbols: list[str], window: int,
) -> PeerHistory:
    if not 2 <= len(symbols) <= 4 or len(set(symbols)) != len(symbols):
        raise HTTPException(422, "请选择两至四只不同的股票")
    if window not in (0, 5, 10, 20, 60):
        raise HTTPException(422, "请选择可用的比较周期")
    if not sessions.session_day(target) or target > sessions.now_cn().date():
        raise HTTPException(422, "该日期没有可用的交易日历或尚未开市")
    td = target.isoformat()
    inp = _load_sector_inputs_from_db(db, days=10, end_trade_date=td)
    definition = (inp.get("definitions", {}).get(level, {}).get(td, {}).get(code) or {})
    if not set(symbols).issubset(definition.get("members", set())):
        raise HTTPException(422, "部分股票不在当日板块名录，请重新选择")
    if not window:
        rows = _intraday(db, td, symbols, td in read_closes(db, td, td, level, only=code))
    else:
        if target > sessions.closed_through(sessions.now_cn()):
            raise HTTPException(422, "该日尚未收盘，请切换当日分时")
        rows = _daily(db, td, level, code, symbols, window)
    return PeerHistory(
        trade_date=td, sector_code=code, level=level, symbols=symbols, intraday=not window, observations=rows,
    )
