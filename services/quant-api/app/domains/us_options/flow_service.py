"""US Options Unusual Flow Service (Redis Recent Feed + Deterministic Snapshot-Delta Fallback)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.engines.us_options.flow_detector import OptionFlowEvent
from app.infra.redis_client import US_FLOW_CHANNEL, RedisRuntime, get_redis_runtime, us_flow_recent_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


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
        events = []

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

    if not filtered:
        if not cfg.has_massive_api_key() and not raw_items:
            return {
                "events": [],
                "is_delayed": False,
                "delay_minutes": 0,
                "source_mode": "unavailable",
                "unavailable_reason": "missing_api_key",
            }
        return {
            "events": [],
            "is_delayed": True,
            "delay_minutes": 15,
            "source_mode": "starter_delayed",
            "unavailable_reason": None,
        }

    any_delayed = any(ev.get("is_delayed", True) for ev in filtered)
    return {
        "events": filtered[: max(1, limit)],
        "is_delayed": any_delayed,
        "delay_minutes": 15 if any_delayed else 0,
        "source_mode": "starter_delayed" if any_delayed else "advanced_live",
        "unavailable_reason": None,
    }
