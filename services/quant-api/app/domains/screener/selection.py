"""Freeze the member's discovery context separately from the pool's current analysis."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any, Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.market import sessions
from app.domains.market.minute_quotes import minute_key
from app.domains.sector.radar_service import get_sector_constituents
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Symbol = Annotated[str, Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")]
FILTERS = {
    "theme": {"sort", "horizon", "at", "track", "tier", "metric", "order"},
    "screener": {"scene", "scope", "sort", "direction", "display"},
}


class SelectionRef(BaseModel):
    """Identifiers only for sector comparisons. Quotes, roles and names come from dated rows."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["theme", "screener", "today", "research"]
    day: date
    sector: str | None = Field(default=None, min_length=1, max_length=80)
    level: Literal["CONCEPT", "INDUSTRY", "SUPER"] | None = None
    compared: list[Symbol] = Field(default_factory=list, max_length=4)
    filters: dict[str, str] = Field(default_factory=dict, max_length=7)
    reason: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if bool(self.sector) != bool(self.level) or (self.source == "theme" and not self.sector):
            raise ValueError("请选择来源板块")
        if self.sector and (
            self.source not in FILTERS or not re.fullmatch(r"[\w.·():（）+\-&]+", self.sector)
        ):
            raise ValueError("请重新选择板块")
        if any(
            k not in FILTERS.get(self.source, set()) or (
                (minute_key(v) != v or self.filters.get("horizon") != "intraday")
                if k == "at" else not re.fullmatch(r"[a-z0-9_]{1,40}", v)
            )
            for k, v in self.filters.items()
        ):
            raise ValueError("筛选条件无效")
        if self.compared and (
            self.source != "theme" or len(self.compared) < 2 or len(set(self.compared)) != len(self.compared)
        ):
            raise ValueError("请选择两至四只同板块股票")
        return self


def capture_selection(db: DuckDBClient, symbols: list[str], ref: SelectionRef) -> dict[str, Any]:
    if len(symbols) != 1:
        raise HTTPException(422, "请为每只股票单独保留入选依据")
    symbol = symbols[0]
    day = ref.day.isoformat()
    now = sessions.now_cn()
    if ref.day > now.date() or (ref.compared and symbol not in ref.compared):
        raise HTTPException(422, "请核对入选日期和对比股票")
    result = ref.model_dump(mode="json", exclude={"reason", "compared"}, exclude_none=True)
    result["partial"] = ref.day > sessions.closed_through(now)
    missing = HTTPException(409, "当日板块或行情已变化，请返回来源重新核对，未新增计划")
    if ref.source == "theme":
        focus = ref.compared or [symbol]
        rows = get_sector_constituents(db, ref.sector, level=ref.level, trade_date=day, focus=focus)
        if rows["trade_date"] != day or rows["sector_code"] != ref.sector or rows["level"] != ref.level:
            raise missing
        items = {row["symbol"]: row for row in rows["items"]}
        if any(t not in items or items[t]["price"] <= 0 or normalize_symbol(t[:6]) != t for t in focus):
            raise missing
        result["sector_name"] = rows["sector_name"]
        result["peers"] = [
            {k: items[t][k] for k in ("name", "symbol", "role_tag", "price", "pct_chg", "amount_yi")}
            for t in focus
        ]
        result["basis"] = items[symbol]["note"]
    elif ref.source != "research":
        row = db.fetchone_dict(
            """SELECT close FROM screener_daily_snapshot
               WHERE symbol=? AND trade_date=? AND isfinite(close) AND close>0""",
            [symbol, day],
        )
        if not row:
            raise missing
        # Keep the selected link's text as a personal annotation, never as a verified measurement.
        result["reason"] = " ".join(ref.reason.split())
        result["close"] = round(float(row["close"]), 2)
    return result
