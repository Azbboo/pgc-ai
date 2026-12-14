"""Short-lived coverage of actual checks. Never infer a negative result from silence."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from app.domains.us_options.rule_options import details
from app.infra.redis_client import RedisRuntime


def activation(rule: dict[str, Any]) -> str:
    """Each edited or resumed rule starts a separate series of observations."""
    since = details(rule.get("meta_json")).get("active_since")
    return hashlib.sha256(str(since).encode()).hexdigest()[:24] if since else ""


def _key(owner: str, rid: str, version: str) -> str:
    return f"pgc:us:check:{owner}:{rid}" + (f":{version}" if version else "")


def health(rt: RedisRuntime, owner: str, rid: str, version: str = "") -> dict[str, Any]:
    entry = rt.get_json(_key(owner, rid, version))
    return entry if isinstance(entry, dict) else {}


def checked(
    rt: RedisRuntime, rule: dict[str, Any], now: datetime, point: dict[str, Any], matched: bool
) -> None:
    """Up to three days of 15-minute buckets, not prices, not personal notes."""
    owner, rid = rule["user_id"], rule["rule_id"]
    version = activation(rule)
    last = health(rt, owner, rid, version)
    if last.get("threshold") != rule["threshold"]:
        last = {}
    stamps = last.get("checks", {})
    seen = now.timestamp()
    stamp = int(point["at"].timestamp())
    if last.get("fact", 0) >= stamp:
        return
    stamps[str(int(seen) // 900)] = seen
    rt.set_json(
        _key(owner, rid, version),
        {
            "fact": stamp,
            "last": now.astimezone(UTC).isoformat(),
            "delayed": point["is_delayed"],
            "checks": {k: v for k, v in stamps.items() if seen - 3 * 86400 <= v <= seen},
            "matched": matched,
            "threshold": rule["threshold"],
        },
        ttl_seconds=3 * 86400,
    )
