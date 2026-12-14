"""US Options Unusual Flow Detector (Starter Snapshot Delta & Advanced OPRA NBBO/Sweep).

Provides unified 22-field ``OptionFlowEvent`` detection for both 15-minute delayed
Starter chain snapshots (volume-delta + Vol>OI) and Advanced live trade prints
(NBBO aggressor + multi-exchange sweep/block aggregation). Zero fake flow on
cold-start or empty inputs; strict ``open_interest == 0`` and finite-float safety.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.utils.math_safe import safe_div, safe_float

OptionType = Literal["call", "put"]
SentimentType = Literal["BULLISH", "BEARISH", "NEUTRAL"]
AggressorType = Literal["BUY_ASK", "SELL_BID", "MID", "SNAPSHOT_DELTA"]
FlowTagType = Literal["SWEEP", "BLOCK", "UNUSUAL_VOL", "SNAPSHOT_SPIKE"]

_OCC_RE = re.compile(r"^(?:O:)?([A-Z.]{1,6})(\d{6})([CP])(\d{8})$")
_CONTRACT_MULTIPLIER: float = 100.0


class OptionFlowEvent(BaseModel):
    """Unified 22-field unusual option flow event for REST, Redis, and WebSocket."""

    event_id: str
    ts: str
    underlying: str
    option_symbol: str
    option_type: OptionType
    strike: float = Field(gt=0.0)
    expiration: str
    dte: int = Field(ge=0)
    last_price: float = Field(ge=0.0)
    bid: float = Field(ge=0.0)
    ask: float = Field(ge=0.0)
    size: int = Field(gt=0)
    notional_usd: float = Field(ge=0.0)
    volume: int = Field(ge=0)
    open_interest: int = Field(ge=0)
    vol_oi_ratio: float = Field(ge=0.0)
    vol_gt_oi: bool
    iv: float = Field(ge=0.0)
    side_sentiment: SentimentType
    aggressor: AggressorType
    flow_tag: FlowTagType
    is_delayed: bool


class OptionSnapshotInput(BaseModel):
    """Typed option snapshot contract input for Starter snapshot-delta flow detection."""

    option_symbol: str
    underlying: str = ""
    option_type: OptionType | None = None
    strike: float | None = None
    expiration: str = ""
    dte: int | None = None
    last_price: float = 0.0
    mid: float = 0.0
    bid: float = 0.0
    ask: float = 0.0
    volume: int = 0
    open_interest: int = 0
    iv: float = 0.0
    is_delayed: bool | None = None
    ts: str | None = None


class OptionTradeInput(BaseModel):
    """Typed OPRA trade print input for Advanced NBBO/Sweep/Block flow detection."""

    option_symbol: str
    underlying: str = ""
    option_type: OptionType | None = None
    strike: float | None = None
    expiration: str = ""
    dte: int | None = None
    price: float
    size: int
    bid: float | None = None
    ask: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    iv: float | None = None
    exchange: str | int = ""
    ts: str | int | float | datetime | None = None


@dataclass(frozen=True)
class _NormTrade:
    ts: str
    ts_epoch: float
    underlying: str
    option_symbol: str
    option_type: OptionType
    strike: float
    expiration: str
    dte: int
    price: float
    bid: float
    ask: float
    size: int
    notional_usd: float
    volume: int
    open_interest: int
    iv: float
    exchange: str
    aggressor: Literal["BUY_ASK", "SELL_BID", "MID"]
    side_sentiment: SentimentType
    seq: int = 0


def parse_occ_symbol(option_symbol: str) -> tuple[str, str, OptionType, float] | None:
    """Parse OCC option code like 'O:NVDA261218C00150000' -> (underlying, YYYY-MM-DD, type, strike)."""
    match = _OCC_RE.match(str(option_symbol or "").strip().upper())
    if not match:
        return None
    underlying, yymmdd, cp_flag, strike_milli = match.groups()
    try:
        exp_date = date(2000 + int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6]))
    except ValueError:
        return None
    opt_type: OptionType = "call" if cp_flag == "C" else "put"
    strike = int(strike_milli) / 1000.0
    return (underlying, exp_date.isoformat(), opt_type, strike) if strike > 0.0 else None


def compute_safe_vol_oi_ratio(volume: int, open_interest: int) -> float:
    """Compute finite Vol/OI ratio safely when open_interest == 0."""
    vol, oi = max(0, int(volume)), max(0, int(open_interest))
    if vol == 0:
        return 0.0
    return float(vol) if oi == 0 else round(safe_div(float(vol), float(oi), 0.0), 4)


def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        val = getattr(obj, name, None)
        if val is not None:
            return val
    return default


def _positive_finite(val: Any) -> float | None:
    if val is None:
        return None
    f = safe_float(val, -1.0)
    return f if math.isfinite(f) and f > 0.0 else None


def _normalize_option_type(raw: Any) -> OptionType | None:
    if raw is None:
        return None
    cleaned = str(raw).strip().lower()
    return "call" if cleaned in {"c", "call"} else ("put" if cleaned in {"p", "put"} else None)


def _normalize_ts(raw_ts: Any, fallback_dt: datetime | None = None) -> tuple[str, float]:
    dt = fallback_dt or datetime.now(UTC)
    if isinstance(raw_ts, datetime):
        dt = raw_ts.astimezone(UTC) if raw_ts.tzinfo else raw_ts.replace(tzinfo=UTC)
    elif isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
        val = safe_float(raw_ts, -1.0)
        if val > 0.0:
            if val > 1e17:
                val /= 1e9
            elif val > 1e14:
                val /= 1e6
            elif val > 1e11:
                val /= 1e3
            dt = datetime.fromtimestamp(val, tz=UTC)
    elif isinstance(raw_ts, str) and raw_ts.strip():
        txt = raw_ts.strip()
        try:
            parsed = datetime.fromisoformat(txt.replace("Z", "+00:00"))
            dt = parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            num = safe_float(txt, -1.0)
            if num > 0.0:
                return _normalize_ts(num, fallback_dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), dt.timestamp()


def _resolve_contract_meta(obj: Any, ref_ts: str) -> tuple[str, str, OptionType, float, str, int] | None:
    option_symbol = str(_get_field(obj, "option_symbol", "occ_symbol", "symbol", "ticker", default="")).strip().upper()
    parsed = parse_occ_symbol(option_symbol) if option_symbol else None
    underlying = str(_get_field(obj, "underlying", "underlying_ticker", default="")).strip().upper()
    if not underlying and parsed:
        underlying = parsed[0]

    raw_exp = _get_field(obj, "expiration", "expiration_date", default="")
    exp_str = raw_exp.isoformat()[:10] if isinstance(raw_exp, (date, datetime)) else str(raw_exp).strip()[:10]
    if not exp_str and parsed:
        exp_str = parsed[1]

    opt_type = _normalize_option_type(_get_field(obj, "option_type", "contract_type", "type"))
    if opt_type is None and parsed:
        opt_type = parsed[2]

    strike = safe_float(_get_field(obj, "strike", "strike_price", default=0.0), 0.0)
    if strike <= 0.0 and parsed:
        strike = parsed[3]
    if not option_symbol or not underlying or opt_type is None or round(strike, 4) <= 0.0:
        return None

    raw_dte = _get_field(obj, "dte")
    if raw_dte is not None:
        dte = max(0, int(safe_float(raw_dte, 0.0)))
    elif exp_str:
        try:
            dte = max(0, (date.fromisoformat(exp_str) - date.fromisoformat(ref_ts[:10])).days)
        except ValueError:
            dte = 0
    else:
        dte = 0
    return option_symbol, underlying, opt_type, strike, exp_str, dte


def _classify_nbbo(
    price: float, bid: float, ask: float, opt_type: OptionType
) -> tuple[Literal["BUY_ASK", "SELL_BID", "MID"], SentimentType]:
    if bid > 0.0 and ask > 0.0 and ask >= bid:
        if price >= ask - 1e-6:
            return "BUY_ASK", ("BULLISH" if opt_type == "call" else "BEARISH")
        if price <= bid + 1e-6:
            return "SELL_BID", ("BEARISH" if opt_type == "call" else "BULLISH")
    return "MID", "NEUTRAL"


def _make_flow_event(
    *,
    ts: str,
    meta: tuple[str, str, OptionType, float, str, int],
    last_price: float,
    bid: float,
    ask: float,
    size: int,
    notional_usd: float,
    volume: int,
    open_interest: int,
    iv: float,
    side_sentiment: SentimentType,
    aggressor: AggressorType,
    flow_tag: FlowTagType,
    is_delayed: bool,
    ts_epoch: float | None = None,
    disambiguator: str = "",
) -> OptionFlowEvent:
    option_symbol, underlying, opt_type, strike, expiration, dte = meta
    notional_r = round(safe_float(notional_usd, 0.0), 2)
    ts_part = f"{ts_epoch:.6f}" if ts_epoch is not None else ts
    payload = f"{flow_tag}|{ts_part}|{option_symbol}|{size}|{notional_r:.2f}|{disambiguator}"
    event_id = f"flow-{hashlib.sha1(payload.encode('utf-8')).hexdigest()[:12]}"
    return OptionFlowEvent(
        event_id=event_id, ts=ts, underlying=underlying, option_symbol=option_symbol,
        option_type=opt_type, strike=round(strike, 4), expiration=expiration, dte=dte,
        last_price=round(last_price, 4), bid=round(bid, 4), ask=round(ask, 4),
        size=size, notional_usd=notional_r, volume=volume, open_interest=open_interest,
        vol_oi_ratio=compute_safe_vol_oi_ratio(volume, open_interest),
        vol_gt_oi=volume > open_interest, iv=round(iv, 6), side_sentiment=side_sentiment,
        aggressor=aggressor, flow_tag=flow_tag, is_delayed=is_delayed,
    )


def _extract_chain(chain: Sequence[Any] | Mapping[str, Any] | Any | None) -> tuple[list[Any], str | None, bool | None]:
    if chain is None:
        return [], None, None
    if isinstance(chain, Mapping):
        contracts = chain.get("contracts") or chain.get("options")
        if not contracts and ("calls" in chain or "puts" in chain):
            contracts = [*(chain.get("calls") or []), *(chain.get("puts") or [])]
        chain_ts = chain.get("ts") or chain.get("updated_at") or chain.get("as_of")
        return list(contracts or []), (str(chain_ts) if chain_ts is not None else None), chain.get("is_delayed")
    if hasattr(chain, "contracts") or (hasattr(chain, "calls") and hasattr(chain, "puts")):
        contracts = getattr(chain, "contracts", None)
        if not contracts:
            contracts = [*(getattr(chain, "calls", None) or []), *(getattr(chain, "puts", None) or [])]
        chain_ts = getattr(chain, "ts", None) or getattr(chain, "updated_at", None) or getattr(chain, "as_of", None)
        return list(contracts), (str(chain_ts) if chain_ts is not None else None), getattr(chain, "is_delayed", None)
    if isinstance(chain, Sequence) and not isinstance(chain, (str, bytes)):
        return list(chain), None, None
    return [], None, None


def detect_flow_from_snapshot_delta(
    prev_chain: Sequence[Any] | Mapping[str, Any] | Any | None,
    cur_chain: Sequence[Any] | Mapping[str, Any] | Any | None,
    *,
    min_notional_usd: float = 25_000.0,
    min_delta_volume: int = 10,
    min_vol_oi_ratio: float = 1.25,
    is_delayed: bool | None = None,
    ts: str | None = None,
) -> list[OptionFlowEvent]:
    """Detect unusual option flow by diffing cumulative volume between Starter snapshots."""
    prev_contracts, _, _ = _extract_chain(prev_chain)
    cur_contracts, cur_ts_raw, cur_delayed = _extract_chain(cur_chain)
    if not prev_contracts or not cur_contracts:
        return []

    prev_vol_by_sym: dict[str, int] = {}
    for prev in prev_contracts:
        sym = str(_get_field(prev, "option_symbol", "occ_symbol", "symbol", "ticker", default="")).strip().upper()
        if sym and _get_field(prev,"volume","day_volume") is not None and "volume" not in (_get_field(prev,"missing_fields") or []):
            prev_vol_by_sym[sym] = max(0, int(safe_float(_get_field(prev, "volume", "day_volume", default=0), 0.0)))

    default_ts_str, _ = _normalize_ts(ts or cur_ts_raw)
    events: list[OptionFlowEvent] = []

    for idx, cur in enumerate(cur_contracts):
        item_ts, item_epoch = _normalize_ts(ts or _get_field(cur, "ts", "updated_at", "as_of") or default_ts_str)
        meta = _resolve_contract_meta(cur, item_ts)
        if meta is None:
            continue
        option_symbol, _, opt_type, _, _, _ = meta

        cur_vol = max(0, int(safe_float(_get_field(cur, "volume", "day_volume", default=0), 0.0)))
        if option_symbol not in prev_vol_by_sym or "volume" in (_get_field(cur,"missing_fields") or []):
            continue
        delta_vol = cur_vol - prev_vol_by_sym[option_symbol]
        if delta_vol <= 0 or delta_vol < min_delta_volume:
            continue

        bid = max(0.0, safe_float(_get_field(cur, "bid", default=0.0), 0.0))
        ask = max(0.0, safe_float(_get_field(cur, "ask", default=0.0), 0.0))
        last_px = max(0.0, safe_float(_get_field(cur, "last_price", "last", "close", default=0.0), 0.0))
        mid_px = max(0.0, safe_float(_get_field(cur, "mid", default=0.0), 0.0))
        ref_price = last_px if last_px > 0.0 else (mid_px if mid_px > 0.0 else (0.5 * (bid + ask) if bid > 0.0 and ask > 0.0 else max(bid, ask, 0.0)))
        if ref_price <= 0.0:
            continue

        notional_usd = round(safe_float(ref_price * delta_vol * _CONTRACT_MULTIPLIER, 0.0), 2)
        if notional_usd < min_notional_usd:
            continue

        oi = max(0, int(safe_float(_get_field(cur, "open_interest", "oi", default=0), 0.0)))
        vol_oi_ratio = compute_safe_vol_oi_ratio(cur_vol, oi)
        iv = max(0.0, safe_float(_get_field(cur, "iv", "implied_volatility", default=0.0), 0.0))
        _, sentiment = _classify_nbbo(ref_price, bid, ask, opt_type)
        flow_tag: FlowTagType = "UNUSUAL_VOL" if (cur_vol > oi or vol_oi_ratio >= min_vol_oi_ratio) else "SNAPSHOT_SPIKE"
        delayed_flag = is_delayed if is_delayed is not None else bool(
            _get_field(cur, "is_delayed", default=cur_delayed if cur_delayed is not None else True)
        )
        events.append(
            _make_flow_event(
                ts=item_ts, meta=meta, last_price=ref_price, bid=bid, ask=ask, size=delta_vol,
                notional_usd=notional_usd, volume=cur_vol, open_interest=oi, iv=iv,
                side_sentiment=sentiment, aggressor="SNAPSHOT_DELTA", flow_tag=flow_tag,
                is_delayed=delayed_flag, ts_epoch=item_epoch, disambiguator=f"snap:{idx}",
            )
        )

    events.sort(key=lambda e: (e.notional_usd, e.ts, e.option_symbol), reverse=True)
    return events


def detect_flow_from_trades(
    trades: Sequence[OptionTradeInput | Mapping[str, Any] | Any],
    quotes_by_symbol: Mapping[str, Any] | None = None,
    *,
    min_notional_usd: float = 25_000.0,
    block_notional_usd: float = 50_000.0,
    block_min_size: int = 100,
    sweep_window_seconds: float = 2.0,
    is_delayed: bool = False,
) -> list[OptionFlowEvent]:
    """Detect SWEEP, BLOCK, and UNUSUAL_VOL events from live OPRA trade prints + NBBO."""
    if not trades:
        return []

    quotes = {str(k).strip().upper(): v for k, v in (quotes_by_symbol or {}).items()}
    norm_trades: list[_NormTrade] = []

    for seq, tr in enumerate(trades):
        price = safe_float(_get_field(tr, "price", "last_price", "last", default=0.0), 0.0)
        size = int(safe_float(_get_field(tr, "size", "qty", "volume_delta", default=0), 0.0))
        if price <= 0.0 or size <= 0:
            continue

        ts_str, ts_epoch = _normalize_ts(_get_field(tr, "ts", "timestamp", "timestamp_ms", "sip_timestamp"))
        meta = _resolve_contract_meta(tr, ts_str)
        if meta is None:
            continue
        option_symbol, underlying, opt_type, strike, exp_str, dte = meta
        quote = quotes.get(option_symbol)

        bid = _positive_finite(_get_field(tr, "bid")) or _positive_finite(_get_field(quote, "bid")) or 0.0
        ask = _positive_finite(_get_field(tr, "ask")) or _positive_finite(_get_field(quote, "ask")) or 0.0
        raw_oi = _get_field(tr, "open_interest", "oi")
        oi = max(0, int(safe_float(raw_oi if raw_oi is not None else _get_field(quote, "open_interest", "oi", default=0), 0.0)))
        raw_vol = _get_field(tr, "volume")
        vol = max(0, int(safe_float(raw_vol if raw_vol is not None else _get_field(quote, "volume", default=0), 0.0)))
        raw_iv = _get_field(tr, "iv", "implied_volatility")
        iv = max(0.0, safe_float(raw_iv if raw_iv is not None else _get_field(quote, "iv", "implied_volatility", default=0.0), 0.0))
        raw_exch = _get_field(tr, "exchange", "exch")
        exchange = str(raw_exch).strip().upper() if raw_exch is not None else ""
        aggressor, sentiment = _classify_nbbo(price, bid, ask, opt_type)
        notional = round(safe_float(price * size * _CONTRACT_MULTIPLIER, 0.0), 2)

        norm_trades.append(
            _NormTrade(
                ts=ts_str, ts_epoch=ts_epoch, underlying=underlying, option_symbol=option_symbol,
                option_type=opt_type, strike=strike, expiration=exp_str, dte=dte, price=price,
                bid=bid, ask=ask, size=size, notional_usd=notional, volume=vol, open_interest=oi,
                iv=iv, exchange=exchange, aggressor=aggressor, side_sentiment=sentiment, seq=seq,
            )
        )

    if not norm_trades:
        return []

    norm_trades.sort(key=lambda t: (t.option_symbol, t.ts_epoch, t.exchange, t.seq))
    clusters: list[list[_NormTrade]] = []
    open_directional: dict[tuple[str, str], list[_NormTrade]] = {}
    for item in norm_trades:
        if item.aggressor in {"BUY_ASK", "SELL_BID"}:
            key = (item.option_symbol, item.aggressor)
            active = open_directional.get(key)
            if active is not None and (item.ts_epoch - active[0].ts_epoch) <= sweep_window_seconds:
                active.append(item)
            else:
                cluster = [item]
                clusters.append(cluster)
                open_directional[key] = cluster
        else:
            clusters.append([item])

    events: list[OptionFlowEvent] = []
    for cluster in clusters:
        exchanges = {p.exchange for p in cluster if p.exchange}
        total_notional = round(sum(p.notional_usd for p in cluster), 2)
        if len(cluster) >= 2 and len(exchanges) >= 2 and total_notional >= min_notional_usd:
            total_size = sum(p.size for p in cluster)
            last_p = cluster[-1]
            vwap = safe_div(total_notional, total_size * _CONTRACT_MULTIPLIER, last_p.price)
            meta = (last_p.option_symbol, last_p.underlying, last_p.option_type, last_p.strike, last_p.expiration, last_p.dte)
            eff_vol = max(max(p.volume for p in cluster), total_size)
            events.append(
                _make_flow_event(
                    ts=last_p.ts, meta=meta, last_price=vwap, bid=last_p.bid, ask=last_p.ask, size=total_size,
                    notional_usd=total_notional, volume=eff_vol, open_interest=last_p.open_interest, iv=last_p.iv,
                    side_sentiment=last_p.side_sentiment, aggressor=last_p.aggressor, flow_tag="SWEEP",
                    is_delayed=is_delayed, ts_epoch=last_p.ts_epoch, disambiguator=f"{','.join(sorted(exchanges))}:{cluster[0].seq}",
                )
            )
            continue

        for p in cluster:
            if p.notional_usd < min_notional_usd:
                continue
            eff_vol = max(p.volume, p.size)
            if p.size >= block_min_size or p.notional_usd >= block_notional_usd:
                tag: FlowTagType = "BLOCK"
            elif eff_vol > p.open_interest:
                tag = "UNUSUAL_VOL"
            else:
                continue
            meta = (p.option_symbol, p.underlying, p.option_type, p.strike, p.expiration, p.dte)
            events.append(
                _make_flow_event(
                    ts=p.ts, meta=meta, last_price=p.price, bid=p.bid, ask=p.ask, size=p.size,
                    notional_usd=p.notional_usd, volume=eff_vol, open_interest=p.open_interest, iv=p.iv,
                    side_sentiment=p.side_sentiment, aggressor=p.aggressor, flow_tag=tag,
                    is_delayed=is_delayed, ts_epoch=p.ts_epoch, disambiguator=f"{p.exchange}:{p.seq}",
                )
            )

    events.sort(key=lambda e: (e.ts, e.notional_usd, e.option_symbol), reverse=True)
    return events
