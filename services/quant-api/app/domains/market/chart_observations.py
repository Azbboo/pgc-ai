"""Keep the symbol, date and price basis of each chart observation verifiable."""

from datetime import date
from typing import Any

from app.domains.market import sessions
from app.domains.market.directory_service import fmt_iso_date
from app.domains.market.pulse_fields import observed
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_pct_change


def valid_chart_day(day: date, through: date) -> bool:
    if day > through or day.weekday() >= 5:
        return False
    # Older bars may predate the confirmed exchange calendar. Do not infer a live session.
    return day.year not in sessions.CONFIRMED or sessions.session_day(day)


def _matches(row: dict, symbol: str) -> bool:
    # A-share codes and index codes may overlap. Never ignore an explicit exchange suffix.
    code = symbol.split(".")[0]
    for key in ("symbol", "code"):
        raw = str(row.get(key) or "").strip().upper()
        if raw and raw != code and normalize_symbol(raw) != symbol:
            return False
    return True


def _amount(raw: object, index: bool) -> float | None:
    value = observed(raw)
    if value is None or value < 0:
        return None
    if index and value < 1e10:
        return round(value / 1e5 if value >= 1e6 else value, 2)
    return round(value / 1e8, 2)


def normalize_rows(
    rows: list[dict[str, Any]], *, is_index: bool, symbol: str, through: date
) -> list[dict[str, Any]]:
    by_iso: dict[str, dict[str, Any]] = {}
    conflicts: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not _matches(row, symbol):
            continue
        iso = fmt_iso_date(str(row.get("tradedate") or ""))
        try:
            day = date.fromisoformat(iso)
        except ValueError:
            continue
        if not valid_chart_day(day, through):
            continue
        o = observed(row.get("open"), positive=True)
        h = observed(row.get("high"), positive=True)
        lo = observed(row.get("low"), positive=True)
        c = observed(row.get("close"), positive=True)
        if o is None or h is None or lo is None or c is None or lo > min(o, c) or h < max(o, c):
            continue
        item = {
            "iso": iso,
            "open": o, "high": h, "low": lo, "close": c,
            "prev_close": observed(row.get("pre_close"), row.get("preclose"), positive=True) or 0.0,
            "pct_chg": observed(row.get("pct_chg")),
            "vol": observed(row.get("vol"), positive=True),
            "amount_yi": _amount(row.get("amount"), is_index),
        }
        if iso in by_iso and by_iso[iso] != item:
            conflicts.add(iso)
        by_iso[iso] = item

    parsed = [by_iso[k] for k in sorted(by_iso.keys() - conflicts)]
    for idx, bar in enumerate(parsed):
        if bar["prev_close"] <= 0 and idx > 0:
            bar["prev_close"] = parsed[idx - 1]["close"]
        if bar["pct_chg"] is None or (bar["pct_chg"] == 0 and bar["close"] != bar["prev_close"]):
            bar["pct_chg"] = safe_pct_change(bar["close"], bar["prev_close"], 0.0)
    return parsed
