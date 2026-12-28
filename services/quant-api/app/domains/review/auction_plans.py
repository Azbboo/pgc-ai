"""Read-only, point-in-time comparison against plans committed before the opening call."""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.domains.auction.time_rules import creation_end
from app.domains.market.sessions import CN, CONFIRMED, domestic_day
from app.storage.duckdb_client import DuckDBClient

from .plan_versions import PlanScenario

Source = Literal["missing", "waiting", "unverified", "mismatch", "frozen", "matched"]
Position = Literal["defense", "target", "inside", "above", "below", "unpriced", "waiting"]


class AuctionExpectation(BaseModel):
    plan_id: str
    generation: int
    confirmed_at: str
    symbol: str
    name: str
    goal: str
    invalidation: str
    main: PlanScenario
    source: Source
    price: float | None
    position: Position
    difference_pct: float | None


class OpeningBook(BaseModel):
    day: date
    cutoff: str
    phase: Literal["before", "auction", "ended", "closed", "unknown"]
    items: list[AuctionExpectation]
    checked: int


def _price(value: Any) -> float | None:
    return float(value) if isinstance(value, (float, int)) and math.isfinite(value) and value > 0 else None


def _prices(
    db: DuckDBClient, day: date, symbols: list[str], start: datetime, now: datetime
) -> dict[str, tuple[Source, float | None]]:
    if not symbols:
        return {}
    slots = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"""SELECT q.symbol, q.m_price, q.auc_amt,q.auc_vol,
        s.open AS day_open FROM daily_auction q
        LEFT JOIN screener_daily_snapshot s ON q.symbol=s.symbol AND s.trade_date=q.trade_date
        WHERE q.trade_date=? AND q.symbol IN ({slots})""",
        [day, *symbols],
    )
    # Read the transaction store separately. Auction quotes are read-only snapshots.
    frozen_symbols = {
        r["symbol"] for r in db.fetchall_dicts(
            f"""SELECT symbol FROM auction_candidates_daily
            WHERE trade_date=? AND is_frozen=TRUE AND symbol IN ({slots})
            AND created_at>=? AND created_at<? AND created_at<=updated_at AND created_at<=?
            AND updated_at>=? AND updated_at<? AND updated_at<=?""",
            [
                day,
                *symbols,
                start,
                creation_end(day),
                now,
                start,
                start + timedelta(minutes=5),
                now,
            ],
        )
    }
    result = {}
    for row in rows:
        code = row["symbol"]
        px = _price(row["m_price"])
        if px is None:
            continue
        opening = _price(row["day_open"]) if now >= start + timedelta(minutes=5) else None
        frozen = code in frozen_symbols
        traded = _price(row["auc_amt"]) is not None and _price(row["auc_vol"]) is not None
        if opening is not None and abs(px - opening) > 0.005:
            result[code] = ("mismatch", None)
        elif not traded:
            result[code] = ("unverified", None)
        elif opening is not None:
            result[code] = ("matched", px)
        elif frozen:
            result[code] = ("frozen", px)
        else:
            result[code] = ("unverified", None)
    return result


def compare(main: PlanScenario, price: float | None) -> tuple[Position, float | None]:
    if price is None:
        return "waiting", None
    pos: Position
    if main.stop and price <= main.stop:
        pos, edge = "defense", main.stop
    elif main.target and price >= main.target:
        pos, edge = "target", main.target
    elif main.low and main.high:
        if main.low <= price <= main.high:
            return "inside", 0.0
        pos, edge = ("below", main.low) if price < main.low else ("above", main.high)
    else:
        return "unpriced", None
    delta = (price / edge - 1) * 100 if edge > 0 else None
    return pos, round(delta, 3) if delta is not None and math.isfinite(delta) else None


def opening_book(db: DuckDBClient, owner: str, day: date, at: datetime | None = None) -> OpeningBook:
    now = (at or datetime.now(UTC)).astimezone(CN)
    if day > now.date():
        raise HTTPException(422, "不可回看未来竞价")
    start = datetime.combine(day, time(9, 15), tzinfo=CN)
    end = start + timedelta(minutes=10)
    limit = min(now, start).astimezone(UTC)
    if day.year not in CONFIRMED or domestic_day(day - timedelta(days=1)) != day:
        phase = "unknown" if day.year not in CONFIRMED else "closed"
        return OpeningBook(day=day, cutoff=limit.isoformat(), phase=phase, items=[], checked=0)
    # A check is not a new terms generation. An archive removes the plan until an explicit restore.
    rows = db.fetchall_dicts(
        """SELECT plan_id,revision,symbol,recorded_at,payload FROM (
              SELECT v.*, ROW_NUMBER() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS pos
              FROM user_plan_versions v WHERE user_id=? AND recorded_at<?
              AND action IN ('save','restore','archive')
           ) eligible WHERE pos=1 AND action<>'archive' ORDER BY recorded_at DESC,plan_id""",
        [owner, limit.replace(tzinfo=None)],
    )
    phase = "before" if now < start else "auction" if now < end else "ended"
    prices = (
        _prices(
            db,
            day,
            sorted({r["symbol"] for r in rows}),
            end.astimezone(UTC).replace(tzinfo=None),
            now.astimezone(UTC).replace(tzinfo=None),
        )
        if now >= end
        else {}
    )
    items = []
    for r in rows:
        data = json.loads(r["payload"])
        terms = data["terms"]
        source, price = prices.get(r["symbol"], ("missing" if now >= end else "waiting", None))
        main = PlanScenario.model_validate(terms["scenarios"][terms["primary"]])
        position, diff = compare(main, price)
        items.append(
            AuctionExpectation(
                plan_id=r["plan_id"],
                generation=r["revision"],
                symbol=r["symbol"],
                name=data["name"],
                confirmed_at=r["recorded_at"].replace(tzinfo=UTC).isoformat(),
                goal=terms["goal"],
                invalidation=terms["invalidation"],
                main=main,
                source=source,
                price=price,
                position=position,
                difference_pct=diff,
            )
        )
    priority = {"defense": 0, "target": 1, "inside": 2, "below": 3, "above": 3, "unpriced": 4, "waiting": 5}
    items.sort(key=lambda a: priority[a.position])
    return OpeningBook(
        day=day,
        cutoff=limit.isoformat(),
        phase=phase,
        items=items,
        checked=sum(item.price is not None for item in items),
    )
