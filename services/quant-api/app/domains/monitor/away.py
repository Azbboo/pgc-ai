"""Five-minute evidence for the specific A-share rules in one member's absence."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from app.domains.market import sessions
from app.domains.market.freshness import in_session
from app.domains.market.pulse_fields import observed
from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.preferences import from_stamp, scope_id, stamp
from app.domains.monitor.quota_order import rules, selected
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
DAYS = 7
STEP = 5
MINUTES = (9 * 60 + 30, 13 * 60)
TTL = (DAYS + 1) * 86400


def _hash(*parts: object) -> str:
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:32]


def _identity(rule: Row) -> str:
    return _hash(
        rule["rule_id"],
        rule["symbol"],
        rule["rule_type"],
        float(rule["threshold"]),
        (rule.get("plan_link") or {}).get("plan_version"),
    )


def _key(owner: str, start: str, slot: int) -> str:
    return "pgc:cn:away:" + _hash(owner, start) + ":" + str(slot)


def _interval(when: datetime) -> int:
    """Include the final print of each session in its last bucket."""
    cn = when.astimezone(sessions.CN)
    minute = cn.hour * 60 + cn.minute
    first = MINUTES[int(minute >= MINUTES[1])]
    offset = first + min(120 - STEP, ((minute - first) // STEP) * STEP)
    return int(cn.replace(hour=offset // 60, minute=offset % 60, second=0, microsecond=0).timestamp())


def _expected(start: datetime, end: datetime) -> list[int]:
    first = start.astimezone(sessions.CN)
    last = end.astimezone(sessions.CN)
    days = (last.date() - first.date()).days
    slots = []
    for delta in range(days + 1):
        day = (first + timedelta(days=delta)).replace(hour=0, minute=0, second=0, microsecond=0)
        if not sessions.session_day(day.date()):
            continue
        for opening in MINUTES:
            for offset in range(0, 120, STEP):
                left = day + timedelta(minutes=opening + offset)
                right = left + timedelta(minutes=STEP + int(offset + STEP == 120))
                if left <= last and right > first:
                    slots.append(int(left.timestamp()))
    return slots


def _bounds(slot: int, begin: datetime, end: datetime) -> tuple[int, int]:
    start = datetime.fromtimestamp(slot, sessions.CN)
    # The same buckets as _expected, clipped to the actual absence.
    final = start.minute == 55 and start.hour == 14 or start.minute == 25 and start.hour == 11
    right = slot + 60 * (STEP + int(final))
    return max(slot, int(begin.timestamp())), min(right, int(end.timestamp()))


def snapshot(db: DuckDBClient, owner: str) -> list[Row]:
    active = selected(
        db, owner, "CN_A", rules(db, owner, "CN_A", enabled_only=True), get_user_entitlement(db, owner)
    )
    return [
        {
            "key": _identity(rule),
            "symbol": rule["symbol"],
            "name": rule["name"],
            "rule_type": rule["rule_type"],
            "threshold": rule["threshold"],
            "plan": bool(rule.get("plan_link")),
        }
        for rule in active
    ]


def record(runtime: RedisRuntime, owner: str, policy: Row, at: datetime, checked: list[Row]) -> None:
    """Receive only checks with the required quote fields, including non-hits."""
    start = from_stamp(policy.get("away_from"))
    if not start or policy.get("away_until") or not checked or not at.tzinfo:
        return
    if at.astimezone(UTC).replace(tzinfo=None) < start or not in_session(at.astimezone(sessions.CN)):
        return
    baseline = {r["key"] for r in policy.get("away_rules", []) if "key" in r}
    matched = baseline.intersection(_identity(r) for r in checked)
    if not matched:
        return
    slot = _interval(at)
    key = _key(owner, policy["away_from"], slot)
    stored = runtime.get_json(key)
    stamps = stored if isinstance(stored, dict) else {}
    for signature in matched:
        stamps[signature] = max(at.timestamp(), observed(stamps.get(signature)) or 0)
    runtime.set_json(key, stamps, ttl_seconds=TTL)


def coverage(db: DuckDBClient, owner: str, policy: Row, at: datetime, rt: RedisRuntime | None = None) -> Row:
    """A bucket proves at least one valid evaluation, never continuous coverage."""
    frozen = policy.get("away_coverage")
    if frozen is not None and policy.get("away_until"):
        return frozen
    latest = snapshot(db, owner)
    current = {r["key"] for r in latest}
    raw_start = from_stamp(policy.get("away_from"))
    legacy = raw_start is not None and "away_rules" not in policy
    baseline = policy.get("away_rules", [] if raw_start else latest)
    end = (from_stamp(policy.get("away_until")) or at).replace(tzinfo=UTC)
    original = raw_start.replace(tzinfo=UTC) if raw_start else end
    begin = max(original, end - timedelta(days=DAYS))
    slots = _expected(begin, end) if raw_start and not legacy else []
    keys = [_key(owner, policy["away_from"], slot) for slot in slots]
    reads = (rt or get_redis_runtime()).get_json_many(keys) if baseline and keys else {}
    details = []
    for rule in baseline:
        identity = rule["key"]
        seen = []
        first_gap = None
        mask: list[str] = []
        for slot, key in zip(slots, keys, strict=True):
            row = reads.get(key)
            value = observed(row.get(identity), positive=True) if isinstance(row, dict) else None
            if (
                value
                and begin.timestamp() <= value <= end.timestamp()
                and _interval(datetime.fromtimestamp(value, UTC)) == slot
            ):
                seen.append(value)
                mask.append("1")
            else:
                mask.append("0")
                if first_gap is None:
                    first_gap = stamp(max(begin, datetime.fromtimestamp(slot, UTC)))
        details.append(
            {
                **{k: v for k, v in rule.items() if k != "key"},
                "changed": identity not in current,
                "seen": len(seen),
                "checks": "".join(mask),
                "latest": stamp(datetime.fromtimestamp(max(seen), UTC)) if seen else None,
                "first_gap": first_gap,
            }
        )
    return {
        "rules": details,
        "scope": scope_id(baseline),
        "expected": len(slots),
        "intervals": [list(_bounds(slot, begin, end)) for slot in slots],
        "legacy": legacy,
        "limited": original < begin,
        "days": DAYS,
        "minutes": STEP,
        "unconfirmed_calendar": raw_start is not None
        and any(cn.astimezone(sessions.CN).year not in sessions.CONFIRMED for cn in (begin, end)),
        "additional": len(current - {r["key"] for r in baseline}) if not legacy else 0,
    }
