"""Personal US away checklist and bounded proof-of-observation summary."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import Any

from app.domains.monitor.preferences import preferences, scope_id
from app.domains.us_options.execution_replay import replay
from app.domains.us_options.executions import enabled_symbols
from app.domains.us_options.rules_service import list_us_monitor_rules
from app.domains.us_options.trading_clock import NY_TZ, get_us_market_session, regular_end
from app.domains.us_options.watch_health import activation, health
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def active_rules(db: DuckDBClient, owner: str) -> list[Row]:
    return [
        {
            **{
                k: r[k]
                for k in (
                    "rule_id",
                    "symbol",
                    "underlying_symbol",
                    "threshold",
                    "rule_type",
                    "rule_label",
                    "confirmed_plan",
                )
            },
            "activation": activation(r),
        }
        for r in list_us_monitor_rules(db, owner)
        if r["enabled"] and not r["over_limit_paused"]
    ]


def _schedule(now: datetime) -> Row:
    session = get_us_market_session(now)
    opening = None
    close = None
    for i in range(12):
        day = now.date() + timedelta(days=i)
        begin = datetime.combine(day, time(9, 30), NY_TZ)
        end = datetime.combine(day, regular_end(day), NY_TZ)
        if end > now and get_us_market_session(begin).is_trading_day:
            opening = begin.isoformat()
            close = end.isoformat()
            break
    return {
        "as_of": now.isoformat(),
        "session": session.session_label_cn,
        "trading": session.session == "REGULAR",
        "open": opening,
        "close": close,
        "dst": session.is_dst,
    }


def _windows(start: datetime | None, end: datetime) -> set[int]:
    if not start or end <= start:
        return set()
    lo = int(max(start.timestamp(), end.timestamp() - 3 * 86400))
    return {
        bucket
        for bucket in range(lo // 900, int(end.timestamp()) // 900 + 1)
        if get_us_market_session(datetime.fromtimestamp(bucket * 900, UTC)).session == "REGULAR"
    }


def _holdings(db: DuckDBClient, owner: str, enabled: set[str], today: str, through: str) -> list[Row]:
    records: dict[str, dict[int, Row]] = {}
    for r in db.fetchall_dicts(
        "SELECT book_id,seq,payload FROM user_us_journal WHERE user_id=? ORDER BY seq", [owner]
    ):
        records.setdefault(r["book_id"], {})[r["seq"]] = json.loads(r["payload"])
    rows = []
    for book_id, events in records.items():
        for group in replay(events, None, enabled)["groups"]:
            for leg in group["legs"]:
                if not leg["remaining"]:
                    continue
                expiry = leg["expiration"]
                symbol = group["symbol"]
                if symbol in enabled and (not expiry or expiry > through):
                    continue
                rows.append(
                    {
                        "symbol": symbol,
                        "occ": leg["occ"],
                        "expiry": expiry,
                        "book_id": book_id,
                        "pending": bool(expiry and (expiry < today or leg["state"] == "settlement")),
                        "outside": symbol not in enabled,
                        "side": leg["side"],
                    }
                )
    return sorted(rows, key=lambda x: x["expiry"] or "9999")


def night(db: DuckDBClient, owner: str, at: datetime | None = None, rt: RedisRuntime | None = None) -> Row:
    now = (at or datetime.now(UTC)).astimezone(NY_TZ)
    clock = _schedule(now)
    today = now.date().isoformat()
    policy = preferences(db, owner, "US")
    redis = rt or get_redis_runtime()
    enabled = enabled_symbols(db)
    start = datetime.fromisoformat(policy["away_from"]) if policy.get("away_from") else None
    end = datetime.fromisoformat(policy["away_until"]) if policy.get("away_until") else now
    earliest = now.astimezone(UTC) - timedelta(days=3)
    limited = bool(start and start < earliest)
    since = max(earliest, start) if start else None
    expected = sorted(_windows(since, end))
    intervals = [
        [max(bucket * 900, int(since.timestamp())), min((bucket + 1) * 900, int(end.timestamp()))]
        for bucket in expected
        if since
    ]
    current = active_rules(db, owner)
    watch = policy.get("away_rules") if start else None
    checks = []
    for rule in watch if watch is not None else current:
        state = health(redis, owner, rule["rule_id"], rule.get("activation", ""))
        if state.get("threshold") != rule["threshold"]:
            state = {}
        expiry = parse_occ_symbol(rule["symbol"])
        info = ""
        if rule not in current:
            info = "离席后规则已变动"
        elif rule["underlying_symbol"] not in enabled:
            info = "未覆盖标的"
        elif expiry and expiry[1] < today:
            info = "合约已到期"
        elif state.get("delayed") and not policy["settings"].get("delayed_watch"):
            info = "未授权延迟观察"
        elif not state:
            info = "尚无有效检查"
        elif clock["trading"] and now.timestamp() - state["fact"] > (1200 if state.get("delayed") else 180):
            info = "行情待更新"
        checked = {
            int(k)
            for k, t in state.get("checks", {}).items()
            if since and since.timestamp() <= t <= end.timestamp() and int(k) == int(t) // 900
        }
        mask = "".join("1" if k in checked else "0" for k in expected)
        observed = mask.count("1")
        checks.append(
            {
                **rule,
                "issue": info,
                "seen": observed,
                "checks": mask,
                "latest": state.get("last") if not start or observed else None,
                "delayed": state.get("delayed", False),
            }
        )
    frozen = policy.get("away_coverage")
    if frozen:
        intervals = frozen.get("intervals", [])
        checks, expected_count, limited = frozen["rules"], frozen["expected"], frozen["limited"]
    else:
        expected_count = len(expected)
    return {
        **clock,
        "rules": checks,
        "scope": scope_id(current),
        "current_count": len(current),
        "expected": expected_count,
        "intervals": intervals,
        "limited": limited,
        "changed": watch is not None and watch != current,
        "holdings": _holdings(db, owner, enabled, today, (now.date() + timedelta(days=7)).isoformat()),
    }
