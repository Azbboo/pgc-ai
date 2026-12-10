"""Massive (formerly Polygon.io) Options & Stocks Adapter with Dual-Mode Graceful Degradation.

Invariants:
- MASSIVE_API_KEY is resolved strictly from server-side SecretStr/env and NEVER logged or echoed.
- Supports Massive Starter (15m delayed REST) and Advanced (live OPRA WebSocket) dual-mode.
- Automatically downgrades to `starter_delayed` on HTTP 403 or WS `auth_failed` entitlement errors.
- NEVER fabricates simulated prices or fake option flow ticks.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import threading
import time
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

import certifi
import httpx
import websockets

from app.config import Settings, get_settings
from app.connectors.us_market.base import (
    SourceMode,
    UsBar,
    UsExpirationMeta,
    UsLiveEvent,
    USMarketAdapter,
    UsOptionChainSnapshot,
    UsOptionContract,
    UsQuoteSnapshot,
)

logger = logging.getLogger("pgc_ai.massive_adapter")

_NY_TZ = ZoneInfo("America/New_York")


class MassiveError(Exception):
    """Base redacted exception for Massive API calls."""

    def __init__(self, message: str, status_code: int | None = None, operation: str | None = None) -> None:
        self.status_code = status_code
        self.operation = operation
        super().__init__(message)


class MassiveUnauthorizedError(MassiveError):
    """401 circuit breaker or missing API key — never retry."""


class MassiveForbiddenError(MassiveError):
    """403 plan-level permission denial — triggers starter_delayed downgrade."""


def _redact(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED_MASSIVE_KEY]")


def _strip_apikey_query(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.query:
        return url
    filtered = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() != "apikey"]
    return urlunparse(parsed._replace(query=urlencode(filtered)))


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _safe_opt_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _first_positive_float(*values: Any, default: float = 0.0) -> float:
    for val in values:
        parsed = _safe_opt_float(val)
        if parsed is not None and parsed > 0:
            return parsed
    return default


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return int(f)


def _normalize_ticker(raw: str) -> str:
    clean = raw.strip().upper()
    if not clean:
        raise ValueError("Empty US symbol")
    return clean


def _massive_api_ticker(ticker: str) -> str:
    """Map index strip symbols (e.g., VIX) to Massive/Polygon index ticker prefix `I:`."""
    return "I:VIX" if ticker == "VIX" else ticker


def _extract_underlying_from_occ(occ_symbol: str) -> str:
    s = occ_symbol.strip().upper()
    if s.startswith("O:"):
        s = s[2:]
    chars: list[str] = []
    for ch in s:
        if ch.isdigit():
            break
        chars.append(ch)
    return "".join(chars) or s


def _epoch_to_et_str(ts_raw: Any) -> tuple[str, int]:
    """Convert Massive ns/ms/s epoch timestamp to NY ISO string + epoch ms."""
    num = _safe_int(ts_raw, 0)
    if num <= 0:
        return "", 0
    if num > 10**16:  # nanoseconds
        ms = num // 1_000_000
    elif num > 10**13:  # microseconds
        ms = num // 1_000
    elif num > 10**10:  # milliseconds
        ms = num
    else:  # seconds
        ms = num * 1000
    dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC).astimezone(_NY_TZ)
    return dt.isoformat(), ms


def _is_monthly_third_friday(exp_date: date) -> bool:
    return exp_date.weekday() == 4 and 15 <= exp_date.day <= 21


class MassiveAdapter(USMarketAdapter):
    """Production Massive REST & OPRA WebSocket client with Starter/Advanced dual-mode."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.Client | None = None,
        ws_connect_fn: Callable[..., Any] | None = None,
        sleep_fn: Callable[[float], Any] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = http_client is not None
        self._managed_singleton = False
        self._state_lock = threading.RLock()
        self._client = http_client or httpx.Client(
            timeout=self.settings.massive_timeout_seconds,
            verify=certifi.where(),
            limits=httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
                keepalive_expiry=30.0,
            ),
        )
        self._ws_connect_fn = ws_connect_fn or websockets.connect
        self._sleep_fn = sleep_fn
        self._circuit_open_401: bool = False
        self._advanced_downgraded: bool = False
        self._advanced_verified: bool = False

    def close(self, *, force: bool = False) -> None:
        if self._external_client:
            return
        if self._managed_singleton and not force:
            return
        self._client.close()

    @property
    def effective_source_mode(self) -> SourceMode:
        tier = self.settings.massive_tier
        if tier == "starter" or self._advanced_downgraded:
            return "starter_delayed"
        if tier == "advanced":
            return "advanced_live"
        if self._advanced_verified:
            return "advanced_live"
        return "starter_delayed"

    @property
    def is_delayed(self) -> bool:
        return self.effective_source_mode == "starter_delayed"

    @property
    def delay_minutes(self) -> int:
        return 15 if self.is_delayed else 0

    def _require_api_key(self, operation: str) -> str:
        if self._circuit_open_401:
            raise MassiveUnauthorizedError(
                "MASSIVE_API_KEY 未配置或已失效（401 熔断已激活）",
                status_code=401,
                operation=operation,
            )
        api_key = self.settings.resolve_massive_api_key()
        if not api_key:
            raise MassiveUnauthorizedError(
                "MASSIVE_API_KEY 未配置，无法访问美股行情数据源",
                status_code=401,
                operation=operation,
            )
        return api_key

    def _request_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        operation: str = "request",
        sleep_fn: Callable[[float], Any] | None = None,
    ) -> dict[str, Any]:
        api_key = self._require_api_key(operation)
        clean_url = _strip_apikey_query(url)
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        sleeper = sleep_fn or self._sleep_fn
        backoff_5xx = [1.0, 3.0, 7.0]
        retries_429 = 0
        retries_5xx = 0

        while True:
            try:
                resp = self._client.get(clean_url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                raise MassiveError(
                    _redact(f"Massive 连接异常 ({operation}): {type(exc).__name__}", api_key),
                    status_code=None,
                    operation=operation,
                ) from None

            code = resp.status_code
            if code == 200:
                try:
                    data = resp.json()
                except Exception:
                    raise MassiveError(
                        f"Massive 响应非合法 JSON ({operation})",
                        status_code=200,
                        operation=operation,
                    ) from None
                if not isinstance(data, dict):
                    raise MassiveError(
                        f"Massive 响应结构异常 ({operation})",
                        status_code=200,
                        operation=operation,
                    )
                return data

            if code == 401:
                with self._state_lock:
                    self._circuit_open_401 = True
                raise MassiveUnauthorizedError(
                    "MASSIVE_API_KEY 未授权或已失效（401 Unauthorized，已触发熔断）",
                    status_code=401,
                    operation=operation,
                )

            if code == 403:
                with self._state_lock:
                    self._advanced_downgraded = True
                raise MassiveForbiddenError(
                    _redact(f"Massive 接口权限不足 ({operation}, 403)，已降级为延迟模式", api_key),
                    status_code=403,
                    operation=operation,
                )

            if code == 429:
                if retries_429 < 2:
                    retries_429 += 1
                    raw_retry = resp.headers.get("Retry-After", "2")
                    try:
                        wait_s = min(30.0, max(0.5, float(raw_retry)))
                    except ValueError:
                        wait_s = 2.0
                    sleeper(wait_s)
                    continue
                raise MassiveError(
                    f"Massive 请求限流超出重试上限 ({operation})",
                    status_code=429,
                    operation=operation,
                )

            if 500 <= code < 600:
                if retries_5xx < len(backoff_5xx):
                    delay = backoff_5xx[retries_5xx]
                    retries_5xx += 1
                    sleeper(delay)
                    continue
                raise MassiveError(
                    f"Massive 服务端异常 {code} ({operation})",
                    status_code=code,
                    operation=operation,
                )

            raise MassiveError(
                _redact(f"Massive 未预期状态码 {code} ({operation})", api_key),
                status_code=code,
                operation=operation,
            )

    def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
        ticker = _normalize_ticker(symbol)
        api_ticker = _massive_api_ticker(ticker)
        base = self.settings.massive_base_url.rstrip("/")
        if api_ticker.startswith("I:"):
            prev_url = f"{base}/v2/aggs/ticker/{api_ticker}/prev"
            prev_body = self._request_json(prev_url, params={"adjusted": "true"}, operation="get_underlying_quote_prev")
            return self._parse_prev_aggs_quote(ticker, prev_body, force_delayed=self.is_delayed)
        snap_url = f"{base}/v2/snapshot/locale/us/markets/stocks/tickers/{api_ticker}"

        body: dict[str, Any] | None = None
        try:
            body = self._request_json(snap_url, operation="get_underlying_quote")
        except MassiveForbiddenError:
            # Starter / options-only tier may reject stock snapshot; fallback to prev-day aggregate.
            prev_url = f"{base}/v2/aggs/ticker/{api_ticker}/prev"
            body = self._request_json(prev_url, params={"adjusted": "true"}, operation="get_underlying_quote_prev")
            return self._parse_prev_aggs_quote(ticker, body, force_delayed=True)

        ticker_obj = body.get("ticker")
        if isinstance(ticker_obj, dict) and ticker_obj:
            return self._parse_snapshot_quote(ticker, ticker_obj, body)

        # Fallback if snapshot wrapper lacks ticker payload
        prev_url = f"{base}/v2/aggs/ticker/{api_ticker}/prev"
        prev_body = self._request_json(prev_url, params={"adjusted": "true"}, operation="get_underlying_quote_prev")
        return self._parse_prev_aggs_quote(ticker, prev_body, force_delayed=self.is_delayed)

    def _parse_snapshot_quote(
        self,
        ticker: str,
        ticker_obj: dict[str, Any],
        root_body: dict[str, Any],
    ) -> UsQuoteSnapshot:
        day = ticker_obj.get("day") if isinstance(ticker_obj.get("day"), dict) else {}
        prev_day = ticker_obj.get("prevDay") if isinstance(ticker_obj.get("prevDay"), dict) else {}
        last_trade = ticker_obj.get("lastTrade") if isinstance(ticker_obj.get("lastTrade"), dict) else {}
        last_quote = ticker_obj.get("lastQuote") if isinstance(ticker_obj.get("lastQuote"), dict) else {}

        prev_close = _safe_float(prev_day.get("c"), 0.0)
        price = _first_positive_float(
            last_trade.get("p"),
            day.get("c"),
            prev_close,
            default=0.0,
        )
        change = _safe_float(
            ticker_obj.get("todaysChange"),
            (price - prev_close) if prev_close > 0 and price > 0 else 0.0,
        )
        pct_chg = _safe_float(
            ticker_obj.get("todaysChangePerc"),
            ((price - prev_close) / prev_close * 100.0) if prev_close > 0 and price > 0 else 0.0,
        )
        bid = _safe_opt_float(last_quote.get("p"))
        ask = _safe_opt_float(last_quote.get("P"))
        volume = _safe_int(day.get("v"), 0)
        ts_raw = ticker_obj.get("updated") or last_trade.get("t") or last_quote.get("t") or 0
        timestamp_et, updated_ms = _epoch_to_et_str(ts_raw)

        # Respect vendor delayed flag if explicitly provided
        delayed_flag = root_body.get("delayed")
        if delayed_flag is True:
            is_delayed = True
            delay_min = 15
            mode: SourceMode = "starter_delayed"
        elif delayed_flag is False and self.effective_source_mode == "advanced_live":
            is_delayed = False
            delay_min = 0
            mode = "advanced_live"
        else:
            is_delayed = self.is_delayed
            delay_min = self.delay_minutes
            mode = self.effective_source_mode

        return UsQuoteSnapshot(
            symbol=ticker,
            price=round(price, 4),
            prev_close=round(prev_close, 4),
            change=round(change, 4),
            pct_chg=round(pct_chg, 4),
            bid=round(bid, 4) if bid is not None else None,
            ask=round(ask, 4) if ask is not None else None,
            volume=volume,
            timestamp_et=timestamp_et,
            updated_ts_ms=updated_ms,
            is_delayed=is_delayed,
            delay_minutes=delay_min,
            source_mode=mode,
        )

    def _parse_prev_aggs_quote(
        self,
        ticker: str,
        body: dict[str, Any],
        *,
        force_delayed: bool = True,
    ) -> UsQuoteSnapshot:
        results = body.get("results") or []
        row = results[0] if results and isinstance(results[0], dict) else {}
        close_px = _safe_float(row.get("c"), 0.0)
        open_px = _safe_float(row.get("o"), close_px)
        change = close_px - open_px if open_px > 0 and close_px > 0 else 0.0
        pct_chg = (change / open_px * 100.0) if open_px > 0 and close_px > 0 else 0.0
        ts_et, ts_ms = _epoch_to_et_str(row.get("t"))
        mode: SourceMode = "starter_delayed" if force_delayed else self.effective_source_mode
        return UsQuoteSnapshot(
            symbol=ticker,
            price=round(close_px, 4),
            prev_close=round(open_px, 4),
            change=round(change, 4),
            pct_chg=round(pct_chg, 4),
            volume=_safe_int(row.get("v"), 0),
            timestamp_et=ts_et,
            updated_ts_ms=ts_ms,
            is_delayed=(mode == "starter_delayed"),
            delay_minutes=15 if mode == "starter_delayed" else 0,
            source_mode=mode,
        )

    def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
        ticker = _normalize_ticker(symbol)
        api_ticker = _massive_api_ticker(ticker)
        p_norm = period.strip().lower()
        if p_norm in ("day", "daily", "1d"):
            mult, timespan, lookback_days = 1, "day", max(30, limit * 2)
        elif p_norm in ("week", "weekly", "1w"):
            mult, timespan, lookback_days = 1, "week", max(90, limit * 8)
        elif p_norm in ("intraday", "5m"):
            mult, timespan, lookback_days = 5, "minute", 7
        elif p_norm in ("1m", "minute"):
            mult, timespan, lookback_days = 1, "minute", 5
        else:
            raise ValueError(f"Unsupported US bar period: {period!r}")

        today_ny = datetime.now(_NY_TZ).date()
        start_ny = today_ny - timedelta(days=lookback_days)
        base = self.settings.massive_base_url.rstrip("/")
        url = f"{base}/v2/aggs/ticker/{api_ticker}/range/{mult}/{timespan}/{start_ny.isoformat()}/{today_ny.isoformat()}"
        body = self._request_json(
            url,
            params={"adjusted": "true", "sort": "desc", "limit": max(1, min(5000, int(limit)))},
            operation="get_underlying_bars",
        )
        pairs: list[tuple[int, UsBar]] = []
        for idx, item in enumerate(body.get("results") or []):
            if not isinstance(item, dict):
                continue
            ts_et, ts_ms = _epoch_to_et_str(item.get("t"))
            if timespan in ("day", "week") and ts_ms > 0:
                ts_label = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC).astimezone(_NY_TZ).date().isoformat()
            else:
                ts_label = ts_et
            sort_key = ts_ms if ts_ms > 0 else idx
            pairs.append(
                (
                    sort_key,
                    UsBar(
                        timestamp=ts_label,
                        open=_safe_float(item.get("o"), 0.0),
                        high=_safe_float(item.get("h"), 0.0),
                        low=_safe_float(item.get("l"), 0.0),
                        close=_safe_float(item.get("c"), 0.0),
                        volume=_safe_int(item.get("v"), 0),
                        vwap=_safe_opt_float(item.get("vw")),
                        transactions=_safe_int(item.get("n"), 0),
                    ),
                )
            )
        pairs.sort(key=lambda p: p[0])
        return [bar for _, bar in pairs][-limit:]

    def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
        ul = _normalize_ticker(underlying)
        base = self.settings.massive_base_url.rstrip("/")
        url: str | None = f"{base}/v3/reference/options/contracts"
        params: dict[str, Any] | None = {
            "underlying_ticker": ul,
            "expired": "false",
            "limit": 1000,
        }

        counts: dict[str, int] = {}
        pages = 0
        while url and pages < 12:
            pages += 1
            body = self._request_json(url, params=params, operation="get_option_expirations")
            params = None
            for item in body.get("results") or []:
                if not isinstance(item, dict):
                    continue
                exp = str(item.get("expiration_date") or "").strip()
                if exp:
                    counts[exp] = counts.get(exp, 0) + 1
            next_raw = body.get("next_url")
            url = str(next_raw).strip() if next_raw else None

        today_ny = datetime.now(_NY_TZ).date()
        metas: list[UsExpirationMeta] = []
        for exp_str in sorted(counts.keys()):
            try:
                exp_d = date.fromisoformat(exp_str)
            except ValueError:
                continue
            dte = (exp_d - today_ny).days
            is_0dte = dte == 0
            is_monthly = _is_monthly_third_friday(exp_d)
            metas.append(
                UsExpirationMeta(
                    expiration=exp_str,
                    dte=dte,
                    is_0dte=is_0dte,
                    is_weekly=(not is_0dte and not is_monthly),
                    is_monthly=is_monthly,
                    contract_count=counts[exp_str],
                )
            )
        return metas

    def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
        ul = _normalize_ticker(underlying)
        exp = expiration.strip()
        base = self.settings.massive_base_url.rstrip("/")
        url: str | None = f"{base}/v3/snapshot/options/{ul}"
        params: dict[str, Any] | None = {
            "expiration_date": exp,
            "limit": 250,
        }

        raw_results: list[dict[str, Any]] = []
        pages = 0
        while url and pages < 20:
            pages += 1
            body = self._request_json(url, params=params, operation="get_option_chain")
            params = None
            for item in body.get("results") or []:
                if isinstance(item, dict):
                    raw_results.append(item)
            next_raw = body.get("next_url")
            url = str(next_raw).strip() if next_raw else None

        calls: list[UsOptionContract] = []
        puts: list[UsOptionContract] = []
        spot_price = 0.0
        latest_ts_ms = 0
        is_delayed = self.is_delayed
        delay_minutes = self.delay_minutes
        mode = self.effective_source_mode

        for item in raw_results:
            details = item.get("details") if isinstance(item.get("details"), dict) else {}
            greeks = item.get("greeks") if isinstance(item.get("greeks"), dict) else {}
            day = item.get("day") if isinstance(item.get("day"), dict) else {}
            last_quote = item.get("last_quote") if isinstance(item.get("last_quote"), dict) else {}
            last_trade = item.get("last_trade") if isinstance(item.get("last_trade"), dict) else {}
            ul_asset = item.get("underlying_asset") if isinstance(item.get("underlying_asset"), dict) else {}

            if spot_price <= 0:
                spot_price = _safe_float(ul_asset.get("price"), 0.0)

            occ_symbol = str(details.get("ticker") or item.get("ticker") or "").strip().upper()
            ctype_raw = str(details.get("contract_type") or "").strip().lower()
            if not occ_symbol or ctype_raw not in ("call", "put"):
                continue

            strike = _safe_float(details.get("strike_price"), 0.0)
            if strike <= 0:
                continue

            bid = _safe_float(last_quote.get("bid"), 0.0)
            ask = _safe_float(last_quote.get("ask"), 0.0)
            last = _first_positive_float(last_trade.get("price"), day.get("close"), default=0.0)
            if bid > 0 and ask > 0:
                mid = round((bid + ask) / 2.0, 4)
            elif last > 0:
                mid = round(last, 4)
            else:
                mid = 0.0

            _, q_ms = _epoch_to_et_str(last_quote.get("last_updated") or last_trade.get("sip_timestamp"))
            if q_ms > latest_ts_ms:
                latest_ts_ms = q_ms

            contract = UsOptionContract(
                occ_symbol=occ_symbol,
                underlying=ul,
                expiration=str(details.get("expiration_date") or exp),
                contract_type=ctype_raw,  # type: ignore[arg-type]
                strike=strike,
                bid=round(bid, 4),
                ask=round(ask, 4),
                mid=mid,
                last=round(last, 4),
                volume=_safe_int(day.get("volume"), 0),
                open_interest=_safe_int(item.get("open_interest"), 0),
                implied_volatility=_safe_opt_float(item.get("implied_volatility")),
                delta=_safe_opt_float(greeks.get("delta")),
                gamma=_safe_opt_float(greeks.get("gamma")),
                theta=_safe_opt_float(greeks.get("theta")),
                vega=_safe_opt_float(greeks.get("vega")),
                break_even=_safe_opt_float(item.get("break_even_price")),
                is_delayed=is_delayed,
                delay_minutes=delay_minutes,
            )
            if ctype_raw == "call":
                calls.append(contract)
            else:
                puts.append(contract)

        calls.sort(key=lambda c: c.strike)
        puts.sort(key=lambda p: p.strike)
        as_of_et, _ = _epoch_to_et_str(latest_ts_ms)
        if not as_of_et:
            as_of_et = datetime.now(_NY_TZ).isoformat()

        return UsOptionChainSnapshot(
            underlying=ul,
            expiration=exp,
            spot_price=round(spot_price, 4),
            as_of=as_of_et,
            is_delayed=is_delayed,
            delay_minutes=delay_minutes,
            source_mode=mode,
            calls=calls,
            puts=puts,
        )

    async def stream_live_events(
        self,
        symbols: Sequence[str],
        *,
        stop_event: asyncio.Event | None = None,
    ) -> AsyncIterator[UsLiveEvent]:
        """Stream live OPRA WebSocket events; automatically downgrades to starter_delayed on 403/auth_failed."""
        api_key = self._require_api_key("stream_live_events")
        if self.settings.massive_tier == "starter" or self._advanced_downgraded:
            logger.info("Massive stream_live_events skipped: operating in starter_delayed mode.")
            return

        clean_symbols = [_normalize_ticker(s) for s in symbols if str(s).strip()]
        if not clean_symbols:
            return

        sub_topics: list[str] = []
        for sym in clean_symbols:
            if sym.startswith("O:"):
                sub_topics.extend([f"T.{sym}", f"Q.{sym}"])
            else:
                sub_topics.append(f"A.{sym}")
        sub_params = ",".join(sub_topics)

        try:
            async with self._ws_connect_fn(self.settings.massive_ws_url) as ws:
                await ws.send(json.dumps({"action": "auth", "params": api_key}))

                auth_ok = False
                auth_timeout = max(1.0, float(self.settings.massive_timeout_seconds))
                for _ in range(5):
                    try:
                        auth_raw = await asyncio.wait_for(ws.recv(), timeout=auth_timeout)
                    except TimeoutError:
                        break
                    try:
                        auth_frames = json.loads(auth_raw)
                    except Exception:
                        continue
                    if isinstance(auth_frames, dict):
                        auth_frames = [auth_frames]
                    if not isinstance(auth_frames, list):
                        continue

                    for frame in auth_frames:
                        if not isinstance(frame, dict):
                            continue
                        status = str(frame.get("status") or "").lower()
                        msg_txt = str(frame.get("message") or "").lower()
                        if status == "auth_failed" or "not authorized" in msg_txt or "forbidden" in msg_txt:
                            with self._state_lock:
                                self._advanced_downgraded = True
                            logger.warning(
                                "Massive OPRA WS entitlement rejected (%s); downgrading cleanly to starter_delayed.",
                                _redact(status or "auth_failed", api_key),
                            )
                            return
                        if status == "auth_success":
                            auth_ok = True
                            break
                        if status == "connected":
                            continue
                    if auth_ok:
                        break

                if not auth_ok:
                    with self._state_lock:
                        self._advanced_downgraded = True
                    logger.warning("Massive OPRA WS did not confirm auth_success; downgrading to starter_delayed.")
                    return

                with self._state_lock:
                    self._advanced_verified = True

                await ws.send(json.dumps({"action": "subscribe", "params": sub_params}))

                while stop_event is None or not stop_event.is_set():
                    try:
                        raw_msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:
                        break

                    try:
                        frames = json.loads(raw_msg)
                    except Exception:
                        continue
                    if isinstance(frames, dict):
                        frames = [frames]
                    if not isinstance(frames, list):
                        continue

                    for frame in frames:
                        if not isinstance(frame, dict):
                            continue
                        ev = self._parse_ws_frame(frame)
                        if ev is not None:
                            yield ev
        except MassiveError:
            raise
        except Exception as exc:
            err_msg = _redact(f"Massive WS connection ended: {type(exc).__name__}", api_key)
            logger.warning(err_msg)
            return

    def _parse_ws_frame(self, frame: dict[str, Any]) -> UsLiveEvent | None:
        ev_code = str(frame.get("ev") or "").upper()
        sym = str(frame.get("sym") or "").strip().upper()
        if not sym:
            return None

        if ev_code == "T":
            return UsLiveEvent(
                event_type="option_trade",
                symbol=sym,
                underlying=_extract_underlying_from_occ(sym),
                price=_safe_float(frame.get("p"), 0.0),
                size=_safe_int(frame.get("s"), 0),
                exchange=_safe_int(frame.get("x"), 0) if frame.get("x") is not None else None,
                conditions=[_safe_int(c, 0) for c in (frame.get("c") or [])],
                timestamp_ms=_safe_int(frame.get("t"), 0),
                is_delayed=False,
                delay_minutes=0,
                source_mode="advanced_live",
            )
        if ev_code == "Q":
            bid = _safe_opt_float(frame.get("bp"))
            ask = _safe_opt_float(frame.get("ap"))
            mid = round(((bid or 0.0) + (ask or 0.0)) / 2.0, 4) if (bid and ask) else _safe_float(bid or ask, 0.0)
            return UsLiveEvent(
                event_type="option_quote",
                symbol=sym,
                underlying=_extract_underlying_from_occ(sym),
                price=mid,
                size=_safe_int(frame.get("as"), 0) + _safe_int(frame.get("bs"), 0),
                bid=bid,
                ask=ask,
                exchange=_safe_int(frame.get("bx") or frame.get("ax"), 0)
                if (frame.get("bx") is not None or frame.get("ax") is not None)
                else None,
                timestamp_ms=_safe_int(frame.get("t"), 0),
                is_delayed=False,
                delay_minutes=0,
                source_mode="advanced_live",
            )
        if ev_code in ("A", "AM"):
            return UsLiveEvent(
                event_type="quote",
                symbol=sym,
                underlying=sym,
                price=_safe_float(frame.get("c"), 0.0),
                size=_safe_int(frame.get("v"), 0),
                timestamp_ms=_safe_int(frame.get("e") or frame.get("s"), 0),
                is_delayed=False,
                delay_minutes=0,
                source_mode="advanced_live",
            )
        return None

    def status_summary(self) -> dict[str, Any]:
        """Redacted status metadata safe for logs or diagnostics (zero secrets)."""
        return {
            "massive_key_configured": self.settings.has_massive_api_key(),
            "configured_tier": self.settings.massive_tier,
            "effective_source_mode": self.effective_source_mode,
            "is_delayed": self.is_delayed,
            "delay_minutes": self.delay_minutes,
            "circuit_open_401": self._circuit_open_401,
            "advanced_downgraded": self._advanced_downgraded,
            "base_url": self.settings.massive_base_url,
            "ws_url": self.settings.massive_ws_url,
        }


