"""Accept only dated, market-hour observations. No fill prices or cached history as rule inputs."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.us_options.flow_evidence import instant
from app.domains.us_options.observations import NY, chain
from app.domains.us_options.quote_timing import observation_time
from app.domains.us_options.trading_clock import get_us_market_session
from app.engines.us_options.flow_detector import parse_occ_symbol

Row = dict[str, Any]


def _dict(value: Any) -> Row:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return {}


def _point(row: Row, when: datetime, px: float, label: str) -> Row:
    return {
        "at": when,
        "price": px,
        "iv": observed(row.get("iv"), row.get("implied_volatility"), positive=True),
        "is_delayed": row["is_delayed"],
        "delay_minutes": int(row.get("delay_minutes") or 0),
        "basis": label,
    }


def _quote(occ: str, row: Row, now: datetime) -> Row | None:
    details = parse_occ_symbol(occ)
    if not details or details[1] < now.date().isoformat():
        return None
    if row.get("underlying", details[0]) != details[0] or row.get("expiration", details[1]) != details[1]:
        return None
    candidates = []
    for field, clock, label in [
        ("mid", "quoted_at", "买卖中间价"),
        ("last", "traded_at", "最近成交"),
        ("price", "timestamp_et", "参考价"),
    ]:
        px = observed(row.get(field), positive=True)
        if not px:
            continue
        when = observation_time(row, row.get(clock), now)
        if when:
            candidates.append(_point(row, when, px, label))
    return max(candidates, key=lambda p: p["at"], default=None)


def observations(
    quotes: Mapping[str, Any], chains: Mapping[str, Any], structures: Mapping[str, Any], now: datetime
) -> tuple[dict[str, Row], dict[str, Row]]:
    points = {}
    walls = {}
    if not now.tzinfo or get_us_market_session(now).session != "REGULAR":
        return points, walls
    now = now.astimezone(NY)
    for key, v in quotes.items():
        r = _dict(v)
        sym = key.strip().upper()
        if parse_occ_symbol(sym):
            if r.get("occ_symbol", sym) != sym:
                continue
            point = _quote(sym, r, now)
            if point:
                points[sym.removeprefix("O:")] = point
        else:
            stamp = observation_time(r, r.get("timestamp_et"), now)
            px = observed(r.get("price"), positive=True)
            if stamp and px and r.get("symbol") == sym:
                points[sym] = _point(r, stamp, px, "正股价")
    for raw in chains.values():
        c = _dict(raw)
        end = observation_time(c, c.get("as_of"), now)
        if not end:
            continue
        sym, expiry = c.get("underlying"), c.get("expiration")
        if not sym or not expiry or expiry < end.date().isoformat():
            continue
        for contract in chain(c, sym, expiry)["contracts"]:
            if contract.get("is_delayed") != c["is_delayed"] or contract.get("delay_minutes") != c.get(
                "delay_minutes"
            ):
                continue
            code = contract["occ_symbol"]
            point = _quote(code, {**contract, "source_mode": c["source_mode"]}, now)
            if point and point["at"] <= end:
                points[code.removeprefix("O:")] = point
    for sym, v in structures.items():
        row = _dict(v)
        px = observed(row.get("spot_price"), positive=True)
        when = observation_time(row, row.get("as_of"), now)
        if not when or not px or row.get("underlying") != sym or not row.get("has_walls"):
            continue
        if not row.get("snapshot_id") or (row.get("expiration") or "") < now.date().isoformat():
            continue
        walls[sym] = {**_point(row, when, px, "同一快照的标的价"), "structure": row}
    return points, walls


def _structure(kind: str, sym: str, point: Row, threshold: float) -> str | None:
    """None means the condition could not be checked. An empty string is a checked non-hit."""
    row = point["structure"]
    spot = point["price"]
    call = observed(row.get("call_wall"), positive=True)
    put = observed(row.get("put_wall"), positive=True)
    ref = observed(row.get("zero_gamma_flip"), positive=True)
    if kind == "GEX_WALL_TOUCH":
        if not call or not put:
            return None
        if call and spot >= max(call, threshold):
            return f"{sym} 标的价 {spot:.2f} 已触及或高于看涨墙位 {call:.2f}"
        if put and spot <= min(put, threshold):
            return f"{sym} 标的价 {spot:.2f} 已触及或低于看跌墙位 {put:.2f}"
        return ""
    before = instant(row.get("prev_at"))
    prev = observed(row.get("prev_spot"), positive=True)
    when = point["at"]
    if (
        not row.get("has_gex")
        or not ref
        or not prev
        or not before
        or before.date() != when.date()
        or not before < when <= before + timedelta(minutes=5)
        or get_us_market_session(before).session != "REGULAR"
    ):
        return None
    if abs(ref - threshold) > max(0.50, threshold * 0.005):
        return ""
    if (prev - ref) * (spot - ref) < 0:
        return f"{sym} 标的价从 {prev:.2f} 变为 {spot:.2f}，穿越本次零伽马翻转位 {ref:.2f}"
    return ""


def hit(rule: Row, point: Row) -> str | None:
    kind = rule["rule_type"]
    sym = rule["symbol"]
    threshold = observed(rule["threshold"], positive=True)
    if not threshold:
        return None
    if "structure" in point:
        return _structure(kind, sym, point, threshold)
    is_iv = "_IV_" in kind
    val = point["iv"] if is_iv else point["price"]
    if not val:
        return None
    above = kind.endswith("_ABOVE")
    if (above and val >= threshold) or (kind.endswith("_BELOW") and val <= threshold):
        label = "隐含波动率" if is_iv else point["basis"]
        fmt = ".2%" if is_iv else ".4f"
        verb = "达到或高于" if above else "达到或低于"
        return f"{sym} {label} {val:{fmt}} {verb}设定值 {threshold:{fmt}}"
    return ""
