"""Map dated public releases to domestic observations. Never infer a publication time from ingestion."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time
from urllib.parse import urlsplit

from app.domains.monitor.market_shifts import CN, fingerprint
from app.domains.monitor.preferences import Row, stamp
from app.domains.sector.membership import SECTOR_CODE_SQL, strip_sector_prefix
from app.storage.duckdb_client import DuckDBClient


def _strings(raw: str) -> list[str]:
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))


def _source(raw: str) -> str | None:
    try:
        url = urlsplit(raw)
        if url.scheme in ("http", "https") and url.hostname and not url.username and not url.password:
            return url.geturl()
    except (ValueError, TypeError):
        pass
    return None


def _window(now: datetime, dates: list[date]) -> tuple[datetime, datetime] | None:
    cn = now.astimezone(CN)
    anchor = next((d for d in dates if d < cn.date() or (d == cn.date() and cn.time() >= time(15))), None)
    if not anchor or (cn.date() - anchor).days > 12:
        return None
    close = datetime.combine(anchor, time(15), CN)
    through = cn if anchor == cn.date() else min(cn, datetime.combine(cn.date(), time(9, 30), CN))
    return close.astimezone(UTC).replace(tzinfo=None), through.astimezone(UTC).replace(tzinfo=None)


def overnight(db: DuckDBClient, now: datetime, dates: list[date]) -> Row:
    window = _window(now, dates)
    if not window:
        return {"start": None, "end": None, "items": []}
    start, end = window
    rows = db.fetchall_dicts(
        """SELECT r.item_id,r.title,r.source_name,r.url,r.symbols_json,r.themes_json,r.content_hash,
                  r.importance_score,t.released_at
             FROM intel_raw_items r JOIN intel_release_times t
               ON t.item_id=r.item_id AND t.content_hash=r.content_hash
            WHERE r.market='CN_A' AND r.category='OVERSEAS' AND r.source_tier='PUBLIC_FEED'
              AND r.materiality_passed=TRUE AND r.trade_date<=? AND r.source_name<>'' AND r.title<>''
              AND t.released_at>? AND t.released_at<? AND t.first_seen<=? AND t.released_at<=t.first_seen
            ORDER BY r.importance_score DESC,t.released_at DESC,r.item_id LIMIT 250""",
        [now.astimezone(CN).date(), start, end, now.astimezone(UTC).replace(tzinfo=None)],
    )
    close_day = start.replace(tzinfo=UTC).astimezone(CN).date()
    themes: dict[str, str] = {}
    symbols: set[str] = set()
    if rows:
        themes = {
            r["sector_name"]: strip_sector_prefix(r["sector_code"])
            for r in db.fetchall_dicts(
                f"""WITH members AS (
                       SELECT {SECTOR_CODE_SQL} AS sector_code, sector_name FROM sector_member_map
                       WHERE trade_date=? AND level='CONCEPT'
                   )
                   SELECT min(sector_code) AS sector_code,sector_name FROM members
                   WHERE sector_code<>'' GROUP BY sector_name
                   HAVING count(DISTINCT sector_code)=1 ORDER BY sector_code""",
                [close_day],
            )
        }
        symbols = {
            r["symbol"]
            for r in db.fetchall_dicts(
                "SELECT symbol FROM screener_daily_snapshot WHERE trade_date=? AND close>0", [close_day]
            )
        }
    grouped: dict[str, Row] = {}
    seen: set[str] = set()
    for r in rows:
        url = _source(r["url"])
        match = next((k for k in _strings(r["themes_json"]) if k in themes), None)
        codes = [v.upper() for v in _strings(r["symbols_json"]) if v.upper() in symbols]
        title = r["title"].strip()
        normalized = re.sub(r"[^\w]+", "", title).casefold()
        if not normalized or not url or not (match or codes):
            continue
        if r["content_hash"] in seen or normalized in grouped:
            if normalized in grouped:
                grouped[normalized]["repeats"] += 1
            continue
        seen.add(r["content_hash"])
        related = (f"同题材「{match}」" if match else "") + (
            "　关联标的 " + "、".join(codes[:4]) if codes else ""
        )
        grouped[normalized] = {
            "id": fingerprint("overnight", close_day.isoformat(), normalized),
            "title": title,
            "source": r["source_name"].removesuffix("RSS"),
            "url": url,
            "kind": "overnight",
            "day": close_day.isoformat(),
            "published": stamp(r["released_at"]),
            "basis": f"比对 {close_day} 的本地记录，{related.strip()}。",
            "caution": "主题和标的来自公开信息的关联匹配，未证实直接业务关系或涨跌方向。开盘后核对成交与板块广度。",
            "_score": r["importance_score"],
            "_members": codes,
            "repeats": 1,
            "sector": themes.get(match) if match else None,
        }
    return {"start": stamp(start), "end": stamp(end), "items": list(grouped.values())}
