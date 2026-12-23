"""Point-in-time financial evidence shared by history paging and snapshot selection."""

from datetime import date
from typing import Any

from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

Row = dict[str, Any]
_PUBLICATION = ("ann_date", "f_ann_date", "pub_date", "publish_date", "notice_date")


def compact_date(raw: Any) -> str:
    text = str(raw or "").strip().replace("-", "").replace("/", "")[:8]
    try:
        return date.fromisoformat(text).strftime("%Y%m%d") if len(text) == 8 and text.isdigit() else ""
    except ValueError:
        return ""


def report_period(row: Row) -> str:
    return compact_date(row.get("report_date") or row.get("period") or row.get("end_date") or row.get("report_period"))


def publication(row: Row) -> str:
    # An amended observation cannot be used before its last dated release.
    return max(compact_date(row.get(key)) for key in _PUBLICATION)


def symbol_of(row: Row) -> str:
    return normalize_symbol(str(row.get("symbol") or row.get("ts_code") or row.get("code") or ""))


def disclosures(rows: list[Row], cutoff: str) -> dict[tuple[str, str], Row]:
    result = {}
    for row in rows:
        symbol, period = symbol_of(row), report_period(row)
        actual = compact_date(row.get("actual_date"))
        if not symbol or actual > cutoff or publication(row) > cutoff:
            continue
        if not actual and not compact_date(row.get("pre_date") or row.get("disclosure_date")):
            continue
        key = symbol, period
        old = result.get(key, {})
        if safe_float(row.get("revision_no"), -1) >= safe_float(old.get("revision_no"), -1):
            result[key] = row
    return result


def published_rows(rows: list[Row], cutoff: str, evidence: dict[tuple[str, str], Row] | None = None) -> dict[str, Row]:
    """Only indicators may borrow an actual disclosure, always for the exact report period."""
    chosen, scores = {}, {}
    for row in rows:
        symbol, period, released = symbol_of(row), report_period(row), publication(row)
        if not released and evidence and period:
            released = compact_date(evidence.get((symbol, period), {}).get("actual_date"))
        if not symbol or not released or released > cutoff:
            continue
        score = period, released, safe_float(row.get("revision_no"), -1)
        if symbol not in scores or score >= scores[symbol]:
            chosen[symbol], scores[symbol] = row, score
    return chosen


def need_previous(api: str, rows: list[Row], cutoff: str) -> bool:
    if api == "finance_disclosure_date":
        # Both quarters may be needed as evidence for undated indicators.
        return True
    if api in {"finance_indicator", "finance_holder_number"}:
        # A delayed issuer may still need its older snapshot even when most firms have reported.
        return len(rows) < 1000 or any(not (day := publication(row)) or day > cutoff for row in rows)
    return not any((day := publication(row)) and day <= cutoff for row in rows)
