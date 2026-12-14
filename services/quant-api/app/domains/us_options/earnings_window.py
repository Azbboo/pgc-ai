"""Adjacent regular sessions and same-strike, same-expiry closing observations."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel

from app.domains.market.pulse_fields import observed
from app.domains.us_options.observations import contract
from app.domains.us_options.trading_clock import NY_TZ, is_us_market_holiday, regular_close, regular_end
from app.storage.us_duckdb_client import UsDuckDBClient


class Pair(BaseModel):
    strike: float
    expiration: date
    call_mid: float
    put_mid: float
    premium_pct: float
    iv_pct: float | None


class Window(BaseModel):
    session: Literal["before", "during", "after", "closed"]
    prior_day: date
    reaction_day: date
    prior: float | None = None
    after: float | None = None
    pct: float | None = None
    before_options: Pair | None = None
    after_options: Pair | None = None
    settled: bool


def prior_session(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5 or is_us_market_holiday(day):
        day -= timedelta(days=1)
    return day


def adjacent(accepted: datetime, cutoff: datetime) -> Window:
    at = accepted.astimezone(NY_TZ)
    day = at.date()
    session: Literal["before", "during", "after", "closed"]
    if day.weekday() >= 5 or is_us_market_holiday(day):
        session = "closed"
    elif at.time() < time(9, 30):
        session = "before"
    elif at.time() < regular_end(day):
        session = "during"
    else:
        session = "after"
        day += timedelta(days=1)
    while day.weekday() >= 5 or is_us_market_holiday(day):
        day += timedelta(days=1)
    return Window(
        session=session,
        prior_day=prior_session(day),
        reaction_day=day,
        settled=regular_close(day.isoformat()) <= cutoff,
    )


def closing_pair(
    us: UsDuckDBClient, symbol: str, day: date, through: date, spot: float, match: Pair | None = None
) -> Pair | None:
    if not 0.000001 <= spot <= 1e10:
        return None
    rows = us.fetchall_dicts(
        """SELECT underlying, occ_symbol, expiration, contract_type, strike, bid, ask, implied_volatility
        FROM us_option_chain_eod WHERE underlying=? AND trade_date=? AND expiration BETWEEN ? AND ?
        ORDER BY expiration ASC, strike ASC LIMIT 12000""",
        [
            symbol,
            day,
            match.expiration if match else through,
            match.expiration if match else through + timedelta(days=45),
        ],
    )
    strikes: dict[tuple[date, float], dict[str, dict]] = {}
    for row in rows:
        kind = str(row.get("contract_type") or "").lower()
        if kind not in ("call", "put"):
            continue
        exp = str(row["expiration"])[:10]
        leg = contract({**row, "expiration": exp, "contract_type": kind}, symbol, exp, kind)
        if not leg or not leg["strike"] or match and leg["strike"] != match.strike:
            continue
        key = (date.fromisoformat(exp), leg["strike"])
        sides = strikes.setdefault(key, {})
        sides[kind] = leg if kind not in sides else {}
    if not strikes:
        return None
    # Never substitute another, farther strike to manufacture a two-sided market.
    (expiry, strike), sides = min(strikes.items(), key=lambda t: (t[0][0], abs(t[0][1] - spot), t[0][1]))
    call = sides.get("call", {})
    put = sides.get("put", {})
    c, p = call.get("mid"), put.get("mid")
    if not c or not p or max(c, p) > 1e10:
        return None
    civ, piv = call.get("iv"), put.get("iv")
    iv = round((civ + piv) * 50, 3) if civ and piv and max(civ, piv) <= 100 else None
    return Pair(
        strike=strike,
        expiration=expiry,
        call_mid=c,
        put_mid=p,
        premium_pct=round((c + p) / spot * 100, 4),
        iv_pct=iv,
    )


def reaction(us: UsDuckDBClient | None, symbol: str, accepted: datetime, cutoff: datetime) -> Window:
    result = adjacent(accepted, cutoff)
    if us is None:
        return result
    try:
        rows = us.fetchall_dicts(
            "SELECT trade_date,close FROM us_underlying_daily WHERE symbol=? AND trade_date BETWEEN ? AND ?",
            [symbol, result.prior_day, result.reaction_day if result.settled else result.prior_day],
        )
        prices = {str(r["trade_date"]): observed(r["close"], positive=True) for r in rows}
        result.prior = prices.get(result.prior_day.isoformat())
        if result.settled:
            result.after = prices.get(result.reaction_day.isoformat())
        if result.prior and result.after:
            result.pct = observed(round((result.after / result.prior - 1) * 100, 4))
        if result.prior:
            result.before_options = closing_pair(
                us, symbol, result.prior_day, result.reaction_day, result.prior
            )
        if result.before_options and result.after:
            result.after_options = closing_pair(
                us, symbol, result.reaction_day, result.reaction_day, result.after, result.before_options
            )
    except Exception:
        # Missing partitions must not erase independently verified evidence.
        return result
    return result
