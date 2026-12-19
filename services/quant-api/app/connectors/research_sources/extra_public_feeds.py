"""Additional Batch-1 Free Public Financial Wires & Broker Research Feeds.

Reads strictly public unauthenticated endpoints (Sina 7x24, 10jqka Stock Flash,
Eastmoney Broker Stock/Industry Reports) with short timeouts and circuit breakers.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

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
from app.services.market_data_service import normalize_symbol

logger = logging.getLogger("pgc_ai.research_extra_feeds")
_CN_TZ = ZoneInfo("Asia/Shanghai")

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BRACKET_TITLE_RE = re.compile(r"^【([^】]{4,120})】")
_FIN_KEEP_KEYWORDS: tuple[str, ...] = (
    "股",
    "板块",
    "芯片",
    "算力",
    "电池",
    "机器人",
    "央行",
    "美联储",
    "工信部",
    "发改委",
    "证监会",
    "国务院",
    "同比",
    "涨价",
    "订单",
    "中标",
    "回购",
    "增持",
    "上市",
    "指数",
    "期货",
    "半导体",
    "新能源",
    "医药",
    "商业航天",
    "低空",
    "AI",
    "消费",
    "促消费",
    "扩内需",
    "以旧换新",
    "消费券",
    "免税",
    "百货",
    "零售",
    "餐饮",
    "文旅",
    "白酒",
    "食品",
    "首发经济",
    "红利",
    "高股息",
    "商务部",
    "财政部",
)


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", str(raw or ""))).strip()


def _parse_cn_dt(raw: Any) -> datetime:
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
        try:
            val = float(raw)
            if val > 1e12:
                val /= 1000.0
            if val > 1e8:
                return datetime.fromtimestamp(val, tz=_CN_TZ).replace(tzinfo=None)
        except Exception:
            pass
    txt = str(raw or "").strip()
    if txt:
        clean = txt.split(".")[0].replace("Z", "")
        try:
            return datetime.fromisoformat(clean)
        except Exception:
            pass
    return datetime.now(UTC).replace(tzinfo=None)


def fetch_sina_live_flash(trade_date: str, timeout: float = 5.0) -> list[RawIntelRecord]:
    """Fetch public Sina Finance 7x24 market flash (zhibo_id=152), filtering non-market noise."""
    source_key = "sina_724"
    if is_source_in_cooldown(source_key):
        return []
    url = "https://zhibo.sina.com.cn/api/zhibo/feed"
    params = {"page": 1, "page_size": 30, "zhibo_id": 152}
    try:
        with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS) as client:
            resp = client.get(url, params=params)
            if resp.status_code != 200:
                mark_source_failure(source_key)
                return []
            payload = resp.json()
    except Exception as exc:
        logger.debug("Sina 7x24 flash unavailable: %s", exc)
        mark_source_failure(source_key)
        return []

    rows = (
        (((payload.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []
        if isinstance(payload, dict)
        else []
    )
    records: list[RawIntelRecord] = []
    for row in rows[:30]:
        if not isinstance(row, dict):
            continue
        body = _strip_html(str(row.get("rich_text") or ""))
        if len(body) < 12:
            continue
        tag_names = [
            str(t.get("name") or "").strip()
            for t in (row.get("tag") or [])
            if isinstance(t, dict) and str(t.get("name") or "").strip()
        ]
        meaningful_tags = [t for t in tag_names if t not in ("其他", "焦点")]
        if not meaningful_tags and not any(kw.lower() in body.lower() for kw in _FIN_KEEP_KEYWORDS):
            continue

        m_title = _BRACKET_TITLE_RE.match(body)
        title = (m_title.group(1) if m_title else body[:110]).strip()[:220]
        link = str(row.get("docurl") or "").strip()[:480]
        ch = compute_content_hash(title, "新浪财经7x24", link)
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="PUBLIC_FEED",
                source_name="新浪财经7x24",
                category="FLASH",
                title=title,
                summary=body[:1200],
                url=link,
                content_hash=ch,
                published_at=_parse_cn_dt(row.get("create_time")),
                themes=meaningful_tags[:4],
            )
        )
    return records


def fetch_ths_stock_flash(trade_date: str, timeout: float = 5.0) -> list[RawIntelRecord]:
    """Fetch public 10jqka A-share real-time flash with tagged stock codes."""
    source_key = "ths_flash"
    if is_source_in_cooldown(source_key):
        return []
    url = "https://news.10jqka.com.cn/tapp/news/push/stock/"
    params = {"page": 1, "tag": "", "track": "website", "pagesize": 30}
    try:
        with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS) as client:
            resp = client.get(url, params=params)
            if resp.status_code != 200:
                mark_source_failure(source_key)
                return []
            payload = resp.json()
    except Exception as exc:
        logger.debug("10jqka stock flash unavailable: %s", exc)
        mark_source_failure(source_key)
        return []

    rows = ((payload.get("data") or {}).get("list") or []) if isinstance(payload, dict) else []
    records: list[RawIntelRecord] = []
    for row in rows[:30]:
        if not isinstance(row, dict):
            continue
        title = _strip_html(str(row.get("title") or ""))[:220]
        summary = _strip_html(str(row.get("digest") or title))[:1200]
        if not title:
            continue
        tags = [
            str(t.get("name") or "").strip()
            for t in (row.get("tags") or [])
            if isinstance(t, dict) and str(t.get("name") or "").strip()
        ]
        syms: list[str] = []
        for st in row.get("stock") or []:
            if not isinstance(st, dict):
                continue
            norm = normalize_symbol(str(st.get("stockCode") or ""))
            if norm and norm not in syms:
                syms.append(norm)

        category = "ANNOUNCEMENT" if ("公告" in tags or "公告" in title) else "FLASH"
        themes = [t for t in tags if t not in ("A股", "公告")][:4]
        link = str(row.get("url") or "").strip()[:480]
        ch = compute_content_hash(title, "同花顺快讯", link)
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=trade_date,
                source_tier="PUBLIC_FEED",
                source_name="同花顺快讯",
                category=category,
                title=title,
                summary=summary or title,
                url=link,
                content_hash=ch,
                published_at=_parse_cn_dt(row.get("ctime") or row.get("rtime")),
                symbols=syms,
                themes=themes,
            )
        )
    return records


def fetch_eastmoney_reports(trade_date: str, timeout: float = 5.5) -> list[RawIntelRecord]:
    """Fetch recent public Eastmoney broker stock (qType=0) & industry (qType=1) reports."""
    source_key = "em_report"
    if is_source_in_cooldown(source_key):
        return []
    try:
        end_dt = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        end_dt = datetime.now(_CN_TZ).date()
    begin_dt = end_dt - timedelta(days=5)

    url = "https://reportapi.eastmoney.com/report/list"
    records: list[RawIntelRecord] = []
    queries = (
        (0, 20, "zw_stock"),
        (1, 15, "zw_industry"),
    )
    try:
        with httpx.Client(timeout=timeout, verify=certifi.where(), headers=_HEADERS) as client:
            for q_type, page_size, path_kind in queries:
                resp = client.get(
                    url,
                    params={
                        "pageNo": 1,
                        "pageSize": page_size,
                        "qType": q_type,
                        "beginTime": begin_dt.isoformat(),
                        "endTime": end_dt.isoformat(),
                    },
                )
                if resp.status_code != 200:
                    mark_source_failure(source_key)
                    return records
                payload = resp.json()
                rows = (payload.get("data") or []) if isinstance(payload, dict) else []
                for row in rows[:page_size]:
                    if not isinstance(row, dict):
                        continue
                    raw_title = _strip_html(str(row.get("title") or ""))
                    if not raw_title:
                        continue
                    org = str(row.get("orgSName") or row.get("orgName") or "券商").strip()
                    rating = str(row.get("emRatingName") or "").strip()
                    researcher = str(row.get("researcher") or "").strip()
                    stock_name = str(row.get("stockName") or "").strip()
                    stock_code = str(row.get("stockCode") or "").strip()
                    ind_name = str(row.get("indvInduName") or row.get("industryName") or "").strip()
                    info_code = str(row.get("infoCode") or "").strip()

                    badge = f"{org}·{rating}" if rating else f"{org}研报"
                    if stock_name and stock_name not in raw_title:
                        title = f"[{badge}] {stock_name}：{raw_title}"
                    else:
                        title = f"[{badge}] {raw_title}"

                    syms: list[str] = []
                    norm_sym = normalize_symbol(stock_code)
                    if norm_sym:
                        syms.append(norm_sym)
                    themes = [ind_name] if ind_name else []
                    summary_parts = [f"机构：{org}"]
                    if researcher:
                        summary_parts.append(f"分析师：{researcher}")
                    if rating:
                        summary_parts.append(f"评级：{rating}")
                    if ind_name:
                        summary_parts.append(f"行业：{ind_name}")
                    summary = f"{' | '.join(summary_parts)} — {raw_title}"
                    link = (
                        f"https://data.eastmoney.com/report/{path_kind}.jshtml?infocode={info_code}"
                        if info_code
                        else ""
                    )
                    ch = compute_content_hash(title, "券商研报", link)
                    records.append(
                        RawIntelRecord(
                            item_id=make_item_id(ch),
                            trade_date=trade_date,
                            source_tier="PUBLIC_FEED",
                            source_name="券商研报",
                            category="FLASH",
                            title=title[:220],
                            summary=summary[:1200],
                            url=link[:480],
                            content_hash=ch,
                            published_at=_parse_cn_dt(row.get("publishDate")),
                            release_utc=publication_utc(row.get("publishDate"), domestic=True),
                            symbols=syms,
                            themes=themes,
                        )
                    )
    except Exception as exc:
        logger.debug("Eastmoney broker reports unavailable: %s", exc)
        mark_source_failure(source_key)
        return records

    return records
