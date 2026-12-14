"""A domestic reaction uses the target session only. A later available bar is not a substitute."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel

from app.config import Settings
from app.domains.market.link_evidence import Group, Relation, groups, links
from app.domains.market.pulse_fields import local_pulses, observed
from app.domains.market.sessions import CN, CONFIRMED, after_overnight, closed_through
from app.domains.us_options.directory import find
from app.domains.us_options.filings import public_reports
from app.engines.anomaly_space_engine import next_cn_trading_dates
from app.storage.duckdb_client import DuckDBClient


class Target(BaseModel):
    day: date | None
    status: Literal["no_schedule", "pending", "gap", "closed"]
    open_pct: float | None = None
    close_pct: float | None = None
    close: float | None = None
    previous: float | None = None
    # When recorded after the target auction, this can only be a retrospective note.
    retrospective: bool | None = None


def outcome(
    db: DuckDBClient,
    settings: Settings,
    cn: str,
    name: str,
    when: datetime,
    now: datetime,
    saved: datetime | None = None,
) -> Target:
    day = after_overnight(when)
    if not day:
        return Target(status="no_schedule", day=None)
    result = Target(day=day, status="pending")
    if saved:
        result.retrospective = saved >= datetime.combine(day, time(9, 15), CN)
    if day > closed_through(now):
        return result
    result.status = "gap"
    if not cn or settings.allow_market_demo_seed():
        return result
    row = db.fetchone_dict(
        """SELECT name,open,high,low,close,prev_close,pct_chg,vol FROM screener_daily_snapshot
        WHERE symbol=? AND trade_date=?""",
        [cn, day],
    )
    valid = verified(row, name)
    if not valid:
        return result
    gap, pct, close, prev = valid
    result.status = "closed"
    result.open_pct = round(gap, 3)
    result.close_pct = round(pct, 3)
    result.close = close
    result.previous = prev
    return result


def verified(row: dict | None, name: str) -> tuple[float, float, float, float] | None:
    if not row or row["name"] != name:
        return None
    opening, hi, lo, close, prev, vol = (
        observed(row[k], positive=True) for k in ("open", "high", "low", "close", "prev_close", "vol")
    )
    pct = observed(row["pct_chg"])
    if (
        not close
        or not opening
        or not prev
        or not vol
        or not hi
        or not lo
        or pct is None
        or lo > min(opening, close)
        or hi < max(opening, close)
        or abs((close / prev - 1) * 100 - pct) > 0.1
    ):
        return None
    gap = observed((opening / prev - 1) * 100)
    if gap is None:
        return None
    return gap, pct, close, prev


class DailyReaction(BaseModel):
    day: str
    close_pct: float | None
    sh_pct: float | None


def comparison(
    db: DuckDBClient, settings: Settings, asset: Relation, day: date | None, now: datetime
) -> list[DailyReaction]:
    if not day or settings.allow_market_demo_seed():
        return []
    stop = closed_through(now)
    schedule = [
        date.fromisoformat(e["iso"])
        for e in next_cn_trading_dates((day - timedelta(days=21)).isoformat(), 32)
    ]
    if day not in schedule or day > stop:
        return []
    i = schedule.index(day)
    days = [d for d in schedule[max(i - 5, 0) : i + 6] if d <= stop and d.year in CONFIRMED]
    if not days:
        return []
    rows = db.fetchall_dicts(
        """SELECT trade_date,name,open,high,low,close,prev_close,pct_chg,vol
        FROM screener_daily_snapshot WHERE symbol=? AND trade_date BETWEEN ? AND ?""",
        [asset.cn, days[0], days[-1]],
    )
    data = {row["trade_date"]: v[1] for row in rows if (v := verified(row, asset.name))}
    if not data:
        return []
    market = {p["iso"]: p["shPct"] for p in local_pulses(db, 32, until=days[-1].isoformat())}
    return [
        DailyReaction(day=d.isoformat(), close_pct=data.get(d), sh_pct=market.get(d.isoformat()))
        for d in days
    ]


class Catalyst(BaseModel):
    accepted: datetime
    caption: str
    source_url: str
    accession: str
    response: Target
    series: list[DailyReaction]


class Dossier(BaseModel):
    link: Relation
    us_name: str
    available: bool
    related: list[Group]
    catalyst: Catalyst | None


def mapping(db: DuckDBClient, settings: Settings, now: datetime, us: str = "", cn: str = "") -> list[Dossier]:
    paths = []
    for link in links(db, settings, now):
        if (us and link.us != us.strip().upper()) or (cn and link.cn != cn.strip().upper()):
            continue
        issuer = find(db, settings, link.us)
        catalyst = None
        if issuer.access == "core":
            rows, _ = public_reports(issuer, settings, now)
            # Never suggest an earlier event could have been read through evidence not yet published.
            filing = next((r for r in rows if r.accepted_et.astimezone(CN).date() > link.day), None)
            if filing:
                catalyst = Catalyst(
                    accepted=filing.accepted_et,
                    caption=f"{filing.fiscal_year} 财年第{filing.quarter}季业绩",
                    source_url=filing.root + filing.document,
                    accession=filing.accession,
                    series=comparison(db, settings, link, after_overnight(filing.accepted_et), now),
                    response=outcome(db, settings, link.cn, link.name, filing.accepted_et, now),
                )
        paths.append(
            Dossier(
                link=link,
                us_name=issuer.name_cn or link.us,
                available=issuer.access == "core",
                related=groups(db, link.cn, now),
                catalyst=catalyst,
            )
        )
    return paths
