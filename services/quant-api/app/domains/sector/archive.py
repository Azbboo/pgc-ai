"""Worker close snapshots. Recomputing a chart never rewrites a prior decision."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, time
from typing import Any

from app.domains.market.sessions import CN, session_day
from app.domains.sector.constituent_service import attach_core_leaders, stock_facts, trend_observations
from app.domains.sector.discovery import _tracks
from app.domains.sector.minutes import Book, imported_returns
from app.domains.sector.style_market import style_at_close
from app.engines.sector_decision import RULESET
from app.engines.sector_resonance import compute_sector_universe_series
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
LEVELS = ("CONCEPT", "INDUSTRY", "SUPER")


def rank_history(inp: Row, level: str) -> list[Row]:
    return compute_sector_universe_series(
        prior_etf_day=inp.get("prior_etf_day"),
        dates=inp["dates"], level=level, sector_defs=inp["defs_by_level"][level],
        definitions=inp["definitions"][level], industries_by_date=inp["industries_by_date"],
        **{key: inp[key] for key in (
            "bars_by_date", "limits_by_date", "industry_map", "capital_flow_by_date",
            "etf_flow_by_date", "theme_flow_by_date", "catalyst_counts_by_date",
        )},
    )


def _read(
    db: DuckDBClient, start: str, until: str, level: str, pointer: str | None = None,
) -> dict[str, Row | None]:
    if not db.fetch_scalar("SELECT COUNT(*) FROM information_schema.tables WHERE table_name='sector_close_archive'"):
        return {}
    field = "json_extract(payload, ?)" if pointer is not None else "payload"
    params = [pointer] if pointer is not None else []
    # Publication stamps are stored in UTC. Keep a missing key on a published
    # date distinct from an unpublished date: only the latter may be recomputed.
    rows = db.fetchall_dicts(
        f"""SELECT trade_date, {field} AS data FROM sector_close_archive
            WHERE level=? AND level NOT LIKE 'LP:%' AND trade_date BETWEEN ? AND ?
            AND published_at >= trade_date + INTERVAL '7 hours 5 minutes'
            AND published_at < trade_date + INTERVAL '16 hours'
            ORDER BY trade_date""", [*params, level, start, until],
    )
    return {
        str(r["trade_date"]): json.loads(r["data"]) if isinstance(r["data"], str) else r["data"]
        for r in rows if session_day(r["trade_date"])
    }


def read_closes(
    db: DuckDBClient, start: str, until: str, level: str, *, only: str | None = None,
) -> dict[str, dict[str, Row]]:
    if only is None:
        return {td: row or {} for td, row in _read(db, start, until, level).items()}
    pointer = "/" + only.replace("~", "~0").replace("/", "~1")
    return {td: {only: row} if row else {} for td, row in _read(db, start, until, level, pointer).items()}


def read_universe(db: DuckDBClient, day: str, *, stocks: bool = False) -> Row | None:
    return _read(db, day, day, "MEMBERS", "/stocks" if stocks else "/definitions").get(day)


def read_minutes(db: DuckDBClient, day: str) -> Book:
    return _read(db, day, day, "MINUTES").get(day) or {}


def _capture_universe(db: DuckDBClient, inp: Row, td: str) -> Row:
    # Each stock belongs to many concepts. Store its evidence only once per session.
    stocks = stock_facts(db, td, [r["symbol"] for r in inp["bars_by_date"][td]], inp["industry_map"])
    definitions = {
        level: {code: {**item, "members": sorted(item["members"])} for code, item in pool.items()}
        for level, pool in inp["defs_by_level"].items()
    }
    return {"stocks": stocks, "definitions": definitions}


def close_facts(
    db: DuckDBClient, inp: Row, level: str, *, at: datetime | None = None,
    session: str | None = None, ranked: list[Row] | None = None, only: str | None = None,
    stocks: dict[str, Row] | None = None,
) -> dict[str, Row]:
    dates = inp["dates"]
    selected = session or dates[-1]
    source = ranked if ranked is not None else rank_history(inp, level)
    latest = [dict(r) for r in source if r["trade_date"] == selected and (not only or only == r["sector_code"])]
    defs = inp["definitions"][level][selected]
    attach_core_leaders(db, selected, latest, defs, industries=inp["industries_by_date"][selected])
    if stocks is None:
        names = sorted({s for row in latest for s in defs[row["sector_code"]]["members"]})
        stocks = stock_facts(db, selected, names, inp["industries_by_date"][selected])
    facts = {}
    for row in latest:
        code = row["sector_code"]
        symbols = defs[code]["members"]
        observed = sorted(s for s in symbols if s in stocks)
        ready, leaders = trend_observations([stocks[s] for s in observed])
        state = {
            **row, "archived": at is not None, "published_at": at.isoformat() if at else None,
            "tracks": _tracks(row, row["consecutive_days"]), "members": sorted(symbols),
            "observed": observed, "trend_observed": ready, "trend_leaders": leaders,
        }
        facts[code] = state
    return facts


def capture_close(db: DuckDBClient, at: datetime, verified: set[str]) -> int:
    """Called only for a final close verified by the worker. Never backdate a capture."""
    from app.domains.sector.inputs import _load_sector_inputs_from_db

    if getattr(db, "read_only", False) or not verified:
        return 0
    if not at.tzinfo:
        return 0
    at = at.astimezone(CN)
    if at.time() < time(15, 5) or not session_day(at.date()):
        return 0
    td = at.date().isoformat()
    if db.fetch_scalar("SELECT count(*) FROM sector_close_archive WHERE trade_date=? AND level NOT LIKE 'LP:%'", [td]):
        return 0
    symbols = {s for s, in db.fetchall_tuples(
        "SELECT upper(symbol) FROM screener_daily_snapshot WHERE trade_date=? AND close>0 AND vol>0", [td],
    )}
    if not symbols or not symbols.issubset(verified):
        return 0
    inp = _load_sector_inputs_from_db(db, days=50, end_trade_date=td)
    if not inp["dates"] or inp["dates"][-1] != td:
        return 0
    universe = _capture_universe(db, inp, td)
    payloads = {level: data for level in LEVELS
                if (data := close_facts(db, inp, level, at=at, stocks=universe["stocks"]))}
    if not payloads:
        return 0
    count = len(payloads)
    payloads["MEMBERS"] = universe
    if minutes := imported_returns(db, td, verified, now=at):
        payloads["MINUTES"] = minutes
    if style := style_at_close(db, at):
        payloads["STYLE"] = style
    # A single statement keeps rankings, definitions and constituent facts atomic.
    stamp = at.astimezone(UTC).replace(tzinfo=None)
    params: list[Any] = []
    for level, payload in payloads.items():
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        params.extend((td, level, RULESET, raw, stamp))
    values = ",".join("(?,?,?,?,?)" for _ in payloads)
    db.execute(f"""INSERT INTO sector_close_archive (trade_date,level,ruleset,payload,published_at)
                    VALUES {values} ON CONFLICT(trade_date,level) DO NOTHING""", params)
    return count


def overlay_history(series: list[Row], stored: dict[str, dict[str, Row]]) -> list[Row]:
    if not stored:
        return series
    by_date: dict[str, list[Row]] = defaultdict(list)
    for r in series:
        if r["trade_date"] not in stored:
            by_date[r["trade_date"]].append(r)
    for td, rows in stored.items():
        by_date[td] = [{k: v for k, v in r.items() if k not in ("members", "observed", "trend_observed")} for r in rows.values()]
    return [r for td in sorted(by_date) for r in by_date[td]]


def role_changes(now: Row, before: Row | None, *, trend: bool = False) -> list[Row]:
    if not before:
        return []
    field = "trend_leaders" if trend else "core_leaders"
    coverage = "trend_observed" if trend else "observed"
    new = {x["symbol"]: x for x in now.get(field, [])}
    old = {x["symbol"]: x for x in before.get(field, [])}
    comparable = set(now.get(coverage, [])) & set(before.get(coverage, []))
    return [
        {"symbol": sym, "name": (new.get(sym) or old[sym])["name"], "change": "进入" if sym in new else "退出"}
        for sym in sorted((new.keys() ^ old.keys()) & comparable)
    ]


def archived_stocks(db: DuckDBClient, days: list[str], symbols: list[str]) -> dict[str, dict[str, Row]]:
    """Extract only the chosen securities, not an entire multi-month stock universe."""
    if not days or not symbols or not db.fetch_scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name='sector_close_archive'"
    ):
        return {}
    keys = ["/stocks/" + s.replace("~", "~0").replace("/", "~1") for s in symbols]
    results = {}
    for day, stocks in db.fetchall_tuples(
        """SELECT trade_date, json_extract(payload, ?) FROM sector_close_archive
           WHERE level='MEMBERS' AND trade_date BETWEEN ? AND ?
             AND published_at >= trade_date + INTERVAL '7 hours 5 minutes'
             AND published_at < trade_date + INTERVAL '16 hours'""",
        [keys, days[0], days[-1]],
    ):
        if str(day) in days and session_day(day):
            results[str(day)] = {
                sym: json.loads(raw) if isinstance(raw, str) else raw
                for sym, raw in zip(symbols, stocks, strict=True) if raw
            }
    return results
