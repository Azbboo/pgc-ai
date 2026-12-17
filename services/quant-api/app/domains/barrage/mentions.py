"""Resolve directory symbols in separate stores, then combine in first-mention order."""

import json
import re
from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.domains.barrage.schemas import BarrageHotSymbol, BarrageMention
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import us_quote_key
from app.storage.duckdb_client import DuckDBClient

_CN = r"[0-9]{6}(?:\.(?:SH|SZ|BJ))?"
_US = r"[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)?"
_SCAN = re.compile(rf"(?<!\d){_CN}(?!\d)|\${_US}(?![A-Z0-9])", re.I | re.ASCII)


def normalize_symbol(value: str) -> str:
    key = value.strip().removeprefix("$").upper()
    if not re.fullmatch(rf"{_CN}|{_US}", key):
        raise HTTPException(422, "请检查标的代码")
    return key


def resolve_mentions(db: DuckDBClient, content: str, symbol: str | None) -> list[BarrageMention]:
    explicit = normalize_symbol(symbol) if symbol and symbol.strip() else ""
    candidates = [explicit] if explicit else []
    candidates.extend(match[0].lstrip("$").upper() for match in _SCAN.finditer(content))
    codes = sorted({key[:6] for key in candidates if key[0].isdigit()})
    tickers = sorted({key for key in candidates if not key[0].isdigit()})
    directory: dict[str, BarrageMention] = {}
    if codes:
        slots = ",".join("?" for _ in codes)
        rows = db.fetchall_dicts(
            f"SELECT symbol, code, name FROM stock_directory WHERE code IN ({slots})", codes
        )
        for row in rows:
            item = BarrageMention(symbol=row["symbol"], name=row["name"], market="CN_A")
            directory[row["code"]] = directory[item.symbol] = item
    if tickers:
        slots = ",".join("?" for _ in tickers)
        rows = db.fetchall_dicts(
            f"SELECT symbol, name_cn FROM us_universe_symbols WHERE enabled = TRUE AND symbol IN ({slots})",
            tickers,
        )
        for row in rows:
            item = BarrageMention(symbol=row["symbol"], name=row["name_cn"], market="US")
            directory[item.symbol] = item

    if explicit and explicit not in directory:
        raise HTTPException(422, "未找到所选标的，请重新选择")
    matches = {}
    for key in candidates:
        if item := directory.get(key):
            matches[item.symbol] = item
            if len(matches) == 3:
                break
    return list(matches.values())


def _percentage(raw: Any) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (float, int, str, Decimal)):
        return None
    try:
        value = Decimal(str(raw))
        if value.is_finite():
            return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        pass
    return None


def hydrate_pct_chg(db: DuckDBClient, rt: RedisRuntime, items: list[BarrageMention]) -> None:
    """Read one cache batch for both markets and one latest-day OLAP batch for missing A shares."""
    if not items:
        return
    cn = {item.symbol for item in items if item.market == "CN_A"}
    us = {item.symbol for item in items if item.market == "US"}
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    daily_key = f"pgc:strategy:live_daily:v2:{today}"
    keys = [us_quote_key(symbol) for symbol in us]
    if cn:
        keys.append(daily_key)
    try:
        cache = rt.get_json_many(keys)
    except Exception:
        cache = {}

    snapshot = cache.get(daily_key)
    bars = {}
    if isinstance(snapshot, dict) and snapshot.get("trade_date", today) == today:
        if isinstance(snapshot.get("bars"), dict):
            bars = snapshot["bars"]
    changes: dict[tuple[str, str], float | None] = {}
    missing = []
    for symbol in cn:
        bar = bars.get(symbol)
        pct = None
        if (
            isinstance(bar, dict)
            and bar.get("symbol", symbol) == symbol
            and bar.get("trade_date", today) == today
        ):
            pct = _percentage(bar.get("pct_chg"))
        if pct is None:
            missing.append(symbol)
        else:
            changes["CN_A", symbol] = pct
    if missing:
        slots = ",".join("?" for _ in missing)
        try:
            rows = db.fetchall_dicts(
                f"""SELECT symbol, pct_chg FROM daily_quotes
                    WHERE trade_date = (SELECT MAX(trade_date) FROM daily_quotes)
                    AND symbol IN ({slots})""",
                missing,
            )
        except Exception:
            rows = []
        for row in rows:
            changes["CN_A", row["symbol"]] = _percentage(row["pct_chg"])

    for symbol in us:
        quote = cache.get(us_quote_key(symbol))
        if not isinstance(quote, dict) or quote.get("symbol", symbol) != symbol:
            continue
        if quote.get("source_mode") == "unavailable":
            continue
        pct = _percentage(quote.get("pct_chg"))
        changes["US", symbol] = pct if pct is not None else _percentage(quote.get("change_pct"))
    for item in items:
        item.pct_chg = changes.get((item.market, item.symbol))


def read_mentions(row: dict[str, Any]) -> list[BarrageMention]:
    raw = row.get("mentions")
    if raw is None:
        raw = json.loads(row["mentions_json"])
    return [BarrageMention.model_validate(item) for item in raw]


def compute_hot_symbols(messages_30m: Iterable[dict[str, Any]]) -> list[BarrageHotSymbol]:
    """The feed query bounds the 30-minute window independently of pagination."""
    totals: dict[tuple[str, str], BarrageHotSymbol] = {}
    latest: dict[tuple[str, str], datetime] = {}
    for row in messages_30m:
        if row.get("is_deleted") or row.get("stance") == "SIGNAL":
            continue
        seen = set()
        for mention in read_mentions(row):
            key = (mention.market, mention.symbol)
            if key in seen:
                continue
            seen.add(key)
            if key not in totals:
                totals[key] = BarrageHotSymbol(
                    **mention.model_dump(), mention_count=0, bull_count=0, relay_count=0, bear_count=0
                )
            item = totals[key]
            if key not in latest or row["created_at"] > latest[key]:
                latest[key] = row["created_at"]
                item.name = mention.name
            item.mention_count += 1
            item.bull_count += row["stance"] == "BULL"
            item.relay_count += row["stance"] == "RELAY"
            item.bear_count += row["stance"] == "BEAR"
    ranked = sorted(totals, key=lambda key: (totals[key].mention_count, latest[key], key), reverse=True)
    return [totals[key] for key in ranked[:5]]
