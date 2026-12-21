"""Read the first available domestic session after the judgement, never rewrite the judgement."""

from __future__ import annotations

from datetime import UTC, date, datetime
from math import isfinite

from app.domains.cross_market.members import constituents
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.market.sessions import closed_through, domestic_day
from app.domains.market.tradability import TRADABLE_SQL
from app.domains.monitor.market_shifts import session_floor
from app.domains.monitor.preferences import Row
from app.storage.duckdb_client import DuckDBClient


def evaluation_day(db: DuckDBClient, saved: datetime, now: datetime) -> date | None:
    expected = domestic_day(session_floor(saved.replace(tzinfo=UTC)))
    if not expected or expected > closed_through(now):
        return None
    return db.fetch_scalar(
        "SELECT MIN(trade_date) FROM screener_daily_snapshot WHERE trade_date=?", [expected]
    )


def observe(
    db: DuckDBClient, evidence: Row, day: date | None, verified: set[str] | None = None
) -> Row | None:
    if not day:
        return None
    sector = evidence.get("sector")
    if sector in BY_CODE:
        members = constituents(db, day).get(sector) or list(dict.fromkeys(evidence.get("symbols") or []))
        minimum = min(3, len(members))
    elif sector:
        members = [
            r["symbol"]
            for r in db.fetchall_dicts(
                """SELECT DISTINCT symbol FROM sector_member_map
                   WHERE trade_date=? AND level='CONCEPT' AND sector_code=?""",
                [day, sector],
            )
        ]
        minimum = 5
    elif codes := evidence.get("symbols"):
        members = list(dict.fromkeys(codes))
        minimum = len(members)
    else:
        return None
    rows = db.fetchall_dicts(
        f"""SELECT q.symbol,q.pct_chg FROM screener_daily_snapshot q
            WHERE q.trade_date=? AND q.symbol IN (SELECT unnest(?::VARCHAR[]))
              AND {TRADABLE_SQL} AND q.prev_close>0 AND isfinite(q.prev_close)
              AND isfinite(q.pct_chg)""",
        [day, members],
    )
    valid = [r for r in rows if verified is None or r["symbol"] in verified]
    total = len(members)
    n = len(valid)
    if n < minimum or n < total * 0.8 or not n:
        return {"day": day.isoformat(), "text": f"可核对 {n} 只，样本不足，暂不判断。", "confirmed": False}
    change = sum(r["pct_chg"] for r in valid) / n
    if not isfinite(change):
        return None
    breadth = 100 * sum(r["pct_chg"] > 0 for r in valid) / n
    direction = evidence.get("direction")
    confirmed = (direction == 1 and change > 0 and breadth >= 60) or (
        direction == -1 and change < 0 and breadth <= 40
    )
    return {
        "day": day.isoformat(),
        "text": f"{n}/{total} 只可核对，平均涨幅 {change:+.2f}%，红盘占比 {breadth:.1f}%。",
        "confirmed": confirmed,
    }
