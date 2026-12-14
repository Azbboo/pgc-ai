"""US Options Unusual Flow Service (Redis Recent Feed + Deterministic Snapshot-Delta Fallback)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.domains.us_options.flow_evidence import normalize
from app.domains.us_options.universe_service import list_us_universe
from app.engines.us_options.flow_detector import OptionFlowEvent
from app.infra.redis_client import US_FLOW_CHANNEL, RedisRuntime, get_redis_runtime, us_flow_recent_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def record_flow_events(
    rt: RedisRuntime,
    events: list[OptionFlowEvent | dict[str, Any]],
    *,
    source_mode: str | None = None,
) -> int:
    """Store new unusual flow events into `pgc:us:flow:recent` and broadcast on `pgc:us:flow`."""
    published = 0
    ids = {
        row.get("event_id")
        for row in rt.get_json_list(us_flow_recent_key(), limit=200)
        if isinstance(row, dict)
    }
    for ev in events:
        raw = ev.model_dump() if isinstance(ev, OptionFlowEvent) else dict(ev)
        norm = normalize(raw, source_mode or raw.get("source_mode") or "starter_delayed")
        if not norm or norm["event_id"] in ids or norm["source_mode"] in ("historical", "unverified"):
            continue
        ids.add(norm["event_id"])
        rt.append_capped_json(us_flow_recent_key(), norm, max_items=200, ttl_seconds=86400.0)
        delayed = bool(norm.get("is_delayed", True))
        rt.publish_event(
            {
                "type": "us_flow",
                "synthetic_ticks": False,
                "is_delayed": delayed,
                "delay_minutes": norm["delay_minutes"],
                "source_mode": norm["source_mode"],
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

    seen = set()
    events = []
    allowed = {s["symbol"] for s in list_us_universe(_db)} if _db is not None and raw_items else None
    for raw in raw_items or []:
        item = normalize(raw) if isinstance(raw, dict) else None
        if (
            not item
            or item["event_id"] in seen
            or (allowed is not None and item["underlying"] not in allowed)
        ):
            continue
        events.append(item)
        seen.add(item["event_id"])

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
    modes = {ev["source_mode"] for ev in filtered}
    return {
        "events": filtered[: max(1, limit)],
        "is_delayed": any_delayed,
        "delay_minutes": max(e["delay_minutes"] for e in filtered),
        "source_mode": next(iter(modes)) if len(modes) == 1 else "mixed",
        "unavailable_reason": None,
    }