_shared_massive_lock = threading.Lock()
_shared_massive_adapters: dict[tuple[str, str, str, float, str], MassiveAdapter] = {}


def _massive_pool_key(cfg: Settings) -> tuple[str, str, str, float, str]:
    raw_key = cfg.resolve_massive_api_key() or ""
    key_fp = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16] if raw_key else ""
    return (
        cfg.massive_tier,
        cfg.massive_base_url,
        cfg.massive_ws_url,
        float(cfg.massive_timeout_seconds),
        key_fp,
    )


def get_massive_adapter(settings: Settings | None = None) -> MassiveAdapter:
    """Return a process-wide pooled MassiveAdapter singleton."""
    cfg = settings or get_settings()
    key = _massive_pool_key(cfg)
    with _shared_massive_lock:
        adapter = _shared_massive_adapters.get(key)
        if adapter is None:
            adapter = MassiveAdapter(settings=cfg)
            adapter._managed_singleton = True
            _shared_massive_adapters[key] = adapter
        return adapter


def close_shared_massive_adapter() -> None:
    """Close and clear all pooled MassiveAdapter singletons cleanly on shutdown."""
    with _shared_massive_lock:
        adapters = list(_shared_massive_adapters.values())
        _shared_massive_adapters.clear()
    for adapter in adapters:
        try:
            adapter.close(force=True)
        except Exception:
            pass
