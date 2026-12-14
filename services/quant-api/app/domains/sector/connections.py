"""Dated overlaps, event references and separately labelled chain hypotheses."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.domains.monitor.preferences import stamp
from app.domains.review.panoramic.diffusion_taxonomy import match_chain_tier
from app.domains.sector.archive import read_universe
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]
LEVELS = ("CONCEPT", "INDUSTRY", "SUPER")


def linked_ids(value: Any) -> set[str]:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return set()
    return {s for s in parsed if isinstance(s, str) and s} if isinstance(parsed, list) else set()


def source_link(value: str | None) -> str:
    link = (value or "").strip()
    try:
        url = urlparse(link)
        if url.scheme in ("http", "https") and url.hostname and url.username is None:
            return link
    except ValueError:
        pass
    return ""


def verified_news(db: DuckDBClient, row: Row, target: date) -> list[Row]:
    end = datetime.combine(target, time(15), ZoneInfo("Asia/Shanghai")).astimezone(UTC).replace(tzinfo=None)
    try:
        rows = db.fetchall_dicts(
            """SELECT i.title,i.source_name,i.url,i.themes_json,i.symbols_json,t.released_at,t.first_seen
               FROM intel_raw_items i JOIN intel_release_times t
               ON t.item_id=i.item_id AND t.content_hash=i.content_hash
               WHERE market='CN_A' AND i.source_tier='PUBLIC_FEED' AND trade_date<=? AND t.released_at BETWEEN ? AND ?
                 AND t.first_seen>=t.released_at AND t.first_seen<=?
               ORDER BY t.released_at DESC,i.item_id LIMIT 600""", [target, end - timedelta(days=3), end, end],
        )
    except Exception:
        # Older read-only snapshots have no release ledger.
        return []
    events = []
    pool = set(row["members"])
    for news in rows:
        common = pool & {normalize_symbol(s) for s in linked_ids(news["symbols_json"])}
        exact = row["level"] == "CONCEPT" and row["sector_code"] in linked_ids(news["themes_json"])
        if not common and not exact:
            continue
        link = source_link(news.get("url"))
        events.append({
            "title": news["title"], "source": news["source_name"], "url": link,
            "symbols": sorted(common), "exact": exact,
            "published": stamp(news["released_at"]), "first_seen": stamp(news["first_seen"]),
            "basis": "题材编号匹配" if exact else "提及 " + str(len(common)) + " 只成分股",
        })
        if len(events) == 6:
            break
    return events


def _names(db: DuckDBClient, inp: Row, td: str) -> dict[str, str]:
    saved = read_universe(db, td, stocks=True)
    if saved is not None:
        return {symbol: r["name"] for symbol, r in saved.items()}
    return {r["symbol"]: r["name"] for r in inp["bars_by_date"][td]
            if "ST" not in r["name"].upper() and "退" not in r["name"]}


def _path(left: str, right: str) -> Row | None:
    # The tier vocabulary is a hypothesis, never evidence of a supplier contract.
    if not left or not right or left == right:
        return None
    direction = match_chain_tier(left, right)
    reverse = match_chain_tier(right, left)
    if bool(direction) == bool(reverse):
        return None
    tier = direction or reverse
    if tier is None:
        return None
    parent, child = (left, right) if direction else (right, left)
    return {"parent": parent, "child": child, "tier": tier[1], "stage": tier[0]}


def _related(row: Row, inp: Row, level: str, names: dict[str, str], events: list[Row], query: str = "") -> list[Row]:
    base = set(row["members"])
    hits = []
    td = row["trade_date"]
    for code, other in inp["definitions"][level][td].items():
        if row["level"] == level and code == row["sector_code"]:
            continue
        label = other["sector_name"]
        pool = other["members"]
        if not label or not pool:
            continue
        shared = base & pool
        path = _path(row["sector_name"], label)
        if not shared and not path:
            continue
        if query and query not in label.casefold() and query not in code.casefold() and not any(
            query in names.get(sym, "").casefold() or query in sym.casefold() for sym in shared
        ):
            continue
        targets = sorted(shared & names.keys())
        mentioned = [(i, sorted(set(event["symbols"]) & shared)) for i, event in enumerate(events)]
        directly = {sym for _, links in mentioned for sym in links}
        examples = sorted(targets, key=lambda sym: (
            not bool(query and (query in names[sym].casefold() or query in sym.casefold())),
            sym not in directly, sym,
        ))[:4]
        evidence = [{"event": i, "symbols": links[:4]} for i, links in mentioned if links]
        hits.append({
            "level": level, "code": code, "name": label, "overlap": len(shared), "total": len(pool),
            "covered": len(pool & names.keys()), "date": other.get("member_date"),
            "source": other.get("source") or "directory", "path": path,
            "inference": f"{path['child']}可能属于{path['parent']}的{path['tier']}环节" if path else "",
            "examples": examples, "mentions": evidence,
        })
    hits.sort(key=lambda hit: (-hit["overlap"], not hit["path"], hit["code"]))
    return hits


def _assemble(db: DuckDBClient, row: Row, inp: Row, day: date, query: str = "",
              level: str = "", offset: int | None = None) -> Row:
    td = day.isoformat()
    names = _names(db, inp, td)
    events = verified_news(db, row, day)
    result: list[Row] = []
    counts = {}
    for key in LEVELS:
        hits = _related(row, inp, key, names, events, query)
        counts[key] = len(hits)
        if offset is None:
            result.extend(hits[:4])
            result.extend([hit for hit in hits[4:] if hit["path"]][:2])
        elif not level or key == level:
            result.extend(hits)
    total = counts[level] if level else sum(counts.values())
    if offset is not None:
        result = result[offset:offset+16]
    for event in events:
        event["symbols"] = [s for s in event["symbols"] if s in names][:8]
    ids = {s for hit in result for s in hit["examples"]} | {s for event in events for s in event["symbols"]}
    return {"related": result, "events": events, "connection_counts": counts, "connection_total": total,
            "examples": {s: names[s] for s in sorted(ids)}}


def overview(db: DuckDBClient, row: Row, inp: Row, target: date) -> Row:
    return _assemble(db, row, inp, target)


def lookup(
    db: DuckDBClient, level: str, code: str, target: date, *,
    category: str | None, query: str, offset: int,
) -> Row:
    td = target.isoformat()
    inp = _load_sector_inputs_from_db(db, days=10, end_trade_date=td)
    if not inp["dates"] or inp["dates"][-1] != td:
        raise HTTPException(404, "该交易日没有可核对的板块记录")
    base = inp["definitions"][level][td].get(code)
    if base is None:
        raise HTTPException(404, "当日没有对应板块的成分记录")
    context = {"level": level, "sector_code": code, "trade_date": td}
    facts = _assemble(db, {**context, **base}, inp, target, query.strip().casefold(), category or "", offset)
    return {**context, **facts, "offset": offset, "has_more": offset+len(facts["related"]) < facts["connection_total"]}
