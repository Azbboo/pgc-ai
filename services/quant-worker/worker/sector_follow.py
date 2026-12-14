"""Quiet updates for a member's explicit sector observations, after two verified closes."""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.market.sessions import prior_session  # noqa: E402
from app.domains.monitor.market_shifts import fingerprint  # noqa: E402
from app.domains.monitor.preferences import Row  # noqa: E402
from app.domains.sector.archive import read_closes, role_changes  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def followed_changes(db: DuckDBClient, days: list[date], at: datetime) -> dict[str, list[Row]]:
    if len(days) < 2 or prior_session(days[0].isoformat()) != days[1].isoformat():
        return {}
    day, prior = (td.isoformat() for td in days[:2])
    records = db.fetchall_dicts(
        """SELECT user_id,level,sector_code FROM (
              SELECT user_id,level,sector_code,outcome,recorded_at,trade_date,
                     row_number() OVER(PARTITION BY user_id,level,sector_code
                                      ORDER BY recorded_at DESC,trade_date DESC,revision DESC) AS n
              FROM user_sector_reviews
           ) c WHERE n=1 AND outcome='follow' AND trade_date<? AND recorded_at<?
           ORDER BY recorded_at DESC,level,sector_code""",
        [day, at.astimezone(UTC).replace(tzinfo=None)],
    )
    history = {lv: read_closes(db, prior, day, lv) for lv in {r["level"] for r in records}}
    messages = defaultdict(list)
    for record in records:
        level, sector = record["level"], record["sector_code"]
        stored = history[level]
        before, now = (stored.get(td, {}).get(sector) for td in (prior, day))
        if not before or not now or before["decision"]["version"] != now["decision"]["version"]:
            continue
        description = []
        if now["phase"] != before["phase"]:
            description.append(before["phase"] + " → " + now["phase"])
        for trend, title in [(False, "短线"), (True, "趋势")]:
            changes = role_changes(now, before, trend=trend)
            for direction in ("进入", "退出"):
                names = [r["name"] for r in changes if r["change"] == direction]
                if names:
                    description.append("、".join(names[:2]) + ("等" if len(names) > 2 else "") + direction + title + "前五")
        if not description:
            continue
        messages[record["user_id"]].append({
            "source":"shift", "priority":3, "subject":fingerprint("core", day, level, sector),
            "rule_type":"core", "level":level, "sector":sector, "day":day, "symbol":"",
            "name":now["sector_name"], "message":" · ".join(description),
        })
    return dict(messages)

