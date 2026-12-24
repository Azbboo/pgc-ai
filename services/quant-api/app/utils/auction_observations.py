"""Match external quotes to a requested session without guessing a missing date or venue."""

import re
from datetime import date
from math import isfinite
from typing import Any

from app.utils.market_symbols import normalize_symbol


def _raw_session_date(row: dict[str, Any]) -> str:
    for key in ("tradedate", "trade_date", "date"):
        raw = row.get(key)
        if raw is not None:
            value = str(raw).strip()
            if value:
                return value
    return ""


def session_matches(row: dict[str, Any], td: str) -> bool:
    value = _raw_session_date(row)
    if not value:
        return False
    try:
        return date.fromisoformat(value[:10] if "-" in value else value[:8]).isoformat() == td
    except ValueError:
        return False


def session_matches_or_unlabelled(row: dict[str, Any], td: str) -> bool:
    """Validate explicit date keys strictly against `td`, allowing rows that omit date labels."""
    if not _raw_session_date(row):
        return True
    return session_matches(row, td)


def session_symbol(row: dict[str, Any], td: str) -> str:
    if not session_matches(row, td):
        return ""
    symbol = normalize_symbol(str(row.get("symbol") or ""))
    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol) or normalize_symbol(symbol[:6]) != symbol:
        return ""
    return symbol


def value_of(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return val if isfinite(val) else None


def has_match(row: dict[str, Any]) -> bool:
    return (
        all((value_of(row.get(k)) or 0) > 0 for k in ("m_price", "auc_amt", "auc_vol"))
        and value_of(row.get("auc_pct_chg")) is not None
    )
