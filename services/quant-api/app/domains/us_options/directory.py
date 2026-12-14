"""Disclosure subjects and market-data rights have separate lifecycles."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.config import Settings
from app.domains.market.pulse_fields import observed
from app.domains.us_options.trading_clock import NY_TZ, is_us_market_holiday, regular_close
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient, get_us_duckdb

BUILT_IN = Path(__file__).resolve().parents[2] / "resources" / "us" / "issuers.csv"
RETRIEVED = "2026-12-13"
Row = dict[str, str]


class Issuer(BaseModel):
    symbol: str
    cik: str | None
    name: str
    name_cn: str
    sector: str
    exchange: str
    access: Literal["core", "eod", "directory"]


class SearchResults(BaseModel):
    rows: list[Issuer]
    total: int
    size: int
    retrieved: str
    source: Literal["public", "configured", "fallback"]


class Daily(BaseModel):
    day: str
    close: float


class IssuerArchive(BaseModel):
    issuer: Issuer
    history: list[Daily]


@dataclass(frozen=True)
class Listing:
    name: str
    cik: str
    exchange: str
    search: str


@lru_cache(maxsize=4)
def _load(filename: Path) -> dict[str, Listing]:
    if not filename.is_file() or filename.stat().st_size > 10_000_000:
        raise ValueError
    items: dict[str, Listing] = {}
    with filename.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            symbol, name, cik, exchange = (
                str(row.get(k) or "").strip() for k in ("Ticker", "Name", "CIK", "Exchange")
            )
            if (
                not re.fullmatch(r"[A-Z0-9][A-Z0-9.:-]{0,15}", symbol)
                or symbol in items
                or not re.fullmatch(r"[0-9]{10}", cik)
                or not 0 < len(name) <= 250
                or len(exchange) > 50
                or any(ord(c) < 32 for c in name + exchange)
                or len(items) >= 100000
            ):
                raise ValueError
            items[symbol] = Listing(
                name, cik, "" if exchange in {"None", "N/A"} else exchange, f"{name} {cik}".casefold()
            )
    if not items:
        raise ValueError
    return items


def directory(
    settings: Settings,
) -> tuple[dict[str, Listing], str, Literal["public", "configured", "fallback"]]:
    if settings.us_directory_file:
        try:
            day = date.fromisoformat(settings.us_directory_as_of)
            if day > datetime.now(NY_TZ).date():
                raise ValueError
            return _load(Path(settings.us_directory_file)), day.isoformat(), "configured"
        except (OSError, ValueError, csv.Error):
            return _load(BUILT_IN), RETRIEVED, "fallback"
    return _load(BUILT_IN), RETRIEVED, "public"


def pool(db: DuckDBClient) -> dict[str, Row]:
    return {
        r["symbol"]: r
        for r in db.fetchall_dicts(
            "SELECT symbol,name_cn,sector FROM us_universe_symbols WHERE enabled = TRUE ORDER BY sort_order, symbol"
        )
    }


def research_permissions(settings: Settings) -> set[str]:
    return {s.strip().upper() for s in settings.us_research_eod.split(",") if s.strip()}


def _issuer(symbol: str, item: Listing | None, core: Row | None, licensed: set[str]) -> Issuer:
    return Issuer(
        symbol=symbol,
        cik=item.cik if item else None,
        name=item.name if item else "",
        name_cn=str((core or {}).get("name_cn") or ""),
        exchange=item.exchange if item else "",
        sector=str((core or {}).get("sector") or ""),
        access="core" if core else "eod" if item and f"{symbol}@{item.cik}" in licensed else "directory",
    )


def find(db: DuckDBClient, settings: Settings, symbol: str) -> Issuer:
    sym = symbol.strip().upper()
    item = directory(settings)[0].get(sym)
    core = pool(db).get(sym)
    if not item and not core:
        raise HTTPException(404, "未找到该代码，请核对证券目录")
    return _issuer(sym, item, core, research_permissions(settings))


def search(db: DuckDBClient, settings: Settings, q: str, offset: int = 0, limit: int = 30) -> SearchResults:
    items, retrieved, source = directory(settings)
    eligible = pool(db)
    licensed = research_permissions(settings)
    key = " ".join(q.split()).casefold()
    code = key.upper()
    results: list[tuple[int, str]] = []
    for symbol in dict.fromkeys([*eligible, *items]):
        item = items.get(symbol)
        if not key:
            rank = 0 if symbol in eligible else 1
        elif symbol == code:
            rank = 0
        elif symbol.startswith(code):
            rank = 1
        elif (
            symbol in eligible
            and key in f"{eligible[symbol]['name_cn']} {eligible[symbol]['sector']}".casefold()
        ):
            rank = 2
        elif item and key in item.search:
            rank = 3
        elif code in symbol:
            rank = 4
        else:
            continue
        results.append((rank, symbol))
    results.sort(key=lambda r: r[0])
    rows = [
        _issuer(sym, items.get(sym), eligible.get(sym), licensed)
        for _, sym in results[offset : offset + limit]
    ]
    return SearchResults(rows=rows, total=len(results), size=len(items), retrieved=retrieved, source=source)


def archive(settings: Settings) -> UsDuckDBClient | None:
    # A research lookup never bootstraps a new market database.
    if not settings.resolved_us_duckdb_path().is_file():
        return None
    try:
        return get_us_duckdb(settings)
    except Exception:
        return None


def daily_history(us: UsDuckDBClient | None, symbol: str, cutoff: datetime, limit: int = 120) -> list[Daily]:
    if us is None:
        return []
    try:
        rows = us.fetchall_dicts(
            "SELECT trade_date,close FROM us_underlying_daily WHERE symbol=? AND trade_date<=? "
            "ORDER BY trade_date DESC LIMIT ?",
            [symbol, cutoff.astimezone(NY_TZ).date(), limit + 1],
        )
    except Exception:
        return []
    history = []
    for row in rows:
        value = observed(row.get("close"), positive=True)
        try:
            day = date.fromisoformat(str(row["trade_date"])[:10])
        except ValueError:
            continue
        if (
            value
            and day.weekday() < 5
            and not is_us_market_holiday(day)
            and regular_close(day.isoformat()) <= cutoff
        ):
            history.append(Daily(day=day.isoformat(), close=value))
    return list(reversed(history[:limit]))


def historical(db: DuckDBClient, settings: Settings, symbol: str, cik: str) -> IssuerArchive:
    issuer = find(db, settings, symbol)
    if not issuer.cik or issuer.cik != cik or issuer.access != "eod":
        raise HTTPException(403, "该代码或申报人不在收盘资料授权范围内")
    return IssuerArchive(
        issuer=issuer, history=daily_history(archive(settings), issuer.symbol, datetime.now(NY_TZ))
    )
