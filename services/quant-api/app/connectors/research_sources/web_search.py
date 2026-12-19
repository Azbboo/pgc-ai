"""Layer-3 Pluggable Dual Web Search Adapters (Bocha CN + Tavily Global) with Zero-Key Fallback.

Secrets are read strictly from server-side `platform_settings` or `.env` (BOCHA_API_KEY / TAVILY_API_KEY)
and are NEVER returned in plaintext to frontend, audit diffs, or logs.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.connectors.research_sources.base import (
    RawIntelRecord,
    compute_content_hash,
    is_source_in_cooldown,
    make_item_id,
    mark_source_failure,
    publication_utc,
)
from app.domains.admin.settings_store import KEY_INTEL_SEARCH_CONFIG, get_setting, set_setting
from app.domains.audit.redaction import REDACTED_VALUE
from app.infra.secret_crypto import decrypt_secret, encrypt_secret
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.research_web_search")

_SEARCH_CFG_LOCK = threading.Lock()
_RUNTIME_SEARCH_CFG: dict[str, Any] = {}


def _load_search_cfg_dict(db: DuckDBClient | None, *, settings: Settings | None = None) -> dict[str, Any]:
    with _SEARCH_CFG_LOCK:
        if db is not None:
            try:
                raw = get_setting(db, KEY_INTEL_SEARCH_CONFIG, None)
                if isinstance(raw, dict):
                    decoded = dict(raw)
                    for key_field in ("bocha_api_key", "tavily_api_key"):
                        if key_field in decoded and decoded[key_field]:
                            decoded[key_field] = decrypt_secret(decoded[key_field], settings=settings)
                    _RUNTIME_SEARCH_CFG.clear()
                    _RUNTIME_SEARCH_CFG.update(decoded)
            except Exception:
                pass
        return dict(_RUNTIME_SEARCH_CFG)


def resolve_search_credentials(
    db: DuckDBClient | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Internal-only resolver for Bocha/Tavily keys. Never expose raw output to HTTP responses."""
    cfg = settings or get_settings()
    persisted = _load_search_cfg_dict(db, settings=cfg)
    bocha_key = str(persisted.get("bocha_api_key") or "").strip() or (cfg.resolve_bocha_api_key() or "")
    tavily_key = str(persisted.get("tavily_api_key") or "").strip() or (cfg.resolve_tavily_api_key() or "")
    enabled = bool(persisted.get("enabled", True))
    return {
        "enabled": enabled,
        "bocha_api_key": bocha_key,
        "tavily_api_key": tavily_key,
        "preferred_cn": str(persisted.get("preferred_cn") or "bocha"),
        "preferred_global": str(persisted.get("preferred_global") or "tavily"),
    }


def get_redacted_search_config(
    db: DuckDBClient | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return safe, redacted search adapter status for Admin Ops UI."""
    resolved = resolve_search_credentials(db=db, settings=settings)
    has_bocha = bool(resolved["bocha_api_key"])
    has_tavily = bool(resolved["tavily_api_key"])
    mode_label = (
        "双通道联网检索已就绪"
        if (has_bocha and has_tavily)
        else ("单通道联网检索已就绪" if (has_bocha or has_tavily) else "未配置密钥（自动降级为公开财经源+站内底库）")
    )
    return {
        "enabled": resolved["enabled"],
        "bocha_configured": has_bocha,
        "tavily_configured": has_tavily,
        "preferred_cn": resolved["preferred_cn"],
        "preferred_global": resolved["preferred_global"],
        "status_label": mode_label,
    }


def set_search_config(
    db: DuckDBClient,
    *,
    enabled: bool | None = None,
    bocha_api_key: str | None = None,
    tavily_api_key: str | None = None,
    preferred_cn: str | None = None,
    preferred_global: str | None = None,
    updated_by: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Persist search adapter settings into `platform_settings` with encrypted API keys."""
    cur = _load_search_cfg_dict(db, settings=settings)
    if enabled is not None:
        cur["enabled"] = bool(enabled)
    if bocha_api_key is not None and bocha_api_key != REDACTED_VALUE:
        clean = bocha_api_key.strip()
        if clean:
            cur["bocha_api_key"] = clean
        else:
            cur.pop("bocha_api_key", None)
    if tavily_api_key is not None and tavily_api_key != REDACTED_VALUE:
        clean = tavily_api_key.strip()
        if clean:
            cur["tavily_api_key"] = clean
        else:
            cur.pop("tavily_api_key", None)
    if preferred_cn in ("bocha", "tavily"):
        cur["preferred_cn"] = preferred_cn
    if preferred_global in ("tavily", "bocha"):
        cur["preferred_global"] = preferred_global

    with _SEARCH_CFG_LOCK:
        _RUNTIME_SEARCH_CFG.clear()
        _RUNTIME_SEARCH_CFG.update(cur)
    persisted = dict(cur)
    for key_field in ("bocha_api_key", "tavily_api_key"):
        if persisted.get(key_field):
            persisted[key_field] = encrypt_secret(persisted[key_field], settings=settings)
    set_setting(db, KEY_INTEL_SEARCH_CONFIG, persisted, updated_by=updated_by)
    return get_redacted_search_config(db=db, settings=settings)


async def _query_bocha(
    query: str,
    api_key: str,
    trade_date: str,
    max_results: int = 6,
    timeout: float = 6.0,
) -> list[RawIntelRecord]:
    if not api_key or is_source_in_cooldown("bocha_search"):
        return []
    url = "https://api.bochaai.com/v1/web-search"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"query": query[:200], "freshness": "oneWeek", "summary": True, "count": max(1, min(10, max_results))}
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=certifi.where()) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                mark_source_failure("bocha_search")
                return []
            data = resp.json()
    except Exception as exc:
        logger.debug("Bocha search failed: %s", exc)
        mark_source_failure("bocha_search")
        return []

    pages = ((((data.get("data") or {}).get("webPages") or {}).get("value")) or []) if isinstance(data, dict) else []
    records: list[RawIntelRecord] = []
    for p in pages[:max_results]:
        if not isinstance(p, dict):
            continue
        title = str(p.get("name") or "").strip()[:220]
        summary = str(p.get("summary") or p.get("snippet") or title).strip()[:1200]
        link = str(p.get("url") or "").strip()[:480]
        if not title:
            continue
        ch = compute_content_hash(title, "中文全网检索", link)
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="WEB_SEARCH",
                source_name="中文全网检索",
                release_utc=publication_utc(p.get("datePublished"), domestic=True),
                category="FLASH",
                title=title,
                summary=summary,
                url=link,
                content_hash=ch,
            )
        )
    return records


