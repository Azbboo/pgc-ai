"""Compare two dated cross-sections, without carrying today's memberships into the past."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time
from math import isfinite
from zoneinfo import ZoneInfo

from app.domains.monitor.preferences import Row
from app.domains.sector.membership import SECTOR_CODE_SQL, strip_sector_prefix
from app.storage.duckdb_client import DuckDBClient

CN = ZoneInfo("Asia/Shanghai")


def fingerprint(*fields: object) -> str:
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]


def days_through(db: DuckDBClient, day: date, limit: int = 2) -> list[date]:
    return [
        r["trade_date"]
        for r in db.fetchall_dicts(
            """SELECT DISTINCT trade_date FROM screener_daily_snapshot
               WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT ?""",
            [day, limit],
        )
    ]


def shifts(db: DuckDBClient, dates: list[date], verified: set[str] | None = None) -> list[Row]:
    """Only a consistent group of stocks can support a claim of broadening or narrowing."""
    if len(dates) < 2:
        return []
    day, prior = dates[:2]
    if day <= prior or (day - prior).days > 14:
        return []
    series = db.fetchall_dicts(
        f"""WITH members AS (
            SELECT trade_date, {SECTOR_CODE_SQL} AS sector_code, min(sector_name) AS sector_name, symbol
              FROM sector_member_map
             WHERE level='CONCEPT' AND trade_date IN (?, ?) AND sector_name<>''
             GROUP BY 1, 2, 4
        ), pairs AS (
            SELECT m.sector_code, m.sector_name, m.symbol, count(*) OVER (PARTITION BY m.sector_code) AS size,
                   CASE WHEN p.symbol IS NOT NULL AND q.close > 0 AND b.close > 0 AND q.prev_close > 0
                          AND b.prev_close > 0 AND isfinite(q.pct_chg) AND isfinite(b.pct_chg)
                          AND q.vol>0 AND b.vol>0 THEN TRUE ELSE FALSE END AS ok,
                   b.pct_chg AS earlier, q.pct_chg AS later
            FROM members m
            LEFT JOIN members p ON p.trade_date=?
                 AND p.sector_code=m.sector_code AND p.symbol=m.symbol
            LEFT JOIN screener_daily_snapshot q ON q.trade_date=m.trade_date AND q.symbol=m.symbol
            LEFT JOIN screener_daily_snapshot b ON b.trade_date=p.trade_date AND b.symbol=m.symbol
            WHERE m.trade_date=? AND m.sector_code<>''
        )
        SELECT sector_code, min(sector_name) AS sector_name, max(size) AS size, count(*) AS n,
               avg(CASE WHEN earlier > 0 THEN 100. ELSE 0. END) AS before_breadth,
               avg(CASE WHEN later > 0 THEN 100. ELSE 0. END) AS breadth,
               avg(earlier) AS before_avg, avg(later) AS avg_pct, list(symbol ORDER BY symbol) AS members
          FROM pairs WHERE ok
         GROUP BY sector_code HAVING count(*) >= 5 AND count(*) >= 0.8 * max(size)
         ORDER BY sector_code""",
        [prior, day, prior, day],
    )
    out: list[Row] = []
    seen: set[str] = set()
    for row in series:
        codes = row["members"]
        if verified is not None and not verified.issuperset(codes):
            continue
        before, now = row["before_breadth"], row["breadth"]
        first, second = row["before_avg"], row["avg_pct"]
        if not all(isfinite(n) for n in (before, now, first, second)):
            continue
        if now >= 60 and now - before >= 20 and second >= 1 and second - first >= 1:
            direction = 1
        elif now <= 40 and now - before <= -20 and second <= -1 and second - first <= -1:
            direction = -1
        else:
            continue
        name = row["sector_name"].strip()
        if not name or name in seen:
            continue
        seen.add(name)
        code = strip_sector_prefix(row["sector_code"])
        out.append(
            {
                "id": fingerprint("shift", day.isoformat(), code, direction),
                "kind": "sector",
                "title": name + (" · 上涨面扩大" if direction > 0 else " · 上涨面收窄"),
                "basis": (
                    f"{prior:%m-%d} 至 {day:%m-%d}，红盘占比 {before:.1f}% → {now:.1f}%，"
                    f"平均涨幅 {first:+.2f}% → {second:+.2f}%。两日都有成交的成分 {row['n']}/{row['size']} 只。"
                ),
                "caution": "仅反映可比样本的变化，持续性和资金方向仍待核对。",
                "source": "两日成分与个股行情",
                "day": day.isoformat(),
                "sector": code,
                "direction": direction,
                "_members": codes,
                "_score": abs(now - before),
            }
        )
    return sorted(out, key=lambda r: -r["_score"])


def focus_symbols(db: DuckDBClient, owner: str) -> set[str]:
    watch = db.fetchall_dicts(
        "SELECT symbol FROM user_watchlists WHERE user_id=? AND market='CN_A' AND asset_class='EQUITY' "
        "AND COALESCE(origin_type,'MANUAL') <> 'STARTER'",
        [owner],
    )
    plans = db.fetchall_dicts(
        """SELECT symbol FROM (
              SELECT symbol, action, row_number() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS n
              FROM user_plan_versions WHERE user_id=?
           ) latest WHERE n=1 AND action<>'archive'""",
        [owner],
    )
    return {r["symbol"] for r in watch + plans}


def session_floor(instant: datetime) -> date:
    """A decision taken after the open cannot claim the opening move."""
    from datetime import timedelta

    cn = instant.astimezone(CN)
    return cn.date() if cn.time() >= time(9, 30) else cn.date() - timedelta(days=1)
