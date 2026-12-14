"""Normalize the columns selected by the owner. No market-derived execution fields."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Any

from pydantic import Field, ValidationError

from app.domains.review.personal_trades import Event, Fill
from app.storage.duckdb_client import DuckDBClient

Cell = Annotated[str, Field(max_length=80)]
Row = dict[str, Any]


class MappedFill(Event):
    code: Cell = ""
    name: Cell = ""
    at: Cell = ""
    side: Cell = ""
    price: Cell = ""
    quantity: Cell = ""
    fee: Cell = ""
    reason: str = Field(default="", max_length=500)
    reference: Cell = ""


def _stock(code: str) -> tuple[str, str]:
    raw = code.removeprefix("'").upper()
    match = re.fullmatch(r"(?:(SH|SZ|BJ)[.]?)?([0-9]{6})(?:[.]?(SH|SZ|BJ))?", raw)
    if not match or (match[1] and match[3]):
        return "", ""
    exchange = match[1] or match[3]
    return match[2], f"{match[2]}.{exchange}" if exchange else ""


def directory(db: DuckDBClient, rows: list[MappedFill]) -> dict[str, list[Row]]:
    codes = sorted({_stock(row.code)[0] for row in rows} - {""})
    result: dict[str, list[Row]] = defaultdict(list)
    if codes:
        placeholders = ",".join("?" for _ in codes)
        for entry in db.fetchall_dicts(
            f"SELECT code,symbol,name FROM stock_directory WHERE code IN ({placeholders})", codes
        ):
            result[entry["code"]].append(entry)
    return result


def _at(raw: str) -> str:
    # A local wall time is required. A date alone cannot identify an execution.
    match = re.fullmatch(
        r"([0-9]{4})[-/.]?([0-9]{1,2})[-/.]?([0-9]{1,2})[T ]+([0-9]{1,2}):([0-9]{2})(:[0-9]{2})?", raw
    )
    if not match:
        return ""
    year, month, day, hour, minute, second = match.groups()
    return f"{year}-{month.zfill(2)}-{day.zfill(2)}T{hour.zfill(2)}:{minute}{second or ''}"


def _number(raw: str) -> str:
    if re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[.][0-9]+)?", raw):
        return raw.replace(",", "")
    return ""


def _side(raw: str) -> str:
    if raw.lower() in ("买入", "证券买入", "买", "buy", "b"):
        return "buy"
    if raw.lower() in ("卖出", "证券卖出", "卖", "sell", "s"):
        return "sell"
    return ""


MESSAGES = {
    "price": "核实成交单价",
    "quantity": "填写正整数股数",
    "at": "核实已发生的日期与北京时间",
    "side": "核实买卖方向",
    "fee": "核实总费用",
    "name": "核实股票名称",
    "symbol": "核实股票代码",
}


def parse_line(row: MappedFill, stocks: dict[str, list[Row]]) -> tuple[Row | None, list[str]]:
    code, symbol = _stock(row.code)
    matches = [r for r in stocks.get(code, []) if not symbol or r["symbol"] == symbol]
    errors: list[str] = []
    if len(matches) != 1:
        errors.append("代码不在名录中或不唯一，请补全代码和市场")
    elif row.name and row.name != matches[0]["name"]:
        errors.append("名称与代码不符，请核对更名或选错代码")
    quantity = _number(row.quantity)
    try:
        fill = Fill.model_validate(
            {
                "kind": "fill",
                "at": _at(row.at),
                "side": _side(row.side),
                "price": _number(row.price),
                "quantity": int(quantity) if quantity.isdigit() else 0,
                "fee": _number(row.fee) if row.fee else None,
                "name": matches[0]["name"] if len(matches) == 1 else "",
                "symbol": matches[0]["symbol"] if len(matches) == 1 else "",
                "reason": row.reason,
            }
        )
    except ValidationError as err:
        for detail in err.errors(include_input=False):
            field = str(detail["loc"][0])
            if field in ("name", "symbol") and len(matches) != 1:
                continue
            errors.append(MESSAGES.get(field, "请核对字段格式"))
        return None, errors
    if errors:
        return None, errors
    return fill.model_dump(mode="json"), []


def execution_key(row: Row) -> tuple[Any, ...]:
    # Two different fee estimates or reasons do not make a second fill.
    stamp = row["at"] + (":00" if len(row["at"]) == 16 else "")
    return row["symbol"], stamp, row["side"], Decimal(str(row["price"])), row["quantity"]
