"""Eligibility and provenance of observations for the option flow desk."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.us_options.observations import NY, chain
from app.engines.us_options.flow_detector import detect_flow_from_snapshot_delta, parse_occ_symbol

Row = dict[str, Any]


def instant(value: object) -> datetime | None:
    try:
        if isinstance(value, str):
            dt = datetime.fromisoformat(value)
            return dt.astimezone(NY) if dt.tzinfo else None
    except (OverflowError, ValueError):
        pass
    return None


def _read_price(record: Row, start: datetime, end: datetime) -> tuple[float, str] | None:
    trade = instant(record.get("traded_at"))
    when = instant(record.get("quoted_at"))
    # A previous day's last print is not a reference price for this increase.
    if trade and start < trade <= end and record.get("last"):
        return record["last"], "last"
    if when and start < when <= end and record.get("mid"):
        return record["mid"], "mid"
    return None


def snapshot_events(before: Row, after: Row, now: datetime) -> list[Row]:
    return snapshot_update(before, after, now)[0]


def snapshot_update(before: Row, after: Row, now: datetime) -> tuple[list[Row], Row]:
    """Return publishable changes and the next private comparison baseline."""
    symbol, expiry = after.get("underlying"), after.get("expiration")
    prior = {k: v for k, v in after.items() if k != "_volume_floor"}
    if not symbol or not isinstance(expiry, str) or not now.tzinfo:
        return [], prior
    if any(
        before.get(key) != after.get(key)
        for key in ("source_mode", "underlying", "expiration", "delay_minutes", "is_delayed")
    ):
        return [], prior
    mode, delayed = after.get("source_mode"), after.get("is_delayed")
    delay = _count(after.get("delay_minutes"))
    if not (
        mode == "advanced_live" and delayed is False and delay == 0
        or mode == "starter_delayed" and delayed is True and delay is not None and 0 < delay < 1440
    ):
        return [], prior
    start, end = instant(before.get("as_of")), instant(after.get("as_of"))
    if not start or not end or start.date() != end.date() or not start < end <= start + timedelta(minutes=30):
        return [], prior
    if (
        now.astimezone(NY).date() != end.date()
        or end > now
        or now - end > timedelta(minutes=delay + 3)
        or end.date().isoformat() > expiry
    ):
        return [], prior
    left, right = (chain(item, symbol, expiry) for item in (before, after))
    if left["trade_date"] != right["trade_date"] or right["trade_date"] != end.date().isoformat():
        return [], prior
    previous = {c["occ_symbol"]: c for c in left["contracts"] if c.get("volume") is not None}
    # A downward correction must not turn the recovery to the old count into a new block.
    # A missing leg is also a broken interval. Resume only after two comparable readings.
    floors = dict(before.get("_volume_floor") or {})
    for code, leg in previous.items():
        floors[code] = max(leg["volume"], floors.get(code, 0))
    for c in right["contracts"]:
        code = c["occ_symbol"]
        floor = floors.get(code, 0)
        if code in previous and previous[code]["volume"] < floor:
            previous.pop(code)
        if c["volume"] is not None and c["volume"] >= floor:
            floors.pop(code, None)
    if floors:
        prior["_volume_floor"] = floors
    changes = {}
    prices = {}
    for c in right["contracts"]:
        code = c["occ_symbol"]
        old = previous.get(code)
        if not old or c.get("volume") is None or c["volume"] <= old["volume"]:
            continue
        price = _read_price(c, start, end)
        if not price:
            continue
        prices[code] = price[1]
        changes[code] = {**c, "last_price": price[0]}
    events = detect_flow_from_snapshot_delta(
        list(previous.values()),
        list(changes.values()),
        ts=end.isoformat(),
        min_notional_usd=25_000,
        is_delayed=after.get("is_delayed", True),
    )
    result = []
    for event in events:
        code = event.option_symbol
        oi = changes[code]["open_interest"]
        result.append(
            {
                **event.model_dump(),
                "ts": end.isoformat(),
                "interval_start": start.isoformat(),
                "reported_at": now.isoformat(),
                "observations": "snapshot",
                "previous_volume": previous[code]["volume"],
                "open_interest": oi,
                "reference": prices[code],
                "source_mode": after["source_mode"],
                "flow_tag": event.flow_tag if oi is not None else "SNAPSHOT_SPIKE",
                "side_sentiment": "NEUTRAL",
                "delay_minutes": delay,
                "dte": (datetime.fromisoformat(expiry).date() - end.date()).days,
                "min_size": 10,
                "min_notional": 25000,
            }
        )
    return result, prior


def _count(raw: object) -> int | None:
    n = observed(raw)
    return int(n) if n is not None and 0 <= n <= 2**53 - 1 and n.is_integer() else None


def normalize(raw: Row, source_mode: str | None = None) -> Row | None:
    code = str(raw.get("option_symbol") or raw.get("occ_symbol") or "").strip().upper()
    meta = parse_occ_symbol(code)
    ident = str(raw.get("event_id") or "").strip()
    at = instant(raw.get("ts"))
    amount = observed(raw.get("notional_usd"), raw.get("notional"), positive=True)
    units = _count(raw.get("size"))
    if not meta or not at or not ident or not amount or not units:
        return None
    symbol, expiry, kind, strike = meta
    if (
        symbol != raw.get("underlying")
        or kind != raw.get("option_type")
        or expiry != raw.get("expiration")
        or at.date().isoformat() > expiry
        or strike != observed(raw.get("strike"))
    ):
        return None
    agg = raw.get("aggressor")
    tag = raw.get("flow_tag")
    inferred = agg == "SNAPSHOT_DELTA" or tag == "SNAPSHOT_SPIKE"
    explicit = not inferred and agg in ("BUY_ASK", "SELL_BID", "MID")
    kind_of_data = "snapshot" if inferred else "prints" if explicit else "unknown"
    if raw.get("observations") not in (None, "", kind_of_data):
        return None
    if explicit and (raw.get("previous_volume") is not None or raw.get("interval_start")):
        return None
    direction = raw.get("side_sentiment")
    if direction not in ("BULLISH", "BEARISH") or not explicit:
        direction = "NEUTRAL"
    volume = _count(raw.get("volume"))
    oi = _count(raw.get("open_interest"))
    has_oi = volume is not None and oi is not None
    before = instant(raw.get("interval_start"))
    previous = _count(raw.get("previous_volume"))
    if inferred and (before is not None or previous is not None):
        if (
            before is None
            or previous is None
            or before.date() != at.date()
            or not before < at <= before + timedelta(minutes=30)
            or previous + units != volume
        ):
            return None
    if not inferred:
        before = previous = None
    reported = instant(raw.get("reported_at"))
    if raw.get("reported_at") and (not reported or reported < at):
        return None
    if source_mode and raw.get("source_mode") not in (None, "", source_mode):
        return None
    origin = source_mode or raw.get("source_mode")
    delayed = origin != "advanced_live" or raw.get("is_delayed") is not False
    source = origin if origin in ("advanced_live", "starter_delayed", "historical") else "unverified"
    return {
        "event_id": ident,
        "ts": at.isoformat(),
        "underlying": symbol,
        "option_symbol": code,
        "occ_symbol": code,
        "option_type": kind,
        "strike": strike,
        "expiration": expiry,
        "dte": (datetime.fromisoformat(expiry).date() - at.date()).days,
        **{k: observed(raw.get(k), positive=True) for k in ("last_price", "bid", "ask", "iv")},
        "size": units,
        "notional_usd": round(amount, 2),
        "volume": volume,
        "open_interest": oi,
        "vol_oi_ratio": round(volume / oi, 4) if has_oi and oi else None,
        "vol_gt_oi": bool(has_oi and volume > oi),
        "side_sentiment": direction,
        "aggressor": agg if explicit else "SNAPSHOT_DELTA" if inferred else "UNKNOWN",
        "flow_tag": tag if tag in ("UNUSUAL_VOL", "SNAPSHOT_SPIKE", "SWEEP", "BLOCK") else "UNKNOWN",
        "observations": kind_of_data,
        "source_mode": source,
        "reference": raw.get("reference")
        if inferred and raw.get("reference") in ("last", "mid")
        else "trade"
        if explicit
        else "unknown",
        "is_delayed": delayed,
        "delay_minutes": (_count(raw.get("delay_minutes")) or 0) if delayed else 0,
        "interval_start": before.isoformat() if before else None,
        "previous_volume": previous,
        "reported_at": reported.isoformat() if reported and reported >= at else None,
        "min_size": _count(raw.get("min_size")),
        "min_notional": observed(raw.get("min_notional"), positive=True),
    }
