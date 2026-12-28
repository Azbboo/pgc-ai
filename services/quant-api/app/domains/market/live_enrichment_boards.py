"""Enrich official five-column rankings only with same-day concept data."""

import re
from typing import Any

from app.domains.market.live_enrichment_validators import finite_number, parse_strict_cn_date
from app.storage.duckdb_client import DuckDBClient


def _code(raw: Any) -> str | None:
    match = re.fullmatch(r"(?:kpl:)?([0-9]+k)", str(raw or "").strip().lower())
    return match[1] if match else None


def _rounded(value: Any, digits: int) -> float | None:
    number = finite_number(value)
    return round(number, digits) if number is not None else None


def _load_board(db: DuckDBClient, target_date: str, rows: list[dict[str, Any]]) -> None:
    try:
        sec_rows = db.fetchall_dicts(
            "SELECT sector_code, sector_name, avg_pct, resonance_score FROM sector_universe_daily "
            "WHERE trade_date = ? AND level = 'CONCEPT'",
            [target_date],
        )
    except Exception:
        return
    concepts = {code: r for r in sec_rows if (code := _code(r.get("sector_code")))}
    if not any(_code(it.get("theme_symbol")) in concepts for it in rows):
        return
    leaders: dict[str, dict[str, Any]] = {}
    try:
        lead_rows = db.fetchall_dicts(
            """
            SELECT m.theme_code, UPPER(m.symbol) AS symbol, q.name AS stock_name, q.pct_chg, q.amount_yi
            FROM (
                SELECT theme_code, symbol FROM theme_kpl_members WHERE trade_date = ?
                UNION ALL
                SELECT sector_code AS theme_code, symbol FROM sector_member_map WHERE trade_date = ? AND level = 'CONCEPT'
            ) m
            JOIN screener_daily_snapshot q ON q.trade_date = ? AND UPPER(q.symbol) = UPPER(m.symbol)
            WHERE q.pct_chg IS NOT NULL
            ORDER BY q.pct_chg DESC, COALESCE(q.amount_yi, 0) DESC
            """,
            [target_date, target_date, target_date],
        )
        for r in lead_rows:
            code = _code(r.get("theme_code"))
            if code and code in concepts:
                leaders.setdefault(code, r)
    except Exception:
        pass

    for item in rows:
        code = _code(item.get("theme_symbol"))
        if not code or code not in concepts:
            continue
        sector = concepts[code]
        item["pct_chg"] = _rounded(sector.get("avg_pct"), 2)
        item["heat_score"] = _rounded(sector.get("resonance_score"), 1)
        if lead := leaders.get(code):
            item["lead_stock_symbol"] = str(lead.get("symbol") or "").strip() or None
            item["lead_stock_name"] = str(lead.get("stock_name") or "").strip() or None
            item["lead_stock_pct"] = _rounded(lead.get("pct_chg"), 2)


def enrich_boards(items: list[dict[str, Any]], db: DuckDBClient | None) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    results = []
    for item in items:
        if not isinstance(item, dict):
            continue
        day = parse_strict_cn_date(item.get("board_date"))
        row = {k: item.get(k) for k in ("theme_name", "theme_symbol", "rank", "updated_at")}
        row["board_date"] = day.isoformat() if day else None
        results.append(row)
        if day and _code(row["theme_symbol"]):
            groups.setdefault(day.isoformat(), []).append(row)
    if db is not None:
        for day_str, rows in groups.items():
            _load_board(db, day_str, rows)
    return results
