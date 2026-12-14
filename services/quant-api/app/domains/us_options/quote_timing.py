"""Timing checks shared by paper valuations and personal alerts."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.us_options.flow_evidence import instant
from app.domains.us_options.observations import NY
from app.domains.us_options.trading_clock import get_us_market_session


def timing_issue(row: dict[str, Any], stamp: datetime | None, now: datetime, *, stock: bool = False) -> str:
    """Only equities may use an extended-hours quote. Alerts use the regular session."""
    if row.get("historical") or row.get("source_mode") == "historical":
        return "历史快照"
    if row.get("synthetic_ticks"):
        return "报价待核"
    if not stamp or not stamp.tzinfo or not now.tzinfo or stamp > now:
        return "报价时间待核"
    stamp = stamp.astimezone(NY)
    if stamp.date() != now.astimezone(NY).date():
        return "报价已过时"
    if row.get("trade_date") and row["trade_date"] != stamp.date().isoformat():
        return "报价日期待核"
    session = get_us_market_session(stamp).session
    if session == "CLOSED" or (not stock and session != "REGULAR"):
        return "非交易时段"
    mode = row.get("source_mode")
    lag = observed(row.get("delay_minutes", 0))
    if mode == "advanced_live" and row.get("is_delayed") is False and lag == 0:
        lag = 0
    elif not (
        mode == "starter_delayed"
        and row.get("is_delayed") is True
        and lag
        and 1 <= lag <= 60
        and lag.is_integer()
    ):
        return "报价延迟待核"
    if now - stamp < timedelta(minutes=lag, seconds=-30):
        return "报价延迟待核"
    if now - stamp > timedelta(minutes=lag + 3):
        return "报价已过时"
    return ""


def observation_time(row: dict[str, Any], raw: object, now: datetime) -> datetime | None:
    stamp = instant(raw)
    return None if timing_issue(row, stamp, now) else stamp
