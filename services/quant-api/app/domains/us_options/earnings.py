"""Release-time research, isolated from current-only revised results and estimates."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel

from app.config import Settings
from app.connectors.us_market.massive_reference import fetch_us_financials
from app.connectors.us_market.us_events_calendar import fetch_us_earnings_calendar
from app.domains.market.pulse_fields import observed
from app.domains.us_options.directory import Issuer, archive, find
from app.domains.us_options.earnings_window import Window, reaction
from app.domains.us_options.filings import Filing, public_reports
from app.domains.us_options.trading_clock import NY_TZ
from app.storage.duckdb_client import DuckDBClient


class Report(BaseModel):
    release: Filing
    source_url: str
    index_url: str
    window: Window
    previous_id: str | None = None
    revenue_yoy: float | None = None
    earnings_change: float | None = None


class RevisedQuarter(BaseModel):
    fiscal_year: str
    period_end: str
    fiscal_period: str
    filing_date: str
    currency: str | None
    revenue: float | None
    net_income: float | None
    eps_diluted: float | None


class Forecast(BaseModel):
    date: str
    hour: str
    eps_estimate: float | None
    revenue_estimate: float | None


class Results(BaseModel):
    issuer: Issuer
    at: AwareDatetime
    historical: bool
    fallback: bool
    releases: list[Report]
    revised: list[RevisedQuarter]
    forecast: list[Forecast]


def read_earnings(
    db: DuckDBClient,
    settings: Settings,
    symbol: str,
    at: datetime | None = None,
    accession: str | None = None,
) -> Results:
    now = datetime.now(UTC)
    if at is not None and (not at.tzinfo or at > now or at.year < 1900):
        raise HTTPException(422, "复盘时间须含时区且不晚于当前时间")
    cutoff = (at or now).astimezone(NY_TZ)
    issuer = find(db, settings, symbol)
    if issuer.access != "core":
        raise HTTPException(403, "当前财报联动仅覆盖启用的核心标的")
    exhibits, fallback = public_reports(issuer, settings, cutoff)
    us = archive(settings) if exhibits else None
    releases = []
    recent = exhibits[:12]
    if accession:
        # A saved plan may point outside the latest 12. Only add a filing visible at this cutoff.
        older = next((r for r in exhibits[12:] if r.accession == accession), None)
        if older:
            recent.append(older)
    for row in recent:
        prev = next(
            (
                r
                for r in exhibits
                if r.fiscal_year == row.fiscal_year - 1
                and r.quarter == row.quarter
                and r.accepted_et < row.accepted_et
                and r.period_end < row.period_end
            ),
            None,
        )
        report = Report(
            release=row,
            source_url=row.root + row.document,
            index_url=row.root + row.accession + "-index.htm",
            window=reaction(us, issuer.symbol, row.accepted_et, cutoff),
        )
        if prev:
            report.previous_id = prev.accession
            if prev.revenue and prev.revenue > 0 and row.revenue is not None:
                report.revenue_yoy = observed(round((row.revenue / prev.revenue - 1) * 100, 3))
            if prev.eps_diluted is not None and row.eps_diluted is not None:
                report.earnings_change = round(row.eps_diluted - prev.eps_diluted, 4)
        releases.append(report)
    # As-of requests never ask current providers for today's view of history.
    revised = []
    forecast = []
    if at is None:
        if issuer.cik:
            revised = [
                row
                for row in fetch_us_financials(issuer.symbol, limit=8, settings=settings)
                if row.get("cik") == issuer.cik
            ]
        calendar = fetch_us_earnings_calendar(issuer.symbol, settings=settings)
        for event in calendar.get("upcoming") or []:
            if isinstance(event, dict) and str(event.get("date", "")) >= cutoff.date().isoformat():
                forecast.append(
                    {k: event.get(k) for k in ("date", "hour", "eps_estimate", "revenue_estimate")}
                )
    return Results(
        issuer=issuer,
        at=cutoff,
        historical=at is not None,
        fallback=fallback,
        releases=releases,
        revised=revised,
        forecast=forecast,
    )