async def _query_tavily(
    query: str,
    api_key: str,
    trade_date: str,
    max_results: int = 6,
    timeout: float = 6.0,
) -> list[RawIntelRecord]:
    if not api_key or is_source_in_cooldown("tavily_search"):
        return []
    url = "https://api.tavily.com/search"
    payload = {
        "api_key": api_key,
        "query": query[:200],
        "search_depth": "basic",
        "topic": "news",
        "max_results": max(1, min(10, max_results)),
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=certifi.where()) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                mark_source_failure("tavily_search")
                return []
            data = resp.json()
    except Exception as exc:
        logger.debug("Tavily search failed: %s", exc)
        mark_source_failure("tavily_search")
        return []

    results = (data.get("results") or []) if isinstance(data, dict) else []
    records: list[RawIntelRecord] = []
    for r in results[:max_results]:
        if not isinstance(r, dict):
            continue
        title = str(r.get("title") or "").strip()[:220]
        summary = str(r.get("content") or title).strip()[:1200]
        link = str(r.get("url") or "").strip()[:480]
        if not title:
            continue
        ch = compute_content_hash(title, "海外热点检索", link)
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="WEB_SEARCH",
                source_name="海外热点检索",
                release_utc=publication_utc(r.get("published_date")),
                category="OVERSEAS",
                title=title,
                summary=summary,
                url=link,
                content_hash=ch,
            )
        )
    return records


async def search_web_intel(
    query: str,
    *,
    trade_date: str,
    db: DuckDBClient | None = None,
    settings: Settings | None = None,
    include_global: bool = True,
    max_results: int = 6,
) -> tuple[list[RawIntelRecord], dict[str, Any]]:
    """Run pluggable CN + Global web search; gracefully returns empty with status when unset."""
    creds = resolve_search_credentials(db=db, settings=settings)
    if not creds["enabled"]:
        return [], {"web_search_mode": "disabled", "count": 0}

    bocha_key = creds["bocha_api_key"]
    tavily_key = creds["tavily_api_key"]
    if not bocha_key and not tavily_key:
        return [], {"web_search_mode": "fallback_no_key", "count": 0}

    records: list[RawIntelRecord] = []
    used: list[str] = []

    if bocha_key:
        res_cn = await _query_bocha(query, bocha_key, trade_date, max_results=max_results)
        records.extend(res_cn)
        if res_cn:
            used.append("中文全网检索")

    if include_global and tavily_key:
        res_gl = await _query_tavily(query, tavily_key, trade_date, max_results=max(3, max_results // 2))
        records.extend(res_gl)
        if res_gl:
            used.append("海外热点检索")

    return records, {"web_search_mode": "live" if used else "empty_or_cooldown", "sources": used, "count": len(records)}
