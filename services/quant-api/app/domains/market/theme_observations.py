"""Dated inputs for legacy theme links. Never infer turnover, speed or limit counts from rank."""

import json
from datetime import date
from math import prod
from typing import Any

from app.domains.market import completed, sessions
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_matches
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]


def amount(value, *, scale=1, digits=2, positive=False):
    number = observed(value, positive=positive)
    return round(number / scale, digits) if number is not None else None


def symbols(raw: Any) -> list[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return []
    if not isinstance(raw, list):
        return []
    values = (normalize_symbol(str(s.get("symbol") if isinstance(s,dict) else s)) for s in raw)
    return list(dict.fromkeys(s for s in values if len(s)==9 and s[:6].isdigit() and normalize_symbol(s[:6]) == s))


def observations(db: DuckDBClient, td: str, remote: list[Row]) -> list[Row]:
    if not td:
        return []
    if remote:
        rows = []
        for r in remote:
            code = str(r.get("theme_symbol") or "").strip()
            if not code or not session_matches(r, td):
                continue
            rows.append(
                {
                    "theme_symbol": code,
                    "theme_name": str(r.get("theme_name") or code),
                    "strength": amount(r.get("strength"), digits=0),
                    "pct_chg": amount(r.get("pct_chg")),
                    "main_net_yi": amount(r.get("main_net_amount"), scale=1e8),
                    "amount_yi": amount(r.get("amount"), scale=1e8, digits=1, positive=True),
                    "chg_speed": amount(r.get("chg_speed")),
                    "source": "dated",
                }
            )
        if rows:
            return rows
    if date.fromisoformat(td) > sessions.closed_through(sessions.now_cn()):
        return []
    rows = db.fetchall_dicts(
        """SELECT theme_code AS theme_symbol, theme_name,pct_chg,amount_yi,mf_net_yi AS main_net_yi
        FROM theme_daily_flow WHERE trade_date=? ORDER BY theme_code""",
        [td],
    )
    if not rows:
        rows = db.fetchall_dicts(
            """SELECT theme_id AS theme_symbol, theme_name,sector_gain_pct AS pct_chg,
                net_inflow_yi AS main_net_yi,heat_score AS strength FROM theme_rotation_daily
                WHERE trade_date=? ORDER BY heat_score DESC,theme_id""",
            [td],
        )
    return [
        {
            "theme_symbol": r["theme_symbol"],
            "theme_name": r.get("theme_name") or r["theme_symbol"],
            "strength": amount(r.get("strength")),
            "pct_chg": amount(r.get("pct_chg")),
            "chg_speed": None,
            "amount_yi": amount(r.get("amount_yi"), positive=True),
            "main_net_yi": amount(r.get("main_net_yi")),
            "source": "archive",
        }
        for r in rows
    ]


def archive_day(db: DuckDBClient) -> str:
    today = sessions.now_cn()
    daily = completed.latest(db, today)
    flow = completed.latest_from(db, "theme_daily_flow", today)
    rotation = completed.latest_from(db, "theme_rotation_daily", today)
    available = [day for day in (daily, flow, rotation) if day]
    return max(available).isoformat() if available else ""


def rolling(db: DuckDBClient, td: str, themes: list[Row]) -> dict[str, float]:
    if not themes or not td:
        return {}
    days = [td]
    while len(days) < 5:
        prev = sessions.prior_session(days[-1])
        if not prev:
            return {}
        days.append(prev)
    records = {}
    for table, ident, pct in (
        ("theme_daily_flow", "theme_code", "pct_chg"),
        ("theme_rotation_daily", "theme_id", "sector_gain_pct"),
    ):
        for r in db.fetchall_dicts(
            f"""SELECT {ident} AS code,trade_date,{pct} AS gain
                FROM {table} WHERE trade_date IN (?,?,?,?)""",
            days[1:],
        ):
            key = (r["code"], str(r["trade_date"]))
            records.setdefault(key, observed(r["gain"]))
    result = {}
    for row in themes:
        code = row["theme_symbol"]
        gains = [row["pct_chg"], *[records.get((code, d)) for d in days[1:]]]
        if all(g is not None and g > -100 for g in gains):
            value = observed((prod(1 + g / 100 for g in gains) - 1) * 100)
            if value is not None:
                result[code] = round(value, 2)
    return result


def classify(cumulative, net, change):
    if cumulative is None or change is None or net is None:
        return "样本待补"
    if cumulative >= 3:
        return "持续走强" if net > 0 or change >= 1.2 else "高位分歧"
    return "初步走强" if net > 0 or change >= 1.5 else "偏弱观察"


def minutes(rows: list[Row], td: str) -> list[Row]:
    now = sessions.now_cn()
    out = []
    for r in rows:
        if not session_matches(r, td) or not r.get("theme_symbol"):
            continue
        raw = str(r.get("trademin") or "").replace(":", "").zfill(4)
        if len(raw) != 4 or not raw.isdigit() or int(raw[2:]) >= 60:
            continue
        minute = int(raw[:2]) * 60 + int(raw[2:])
        if not (570 <= minute <= 690 or 780 <= minute <= 900):
            continue
        if td == now.date().isoformat() and minute > now.hour * 60 + now.minute:
            continue
        pct = amount(r.get("pct_chg"))
        if pct is not None:
            out.append({**r, "trademin": raw, "pct_chg": pct})
    return out
