"""Immutable public earnings exhibits. Dates on revised statements are insufficient here."""

from __future__ import annotations

import csv
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from app.config import Settings
from app.domains.us_options.directory import BUILT_IN, Issuer
from app.domains.us_options.trading_clock import NY_TZ


class Filing(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9.:-]{0,15}$")
    cik: str = Field(pattern=r"^[0-9]{10}$")
    accession: str = Field(pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
    document: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,135}\.html?$")
    accepted_et: AwareDatetime
    period_end: date
    fiscal_year: int = Field(ge=1900, le=2200)
    quarter: int = Field(ge=1, le=4)
    revenue: FiniteFloat | None = None
    net_income: FiniteFloat | None = None
    eps_diluted: FiniteFloat | None = None

    @model_validator(mode="after")
    def consistent(self) -> Filing:
        et = self.accepted_et.astimezone(NY_TZ)
        if (
            et.utcoffset() != self.accepted_et.utcoffset()
            or et.date() < self.period_end
            or abs(self.period_end.year - self.fiscal_year) > 1
            or et.strftime("%y") != self.accession[11:13]
            or ".." in self.document
            or any(abs(n) > 1e18 for n in [self.revenue, self.net_income, self.eps_diluted] if n is not None)
        ):
            raise ValueError("披露时间、附件或期间不匹配")
        return self

    @property
    def root(self) -> str:
        return f"https://www.sec.gov/Archives/edgar/data/{int(self.cik)}/{self.accession.replace('-', '')}/"


@lru_cache(maxsize=3)
def read_filings(file: Path) -> tuple[Filing, ...]:
    if not file.is_file() or file.stat().st_size > 10_000_000:
        raise ValueError
    with file.open(encoding="utf-8-sig", newline="") as stream:
        records = tuple(
            Filing.model_validate({k: v or None for k, v in row.items()}) for row in csv.DictReader(stream)
        )
    if not records or len({row.accession for row in records}) != len(records):
        raise ValueError
    return tuple(sorted(records, key=lambda row: row.accepted_et, reverse=True))


def public_reports(issuer: Issuer, settings: Settings, cutoff: datetime) -> tuple[list[Filing], bool]:
    file = BUILT_IN.with_name("filings.csv")
    fallback = False
    try:
        records = read_filings(Path(settings.us_filings_file) if settings.us_filings_file else file)
    except (OSError, ValueError, csv.Error):
        records = read_filings(file)
        fallback = True
    return [
        r for r in records if r.symbol == issuer.symbol and r.cik == issuer.cik and r.accepted_et <= cutoff
    ], fallback
