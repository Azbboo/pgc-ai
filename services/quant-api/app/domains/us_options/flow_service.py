"""US Options Unusual Flow Service (Redis Recent Feed + Deterministic Snapshot-Delta Fallback)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.domains.us_options.baseline_fixtures import build_baseline_chain, build_baseline_expirations
from app.engines.us_options.flow_detector import OptionFlowEvent, detect_flow_from_snapshot_delta
from app.infra.redis_client import US_FLOW_CHANNEL, RedisRuntime, get_redis_runtime, us_flow_recent_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_STARTER_FLOW_SYMBOLS: tuple[str, ...] = ("NVDA", "SPY", "QQQ", "TSLA", "AAPL")


def _normalize_flow_item(raw: dict[str, Any]) -> dict[str, Any]:
    opt_sym = str(raw.get("option_symbol") or raw.get("occ_symbol") or "").strip().upper()
    return {
        "event_id": str(raw.get("event_id") or ""),
        "ts": str(raw.get("ts") or ""),
        "underlying": str(raw.get("underlying") or "").strip().upper(),
        "option_symbol": opt_sym,
        "occ_symbol": opt_sym,
        "option_type": str(raw.get("option_type") or "call").lower(),
        "strike": round(safe_float(raw.get("strike"), 0.0), 4),
        "expiration": str(raw.get("expiration") or ""),
        "dte": max(0, int(safe_float(raw.get("dte"), 0))),
        "last_price": round(safe_float(raw.get("last_price"), 0.0), 4),
        "bid": round(safe_float(raw.get("bid"), 0.0), 4),
        "ask": round(safe_float(raw.get("ask"), 0.0), 4),
        "size": max(1, int(safe_float(raw.get("size"), 1))),
        "notional_usd": round(safe_float(raw.get("notional_usd") if raw.get("notional_usd") is not None else raw.get("notional"), 0.0), 2),
        "volume": max(0, int(safe_float(raw.get("volume"), 0))),
        "open_interest": max(0, int(safe_float(raw.get("open_interest"), 0))),
        "vol_oi_ratio": round(safe_float(raw.get("vol_oi_ratio"), 0.0), 4),
        "vol_gt_oi": bool(raw.get("vol_gt_oi", False)),
        "iv": round(safe_float(raw.get("iv"), 0.0), 6),
        "side_sentiment": str(raw.get("side_sentiment") or raw.get("sentiment") or "NEUTRAL").upper(),
        "aggressor": str(raw.get("aggressor") or "SNAPSHOT_DELTA"),
        "flow_tag": str(raw.get("flow_tag") or "UNUSUAL_VOL"),
        "is_delayed": bool(raw.get("is_delayed", True)),
    }


def _baseline_starter_flow() -> list[dict[str, Any]]:
    """Compute deterministic baseline Starter snapshot-delta flow when Redis has no live worker events yet."""
    collected: list[OptionFlowEvent] = []
    for sym in _STARTER_FLOW_SYMBOLS:
        exps = build_baseline_expirations(sym)
        target_exp = next((e.expiration for e in exps if e.dte >= 3), exps[0].expiration)
        cur_snap = build_baseline_chain(sym, target_exp)
        prev_contracts: list[dict[str, Any]] = []
        cur_contracts: list[dict[str, Any]] = []
        for idx, c in enumerate([*cur_snap.calls, *cur_snap.puts]):
            prev_vol = max(0, int(c.volume * 0.15)) if idx % 2 == 0 else c.volume
            # Anchor last print to ask on ask-side flow bursts so BULLISH/BEARISH classification works naturally
            last_px = c.ask if (idx % 2 == 0 and c.ask > 0) else c.last
            prev_contracts.append(
                {
                    "option_symbol": c.occ_symbol,
                    "underlying": c.underlying,
                    "expiration": c.expiration,
                    "strike": c.strike,
                    "option_type": c.contract_type,
                    "bid": c.bid,
                    "ask": c.ask,
                    "mid": c.mid,
                    "last": c.last,
                    "volume": prev_vol,
                    "open_interest": c.open_interest,
                    "iv": c.implied_volatility or 0.35,
                    "is_delayed": True,
                }
            )
            cur_contracts.append(
                {
                    "option_symbol": c.occ_symbol,
                    "underlying": c.underlying,
                    "expiration": c.expiration,
                    "strike": c.strike,
                    "option_type": c.contract_type,
                    "bid": c.bid,
                    "ask": c.ask,
                    "mid": c.mid,
                    "last": last_px,
                    "volume": c.volume,
                    "open_interest": c.open_interest,
                    "iv": c.implied_volatility or 0.35,
                    "as_of": cur_snap.as_of,
                    "is_delayed": True,
                }
            )
        events = detect_flow_from_snapshot_delta(
            prev_contracts,
            cur_contracts,
            min_notional_usd=50_000.0,
            min_delta_volume=20,
            is_delayed=True,
            ts=cur_snap.as_of,
        )
        collected.extend(events[:4])

    collected.sort(key=lambda e: (e.notional_usd, e.option_symbol), reverse=True)
    return [_normalize_flow_item(ev.model_dump()) for ev in collected]


def record_flow_events(
    rt: RedisRuntime,
    events: list[OptionFlowEvent | dict[str, Any]],
    *,
    source_mode: str = "starter_delayed",
) -> int:
    """Store new unusual flow events into `pgc:us:flow:recent` and broadcast on `pgc:us:flow`."""
    published = 0
    for ev in events:
        raw = ev.model_dump() if isinstance(ev, OptionFlowEvent) else dict(ev)
        norm = _normalize_flow_item(raw)
        rt.append_capped_json(us_flow_recent_key(), norm, max_items=200, ttl_seconds=86400.0)
        delayed = bool(norm.get("is_delayed", True))
        rt.publish_event(
            {
                "type": "us_flow",
                "synthetic_ticks": False,
                "is_delayed": delayed,
                "delay_minutes": 15 if delayed else 0,
                "source_mode": source_mode,
                "payload": norm,
            },
            channel=US_FLOW_CHANNEL,
        )
        published += 1
    return published


def list_us_flow(
    _db: DuckDBClient | None = None,
    *,
    underlying: str | None = None,
    min_premium: float = 0.0,
    sentiment: str | None = None,
    min_dte: int | None = None,
    max_dte: int | None = None,
    vol_gt_oi_only: bool = False,
    limit: int = 100,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """List & filter recent unusual option flow events."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    raw_items = redis_rt.get_json_list(us_flow_recent_key(), limit=500)
    if not raw_items:
        fallback_list = redis_rt.get_json(us_flow_recent_key())
        if isinstance(fallback_list, list):
            raw_items = fallback_list

    if raw_items:
        events = [_normalize_flow_item(it) for it in raw_items if isinstance(it, dict)]
    else:
        events = _baseline_starter_flow()

    ul_filter = underlying.strip().upper() if underlying and underlying.strip() else None
    sent_filter = sentiment.strip().upper() if sentiment and sentiment.strip() else None
    min_p = safe_float(min_premium, 0.0)

    filtered: list[dict[str, Any]] = []
    for ev in events:
        if ul_filter and ev["underlying"] != ul_filter:
            continue
        if ev["notional_usd"] < min_p:
            continue
        if sent_filter and ev["side_sentiment"] != sent_filter:
            continue
        if min_dte is not None and ev["dte"] < min_dte:
            continue
        if max_dte is not None and ev["dte"] > max_dte:
            continue
        if vol_gt_oi_only and not ev["vol_gt_oi"]:
            continue
        filtered.append(ev)

    any_delayed = any(ev.get("is_delayed", True) for ev in filtered) if filtered else True
    return {
        "events": filtered[: max(1, limit)],
        "is_delayed": any_delayed,
        "delay_minutes": 15 if any_delayed else 0,
        "source_mode": "starter_delayed" if any_delayed else "advanced_live",
    }
