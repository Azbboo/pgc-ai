"""Fixed-pool A-share replay from a single read-only, unadjusted daily snapshot."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator

from app.domains.market.directory_service import normalize_symbol
from app.domains.market.pulse_fields import observed
from app.domains.market.sessions import calendar_contract
from app.storage.duckdb_client import DuckDBClient

_POOL_SIZE = 9


class ReplayQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbols: str | None = Field(None, max_length=120, description="一至九只股票，逗号分隔。省略时按首日成交额选取。")
    days: int = Field(60, ge=1, le=120)
    as_of: date | None = Field(None, description="截止日期，含当日，格式为 YYYY-MM-DD。")

    @field_validator("as_of", mode="before")
    @classmethod
    def iso_date(cls, value: Any) -> Any:
        if isinstance(value, str) and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("请使用年-月-日填写截止日期")
        return value

    @field_validator("symbols")
    @classmethod
    def fixed_pool(cls, value: str | None) -> str | None:
        if value is None:
            return None
        codes = [item.strip().upper() for item in value.split(",")]
        if len(codes) > _POOL_SIZE:
            raise ValueError("最多对照九只股票")
        if any(not re.fullmatch(r"[0-9]{6}(?:\.(?:SH|SZ|BJ))?", code) for code in codes):
            raise ValueError("请填写 A 股代码，多只股票用逗号分隔")
        # Preserve explicitly qualified codes, even when the requested stock has no history.
        codes = [code if "." in code else normalize_symbol(code) for code in codes]
        if len(set(codes)) != len(codes):
            raise ValueError("观察池中有重复的股票")
        return ",".join(codes)


class ReplayBar(BaseModel):
    open: FiniteFloat | None
    high: FiniteFloat | None
    low: FiniteFloat | None
    close: FiniteFloat
    pct_chg: FiniteFloat | None
    amount_yi: FiniteFloat | None
    reference_ratio: FiniteFloat | None = None


class ReplayStock(BaseModel):
    symbol: str
    name: str
    bars: list[ReplayBar | None]


class ReplayWindow(BaseModel):
    dates: list[date]
    stocks: list[ReplayStock]


def _latest_closed_day() -> date:
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    return now.date() if now.hour >= 15 else now.date() - timedelta(days=1)


def _bar(row: dict[str, Any]) -> ReplayBar | None:
    close = observed(row["close"], positive=True)
    volume = observed(row["vol"], positive=True)
    if close is None or volume is None:
        return None
    previous = observed(row["prev_close"], positive=True)
    ratio = observed(close / previous, positive=True) if previous and volume else None
    opening = observed(row["open"], positive=True)
    high = observed(row["high"], positive=True)
    low = observed(row["low"], positive=True)
    amount = observed(row["amount_yi"])
    pct = observed(row["pct_chg"])
    return ReplayBar(
        open=opening,
        high=high if high is not None and high >= max(opening or close, close) else None,
        low=low if low is not None and low <= min(opening or close, close) else None,
        close=close,
        reference_ratio=ratio,
        # Keep the reported change separate from returns calculated from adjacent closes.
        pct_chg=pct if pct is not None and pct > -100 else None,
        amount_yi=amount if amount is not None and amount >= 0 else None,
    )


_FIRST_DAY_POOL = """
    SELECT symbol, amount_yi
    FROM screener_daily_snapshot
    WHERE trade_date = (SELECT MIN(trade_date) FROM calendar)
      AND isfinite(close) AND close > 0 AND isfinite(amount_yi) AND amount_yi > 0
      AND vol > 0 AND isfinite(vol)
      AND regexp_full_match(symbol, '[0-9]{6}[.](SH|SZ|BJ)')
    ORDER BY amount_yi DESC, symbol
    LIMIT ?
"""
_FIXED_POOL = "SELECT unnest(?::VARCHAR[]) AS symbol, NULL AS amount_yi"


def replay_window(db: DuckDBClient, query: ReplayQuery, *, demo: bool = False) -> ReplayWindow:
    symbols = query.symbols.split(",") if query.symbols else []
    stocks = {code: ReplayStock(symbol=code, name=code, bars=[]) for code in symbols}
    if demo:
        return ReplayWindow(dates=[], stocks=list(stocks.values()))

    cutoff = _latest_closed_day()
    contract = calendar_contract()
    params = [
        min(query.as_of or cutoff, cutoff), contract["closed"], query.days, contract["years"],
        contract["closed"], query.days, symbols or _POOL_SIZE,
    ]
    # One statement prevents a published snapshot change between calendar and quote reads.
    # Start from the market calendar so even a day missing for the entire pool is retained.
    rows = db.fetchall_dicts(
        f"""
        WITH snapshots AS (
            SELECT DISTINCT trade_date FROM screener_daily_snapshot
            WHERE trade_date <= ? AND isodow(trade_date) <= 5 AND trade_date NOT IN (SELECT unnest(?::DATE[]))
            ORDER BY trade_date DESC LIMIT ?
        ), span AS (
            SELECT unnest(generate_series(min(trade_date),max(trade_date),INTERVAL 1 DAY))::DATE AS trade_date
            FROM snapshots
        ), recent AS (
            SELECT trade_date FROM snapshots
            UNION
            SELECT trade_date FROM span WHERE isodow(trade_date)<=5 AND year(trade_date) IN (SELECT unnest(?::INT[]))
               AND trade_date NOT IN (SELECT unnest(?::DATE[]))
            ORDER BY trade_date DESC LIMIT ?
        ), calendar AS (
            -- Preserve interior market-wide outages. Never choose a default pool on a fabricated first date.
            SELECT trade_date FROM recent
            WHERE trade_date >= (SELECT min(trade_date) FROM recent JOIN snapshots USING(trade_date))
        ), pool AS ({_FIXED_POOL if symbols else _FIRST_DAY_POOL})
        SELECT c.trade_date, p.symbol, s.name, s.open, s.high, s.low, s.close, s.pct_chg, s.amount_yi, s.prev_close, s.vol
        FROM calendar c LEFT JOIN pool p ON TRUE
        LEFT JOIN screener_daily_snapshot s ON s.trade_date = c.trade_date AND s.symbol = p.symbol
        ORDER BY c.trade_date, p.amount_yi DESC, p.symbol
        """,
        params,
    )
    dates: list[date] = []
    for row in rows:
        day, code = row["trade_date"], row["symbol"]
        if not dates or dates[-1] != day:
            dates.append(day)
        if code is None:
            continue
        if code not in stocks:
            stocks[code] = ReplayStock(symbol=code, name=code, bars=[])
        stock = stocks[code]
        if not stock.bars:
            # Freeze display names at the first date too, never backfill a future rename.
            stock.name = (row["name"] or "").strip() or code
        stock.bars.append(_bar(row))
    return ReplayWindow(dates=dates, stocks=list(stocks.values()))
