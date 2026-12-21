"""Emit quiet, member-specific changes from a verified end-of-day publication."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from math import isfinite

from worker.config import ensure_quant_api_importable
from worker.sector_follow import followed_changes

ensure_quant_api_importable()

from app.domains.market.sessions import session_day  # noqa: E402
from app.domains.monitor.discovery_review import evaluation_day, observe  # noqa: E402
from app.domains.monitor.history import record_alert  # noqa: E402
from app.domains.monitor.market_shifts import CN, days_through, focus_symbols, shifts  # noqa: E402
from app.domains.monitor.preferences import Row, preferences  # noqa: E402
from app.domains.sector.archive import capture_close  # noqa: E402
from app.domains.strategy.tracking import capture_strategies  # noqa: E402
from app.infra.redis_client import get_redis_runtime  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def _waiting(db: DuckDBClient, owner: str, at: datetime) -> list[Row]:
    utc = at.astimezone(UTC).replace(tzinfo=None)
    return db.fetchall_dicts(
        """SELECT * FROM (
             SELECT choice,snapshot,recorded_at,row_number() OVER (
                PARTITION BY event_id ORDER BY revision DESC
             ) AS n FROM user_discovery_decisions
             WHERE user_id=? AND market='CN_A' AND recorded_at>=?
           ) latest WHERE n=1 AND choice='wait' AND recorded_at<?
           ORDER BY recorded_at DESC LIMIT 30""",
        [owner, utc - timedelta(days=15), utc],
    )


def _event(item: Row, symbol: str, message: str, day: str) -> Row:
    return {
        "source": "shift",
        "priority": 3,
        "subject": item["id"],
        "rule_type": "breadth",
        "sector": item["sector"],
        "day": day,
        "symbol": symbol,
        "name": item["title"],
        "message": message,
    }


def evaluate_market_shifts(db: DuckDBClient, *, now_cn: datetime | None = None) -> int:
    now = now_cn or datetime.now(CN)
    now = now.astimezone(CN) if now.tzinfo else now.replace(tzinfo=CN)
    if now.time() < time(15, 5) or not session_day(now.date()):
        return 0
    day = now.date().isoformat()
    meta = get_redis_runtime().get_json("pgc:screener:last_sync:" + day)
    if not isinstance(meta, dict) or meta.get("trade_date") != day or meta.get("is_closed_final") is not True:
        return 0
    ts, batch = meta.get("ts"), meta.get("verified_symbols")
    if not isinstance(ts, (float, int)) or not isfinite(ts) or not isinstance(batch, list):
        return 0
    if not 0 <= now.timestamp() - ts <= 3600:
        return 0
    at = datetime.fromtimestamp(ts, CN)
    verified = {s.strip().upper() for s in batch if isinstance(s, str) and s.strip()}
    if not verified or at.time() < time(15, 5) or at.date() != now.date():
        return 0
    days = days_through(db, now.date())
    if not days or days[0] != now.date():
        return 0
    capture_close(db, at, verified)
    capture_strategies(db, at, verified)
    changes = shifts(db, days, verified)
    watched = followed_changes(db, days, at)
    owners = db.fetchall_dicts(
        """SELECT user_id FROM user_watchlists WHERE market='CN_A'
           UNION SELECT user_id FROM user_plan_versions
           UNION SELECT user_id FROM user_discovery_decisions WHERE market='CN_A' AND choice='wait'"""
    )
    count = 0
    for owner in {r["user_id"] for r in owners} | watched.keys():
        if not owner or not db.fetch_scalar(
            """SELECT 1 FROM users WHERE user_id=? AND status='active' AND user_id<>'user-demo-trader'
               AND role IN ('admin','trader','member')""",
            [owner],
        ):
            continue
        policy = preferences(db, owner)
        limit = policy["settings"]["discoveries"]
        if limit <= 0:
            continue
        wanted: dict[str, Row] = {}
        for w in _waiting(db, owner, at):
            if evaluation_day(db, w["recorded_at"], at) != at.date():
                continue
            item = json.loads(w["snapshot"])
            review = observe(db, item, at.date(), verified)
            if review and review["confirmed"]:
                wanted[item["sector"]] = _event(item, "", "再次核对符合条件。" + review["text"], day)
        for item in watched.get(owner, [])[:limit]:
            wanted[item["sector"]] = item
        if changes and len(wanted) < limit:
            focus = focus_symbols(db, owner)
            for shift in changes:
                if shift["sector"] in wanted:
                    continue
                related = sorted(focus.intersection(shift["_members"]))
                if not related:
                    continue
                wanted[shift["sector"]] = _event(shift, related[0], shift["basis"], day)
                if len(wanted) >= limit:
                    break
        for payload in wanted.values():
            if record_alert(db, owner, "CN_A", payload, at=at, policy=policy):
                count += 1
    return count
