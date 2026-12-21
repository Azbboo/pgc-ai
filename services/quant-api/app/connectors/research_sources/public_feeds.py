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
    publication_utc,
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
    ("美股行业快讯", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=CIBR,SMH,IGV,BOTZ,XBI,ITA,URA,QTUM,CRWD,NVDA&region=US&lang=en-US"),
    ("海外科技RSS", "https://techcrunch.com/feed/"),
    ("海外财经RSS", "https://feeds.marketwatch.com/marketwatch/topstories/"),
    ("海外宏观RSS", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
)

_CNINFO_RISK_OR_CATALYST_RE = re.compile(
    r"业绩预告|业绩快报|业绩修正|减持|解禁|限售股|风险提示|异常波动|问询函|关注函|监管函|立案|"
    r"停牌|复牌|退市|ST|重大资产重组|并购|收购|回购|增持|中标|重大合同|股权激励|定增"
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", str(raw or ""))).strip()


def _reported_release(raw: str) -> datetime | None:
    for parse in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            dt = parse(raw.strip())
            if dt.tzinfo:
                return dt.astimezone(UTC).replace(tzinfo=None)
        except (ValueError, TypeError, OverflowError, IndexError):
            continue
    return None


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
        release = publication_utc(row.get("showTime"), domestic=True)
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
                published_at=release or _parse_dt_safe(row.get("showTime")),
                release_utc=release,
            )
        )
    return records


def _resolve_cn_symbol_suffix(sec_code: str) -> str:
    if sec_code.startswith(("4", "8", "92")):
        return ".BJ"
    if sec_code.startswith(("6", "9")):
        return ".SH"
    return ".SZ"


def fetch_cninfo_public_announcements(trade_date: str, timeout: float = 5.5) -> list[RawIntelRecord]:
    """Fetch public A-share material & risk announcements across SSE/SZSE/STAR/BSE via HTTPS CNINFO."""
    source_key = "cninfo_announcements"
    if is_source_in_cooldown(source_key):
        return []
    url = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
    queries: tuple[tuple[str, str, int], ...] = (
        ("szse", "sh;sz", 3),  # Covers SSE (incl. STAR) + SZSE (incl. ChiNext)
        ("third", "bj", 1),  # Covers BSE (北交所 4/8/920)
    )
    all_rows: list[dict[str, Any]] = []
    any_ok = False
    try:
        with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS) as client:
            for column, plate, max_pages in queries:
                for page_num in range(1, max_pages + 1):
                    form_data = {
                        "pageNum": page_num,
                        "pageSize": 30,
                        "column": column,
                        "tabName": "fulltext",
                        "plate": plate,
                        "stock": "",
                        "searchkey": "",
                        "secid": "",
                        "category": "",
                        "trade": "",
                        "seDate": f"{trade_date}~{trade_date}",
                        "sortName": "",
                        "sortType": "",
                        "isHLtitle": "false",
                    }
                    resp = client.post(url, data=form_data)
                    if resp.status_code != 200:
                        continue
                    payload = resp.json()
                    if not isinstance(payload, dict):
                        continue
                    any_ok = True
                    batch = payload.get("announcements") or []
                    if not isinstance(batch, list) or not batch:
                        break
                    all_rows.extend(r for r in batch if isinstance(r, dict))
                    if len(batch) < 30:
                        break
    except Exception as exc:
        logger.debug("CNINFO public announcements unavailable: %s", exc)
        if not any_ok:
            mark_source_failure(source_key)
            return []

    if not any_ok:
        mark_source_failure(source_key)
        return []

    # Prioritize high-signal risk/catalyst announcements (减持/解禁/问询/立案/ST/停复牌/业绩/并购/回购)
    priority_rows = [
        r for r in all_rows if _CNINFO_RISK_OR_CATALYST_RE.search(_strip_html(str(r.get("announcementTitle") or "")))
    ]
    selected_rows = priority_rows[:80] if priority_rows else all_rows[:40]
    seen_hashes: set[str] = set()
    records: list[RawIntelRecord] = []
    for row in selected_rows:
        sec_code = str(row.get("secCode") or "").strip()
        sec_name = str(row.get("secName") or "").strip()
        raw_title = _strip_html(str(row.get("announcementTitle") or ""))
        if not raw_title:
            continue
        title = f"{sec_name}：{raw_title}" if sec_name and sec_name not in raw_title else raw_title
        adj_url = str(row.get("adjunctUrl") or "").lstrip("/")
        link = f"https://static.cninfo.com.cn/{adj_url}" if adj_url else ""
        ch = compute_content_hash(title, "交易所公告", link)
        release = publication_utc(row.get("announcementTime"), domestic=True)
        if ch in seen_hashes:
            continue
        seen_hashes.add(ch)
        syms: list[str] = []
        if len(sec_code) == 6 and sec_code.isdigit():
            syms.append(f"{sec_code}{_resolve_cn_symbol_suffix(sec_code)}")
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
                published_at=release or _parse_dt_safe(row.get("announcementTime")),
                release_utc=release,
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
            with httpx.Client(timeout=min(5.0,timeout), verify=certifi.where(), headers=_HEADERS, follow_redirects=True) as client:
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
                    release_utc=_reported_release(pub),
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
