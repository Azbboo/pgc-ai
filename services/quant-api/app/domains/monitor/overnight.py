"""Map dated public releases to domestic observations. Never infer a publication time from ingestion."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time
from urllib.parse import urlsplit

from app.domains.cross_market.members import constituents
from app.domains.cross_market.subtheme_catalog import BY_CODE, display_text, match_codes
from app.domains.cross_market.us_trends import us_trends
from app.domains.market.sessions import domestic_day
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
        return {"start": None, "end": None, "items": [], "us_sector_trends": []}
    start, end = window
    rows = db.fetchall_dicts(
        """SELECT r.item_id,r.title,r.summary,r.category,r.source_name,r.url,r.symbols_json,r.themes_json,r.content_hash,
                  r.importance_score,t.released_at
             FROM intel_raw_items r JOIN intel_release_times t
               ON t.item_id=r.item_id AND t.content_hash=r.content_hash
            WHERE r.market='CN_A' AND (r.category='OVERSEAS' OR (r.category='FLASH' AND r.source_name IN ('新浪财经7x24','同花顺快讯'))) AND r.source_tier='PUBLIC_FEED'
              AND r.materiality_passed=TRUE AND r.trade_date<=? AND r.source_name<>'' AND r.title<>''
              AND t.released_at>? AND t.released_at<? AND t.first_seen<=? AND t.released_at<=t.first_seen
            ORDER BY r.importance_score DESC,t.released_at DESC,r.item_id LIMIT 250""",
        [now.astimezone(CN).date(), start, end, end],
    )
    close_day = start.replace(tzinfo=UTC).astimezone(CN).date()
    next_day = domestic_day(close_day)
    trends = (
        [
            t
            for t in us_trends(db, next_day, end.replace(tzinfo=UTC))
            if t["active"] and t["us_trade_date"] >= str(close_day)
        ]
        if next_day
        else []
    )
    pools = constituents(db, close_day) if rows or trends else {}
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
                """SELECT s.symbol FROM screener_daily_snapshot s LEFT JOIN stock_directory d USING(symbol)
                   WHERE s.trade_date=? AND s.close>0 AND s.vol>0 AND upper(s.name) NOT LIKE '%ST%'
                     AND s.name NOT LIKE '%退%' AND coalesce(d.list_status,'L')='L'
                     AND upper(coalesce(d.name,'')) NOT LIKE '%ST%' AND coalesce(d.name,'') NOT LIKE '%退%'
                     AND NOT EXISTS(SELECT 1 FROM stock_fundamental_risk f WHERE f.symbol=s.symbol
                            AND f.as_of_date=s.trade_date AND (f.is_suspended OR f.is_st_official))""",
                [close_day],
            )
        }
    grouped: dict[str, Row] = {}
    seen: set[str] = set()
    for r in rows:
        url = _source(r["url"])
        match = next((k for k in _strings(r["themes_json"]) if k in themes), None)
        codes = [v.upper() for v in _strings(r["symbols_json"]) if v.upper() in symbols]
        title = display_text(r["title"].strip())
        matches = match_codes(" ".join([title, r["summary"] or "", *_strings(r["themes_json"])]))
        for code in matches:
            codes.extend(s for s in pools.get(code, ()) if s not in codes)
        if not match and matches:
            match = BY_CODE[matches[0]].name
        if r["category"] == "FLASH" and not matches:
            continue
        normalized = re.sub(r"[^\w]+", "", title).casefold()
        if not normalized or (not url and (r["url"] or r["category"] != "FLASH")) or not (match or codes):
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
            "source": display_text(r["source_name"].removesuffix("RSS")),
            "url": url,
            "kind": "overnight",
            "day": close_day.isoformat(),
            "published": stamp(r["released_at"]),
            "basis": f"比对 {close_day} 的本地记录，{related.strip()}。",
            "caution": "主题和标的来自公开信息的关联匹配，未证实直接业务关系或涨跌方向。开盘后核对成交与板块广度。",
            "_score": r["importance_score"],
            "_members": codes,
            "repeats": 1,
            "sector": themes.get(match) or next(iter(matches), None),
            "subtheme_codes": matches,
        }
    names = (
        {
            r["symbol"]: r["name"]
            for r in db.fetchall_dicts(
                "SELECT symbol,name FROM screener_daily_snapshot WHERE trade_date=?", [close_day]
            )
        }
        if trends
        else {}
    )
    for t in sorted(trends, key=lambda t: -abs(t["ret_1d"] or 0)):
        code = t["subtheme_code"]
        members = pools.get(code, [])
        leaders = "、".join(
            f"{s['name_cn']}({s['symbol']}){s['ret_1d']:+.2f}%"
            for s in t["leaders"]
            if s["us_trade_date"] == t["us_trade_date"] and s["ret_1d"] is not None
        )
        change = f"{t['ret_1d']:+.2f}%" if t["ret_1d"] is not None else "单日涨幅待补"
        five = f"，近五日{t['ret_5d']:+.2f}%" if t["ret_5d"] is not None else ""
        grouped[code] = dict(
            id=fingerprint("us", str(close_day), code, t["us_trade_date"]),
            kind="overnight",
            day=str(close_day),
            title=f"美股板块隔夜趋势映射 · {t['name_cn']}({t['symbol']}) {change}",
            source=t["source"] or "美股收盘行情",
            url=None,
            published=None,
            sector=code,
            basis=f"{t['us_trade_date']} 收盘{change}{five}。{leaders or '龙头行情待补'}。"
            f"对应A股「{t['subtheme_name']}」，{'、'.join(names[s] for s in members[:4]) or '成分待核'}。",
            caution="仅作隔夜对照，开盘后核对量价和板块广度。",
            _score=70,
            _members=members,
            repeats=1,
        )
    return {
        "start": stamp(start),
        "end": stamp(end),
        "items": list(grouped.values()),
        "us_sector_trends": trends,
    }
