"""Shared, request-scoped US marks. Never value a missing contract from an assumed volatility."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings
from app.domains.market.pulse_fields import observed
from app.domains.us_options.flow_evidence import instant
from app.domains.us_options.market_service import get_us_option_chain, get_us_quote_and_bars
from app.domains.us_options.observations import NY
from app.domains.us_options.quote_timing import timing_issue
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient


def entry_clock(raw: object) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(raw))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


class QuoteBook:
    def __init__(self, db: DuckDBClient, cfg: Settings, rt: RedisRuntime | None = None):
        self.db, self.cfg, self.rt = db, cfg, rt
        self.cache: dict[tuple[str, str], dict[str, Any]] = {}
        self.now = datetime.now(NY)

    def _fetch(self, sym: str, expiry: str) -> dict[str, Any]:
        key = (sym, expiry)
        if key not in self.cache:
            try:
                if expiry:
                    raw = get_us_option_chain(self.db, sym, expiration=expiry, settings=self.cfg, rt=self.rt)
                    raw = {**raw, "lookup": {c["occ_symbol"].removeprefix("O:"): c for c in raw["contracts"]}}
                else:
                    raw = get_us_quote_and_bars(
                        self.db, sym, period="day", limit=1, settings=self.cfg, rt=self.rt
                    )
            except (HTTPException, ValueError, KeyError, TimeoutError):
                raw = {}
            self.cache[key] = raw
        return self.cache[key]

    def mark(self, sym: str, occ: str, opened: object) -> dict[str, Any]:
        parsed = parse_occ_symbol(occ) if occ else None
        if occ and (not parsed or parsed[0] != sym):
            return {"reason": "合约待核"}
        expiry = parsed[1] if parsed else ""
        if expiry and expiry < self.now.date().isoformat():
            return {"reason": "已到期，待结算"}
        data = self._fetch(sym, expiry)
        mode = data.get("source_mode", "unavailable")
        if mode == "unavailable":
            return {"reason": "缺少报价"}
        trade_date = str(data.get("trade_date") or "")
        entry = entry_clock(opened)
        reason = ""
        if occ:
            c = data.get("lookup", {}).get(occ.removeprefix("O:"))
            if not c:
                return {"reason": "合约暂无报价"}
            if data.get("underlying") != sym or data.get("expiration") != expiry:
                return {"reason": "合约待核"}
            # Prefer the midpoint. A stale order book need not invalidate a newer trade.
            end = instant(data.get("as_of"))
            issue = timing_issue(data, end, self.now)
            if c.get("is_delayed") is not data.get("is_delayed") or c.get("delay_minutes") != data.get(
                "delay_minutes"
            ):
                issue = issue or "报价延迟待核"
            candidates = []
            for field, clock, kind in (("mid", "quoted_at", "中间价"), ("last", "traded_at", "最近成交")):
                amount = observed(c.get(field), positive=True)
                if amount is None:
                    continue
                when = c.get(clock) or (trade_date if mode == "historical" else "")
                at = instant(when)
                error = issue or timing_issue(data, at, self.now)
                if at and end and at > end:
                    error = "报价时间待核"
                if at and entry and at < entry:
                    error = "报价早于开仓"
                candidates.append((amount, kind, when, at, error))
            if not candidates:
                return {"reason": "缺少参考价"}
            price, method, when, stamp, reason = next((p for p in candidates if not p[-1]), candidates[0])
        else:
            if data.get("symbol") != sym:
                return {"reason": "正股待核"}
            price = observed(data.get("price"), positive=True)
            method = "正股价"
            c = {}
            when = data.get("timestamp_et") or trade_date
            stamp = instant(when)
            reason = timing_issue(data, stamp, self.now, stock=True)
        label = stamp.isoformat() if stamp else str(when or "")[:10]
        if not price:
            reason = "缺少参考价"
        elif not entry:
            reason = "开仓时间待核"
        elif stamp and stamp < entry:
            reason = "报价早于开仓"
        elif trade_date and trade_date < entry.astimezone(NY).date().isoformat():
            reason = "报价早于开仓"
        fields = {key: observed(c.get(key)) for key in ("delta", "gamma", "theta", "vega", "iv")}
        return {
            **fields,
            "stamp": label,
            "mode": mode,
            "method": method,
            "reference": price,
            "price": price if not reason else None,
            "reason": reason,
            "delayed": bool(data.get("is_delayed", True)),
            "spot": observed(data.get("spot_price"), data.get("price"), positive=True),
        }
