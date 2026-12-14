"""Normalize revised quarterly statements. These are never historical release vintages."""

import re
from datetime import date, datetime
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.us_options.trading_clock import NY_TZ


def today_et() -> date:
    return datetime.now(NY_TZ).date()


def numeric(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    n = observed(raw)
    return n if n is not None and abs(n) < 1e18 else None


def statement(symbol: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    tickers = raw.get("tickers")
    if not isinstance(tickers, list) or symbol not in tickers or raw.get("timeframe") != "quarterly":
        return None
    cik = str(raw.get("cik") or "")
    if not re.fullmatch("[0-9]{1,10}", cik):
        return None
    try:
        end = date.fromisoformat(str(raw.get("period_end")))
        filing = date.fromisoformat(str(raw.get("filing_date")))
    except ValueError:
        return None
    # A filing date has no intraday timestamp. Hold it through midnight ET.
    if end > filing or filing >= today_et():
        return None
    quarter = str(raw.get("fiscal_quarter"))
    year = str(raw.get("fiscal_year"))
    if quarter not in {"1", "2", "3", "4"} or not re.fullmatch("[0-9]{4}", year):
        return None
    currency = raw.get("currency")
    return {
        "cik": cik.zfill(10),
        "fiscal_period": "Q" + quarter,
        "fiscal_year": year,
        "period_end": end.isoformat(),
        "filing_date": filing.isoformat(),
        "currency": currency if isinstance(currency, str) and re.fullmatch("[A-Z]{3}", currency) else None,
        "revenue": numeric(raw.get("revenue")),
        "net_income": numeric(raw.get("consolidated_net_income_loss")),
        "eps_diluted": numeric(raw.get("diluted_earnings_per_share")),
        "basis": "revised",
    }
