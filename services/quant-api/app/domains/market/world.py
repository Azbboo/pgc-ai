"""A review-only board of dated closes. Session dates are local to each asset."""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat

from app.config import Settings
from app.domains.market.pulse_fields import local_pulses, observed
from app.domains.market.sessions import CN, closed_through
from app.domains.us_options.directory import archive, daily_history, pool
from app.domains.us_options.earnings_window import prior_session
from app.domains.us_options.trading_clock import NY_TZ, regular_close
from app.storage.duckdb_client import DuckDBClient


class Asset(BaseModel):
    symbol: str
    group: Literal["china", "us", "macro"]
    label: str
    timezone: str
    unit: str
    day: date | None = None
    price: float | None = None
    pct: float | None = None
    at: datetime | None = None
    source: str | None = None
    url: str | None = None
    proxy: bool = False
    eligible: bool = False


class Supplemental(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str
    day: date
    reported: AwareDatetime
    price: FiniteFloat = Field(gt=0, le=1e10)
    previous: FiniteFloat | None = Field(default=None, gt=0.000001, le=1e10)
    source: str = Field(min_length=1, max_length=48)
    url: str = Field(min_length=10, max_length=500)


EXTERNAL = (
    ("HSI", "恒生指数", "Asia/Hong_Kong", "点"),
    ("N225", "日经平均", "Asia/Tokyo", "点"),
    ("DXY", "美元指数", "America/New_York", "点"),
    ("USDCNH", "美元兑离岸人民币", "Asia/Hong_Kong", "元"),
    ("WTI", "美原油结算", "America/New_York", "美元/桶"),
)


def supplemental(asset: Asset, row: Supplemental, now: datetime) -> None:
    url = urlsplit(row.url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or "\\" in row.url
    ):
        return
    at = row.reported.astimezone(ZoneInfo(asset.timezone))
    if (
        at > now
        or row.day > at.date()
        or (asset.at and at <= asset.at)
        or (asset.day and row.day < asset.day)
    ):
        return
    asset.day, asset.at, asset.price, asset.source, asset.url = row.day, at, row.price, row.source, row.url
    asset.pct = round((row.price / row.previous - 1) * 100, 3) if row.previous else None


def external(path: str, now: datetime) -> list[Asset]:
    assets = {s: Asset(symbol=s, label=n, timezone=tz, unit=u, group="macro") for s, n, tz, u in EXTERNAL}
    try:
        if path and Path(path).is_file() and Path(path).stat().st_size < 1_000_000:
            # Read the configured local publication only. Do not fetch any supplied URL.
            with Path(path).open(encoding="utf-8-sig", newline="") as f:
                for raw in csv.DictReader(f):
                    try:
                        row = Supplemental.model_validate({k: v or None for k, v in raw.items()})
                        if row.symbol in assets:
                            supplemental(assets[row.symbol], row, now)
                    except (ValueError, OverflowError):
                        continue
    except (OSError, csv.Error, UnicodeError):
        return [Asset(symbol=s, label=n, timezone=tz, unit=u, group="macro") for s, n, tz, u in EXTERNAL]
    return list(assets.values())


def world(db: DuckDBClient, settings: Settings, now: datetime | None = None) -> list[Asset]:
    now = now or datetime.now(UTC)
    enabled = pool(db)
    us = archive(settings)
    assets = []
    pulses = (
        []
        if settings.allow_market_demo_seed()
        else local_pulses(db, 1, until=closed_through(now).isoformat())
    )
    latest = pulses[-1] if pulses else {}
    for code, name, key in (
        ("000001.SH", "上证指数", "shPct"),
        ("399006.SZ", "创业板指", "cyPct"),
        ("000688.SH", "科创五十", "kcPct"),
    ):
        priced = latest.get("shClose") if key == "shPct" else None
        pct = latest.get(key)
        day = latest["iso"] if priced or pct is not None else None
        assets.append(
            Asset(
                symbol=code,
                label=name,
                group="china",
                timezone=CN.key,
                unit="点",
                price=priced,
                pct=pct,
                day=day,
                source="本地指数日档" if day else None,
            )
        )
    for symbol, label in (
        ("SPY", "标普五百基金"),
        ("QQQ", "纳指一百基金"),
        ("IWM", "罗素两千基金"),
        ("TLT", "长期美债基金"),
        ("GLD", "黄金基金"),
        ("VIX", "波动率指数"),
    ):
        index = symbol == "VIX"
        item = Asset(
            symbol=symbol,
            label=label,
            group="us",
            timezone=NY_TZ.key,
            unit="点" if index else "美元",
            proxy=not index,
            eligible=symbol in enabled,
        )
        rows = daily_history(us, symbol, now, limit=2) if item.eligible or index else []
        if rows:
            day = date.fromisoformat(rows[-1].day)
            item.day = day
            item.price = rows[-1].close
            item.at = regular_close(rows[-1].day)
            item.source = "美股收盘档案"
            if len(rows) > 1 and rows[0].day == prior_session(day).isoformat():
                item.pct = observed(round((rows[-1].close / rows[0].close - 1) * 100, 4))
        assets.append(item)
    return [*assets, *external(settings.world_closes_file, now)]
