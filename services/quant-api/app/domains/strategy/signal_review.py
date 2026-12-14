"""A dated, read-only check of archived signals against the contemporaneous comparison set."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from math import isfinite, prod
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.domains.market import sessions
from app.domains.strategy import tracking
from app.engines.strategy_arena import EMOTION_LABEL_MAP, STRATEGY_BY_ID, get_strategy_track
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Verdict = Literal["hit", "below", "missing", "missed", "new"]
Group = Literal["selected", "hit", "below", "missing", "missed"]
Label = Literal["rise", "three", "five"]
Mode = Literal["due", "new"]


class SignalSource(BaseModel):
    key: str
    name: str
    version: str
    count: int
    blocked: bool | None
    reduced: bool
    paused: bool


class SignalResult(BaseModel):
    symbol: str
    name: str
    verdict: Verdict
    change_pct: float | None
    sources: list[str]
    reasons: list[str]
    missing_day: date | None


class SignalReview(BaseModel):
    day: date
    signal_day: date | None = None
    published_at: datetime | None = None
    settled_at: datetime | None = None
    state: Literal["ready", "calendar", "rest", "pending", "absent", "gap", "inactive", "blocked"]
    mode: Mode
    horizon: int
    target: Label
    stage: str | None = None
    gap_days: list[date] = []
    prior: date | None = None
    strategies: list[SignalSource] = []
    selected: int = 0
    hit: int | None = None
    below: int | None = None
    missing: int | None = None
    mean_pct: float | None = None
    market_mean_pct: float | None = None
    selected_bands: list[int] = []
    market_bands: list[int] = []
    band: int | None = None
    universe: int | None = None
    comparable: int | None = None
    missed: int | None = None
    group: Group
    total: int = 0
    rows: list[SignalResult] = []


def _json(value: Any) -> Row:
    return (json.loads(value) if isinstance(value, str) else value) or {}


def _sessions(day: date, count: int) -> list[date]:
    days = [day]
    for _ in range(count):
        previous = sessions.prior_session(days[-1].isoformat())
        if previous is None:
            return []
        days.append(date.fromisoformat(previous))
    return days[::-1]


def _read(db: DuckDBClient, dates: list[date], now: datetime) -> dict[date, Row]:
    # Raw screen details are only needed for the origin day. Never import live names or prices.
    records = db.fetchall_dicts(
        """SELECT trade_date,published_at,payload,
           CASE WHEN trade_date=? THEN picks END AS original,
           json_extract(picks, '$._comparison') AS comparison
           FROM strategy_close_archive WHERE ruleset=? AND trade_date BETWEEN ? AND ? AND published_at<=?
           ORDER BY trade_date""",
        [dates[0], tracking.RULESET, dates[0], dates[-1], now.astimezone(UTC).replace(tzinfo=None)],
    )
    result = {}
    for record in records:
        dt = record["trade_date"]
        if dt not in dates or not tracking.eligible_release(dt, record["published_at"]):
            continue
        raw = _json(record["original"])
        raw.pop(tracking.COMPARISON, None)
        result[dt] = {
            "as_of": record["published_at"].replace(tzinfo=UTC),
            "base": _json(record["comparison"]),
            "picks": raw,
            "record": _json(record["payload"]),
        }
    return result


def _prior(db: DuckDBClient, day: date, now: datetime) -> date | None:
    rows = db.fetchall_dicts(
        """SELECT trade_date,published_at FROM strategy_close_archive
           WHERE ruleset=? AND trade_date<? AND published_at<=? ORDER BY trade_date DESC LIMIT 60""",
        [tracking.RULESET, day, now.astimezone(UTC).replace(tzinfo=None)],
    )
    return next(
        (r["trade_date"] for r in rows if tracking.eligible_release(r["trade_date"], r["published_at"])), None
    )


def _sources(record: Row, horizon: int) -> list[SignalSource]:
    result = []
    for sid, version in record["versions"].items():
        if sid not in STRATEGY_BY_ID or sid not in record["signals"]:
            continue
        days = version.get("horizon", 10 if get_strategy_track(sid) == "TREND_ROTATION" else 1)
        if days != horizon:
            continue
        policy = version.get("guard", {}).get("level")
        tag = str(version.get("version_tag") or "")
        result.append(
            SignalSource(
                key=sid,
                name=version.get("name") or STRATEGY_BY_ID[sid]["name"],
                version=tag[:32] if re.fullmatch(r"[vV]?\d+(?:\.\d+)*", tag) else "",
                count=len(set(record["signals"][sid])),
                blocked=version.get("stage_blocked"),
                reduced=policy == "reduce",
                paused=policy == "pause",
            )
        )
    return sorted(result, key=lambda x: (-x.count, x.name))


def _factor(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0


def _move(symbol: str, dates: list[date], records: dict[date, Row]) -> tuple[float | None, date | None]:
    factors = []
    for day in dates[1:]:
        if day not in records:
            return None, day
        archive = records[day]
        index = archive["base"]
        value = index.get(symbol)
        if index:
            factor = value[1] if isinstance(value, list) and len(value) == 2 else None
        else:
            # Before the comparison set was recorded only actual forward signals had factors.
            factor = archive["record"]["changes"].get(symbol)
        if not _factor(factor):
            return None, day
        factors.append(factor)
    ratio = prod(factors)
    if not _factor(ratio) or not isfinite(100 * ratio):
        return None, dates[-1]
    return round((ratio - 1) * 100, 5), None


def _band(pct: float) -> int:
    # Symmetric intervals around an exact unchanged bucket. End buckets include ±10%.
    if pct == 0:
        return 0
    distance = 1 + sum(abs(pct) >= edge for edge in [3, 5, 10])
    return distance if pct > 0 else -distance


def _qualifies(pct: float, target: Label) -> bool:
    return pct > 0 if target == "rise" else pct >= (3 if target == "three" else 5)


def _symbol_name(base: Row, symbol: str) -> str:
    pair = base.get(symbol)
    return pair[0] if isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) else ""


def _average(changes: list[float]) -> float | None:
    if not changes:
        return None
    value = sum(p / len(changes) for p in changes)
    return round(value, 3) if isfinite(value) else None


def _settle(
    result: SignalReview,
    dates: list[date],
    archives: dict[date, Row],
    stocks: dict[str, list[SignalSource]],
) -> list[SignalResult]:
    first = archives[dates[0]]
    base = first["base"]
    raw = {
        sid: {p["symbol"]: p for p in picks} for sid, picks in first["picks"].items() if sid in STRATEGY_BY_ID
    }
    outcomes = []
    for symbol, models in stocks.items():
        reasons = []
        name = _symbol_name(base, symbol)
        for model in models:
            pick = raw.get(model.key, {}).get(symbol) or {}
            name = name or pick.get("name", "")
            note = pick.get("reason_brief") or pick.get("signal_tag")
            if note:
                reasons.append(f"{model.name}　{note}")
        pct, gap = None, None
        verdict: Verdict = "new"
        if result.mode == "due":
            pct, gap = _move(symbol, dates, archives)
            verdict = "missing" if pct is None else "hit" if _qualifies(pct, result.target) else "below"
        outcomes.append(
            SignalResult(
                symbol=symbol,
                name=name or symbol[:6],
                verdict=verdict,
                change_pct=pct,
                missing_day=gap,
                sources=[m.name for m in models],
                reasons=reasons,
            )
        )
    if result.mode == "new":
        return outcomes

    changes = [r.change_pct for r in outcomes if r.change_pct is not None]
    result.hit = sum(r.verdict == "hit" for r in outcomes)
    result.below = len(changes) - result.hit
    result.missing = len(outcomes) - len(changes)
    result.mean_pct = _average(changes)
    result.selected_bands = [0] * 9
    for pct in changes:
        result.selected_bands[4 + _band(pct)] += 1
    # Never extrapolate omissions from the subset of stocks tracked by the strategies themselves.
    if result.gap_days or not all(a["base"] for a in archives.values()) or not set(stocks) <= set(base):
        return outcomes
    market = changes.copy()
    result.market_bands = result.selected_bands.copy()
    result.universe = len(base)
    result.comparable = len(changes)
    result.missed = 0
    for symbol in base:
        if symbol in stocks:
            continue
        pct, _ = _move(symbol, dates, archives)
        if pct is None:
            continue
        market.append(pct)
        result.market_bands[4 + _band(pct)] += 1
        result.comparable += 1
        if not _qualifies(pct, result.target):
            continue
        result.missed += 1
        if result.group == "missed":
            outcomes.append(
                SignalResult(
                    symbol=symbol,
                    name=_symbol_name(base, symbol) or symbol[:6],
                    verdict="missed",
                    change_pct=pct,
                    missing_day=None,
                    sources=[],
                    reasons=[],
                )
            )
    result.market_mean_pct = _average(market)
    return outcomes


def review(
    db: DuckDBClient,
    day: date,
    *,
    horizon: int = 1,
    mode: Mode = "due",
    target: Label = "rise",
    strategy: str | None = None,
    group: Group = "selected",
    band: int | None = None,
    offset: int = 0,
    limit: int = 30,
) -> SignalReview:
    if horizon not in (1, 10) or mode == "new" and group != "selected":
        raise HTTPException(422, "请核对观察周期和结果分类")
    if band is not None and (mode == "new" or group != "selected" or abs(band) > 4):
        raise HTTPException(422, "请核对涨跌范围")
    result = SignalReview(
        day=day, state="calendar", horizon=horizon, mode=mode, target=target, group=group, band=band
    )
    now = sessions.now_cn()
    if day.year not in sessions.CONFIRMED:
        return result
    if not sessions.session_day(day):
        result.state = "rest"
        return result
    if day > sessions.closed_through(now):
        result.state = "pending"
        return result
    dates = _sessions(day, horizon if mode == "due" else 0)
    if not dates:
        return result
    result.signal_day = dates[0]
    result.state = "absent"
    if not db.fetch_scalar(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name='strategy_close_archive'"
    ):
        return result
    archives = _read(db, dates, now)
    result.gap_days = [d for d in dates if d not in archives]
    if dates[0] not in archives:
        result.prior = _prior(db, day, now)
        return result
    origin = archives[dates[0]]
    data = origin["record"]
    result.stage = EMOTION_LABEL_MAP.get(data["stage"], "阶段待核")
    result.published_at = origin["as_of"]
    result.settled_at = archives[day]["as_of"] if day in archives and mode == "due" else None
    result.strategies = _sources(data, horizon)
    models = [m for m in result.strategies if not strategy or m.key == strategy]
    if not models:
        result.state = "inactive"
        return result
    stocks: dict[str, list[SignalSource]] = defaultdict(list)
    for model in models:
        for symbol in dict.fromkeys(data["signals"][model.key]):
            stocks[symbol].append(model)
    if not stocks and (all(m.blocked for m in models) or data["stage"] == "unknown"):
        result.state = "blocked"
        return result
    result.state = "gap" if result.gap_days else "ready"
    result.selected = len(stocks)
    rows = _settle(result, dates, archives, stocks)
    rows = [r for r in rows if (r.verdict != "missed" if group == "selected" else r.verdict == group)]
    if band is not None:
        rows = [r for r in rows if r.change_pct is not None and _band(r.change_pct) == band]
    rows.sort(key=lambda r: (r.change_pct is None, -(r.change_pct or 0), -len(r.sources), r.symbol))
    result.total = len(rows)
    result.rows = rows[offset : offset + limit]
    return result
