"""Zero-Cost Daily-Cached US Earnings & Macro Events Calendar (Free Finnhub / FMP + Massive Reference).

Invariants:
- Never requires a paid subscription; uses optional free-tier `FINNHUB_API_KEY` or `FMP_API_KEY`.
- Aggressively cached in Redis (12h TTL) so daily calls across 25 core US tickers stay well under free limits.
- Degrades honestly (`source="unconfigured"`, empty list) when neither key is configured — zero fake events.
- Never logs or echoes API keys.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.connectors.us_market.financial_records import numeric, today_et
from app.connectors.us_market.massive_reference import (
    fetch_us_corporate_actions,
    fetch_us_financials,
    fetch_us_market_status,
    fetch_us_news,
)
from app.infra.redis_client import RedisRuntime, get_redis_runtime

logger = logging.getLogger("pgc_ai.us_events_calendar")
_CAL_TTL = 12 * 3600.0
_MACRO_KEYWORDS = (
    "CPI",
    "FOMC",
    "FED",
    "NON FARM",
    "NONFARM",
    "PAYROLL",
    "PCE",
    "GDP",
    "UNEMPLOYMENT",
    "INTEREST RATE",
)


def _redact(text: str, *secrets: str | None) -> str:
    out = text
    for s in secrets:
        if s:
            out = out.replace(s, "[REDACTED]")
    return out


def _days_until(iso_date: str) -> int | None:
    try:
        dt = date.fromisoformat(str(iso_date)[:10])
        return (dt - today_et()).days
    except ValueError:
        return None


def _parse_earnings_rows(sym: str, rows: list[dict[str, Any]], source: str) -> dict[str, Any]:
    today_iso = today_et().isoformat()
    upcoming: list[dict[str, Any]] = []
    for r in rows:
        ev_date = str(r.get("date") or "")[:10]
        if (
            not ev_date
            or ev_date < today_iso
            or _days_until(ev_date) is None
            or str(r.get("symbol") or sym).strip().upper() != sym
        ):
            continue
        eps_est = r.get("epsEstimate") if r.get("epsEstimate") is not None else r.get("epsEstimated")
        rev_est = (
            r.get("revenueEstimate") if r.get("revenueEstimate") is not None else r.get("revenueEstimated")
        )
        upcoming.append(
            {
                "date": ev_date,
                "hour": str(r.get("hour") or r.get("time") or "").lower(),
                "eps_estimate": numeric(eps_est),
                "revenue_estimate": numeric(rev_est),
                "quarter": r.get("quarter"),
                "year": r.get("year"),
            }
        )
    upcoming.sort(key=lambda x: x["date"])
    nxt = upcoming[0] if upcoming else None
    dte = _days_until(nxt["date"]) if nxt else None
    return {
        "symbol": sym,
        "next_earnings": nxt,
        "upcoming": upcoming[:4],
        "days_to_earnings": dte,
        "iv_crush_risk": bool(dte is not None and 0 <= dte <= 14),
        "source": source,
    }


def fetch_us_earnings_calendar(
    ticker: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Fetch upcoming US earnings dates & EPS estimates (12h Redis cache; Finnhub free -> FMP free -> unconfigured)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    sym = ticker.strip().upper()
    empty = {
        "symbol": sym,
        "next_earnings": None,
        "upcoming": [],
        "days_to_earnings": None,
        "iv_crush_risk": False,
        "source": "unconfigured",
    }
    if not sym:
        return empty
    finnhub_key = cfg.resolve_finnhub_api_key()
    fmp_key = cfg.resolve_fmp_api_key()
    if not finnhub_key and not fmp_key:
        return empty
    cache_key = f"pgc:us:cal:v2:earnings:{sym}:{today_et().isoformat()}"
    cached = redis_rt.get_json(cache_key)
    if isinstance(cached, dict) and cached.get("symbol") == sym:
        return cached

    today = today_et()
    end_dt = today + timedelta(days=95)

    if finnhub_key:
        try:
            with httpx.Client(
                timeout=10.0, verify=certifi.where(), headers={"X-Finnhub-Token": finnhub_key}
            ) as client:
                resp = client.get(
                    "https://finnhub.io/api/v1/calendar/earnings",
                    params={"symbol": sym, "from": today.isoformat(), "to": end_dt.isoformat()},
                )
            if resp.status_code == 200:
                data = resp.json()
                rows = (
                    [r for r in (data.get("earningsCalendar") or []) if isinstance(r, dict)]
                    if isinstance(data, dict)
                    else []
                )
                parsed = _parse_earnings_rows(sym, rows, "finnhub")
                redis_rt.set_json(cache_key, parsed, ttl_seconds=_CAL_TTL)
                return parsed
        except Exception as exc:
            logger.debug("Finnhub earnings calendar failed for %s: %s", sym, _redact(str(exc), finnhub_key))

    if fmp_key:
        try:
            with httpx.Client(timeout=10.0, verify=certifi.where()) as client:
                resp = client.get(
                    "https://financialmodelingprep.com/stable/earnings-calendar",
                    params={
                        "symbol": sym,
                        "from": today.isoformat(),
                        "to": end_dt.isoformat(),
                        "apikey": fmp_key,
                    },
                )
            if resp.status_code == 200:
                data = resp.json()
                rows = (
                    [r for r in data if isinstance(r, dict) and str(r.get("symbol") or "").upper() == sym]
                    if isinstance(data, list)
                    else []
                )
                parsed = _parse_earnings_rows(sym, rows, "fmp")
                redis_rt.set_json(cache_key, parsed, ttl_seconds=_CAL_TTL)
                return parsed
        except Exception as exc:
            logger.debug("FMP earnings calendar failed for %s: %s", sym, _redact(str(exc), fmp_key))

    return empty


def fetch_us_macro_calendar(
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Fetch upcoming US high-impact macro events (CPI / FOMC / NFP / PCE / GDP), 12h Redis cached."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    today = today_et()
    cache_key = f"pgc:us:cal:macro:{today.isoformat()}"
    cached = redis_rt.get_json(cache_key)
    if isinstance(cached, dict) and "events" in cached:
        return cached

    fmp_key = cfg.resolve_fmp_api_key()
    finnhub_key = cfg.resolve_finnhub_api_key()
    end_dt = today + timedelta(days=21)
    events: list[dict[str, Any]] = []
    source = "unconfigured"

    if fmp_key:
        try:
            with httpx.Client(timeout=10.0, verify=certifi.where()) as client:
                resp = client.get(
                    "https://financialmodelingprep.com/stable/economic-calendar",
                    params={"from": today.isoformat(), "to": end_dt.isoformat(), "apikey": fmp_key},
                )
            if resp.status_code == 200 and isinstance(resp.json(), list):
                source = "fmp"
                for r in resp.json():
                    if not isinstance(r, dict):
                        continue
                    country = str(r.get("country") or "").upper()
                    ev_name = str(r.get("event") or "").strip()
                    if country not in ("US", "USA", "UNITED STATES"):
                        continue
                    if not any(kw in ev_name.upper() for kw in _MACRO_KEYWORDS):
                        continue
                    events.append(
                        {
                            "date": str(r.get("date") or "")[:16],
                            "event": ev_name[:120],
                            "impact": str(r.get("impact") or "High"),
                            "estimate": r.get("estimate"),
                            "previous": r.get("previous"),
                        }
                    )
        except Exception as exc:
            logger.debug("FMP macro calendar failed: %s", _redact(str(exc), fmp_key))
    elif finnhub_key:
        try:
            with httpx.Client(
                timeout=10.0, verify=certifi.where(), headers={"X-Finnhub-Token": finnhub_key}
            ) as client:
                resp = client.get(
                    "https://finnhub.io/api/v1/calendar/economic",
                    params={"from": today.isoformat(), "to": end_dt.isoformat()},
                )
            if resp.status_code == 200 and isinstance(resp.json(), dict):
                source = "finnhub"
                for r in resp.json().get("economicCalendar") or []:
                    if not isinstance(r, dict):
                        continue
                    if str(r.get("country") or "").upper() != "US":
                        continue
                    ev_name = str(r.get("event") or "").strip()
                    if not any(kw in ev_name.upper() for kw in _MACRO_KEYWORDS):
                        continue
                    events.append(
                        {
                            "date": str(r.get("time") or "")[:16],
                            "event": ev_name[:120],
                            "impact": str(r.get("impact") or "high"),
                            "estimate": r.get("estimate"),
                            "previous": r.get("prev"),
                        }
                    )
        except Exception as exc:
            logger.debug("Finnhub macro calendar failed: %s", _redact(str(exc), finnhub_key))

    result = {"events": events[:12], "source": source}
    if source != "unconfigured":
        redis_rt.set_json(cache_key, result, ttl_seconds=_CAL_TTL)
    return result


def get_us_symbol_events_bundle(
    ticker: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Unified US events bundle for `/api/v1/us/events/{symbol}` (earnings, macro, news, actions, filings, market status)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    sym = ticker.strip().upper()
    return {
        "symbol": sym,
        "earnings": fetch_us_earnings_calendar(sym, settings=cfg, rt=redis_rt),
        "macro": fetch_us_macro_calendar(settings=cfg, rt=redis_rt),
        "news": fetch_us_news(sym, limit=8, settings=cfg, rt=redis_rt),
        "corporate_actions": fetch_us_corporate_actions(sym, settings=cfg, rt=redis_rt),
        "financials": fetch_us_financials(sym, limit=4, settings=cfg, rt=redis_rt),
        "market_status": fetch_us_market_status(settings=cfg, rt=redis_rt),
    }
