"""Point-in-time market context for the KOL board. All reads here are OLAP only."""

from __future__ import annotations

import json
from typing import Any

from app.domains.market.industry_history import industries_at
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

Theme = tuple[str, float, float]
Row = dict[str, Any]


def _tables(db: DuckDBClient) -> set[str]:
    return {r["table_name"] for r in db.fetchall_dicts(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
    )}


def _load_olap_quote_map(db: DuckDBClient, symbols: list[str], as_of_day: str) -> dict[str, Row]:
    if not symbols:
        return {}
    tables = _tables(db)
    quotes: dict[str, Row] = {}
    symbols = list(dict.fromkeys(s.upper() for s in symbols))
    for table in ("screener_daily_snapshot", "daily_quotes"):
        missing = [s for s in symbols if s not in quotes]
        if not missing or table not in tables:
            continue
        boards = "consec_boards" if table == "daily_quotes" else "0"
        rows = db.fetchall_dicts(
            f"""SELECT upper(symbol) AS symbol, name, close, pct_chg, {boards} AS boards
                FROM {table}
                WHERE trade_date <= ? AND close > 0 AND isfinite(close)
                  AND upper(symbol) IN ({','.join('?' for _ in missing)})
                QUALIFY row_number() OVER (PARTITION BY upper(symbol) ORDER BY trade_date DESC) = 1""",
            [as_of_day, *missing],
        )
        for row in rows:
            quotes[row["symbol"]] = dict(
                name=row["name"] or "", close=safe_float(row["close"]),
                pct_chg=round(safe_float(row["pct_chg"]), 2),
                consec_boards=int(row["boards"] or 0), industry="",
            )
    if "stock_directory" in tables:
        industries = industries_at(db, as_of_day)
        for row in db.fetchall_dicts(
            f"""SELECT upper(symbol) AS symbol, name FROM stock_directory
                WHERE upper(symbol) IN ({','.join('?' for _ in symbols)}) AND updated_at <= ?""",
            [*symbols, as_of_day + ' 07:00:00'],
        ):
            quote = quotes.setdefault(row["symbol"], dict(close=0.0, pct_chg=0.0, consec_boards=0, industry=""))
            quote["name"] = quote.get("name") or row["name"] or ""
        for symbol in symbols:
            if symbol in industries:
                quote = quotes.setdefault(symbol, dict(name="", close=0.0, pct_chg=0.0, consec_boards=0))
                quote["industry"] = industries[symbol]
    return quotes


def _latest(db: DuckDBClient, table: str, day: str, fields: str, guard: str) -> list[Row]:
    return db.fetchall_dicts(
        f"""SELECT trade_date, {fields} FROM {table}
            WHERE trade_date <= ? AND {guard}
            QUALIFY trade_date = max(trade_date) OVER ()""", [day],
    )


def _theme_meta(db: DuckDBClient, tables: set[str], day: str) -> tuple[dict[str, Theme], bool]:
    sectors, flows = [], []
    if "sector_universe_daily" in tables:
        sectors = _latest(
            db, "sector_universe_daily", day,
            "sector_code AS code, sector_name AS name, resonance_score AS heat, avg_pct AS gain",
            f"""{CAUSAL_SECTOR_SQL} AND level IN ('CONCEPT', 'INDUSTRY')
                AND upper(sector_code) NOT LIKE 'KPLLIB:%' AND trim(sector_name) <> ''""",
        )
    if "theme_daily_flow" in tables:
        flows = _latest(
            db, "theme_daily_flow", day,
            "theme_code AS code, theme_name AS name, zt_cnt AS heat, pct_chg AS gain",
            "upper(theme_code) NOT LIKE 'KPLLIB:%' AND trim(theme_name) <> ''",
        )
    live = bool(sectors or flows)
    rows = flows + sectors  # Prefer causally certified sector metadata on a tie.
    if not live and "theme_rotation_daily" in tables:
        rows = _latest(
            db, "theme_rotation_daily", day,
            "theme_id AS code, theme_name AS name, heat_score AS heat, sector_gain_pct AS gain",
            "upper(theme_id) NOT LIKE 'KPLLIB:%' AND trim(theme_name) <> ''",
        )
    latest = max((r["trade_date"] for r in rows), default=None)
    meta = {
        str(r["code"]).strip(): (r["name"].strip(), safe_float(r["heat"]), round(safe_float(r["gain"]), 2))
        for r in rows if r["trade_date"] == latest
    }
    return meta, live


def _load_olap_theme_context(
    db: DuckDBClient, as_of_day: str,
) -> tuple[dict[str, list[str]], dict[str, list[Theme]], dict[str, float]]:
    tables = _tables(db)
    meta, live = _theme_meta(db, tables, as_of_day)
    ladder: dict[str, list[str]] = {}
    if (not live or "theme_members_cache" not in tables) and "echelon_ladder_daily" in tables:
        for row in _latest(
            db, "echelon_ladder_daily", as_of_day, "upper(symbol) AS symbol, theme_name",
            "coalesce(upper(theme_id), '') NOT LIKE 'KPLLIB:%' AND trim(theme_name) <> ''",
        ):
            ladder.setdefault(row["symbol"], []).append(row["theme_name"].strip())

    members: dict[str, list[Theme]] = {}
    if meta and "theme_members_cache" in tables:
        rows = db.fetchall_dicts(
            """SELECT theme_symbol, symbols_json FROM theme_members_cache
               WHERE trade_date <= ? AND upper(theme_symbol) NOT LIKE 'KPLLIB:%'
                 AND json_type(try_cast(symbols_json AS JSON)) = 'ARRAY'
               QUALIFY row_number() OVER (PARTITION BY theme_symbol ORDER BY trade_date DESC) = 1""",
            [as_of_day],
        )
        for row in rows:
            theme = meta.get(row["theme_symbol"])
            if theme:
                raw = row["symbols_json"]
                values = json.loads(raw) if isinstance(raw, str) else raw
                for symbol in {normalize_symbol(s) for s in values if isinstance(s, str) and s.strip()}:
                    members.setdefault(symbol, []).append(theme)
        for themes in members.values():
            themes.sort(key=lambda item: (-item[1], -item[2], item[0]))
    return ladder, members, {name: gain for name, _, gain in meta.values()}
