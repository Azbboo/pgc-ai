"""Massive Built-In Reference Data Connector (News, Financials, Dividends/Splits, Market Status).

Invariants:
- Reuses `MASSIVE_API_KEY` via Bearer Authorization header (NEVER logged or placed in error output).
- All responses are Redis-cached with aggressive TTLs to eliminate redundant upstream calls.
- Tracks 403 plan denials in Redis (6h TTL) and degrades honestly to empty results (zero fake data).
"""

from __future__ import annotations

import logging
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.massive_reference")
_BLOCK_TTL = 6 * 3600.0


def _redact(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def _massive_get_json(
    path: str,
    *,
    params: dict[str, Any] | None = None,
    cap_name: str,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any] | list[Any] | None:
    cfg = settings or get_settings()
    key = cfg.resolve_massive_api_key()
    if not key:
        return None
    redis_rt = rt or get_redis_runtime(cfg)
    block_key = f"pgc:us:ref:blocked:{cap_name}"
    if redis_rt.get_json(block_key):
        return None

    base = cfg.massive_base_url.rstrip("/")
    url = f"{base}{path}"
    try:
        with httpx.Client(
            timeout=min(12.0, float(cfg.massive_timeout_seconds)),
            verify=certifi.where(),
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        ) as client:
            resp = client.get(url, params=params or {})
        if resp.status_code == 403:
            redis_rt.set_json(block_key, {"blocked": True}, ttl_seconds=_BLOCK_TTL)
            logger.info("Massive reference endpoint %s returned 403; cached downgrade 6h.", cap_name)
            return None
        if resp.status_code != 200:
            logger.debug("Massive reference %s returned HTTP %s", cap_name, resp.status_code)
            return None
        data = resp.json()
        return data if isinstance(data, (dict, list)) else None
    except Exception as exc:
        logger.debug("Massive reference %s failed: %s", cap_name, _redact(str(exc), key))
        return None


def fetch_us_news(
    ticker: str,
    *,
    limit: int = 8,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> list[dict[str, Any]]:
    """Fetch recent ticker news from Massive `/v2/reference/news` (Redis cached 15m)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    sym = ticker.strip().upper()
    if not sym:
        return []
    cache_key = f"pgc:us:ref:news:{sym}:{limit}"
    cached = redis_rt.get_json(cache_key)
    if isinstance(cached, list):
        return cached

    payload = _massive_get_json(
        "/v2/reference/news",
        params={"ticker": sym, "limit": max(1, min(20, limit)), "order": "desc", "sort": "published_utc"},
        cap_name="news",
        settings=cfg,
        rt=redis_rt,
    )
    items: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        for raw in (payload.get("results") or [])[:limit]:
            if not isinstance(raw, dict):
                continue
            pub = raw.get("publisher") if isinstance(raw.get("publisher"), dict) else {}
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            items.append(
                {
                    "title": title[:180],
                    "published_utc": str(raw.get("published_utc") or ""),
                    "publisher": str(pub.get("name") or ""),
                    "article_url": str(raw.get("article_url") or ""),
                    "tickers": [str(t).upper() for t in (raw.get("tickers") or [])[:6]],
                    "description": str(raw.get("description") or "")[:240],
                }
            )
    if items:
        redis_rt.set_json(cache_key, items, ttl_seconds=900.0)
    return items


def fetch_us_financials(
    ticker: str,
    *,
    limit: int = 4,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> list[dict[str, Any]]:
    """Fetch quarterly/annual SEC filings summary from Massive `/vX/reference/financials` (24h TTL)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    sym = ticker.strip().upper()
    if not sym:
        return []
    cache_key = f"pgc:us:ref:fin:{sym}:{limit}"
    cached = redis_rt.get_json(cache_key)
    if isinstance(cached, list):
        return cached

    payload = _massive_get_json(
        "/vX/reference/financials",
        params={"ticker": sym, "limit": max(1, min(8, limit)), "order": "desc", "sort": "filing_date"},
        cap_name="financials",
        settings=cfg,
        rt=redis_rt,
    )
    rows: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        for raw in (payload.get("results") or [])[:limit]:
            if not isinstance(raw, dict):
                continue
            fin = raw.get("financials") if isinstance(raw.get("financials"), dict) else {}
            inc = fin.get("income_statement") if isinstance(fin.get("income_statement"), dict) else {}
            rev = inc.get("revenues") if isinstance(inc.get("revenues"), dict) else {}
            ni = inc.get("net_income_loss") if isinstance(inc.get("net_income_loss"), dict) else {}
            eps = inc.get("diluted_earnings_per_share") if isinstance(inc.get("diluted_earnings_per_share"), dict) else {}
            rows.append(
                {
                    "fiscal_period": str(raw.get("fiscal_period") or ""),
                    "fiscal_year": str(raw.get("fiscal_year") or ""),
                    "filing_date": str(raw.get("filing_date") or ""),
                    "revenues_usd": safe_float(rev.get("value"), 0.0) if rev.get("value") is not None else None,
                    "net_income_usd": safe_float(ni.get("value"), 0.0) if ni.get("value") is not None else None,
                    "eps_diluted": safe_float(eps.get("value"), 0.0) if eps.get("value") is not None else None,
                }
            )
    if rows:
        redis_rt.set_json(cache_key, rows, ttl_seconds=24 * 3600.0)
    return rows


def fetch_us_corporate_actions(
    ticker: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch upcoming/recent dividends and splits from Massive `/v3/reference/{dividends,splits}` (24h TTL)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    sym = ticker.strip().upper()
    if not sym:
        return {"dividends": [], "splits": []}
    cache_key = f"pgc:us:ref:actions:{sym}"
    cached = redis_rt.get_json(cache_key)
    if isinstance(cached, dict) and "dividends" in cached:
        return cached

    div_payload = _massive_get_json(
        "/v3/reference/dividends",
        params={"ticker": sym, "limit": 4, "order": "desc", "sort": "ex_dividend_date"},
        cap_name="dividends",
        settings=cfg,
        rt=redis_rt,
    )
    spl_payload = _massive_get_json(
        "/v3/reference/splits",
        params={"ticker": sym, "limit": 4, "order": "desc", "sort": "execution_date"},
        cap_name="splits",
        settings=cfg,
        rt=redis_rt,
    )
    divs: list[dict[str, Any]] = []
    if isinstance(div_payload, dict):
        for r in (div_payload.get("results") or [])[:4]:
            if isinstance(r, dict):
                divs.append(
                    {
                        "ex_dividend_date": str(r.get("ex_dividend_date") or ""),
                        "pay_date": str(r.get("pay_date") or ""),
                        "cash_amount": safe_float(r.get("cash_amount"), 0.0),
                        "currency": str(r.get("currency") or "USD"),
                    }
                )
    splits: list[dict[str, Any]] = []
    if isinstance(spl_payload, dict):
        for r in (spl_payload.get("results") or [])[:4]:
            if isinstance(r, dict):
                splits.append(
                    {
                        "execution_date": str(r.get("execution_date") or ""),
                        "split_from": safe_float(r.get("split_from"), 1.0),
                        "split_to": safe_float(r.get("split_to"), 1.0),
                    }
                )
    res = {"dividends": divs, "splits": splits}
    if divs or splits:
        redis_rt.set_json(cache_key, res, ttl_seconds=24 * 3600.0)
    return res


def fetch_us_market_status(
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Fetch Massive `/v1/marketstatus/now` (5m TTL) and `/v1/marketstatus/upcoming` holidays (24h TTL)."""
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    now_key = "pgc:us:ref:marketstatus:now"
    hol_key = "pgc:us:ref:marketstatus:upcoming"

    now_data = redis_rt.get_json(now_key)
    if not isinstance(now_data, dict):
        raw = _massive_get_json("/v1/marketstatus/now", cap_name="marketstatus_now", settings=cfg, rt=redis_rt)
        now_data = raw if isinstance(raw, dict) else {}
        if now_data:
            redis_rt.set_json(now_key, now_data, ttl_seconds=300.0)

    holidays = redis_rt.get_json(hol_key)
    if not isinstance(holidays, list):
        raw_h = _massive_get_json("/v1/marketstatus/upcoming", cap_name="marketstatus_upcoming", settings=cfg, rt=redis_rt)
        holidays = [h for h in raw_h[:8] if isinstance(h, dict)] if isinstance(raw_h, list) else []
        if holidays:
            redis_rt.set_json(hol_key, holidays, ttl_seconds=24 * 3600.0)

    return {
        "market": str(now_data.get("market") or "unknown"),
        "early_hours": bool(now_data.get("earlyHours", False)),
        "after_hours": bool(now_data.get("afterHours", False)),
        "server_time": str(now_data.get("serverTime") or ""),
        "upcoming_holidays": [
            {
                "date": str(h.get("date") or ""),
                "name": str(h.get("name") or ""),
                "status": str(h.get("status") or ""),
                "exchange": str(h.get("exchange") or ""),
            }
            for h in holidays
        ],
    }
