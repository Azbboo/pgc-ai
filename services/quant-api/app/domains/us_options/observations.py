"""Keep source time, contract identity and data coverage explicit in the US workspace."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.market.pulse_fields import observed
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.gex_engine import compute_gex_structure
from app.utils.math_safe import safe_pct_change

Row = dict[str, Any]
NY = ZoneInfo("America/New_York")


def day(raw: object) -> str:
    try:
        if not isinstance(raw, str):
            return ""
        if len(raw) == 10:
            return date.fromisoformat(raw).isoformat()
        value = datetime.fromisoformat(raw)
        return value.astimezone(NY).date().isoformat() if value.tzinfo else ""
    except (ValueError, OverflowError):
        return ""


def quote(raw: Row, bars: list[Row], period: str) -> Row:
    price = observed(raw.get("price"), positive=True)
    prev = observed(raw.get("prev_close"), positive=True)
    state = {**raw}
    stamp = str(raw.get("timestamp_et") or "")
    historical = raw.get("historical") or raw.get("source_mode") == "historical"
    if (not price or raw.get("source_mode") == "unavailable") and bars and period == "day":
        last = bars[-1]
        price = observed(last.get("close"), positive=True)
        if price:
            historical = True
            # A gap in daily bars need not be a consecutive trading session.
            prev = None
            stamp = day(str(last.get("timestamp") or "")[:10])
            state.update(
                timestamp_et=stamp, updated_ts_ms=0, volume=last.get("volume") or 0, unavailable_reason=None
            )
    if historical:
        state.update(
            source_mode="historical",
            is_delayed=True,
            delay_minutes=max(15, int(raw.get("delay_minutes") or 0)),
        )
    state.update(
        trade_date=day(stamp),
        price=price or 0,
        prev_close=prev if price else None,
        change=round(price - prev, 4) if price and prev else None,
        pct_chg=round(safe_pct_change(price, prev, 0.0), 4) if price and prev else None,
    )
    if not price:
        state["source_mode"] = "unavailable"
    return state


def _count(item: Row, key: str) -> int | None:
    if key in (item.get("missing_fields") or []):
        return None
    value = observed(item.get(key))
    if value is None or value < 0 or not value.is_integer() or value > 2**53 - 1:
        return None
    return int(value)


def contract(raw: Row, symbol: str, expiration: str, kind: str) -> Row | None:
    parsed = parse_occ_symbol(str(raw.get("occ_symbol") or ""))
    strike = observed(raw.get("strike"), positive=True)
    if not parsed or parsed != (symbol, expiration, kind, strike):
        return None
    if raw.get("expiration") != expiration or raw.get("underlying") != symbol:
        return None
    if raw.get("contract_type") != kind or raw.get("option_type", kind) != kind:
        return None
    bid, ask = observed(raw.get("bid"), positive=True), observed(raw.get("ask"), positive=True)
    mid = round((bid + ask) / 2, 4) if bid and ask and ask >= bid else None
    iv = observed(raw.get("implied_volatility"), raw.get("iv"), positive=True)
    greeks = {key: observed(raw.get(key)) for key in ("delta", "gamma", "theta", "vega", "break_even")}
    if greeks["gamma"] is not None and greeks["gamma"] < 0:
        greeks["gamma"] = None
    if greeks["delta"] is not None and abs(greeks["delta"]) > 1:
        greeks["delta"] = None
    return {
        **raw,
        **greeks,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "last": observed(raw.get("last"), positive=True),
        "strike": strike,
        "iv": iv,
        "implied_volatility": iv,
        "option_type": kind,
        "volume": _count(raw, "volume"),
        "open_interest": _count(raw, "open_interest"),
    }


def chain(raw: Row, symbol: str, expiration: str) -> Row:
    calls, puts = [], []
    seen = set()
    if (
        raw.get("underlying") == symbol
        and raw.get("expiration") == expiration
        and raw.get("source_mode") != "unavailable"
    ):
        for kind, side in (("call", calls), ("put", puts)):
            for r in raw.get(kind + "s") or []:
                item = contract(r, symbol, expiration, kind)
                if item and (kind, item["strike"]) not in seen:
                    side.append(item)
                    seen.add((kind, item["strike"]))
    combined = sorted(calls + puts, key=lambda r: (r["strike"], r["contract_type"]))
    snapshot = day(raw.get("trade_date")) or day(raw.get("as_of"))
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                symbol,
                expiration,
                snapshot,
                raw.get("as_of"),
                raw.get("spot_price"),
                raw.get("source_mode"),
                raw.get("is_delayed"),
                raw.get("delay_minutes"),
                combined,
            ],
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()[:24]
    return {
        **raw,
        "snapshot_id": fingerprint,
        "underlying": symbol,
        "expiration": expiration,
        "calls": calls,
        "puts": puts,
        "contracts": combined,
        "spot_price": (observed(raw.get("spot_price"), positive=True) or 0) if combined else 0,
        "source_mode": raw.get("source_mode", "starter_delayed") if combined else "unavailable",
        "trade_date": snapshot,
    }


def structure(snapshot: Row) -> Row:
    spot = observed(snapshot.get("spot_price"), positive=True)
    rows = snapshot.get("contracts") or []
    expiration = snapshot.get("expiration")
    at = day(snapshot.get("trade_date")) or day(snapshot.get("as_of"))
    basis = date.fromisoformat(at) if at else None
    active = [r for r in rows if (r.get("open_interest") or 0) > 0]
    coverage = sum(1 for r in rows if r.get("open_interest") is not None)
    missing = []
    uncertain = estimated = 0
    for r in active:
        if not observed(r.get("gamma"), positive=True):
            if basis and expiration and expiration > at and observed(r.get("iv"), positive=True):
                estimated += 1
            else:
                uncertain += 1
    if not spot:
        missing.append("缺少同一快照的正股价格")
    if not at:
        missing.append("行情时间待核对")
    if not rows:
        missing.append("没有合约记录")
    elif not active:
        missing.append("没有有效未平仓量")
    if rows and coverage < len(rows):
        missing.append("部分合约缺少未平仓量")
    if active and (len({r["contract_type"] for r in active}) < 2 or len({r["strike"] for r in active}) < 2):
        missing.append("有持仓的合约不足以对照两侧或多个行权价")
    if at and expiration and at > expiration:
        missing.append("行情日期在合约到期之后")
    ready = not missing
    if uncertain:
        missing.append("持仓合约缺少可核验或可估算的敏感度")
    available = ready and not uncertain
    gex = compute_gex_structure(
        spot or 0, rows if ready else [], expiration_filter=expiration, as_of_date=basis
    )
    result = gex.model_dump()
    return {
        "underlying": snapshot["underlying"],
        "snapshot_id": snapshot.get("snapshot_id") or "",
        "expiration": expiration or None,
        "trade_date": at,
        "as_of": snapshot.get("as_of") or "",
        "spot": spot or 0,
        "spot_price": spot or 0,
        "contracts_count": len(rows),
        "known_interest": coverage,
        "unknown_gamma": uncertain,
        "estimated_gamma": estimated,
        "has_gex": available,
        "has_walls": ready,
        "incomplete": missing,
        "per_strike": result["per_strike"] if available else [],
        "total_net_gex": result["total_net_gex"] if available else 0,
        "zero_gamma_flip": result["zero_gamma_flip"] if available else None,
        "call_wall": result["call_wall"] if ready else None,
        "put_wall": result["put_wall"] if ready else None,
        "max_pain": result["max_pain"] if ready else None,
        "total_call_oi": sum(r["open_interest"] for r in active if r["contract_type"] == "call"),
        "total_put_oi": sum(r["open_interest"] for r in active if r["contract_type"] == "put"),
        "is_delayed": bool(snapshot.get("is_delayed", True)),
        "delay_minutes": int(snapshot.get("delay_minutes") or 0),
        "source_mode": snapshot.get("source_mode") or "unavailable",
        "unavailable_reason": snapshot.get("unavailable_reason"),
    }
