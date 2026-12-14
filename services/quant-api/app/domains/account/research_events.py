"""What was knowable when? Each marker uses the time it first became observable."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.domains.market.directory_service import normalize_symbol
from app.domains.monitor.overnight import _source, _strings
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.strategy import tracking
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.storage.duckdb_client import DuckDBClient

CN = ZoneInfo("Asia/Shanghai")
KINDS = {
    "REPORT": "财报",
    "EARNINGS": "财报",
    "ANNOUNCEMENT": "公告",
    "NOTICE": "公告",
    "DISCLOSURE": "公告",
    "ANOMALY": "异动",
    "FLASH": "快讯",
}
ACTIONS = {"save": "记录计划", "connect": "调整共用入口", "check": "核对计划", "archive": "归档计划", "restore": "恢复计划"}


def local_day(moment: datetime) -> date:
    return moment.replace(tzinfo=UTC).astimezone(CN).date()


def boundary(day: date, hour: int = 15) -> datetime:
    return datetime.combine(day, time(hour), CN).astimezone(UTC).replace(tzinfo=None)


def _entry(
    symbol: str, kind: str, origin: str, title: str, seen: datetime, key: str, source: str, **extra
) -> Row:
    digest = hashlib.sha256(f"{symbol}|{origin}|{key}|{seen}".encode()).hexdigest()[:28]
    return {
        "id": str(local_day(seen)) + "." + digest,
        "kind": kind,
        "origin": origin,
        "symbol": symbol,
        "title": title,
        "source": source,
        "first_seen": stamp(seen),
        "released_at": None,
        "url": None,
        "day": None,
        **extra,
    }


def public_events(db: DuckDBClient, start: datetime, end: datetime, symbols: set[str]) -> list[Row]:
    if not symbols:
        return []
    narrow = " AND i.symbols_json LIKE ?" if len(symbols) == 1 else ""
    params = [start, end, local_day(end)]
    if narrow:
        params.append("%" + next(iter(symbols))[:6] + "%")
    rows = db.fetchall_dicts(
        """SELECT i.item_id,i.trade_date,i.content_hash,i.category,i.title,i.source_name,i.url,
                  i.symbols_json,t.released_at,t.first_seen
             FROM intel_raw_items i JOIN intel_release_times t
               ON i.item_id=t.item_id AND i.content_hash=t.content_hash
            WHERE i.market='CN_A' AND i.source_tier='PUBLIC_FEED'
              AND t.first_seen BETWEEN ? AND ? AND t.first_seen>=t.released_at
              AND i.trade_date<=? """
        + narrow
        + " ORDER BY t.first_seen DESC,i.item_id",
        params,
    )
    result = []
    for r in rows:
        if r["trade_date"] > local_day(r["first_seen"]) or not r["title"].strip():
            continue
        codes = {normalize_symbol(v) for v in _strings(r["symbols_json"])}
        for symbol in sorted(symbols & codes):
            result.append(
                _entry(
                    symbol,
                    KINDS.get(r["category"], "消息"),
                    "public",
                    r["title"],
                    r["first_seen"],
                    r["item_id"] + "." + r["content_hash"],
                    r["source_name"] or "公开披露",
                    url=_source(r["url"]),
                    released_at=stamp(r["released_at"]),
                    day=str(r["trade_date"]),
                )
            )
    return result


def _signals(db: DuckDBClient, symbol: str, start: datetime, end: datetime) -> list[Row]:
    if not db.fetch_scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name='strategy_close_archive'"
    ):
        return []
    items = db.fetchall_dicts(
        """SELECT trade_date,published_at,json_extract(payload,'$.signals') AS signals,
                    json_extract(payload,'$.versions') AS versions,ruleset
             FROM strategy_close_archive WHERE published_at BETWEEN ? AND ? AND trade_date<=? AND ruleset=?
             ORDER BY published_at DESC""",
        [start, end, local_day(end), tracking.RULESET],
    )
    result = []
    for r in items:
        if not tracking.eligible_release(r["trade_date"], r["published_at"]) or not r["signals"]:
            continue
        signals = json.loads(r["signals"]) if isinstance(r["signals"], str) else r["signals"]
        versions = json.loads(r["versions"]) if isinstance(r["versions"], str) else r["versions"]
        for sid, codes in signals.items():
            if sid not in STRATEGY_BY_ID or sid not in (versions or {}) or symbol not in codes:
                continue
            result.append(
                _entry(
                    symbol,
                    "入选",
                    "signal",
                    STRATEGY_BY_ID[sid]["name"],
                    r["published_at"],
                    sid + r["ruleset"],
                    "收盘选股记录",
                    day=str(r["trade_date"]),
                )
            )
    return result


def _personal(db: DuckDBClient, owner: str, symbol: str, start: datetime, end: datetime) -> list[Row]:
    params = [owner, symbol, start, end]
    notes = db.fetchall_dicts(
        """SELECT v.note_id,v.revision,v.payload,v.recorded_at,v.reason
             FROM user_thesis_versions v JOIN user_research_notes n
               ON n.note_id=v.note_id AND n.user_id=v.user_id
            WHERE v.user_id=? AND n.symbol=? AND v.recorded_at BETWEEN ? AND ?""",
        params,
    )
    plans = db.fetchall_dicts(
        """SELECT plan_id,revision,action,payload,recorded_at FROM user_plan_versions
            WHERE user_id=? AND symbol=? AND recorded_at BETWEEN ? AND ?""",
        params,
    )
    result = []
    for r in notes:
        title = json.loads(r["payload"])["draft"]["title"]
        result.append(
            _entry(
                symbol,
                "判断",
                "note",
                title,
                r["recorded_at"],
                r["note_id"] + str(r["revision"]),
                f"我的档案 · 第 {r['revision']} 版",
                detail=r["reason"],
            )
        )
    for r in plans:
        result.append(
            _entry(
                symbol,
                "计划",
                "plan",
                json.loads(r["payload"])["terms"]["goal"],
                r["recorded_at"],
                r["plan_id"] + str(r["revision"]),
                ACTIONS.get(r["action"], "修订计划") + f" · 第 {r['revision']} 版",
            )
        )
    return result


def timeline(db: DuckDBClient, owner: str | None, symbol: str, since: date, day: date | None) -> Row:
    now = utcnow()
    until = min(now, boundary(day)) if day else now
    if not date(1990, 1, 1) <= since <= local_day(until) or (local_day(until) - since).days > 366:
        raise HTTPException(422, "请核对日期，最多查一年")
    start = boundary(since, 0)
    items = public_events(db, start, until, {symbol}) + _signals(db, symbol, start, until)
    if owner and owner != "user-demo-trader":
        items.extend(_personal(db, owner, symbol, start, until))
    items.sort(key=lambda x: (x["first_seen"], x["id"]), reverse=True)
    return {"symbol": symbol, "until": stamp(until), "events": items[:500], "truncated": len(items) > 500}


def resolve(
    db: DuckDBClient, owner: str, symbol: str, ids: list[str], preserved: list[Row] | None = None
) -> list[Row]:
    """Only attach server-validated snapshots, or carry a citation verbatim from this very thesis."""
    found = {s["id"]: s for s in preserved or [] if s["symbol"] == symbol}
    if not ids:
        return []
    missing = set(ids) - found.keys()
    try:
        days = {date.fromisoformat(i[:10]) for i in missing}
    except ValueError:
        raise HTTPException(422, "引用日期无效") from None
    now = utcnow()
    for d in days:
        if d > local_day(now) or d.year < 1990:
            raise HTTPException(422, "引用日期无效")
        start = boundary(d, 0)
        end = min(now, start + timedelta(days=1))
        items = public_events(db, start, end, {symbol}) + _signals(db, symbol, start, end)
        items.extend(_personal(db, owner, symbol, start, end))
        found.update((r["id"], r) for r in items)
    if not set(ids) <= found.keys():
        raise HTTPException(409, "来源已变更，请重新确认引用")
    return [found[k] for k in dict.fromkeys(ids)]
