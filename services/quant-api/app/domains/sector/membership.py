"""Membership known on each session. A name is a label, never a join key."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from app.domains.review.panoramic.diffusion_taxonomy import NOISE_THEME_TOKENS
from app.domains.sector.super_sectors import normalize_theme_key, resolve_super_sector_for_theme_name
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient

Definition = dict[str, Any]
Membership = dict[str, Definition]

# Use the same anchored pattern in DuckDB before joins and distinct counts.
SECTOR_PREFIX = "(?i)^KPL:"
SECTOR_CODE_SQL = f"trim(regexp_replace(trim(sector_code), '{SECTOR_PREFIX}', ''))"


def strip_sector_prefix(code: str) -> str:
    return re.sub(SECTOR_PREFIX, "", (code or "").strip()).strip()


def _label_ok(name: str) -> bool:
    if not name or any(token in name for token in NOISE_THEME_TOKENS):
        return False
    return not (len(name) >= 6 and name[:-1].isdigit() and name[-1].lower() in ("k", "c"))


def _symbols(raw: Any) -> set[str]:
    try:
        symbols = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return set()
    if not isinstance(symbols, list):
        return set()
    return {normalize_symbol(s.strip()) for s in symbols if isinstance(s, str) and s.strip()}


def membership_timeline(
    db: DuckDBClient, dates: list[str], level: str = "CONCEPT", *, named: bool = True,
) -> dict[str, Membership]:
    """Carry forward the last dated definition per ID. Empty revisions retire a pool."""
    ordered = sorted(set(dates))
    if not ordered:
        return {}
    start, until = ordered[0], ordered[-1]
    revisions: dict[str, Membership] = defaultdict(dict)
    names: dict[str, dict[str, str]] = defaultdict(dict)
    if level == "CONCEPT":
        if named:
            label_rows = db.fetchall_dicts(
                """WITH labels AS (
                    SELECT trade_date, theme_code AS code, theme_name, 1 AS priority FROM theme_daily_flow
                    UNION ALL SELECT trade_date, theme_code, theme_name, 2 FROM theme_kpl_members
                    UNION ALL SELECT trade_date, theme_code, theme_name, 3 FROM theme_auction_daily
                    UNION ALL SELECT trade_date, theme_id, theme_name, 4 FROM theme_rotation_daily
                )
                SELECT trade_date, code, theme_name FROM labels
                WHERE trade_date <= ? AND trim(theme_name) <> ''
                QUALIFY row_number() OVER (PARTITION BY code, greatest(trade_date, ?::DATE)
                     ORDER BY trade_date DESC, priority, theme_name) = 1""", [until, start],
            )
            for r in label_rows:
                names[str(r["trade_date"])][str(r["code"])] = r["theme_name"].strip()
        rows = db.fetchall_dicts(
            """SELECT trade_date, theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date <= ?
            QUALIFY row_number() OVER (PARTITION BY theme_symbol, greatest(trade_date, ?::DATE)
                                        ORDER BY trade_date DESC) = 1""", [until, start],
        )
        labels = {code for dated in names.values() for code in dated}
        for r in rows:
            code = str(r["theme_symbol"])
            if named and code not in labels:
                continue
            td = str(r["trade_date"])
            revisions[td][code] = {"members": _symbols(r["symbols_json"]), "member_date": td,
                                   "parent_sector_id": "", "sector_name": "", "source": "theme"}
    mapped = db.fetchall_dicts(
        """WITH versions AS (
           SELECT trade_date, sector_code, min(sector_name) AS sector_name,
                  min(parent_sector_id) AS parent_sector_id, list(DISTINCT upper(symbol)) AS members
           FROM sector_member_map WHERE level = ? AND trade_date <= ? GROUP BY trade_date, sector_code)
           SELECT * FROM versions
           QUALIFY row_number() OVER (PARTITION BY sector_code, greatest(trade_date, ?::DATE)
                                        ORDER BY trade_date DESC) = 1""", [level, until, start],
    )
    for r in mapped:
        code = str(r["sector_code"]).strip()
        td = str(r["trade_date"])
        name = str(r["sector_name"] or "").strip()
        revisions[td][code] = {
            "members": _symbols(r["members"]), "member_date": td, "sector_name": name,
            "parent_sector_id": str(r["parent_sector_id"] or ""), "source": "mapped",
        }
        if name:
            names[td][code] = name

    timeline: dict[str, Membership] = {}
    labels_by_id: dict[str, str] = {}
    known: Membership = {}
    current: Membership = {}
    sessions = set(ordered)
    for td in sorted(sessions | set(names) | set(revisions)):
        labels_by_id.update(names.get(td, {}))
        known.update(revisions.get(td, {}))
        for code in set(names.get(td, {})) | set(revisions.get(td, {})):
            if code not in known:
                continue
            item = known[code]
            name = labels_by_id.get(code, "")
            if not item["members"] or (named and (not name or (level == "CONCEPT" and not _label_ok(name)))):
                current.pop(code, None)
                continue
            parent = resolve_super_sector_for_theme_name(name) if level == "CONCEPT" and name else None
            current[code] = {
                **item, "sector_name": name, "parent_sector_id": item["parent_sector_id"] or (parent[0] if parent else ""),
            }
        if td in sessions:
            visible = current.copy()
            for key, source in current.items():
                if level != "CONCEPT" or not key.upper().startswith("KPL:"):
                    continue
                alias = strip_sector_prefix(key)
                base = current.get(alias)
                if not base or source["sector_name"] != base["sector_name"]:
                    continue
                # A newer revision supersedes a stale alias instead of reviving removed members.
                if base["member_date"] == source["member_date"]:
                    visible[alias] = {**base, "members": base["members"] | source["members"]}
                elif base["member_date"] < source["member_date"]:
                    visible[alias] = source
                visible.pop(key, None)
            timeline[td] = visible
    return timeline


def member_lists(db: DuckDBClient, target: str) -> dict[str, list[str]]:
    mapped = membership_timeline(db, [target], named=False)[target]
    return {code: sorted(data["members"]) for code, data in mapped.items()}


def resolve_sector_def(
    definitions: dict[str, Membership], sector_code: str, level: str,
) -> tuple[str, str, Definition | None]:
    """Prefer an exact ID. Ambiguous names require an explicit level and identity."""
    requested = str(level or "CONCEPT").upper()
    order = [requested] + [lv for lv in ("CONCEPT", "INDUSTRY", "SUPER") if lv != requested]
    for lv in order:
        pool = definitions.get(lv) or {}
        ids = [sector_code]
        if lv == "CONCEPT" and sector_code.upper().startswith("KPL:"):
            ids.append(strip_sector_prefix(sector_code))
        for code in ids:
            if code in pool:
                return lv, code, pool[code]
    query = normalize_theme_key(sector_code)
    candidates = []
    for lv in order:
        matches = [(lv, code, item) for code, item in definitions.get(lv, {}).items()
                   if item["sector_name"] == sector_code or (query and normalize_theme_key(item["sector_name"]) == query)]
        if len(matches) == 1 and lv == requested:
            return matches[0]
        candidates += matches
    return candidates[0] if len(candidates) == 1 else (requested, sector_code, None)
