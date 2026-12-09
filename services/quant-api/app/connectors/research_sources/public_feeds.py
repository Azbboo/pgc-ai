"""Layer-2 Free Public Financial Wires, Exchange Announcements & Overseas Tech RSS Collectors.

Strictly public read-only endpoints with short timeouts (<= 5.5s), 180s circuit breakers,
zero paywall/login/CAPTCHA bypass, and graceful empty fallback in offline environments.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import certifi
import httpx

from app.connectors.research_sources.base import (
    RawIntelRecord,
    compute_content_hash,
    is_source_in_cooldown,
    make_item_id,
    mark_source_failure,
)
from app.connectors.research_sources.extra_public_feeds import (
    fetch_eastmoney_reports,
    fetch_sina_live_flash,
    fetch_ths_stock_flash,
)

logger = logging.getLogger("pgc_ai.research_public_feeds")

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; PGC-AI-ResearchReader/1.0; +https://pgc-ai.local)",
    "Accept": "application/json, application/xml, text/xml, */*",
}

_OVERSEAS_RSS_URLS: tuple[tuple[str, str], ...] = (
    ("海外科技RSS", "https://feeds.reuters.com/reuters/technologyNews"),
    ("海外产业RSS", "https://techcrunch.com/feed/"),
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", str(raw or ""))).strip()


def _parse_dt_safe(raw: Any) -> datetime:
    now = datetime.now(UTC).replace(tzinfo=None)
    if not raw:
        return now
    if isinstance(raw, (int, float)):
        try:
            val = float(raw)
            if val > 1e12:
                val /= 1000.0
            return datetime.fromtimestamp(val, tz=UTC).replace(tzinfo=None)
        except Exception:
            return now
    text = str(raw).strip()
    try:
        dt = parsedate_to_datetime(text)
        return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        return now


def fetch_eastmoney_public_flash(trade_date: str, timeout: float = 5.0) -> list[RawIntelRecord]:
    """Fetch public 7x24 financial flash headlines from Eastmoney public news API."""
    source_key = "eastmoney_flash"
    if is_source_in_cooldown(source_key):
        return []
    url = "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
    params = {"client": "web", "biz": "web_724", "fastColumn": "102", "sortEnd": "", "pageSize": 25}
    try:
        with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS) as client:
            resp = client.get(url, params=params)
            if resp.status_code != 200:
                mark_source_failure(source_key)
                return []
            payload = resp.json()
    except Exception as exc:
        logger.debug("Eastmoney public flash unavailable: %s", exc)
        mark_source_failure(source_key)
        return []

    items = ((payload.get("data") or {}).get("fastNewsList") or []) if isinstance(payload, dict) else []
    records: list[RawIntelRecord] = []
    for row in items[:25]:
        if not isinstance(row, dict):
            continue
        title = _strip_html(str(row.get("title") or row.get("summary") or ""))[:220]
        summary = _strip_html(str(row.get("summary") or row.get("digest") or title))[:1200]
        if not title:
            continue
        code = str(row.get("code") or "")
        link = f"https://finance.eastmoney.com/a/{code}.html" if code else ""
        ch = compute_content_hash(title, "财经7x24快讯", link)
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="PUBLIC_FEED",
                source_name="财经快讯",
                category="FLASH",
                title=title,
                summary=summary,
                url=link,
                content_hash=ch,
                published_at=_parse_dt_safe(row.get("showTime")),
            )
        )
    return records


def fetch_cninfo_public_announcements(trade_date: str, timeout: float = 5.5) -> list[RawIntelRecord]:
    """Fetch public A-share material announcements (orders/earnings/buybacks/reductions)."""
    source_key = "cninfo_announcements"
    if is_source_in_cooldown(source_key):
        return []
    url = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
    form_data = {
        "pageNum": 1,
        "pageSize": 25,
        "column": "szse",
        "tabName": "fulltext",
        "plate": "",
        "stock": "",
        "searchkey": "",
        "secid": "",
        "category": "category_yjygjxz_szsh;category_rcjy_szsh;category_gqjl_szsh",
        "trade": "",
        "seDate": f"{trade_date}~{trade_date}",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "false",
    }
    try:
        with httpx.Client(timeout=timeout, headers=_HEADERS) as client:
            resp = client.post(url, data=form_data)
            if resp.status_code != 200:
                mark_source_failure(source_key)
                return []
            payload = resp.json()
    except Exception as exc:
        logger.debug("CNINFO public announcements unavailable: %s", exc)
        mark_source_failure(source_key)
        return []

    rows = (payload.get("announcements") or []) if isinstance(payload, dict) else []
    records: list[RawIntelRecord] = []
    for row in rows[:25]:
        if not isinstance(row, dict):
            continue
        sec_code = str(row.get("secCode") or "").strip()
        sec_name = str(row.get("secName") or "").strip()
        raw_title = _strip_html(str(row.get("announcementTitle") or ""))
        if not raw_title:
            continue
        title = f"{sec_name}：{raw_title}" if sec_name and sec_name not in raw_title else raw_title
        adj_url = str(row.get("adjunctUrl") or "").lstrip("/")
        link = f"http://static.cninfo.com.cn/{adj_url}" if adj_url else ""
        ch = compute_content_hash(title, "交易所公告", link)
        syms: list[str] = []
        if len(sec_code) == 6 and sec_code.isdigit():
            suffix = ".SH" if sec_code.startswith(("6", "9")) else (".BJ" if sec_code.startswith(("4", "8")) else ".SZ")
            syms.append(f"{sec_code}{suffix}")
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="PUBLIC_FEED",
                source_name="交易所公告",
                category="ANNOUNCEMENT",
                title=title[:220],
                summary=f"[{sec_code} {sec_name}] {raw_title}",
                url=link,
                content_hash=ch,
                published_at=_parse_dt_safe(row.get("announcementTime")),
                symbols=syms,
            )
        )
    return records


def fetch_overseas_tech_rss(trade_date: str, timeout: float = 5.0) -> list[RawIntelRecord]:
    """Fetch public overseas hard-tech & macro RSS headlines for A-share supply-chain mapping."""
    records: list[RawIntelRecord] = []
    for source_label, feed_url in _OVERSEAS_RSS_URLS:
        cb_key = f"rss_{source_label}"
        if is_source_in_cooldown(cb_key):
            continue
        try:
            with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS, follow_redirects=True) as client:
                resp = client.get(feed_url)
                if resp.status_code != 200 or not resp.text.strip():
                    mark_source_failure(cb_key)
                    continue
                root = ET.fromstring(resp.text)
        except Exception as exc:
            logger.debug("Overseas RSS %s unavailable: %s", feed_url, exc)
            mark_source_failure(cb_key)
            continue

        for item in root.findall(".//item")[:10]:
            title = _strip_html(item.findtext("title") or "")[:220]
            desc = _strip_html(item.findtext("description") or "")[:800]
            link = (item.findtext("link") or "").strip()[:480]
            pub = item.findtext("pubDate") or ""
            if not title:
                continue
            ch = compute_content_hash(title, source_label, link)
            records.append(
                RawIntelRecord(
                    item_id=make_item_id(ch),
                    trade_date=trade_date,
                    source_tier="PUBLIC_FEED",
                    source_name=source_label,
                    category="OVERSEAS",
                    title=title,
                    summary=desc or title,
                    url=link,
                    content_hash=ch,
                    published_at=_parse_dt_safe(pub),
                )
            )
    return records


def collect_public_feeds(
    trade_date: str,
    *,
    include_flash: bool = True,
    include_announcements: bool = True,
    include_overseas: bool = True,
    timeout: float = 5.0,
) -> tuple[list[RawIntelRecord], dict[str, Any]]:
    """Collect Layer-2 public feeds with strict circuit-breaker isolation."""
    all_records: list[RawIntelRecord] = []
    stats: dict[str, Any] = {
        "flash": 0,
        "announcements": 0,
        "overseas": 0,
        "reports": 0,
        "sources_ok": [],
    }

    if include_flash:
        fl = fetch_eastmoney_public_flash(trade_date, timeout=timeout)
        all_records.extend(fl)
        stats["flash"] += len(fl)
        if fl:
            stats["sources_ok"].append("财经快讯")

        sina = fetch_sina_live_flash(trade_date, timeout=timeout)
        all_records.extend(sina)
        stats["flash"] += len(sina)
        if sina:
            stats["sources_ok"].append("新浪财经7x24")

        ths = fetch_ths_stock_flash(trade_date, timeout=timeout)
        all_records.extend(ths)
        stats["flash"] += len(ths)
        if ths:
            stats["sources_ok"].append("同花顺快讯")

        rpt = fetch_eastmoney_reports(trade_date, timeout=max(timeout, 5.5))
        all_records.extend(rpt)
        stats["reports"] = len(rpt)
        if rpt:
            stats["sources_ok"].append("券商研报")

    if include_announcements:
        ann = fetch_cninfo_public_announcements(trade_date, timeout=timeout)
        all_records.extend(ann)
        stats["announcements"] = len(ann)
        if ann:
            stats["sources_ok"].append("交易所公告")

    if include_overseas:
        ov = fetch_overseas_tech_rss(trade_date, timeout=timeout)
        all_records.extend(ov)
        stats["overseas"] = len(ov)
        if ov:
            stats["sources_ok"].append("海外硬科技动态")

    return all_records, stats
