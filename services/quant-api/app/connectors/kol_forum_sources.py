"""Public read-only forum & community post adapters for Notable Trader / KOL commentary.

Strictly complies with public access boundaries:
- Only reads unauthenticated public forum listings / stock bars.
- Never sends private cookies, never bypasses login walls, paywalls, or CAPTCHAs.
- Enforces 4.5s timeout, per-platform rate limit, and 180s cooldown circuit breaker.
- Gracefully degrades to an empty list on any error or challenge page.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.connectors.kol_forum_base import (
    BasePublicForumAdapter,
    KolRawPost,
    SourceResilience,
    clean_forum_text,
    extract_list_from_payload,
    format_ts_cn,
    symbol_to_market_codes,
)
from app.services.market_data_service import normalize_symbol

logger = logging.getLogger("pgc_ai.kol_forum_sources")
_CN_TZ = ZoneInfo("Asia/Shanghai")

_EM_ARTICLE_LIST_RE = re.compile(r"var\s+article_list\s*=\s*(\{.*?\});", re.S)
_TGB_LIST_BLOCK_RE = re.compile(
    r'<div class="Nbbs-tiezi-lists">(.*?)<div class="clear"></div>', re.S
)
_JIUYAN_BLOCK_SPLIT_RE = re.compile(r'(?=article_id:"[a-zA-Z0-9]+")')
_JIUYAN_OFFICIAL_MARKERS: tuple[str, ...] = ("官方合集", "清朗浦江", "站规", "打击吹票")


def _unescape_js_literal(raw: str) -> str:
    txt = str(raw or "")
    txt = txt.replace("\\u002F", "/").replace("\\/", "/").replace('\\"', '"')
    txt = txt.replace("\\n", " ").replace("\\r", " ").replace("\\t", " ")
    return clean_forum_text(txt, 700)


def _extract_tgb_article_body(page_html: str) -> str:
    idx = page_html.find('id="first"')
    if idx == -1:
        idx = page_html.find("article-text")
    if idx == -1:
        return ""
    snippet = page_html[idx : idx + 6000]
    end_idx = snippet.find('class="article-label"')
    if end_idx > 40:
        snippet = snippet[:end_idx]
    return clean_forum_text(snippet, 900)


class TaogubaForumAdapter(BasePublicForumAdapter):
    """Public read-only Taoguba essence (/jinghua/), BBS (/bbs/) & notice-stock adapter."""

    source_platform = "淘股吧"
    referer = "https://www.tgb.cn/"
    ESSENCE_PAGE_URL = "https://www.tgb.cn/jinghua/"
    BBS_PAGE_URL = "https://www.tgb.cn/bbs/"
    HOT_NOTICE_URL = "https://www.tgb.cn/new/nrnt/getNoticeStock?type=H"
    HOT_NOTICE_DAY_URL = "https://www.tgb.cn/new/nrnt/getNoticeStock?type=D"

    def __init__(self) -> None:
        super().__init__()
        self._cache_lock = threading.Lock()
        self._cached_essence: tuple[float, list[KolRawPost]] = (0.0, [])
        self._cached_bbs: tuple[float, list[KolRawPost]] = (0.0, [])

    def _parse_tgb_list_html(
        self,
        html_text: str,
        *,
        limit: int,
        seen_urls: set[str],
        min_replies: int = 0,
        min_views: int = 0,
        max_detail_fetches: int = 14,
    ) -> list[KolRawPost]:
        posts: list[KolRawPost] = []
        detail_fetches = 0

        for m in _TGB_LIST_BLOCK_RE.finditer(html_text):
            block = m.group(1)
            link_m = re.search(r'href="(/(?:a|Article)/[^"]+)"[^>]*title="([^"]+)"', block)
            if not link_m:
                continue
            href, raw_title = link_m.group(1), link_m.group(2)
            full_url = f"https://www.tgb.cn{href}" if href.startswith("/") else href
            if full_url in seen_urls:
                continue
            title = clean_forum_text(raw_title, 120)
            if not title:
                continue

            talk_m = re.search(r"middle-list-talk[^>]*>(\d+)\s*/\s*(\d+)", block)
            replies = int(talk_m.group(1)) if talk_m else 0
            views = int(talk_m.group(2)) if talk_m else 0
            if (min_replies > 0 or min_views > 0) and replies < min_replies and views < min_views:
                continue

            seen_urls.add(full_url)
            time_m = re.search(r"middle-list-reply[^>]*>([^<]+)<", block)
            pub_ts = format_ts_cn(time_m.group(1).strip() if time_m else "")

            user_m = re.search(r'middle-list-user.*?href="/blog/(\d+)"[^>]*>(.*?)</a>', block, re.S)
            uid = user_m.group(1).strip() if user_m else ""
            author = clean_forum_text(user_m.group(2) if user_m else "", 48) or "淘股吧精华作者"

            content = title
            if detail_fetches < max_detail_fetches and "/a/" in href:
                art_html = self._get_text(full_url)
                if art_html:
                    body = _extract_tgb_article_body(art_html)
                    if len(body) >= 24:
                        content = body
                detail_fetches += 1

            posts.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author,
                    author_handle=uid or author,
                    title=title,
                    content=content,
                    source_url=full_url,
                    published_at=pub_ts,
                    likes=max(replies, min(views // 120, 250)),
                    replies=replies,
                    is_essence=True,
                )
            )
            if len(posts) >= limit:
                break

        return posts

    def fetch_essence_feed(self, *, limit: int = 24) -> list[KolRawPost]:
        with self._cache_lock:
            ts, cached = self._cached_essence
            if cached and (time.time() - ts) < 300.0:
                return cached[:limit]

        target_cap = max(limit, 24)
        page_urls = (
            self.ESSENCE_PAGE_URL,
            f"{self.ESSENCE_PAGE_URL}?pageNo=2",
        )
        posts: list[KolRawPost] = []
        seen_urls: set[str] = set()

        for page_idx, page_url in enumerate(page_urls):
            if page_idx > 0 and len(posts) >= target_cap:
                break
            html_text = self._get_text(page_url)
            if not html_text:
                if page_idx == 0:
                    return []
                break
            posts.extend(
                self._parse_tgb_list_html(
                    html_text,
                    limit=target_cap - len(posts),
                    seen_urls=seen_urls,
                    max_detail_fetches=14 if page_idx == 0 else 6,
                )
            )

        with self._cache_lock:
            if posts:
                self._cached_essence = (time.time(), posts)
        return posts[:limit]

    def fetch_bbs_hot_feed(self, *, limit: int = 35) -> list[KolRawPost]:
        """Fetch high-engagement active discussions from Taoguba main BBS (/bbs/)."""
        with self._cache_lock:
            ts, cached = self._cached_bbs
            if cached and (time.time() - ts) < 300.0:
                return cached[:limit]

        html_text = self._get_text(self.BBS_PAGE_URL)
        if not html_text:
            return []

        posts = self._parse_tgb_list_html(
            html_text,
            limit=max(limit, 35),
            seen_urls=set(),
            min_replies=5,
            min_views=1500,
            max_detail_fetches=12,
        )
        with self._cache_lock:
            if posts:
                self._cached_bbs = (time.time(), posts)
        return posts[:limit]

    def fetch_hot_stock_symbols(self, *, limit: int = 30) -> list[tuple[str, str]]:
        """Return normalized (symbol, stock_name) pairs from Taoguba 24h notice ranking."""
        payload = self._get_json(self.HOT_NOTICE_DAY_URL)
        rows = extract_list_from_payload(payload, ("dto", "data"))
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for item in rows:
            if not isinstance(item, dict):
                continue
            full_code = str(item.get("fullCode") or item.get("stockCode") or item.get("code") or "")
            sym = normalize_symbol(full_code)
            if not sym or sym in seen:
                continue
            seen.add(sym)
            s_name = clean_forum_text(item.get("stockName") or item.get("name") or "", 32)
            out.append((sym, s_name or sym.split(".")[0]))
            if len(out) >= limit:
                break
        return out

    def _fetch_hot_notice_matches(self, code: str, stock_name: str, limit: int) -> list[KolRawPost]:
        payload = self._get_json(self.HOT_NOTICE_URL)
        rows = extract_list_from_payload(payload, ("dto", "data"))
        out: list[KolRawPost] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            full_code = str(item.get("fullCode") or item.get("stockCode") or item.get("code") or "")
            s_name = clean_forum_text(item.get("stockName") or item.get("name") or "", 32)
            matched = (code and code in full_code) or (stock_name and stock_name in s_name)
            if not matched:
                continue
            reason = clean_forum_text(item.get("reason") or "", 300)
            gn_list = item.get("gnList") or []
            concepts = "、".join(
                str(g.get("gnName") or "") for g in gn_list[:3] if isinstance(g, dict) and g.get("gnName")
            )
            author = clean_forum_text(item.get("userName") or "淘股吧人气热榜", 48)
            content = clean_forum_text(
                item.get("content") or f"{s_name or code}位列淘股吧实时人气第{item.get('ranking') or '-'}名。"
                f"{(' 题材催化：' + concepts + '。') if concepts else ''}"
                f"{(' 异动逻辑：' + reason) if reason else ''}",
                600,
            )
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "淘股吧人气热榜",
                    author_handle=str(item.get("userID") or item.get("userId") or "tgb-hot"),
                    title=clean_forum_text(
                        item.get("subject") or f"{s_name or code}淘股吧人气#{item.get('ranking') or '-'}", 120
                    ),
                    content=content,
                    source_url=f"https://www.tgb.cn/quotes/{full_code.lower()}/" if full_code else "https://www.tgb.cn/",
                    published_at=format_ts_cn(item.get("postDate")),
                    likes=max(20, int(item.get("likeNum") or item.get("popularValue") or 25)),
                    replies=int(item.get("replyNum") or 10),
                    is_essence=True,
                )
            )
            if len(out) >= limit:
                break
        return out

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = symbol_to_market_codes(symbol)
        out: list[KolRawPost] = []
        for p in self.fetch_essence_feed(limit=14):
            blob = f"{p.title} {p.content}"
            if (code and code in blob) or (stock_name and stock_name in blob):
                out.append(p)
            if len(out) >= limit:
                break
        if len(out) < limit:
            out.extend(self._fetch_hot_notice_matches(code, stock_name, limit - len(out)))
        return out[:limit]

    def fetch_author_posts(self, author_handles: list[str], *, limit: int = 12) -> list[KolRawPost]:
        return self.fetch_essence_feed(limit=limit)


class JiuyanPublicAdapter(BasePublicForumAdapter):
    """Public read-only Jiuyan Gongshe SSR home feed + search adapter."""

    source_platform = "韭研公社"
    referer = "https://www.jiuyangongshe.com/"
    HOME_URL = "https://www.jiuyangongshe.com/"
    SEARCH_URL = "https://app.jiuyangongshe.com/jystock-app/api/v1/article/search"

    def __init__(self) -> None:
        super().__init__()
        self.search_resilience = SourceResilience(
            f"{self.source_platform}:search",
            min_interval_sec=0.8,
            cooldown_seconds=1800.0,
            max_cooldown_seconds=21600.0,
            failure_threshold=1,
        )
        self._cache_lock = threading.Lock()
        self._cached_home: tuple[float, list[KolRawPost]] = (0.0, [])

    def fetch_home_feed(self, *, limit: int = 35) -> list[KolRawPost]:
        """Parse Jiuyan Gongshe SSR homepage articles with named authors & mapped stock_list."""
        with self._cache_lock:
            ts, cached = self._cached_home
            if cached and (time.time() - ts) < 300.0:
                return cached[:limit]

        html_text = self._get_text(self.HOME_URL)
        if not html_text:
            return []

        cutoff_day = (datetime.now(_CN_TZ).date() - timedelta(days=45)).isoformat()
        posts: list[KolRawPost] = []
        seen_ids: set[str] = set()

        for block in _JIUYAN_BLOCK_SPLIT_RE.split(html_text)[1:]:
            aid_m = re.match(r'article_id:"([a-zA-Z0-9]+)"', block)
            if not aid_m:
                continue
            aid = aid_m.group(1)
            if aid in seen_ids:
                continue
            seen_ids.add(aid)

            title_m = re.search(r'title:"((?:[^"\\]|\\.)*)"', block)
            nick_m = re.search(r'nickname:"((?:[^"\\]|\\.)*)"', block)
            ct_m = re.search(r'create_time:"([^"]+)"', block)
            content_m = re.search(r'content:"((?:[^"\\]|\\.)*)"', block)
            if not (title_m and nick_m and ct_m):
                continue

            title = _unescape_js_literal(title_m.group(1))[:120]
            author = _unescape_js_literal(nick_m.group(1))[:48]
            pub_ts = format_ts_cn(ct_m.group(1))
            if not title or not author or pub_ts[:10] < cutoff_day:
                continue
            if any(mark in title for mark in _JIUYAN_OFFICIAL_MARKERS):
                continue

            raw_body = _unescape_js_literal(content_m.group(1)) if content_m else ""
            if len(raw_body) < 20:
                raw_body = title

            stock_tags: list[str] = []
            stock_blk_m = re.search(r"stock_list:\[(.*?)\]", block, re.S)
            if stock_blk_m:
                for sm in re.finditer(
                    r'name:"([^"]+)"[^}]*?code:"([a-z]{2}\d{6}|\d{6})"',
                    stock_blk_m.group(1),
                ):
                    s_name = _unescape_js_literal(sm.group(1))[:20]
                    s_code = re.sub(r"^[a-z]+", "", sm.group(2))
                    if s_name and s_code:
                        stock_tags.append(f"{s_name}({s_code})")

            prefix = f"涉及标的：{'、'.join(stock_tags[:6])}。" if stock_tags else ""
            body = clean_forum_text(f"{prefix}{raw_body}", 700)

            posts.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author,
                    author_handle=author,
                    title=title,
                    content=body,
                    source_url=f"https://www.jiuyangongshe.com/a/{aid}",
                    published_at=pub_ts,
                    likes=30,
                    replies=15,
                    is_essence=True,
                )
            )
            if len(posts) >= max(limit, 35):
                break

        with self._cache_lock:
            if posts:
                self._cached_home = (time.time(), posts)
        return posts[:limit]

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = symbol_to_market_codes(symbol)
        kw = stock_name or code
        if not kw:
            return []
        payload = self._get_json(
            self.SEARCH_URL,
            params={"keyword": kw, "limit": limit},
            resilience=self.search_resilience,
        )
        rows = extract_list_from_payload(payload, ("data", "list", "articles"))
        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            title = clean_forum_text(item.get("title") or "", 120)
            body = clean_forum_text(item.get("content") or item.get("summary") or title, 700)
            if not body:
                continue
            user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
            author = clean_forum_text(item.get("author") or user_obj.get("nickname") or "公社研选", 48)
            uid = clean_forum_text(item.get("user_id") or user_obj.get("user_id") or author, 32)
            aid = clean_forum_text(item.get("article_id") or item.get("id") or "", 36)
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "公社研选",
                    author_handle=uid,
                    title=title,
                    content=body,
                    source_url=str(item.get("url") or (f"https://www.jiuyangongshe.com/a/{aid}" if aid else ""))[:500],
                    published_at=format_ts_cn(item.get("create_time") or item.get("published_at")),
                    likes=int(item.get("like_count") or item.get("likes") or 0),
                    replies=int(item.get("comment_count") or item.get("replies") or 0),
                    is_essence=bool(item.get("is_essence", int(item.get("like_count") or 0) >= 20)),
                )
            )
        return out


class XueqiuPublicAdapter(BasePublicForumAdapter):
    """Public read-only Xueqiu stock discussion adapter (degrades to [] if WAF-gated)."""

    source_platform = "雪球"
    referer = "https://xueqiu.com/"
    STATUS_URL = "https://xueqiu.com/query/v1/symbol/search/status"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        _, _, xq_sym = symbol_to_market_codes(symbol)
        if not xq_sym:
            return []
        payload = self._get_json(
            self.STATUS_URL, params={"symbol": xq_sym, "count": limit, "sort": "alpha", "page": 1}
        )
        rows = extract_list_from_payload(payload, ("list", "data", "statuses"))
        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
            author = clean_forum_text(user_obj.get("screen_name") or item.get("author") or "", 48)
            uid = clean_forum_text(user_obj.get("id") or item.get("user_id") or author, 32)
            title = clean_forum_text(item.get("title") or "", 120)
            body = clean_forum_text(item.get("text") or item.get("description") or title, 700)
            if not (author and body):
                continue
            target = str(item.get("target") or "")
            url = f"https://xueqiu.com{target}" if target.startswith("/") else str(item.get("url") or "")
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author,
                    author_handle=uid,
                    title=title or f"{stock_name or xq_sym}讨论",
                    content=body,
                    source_url=url[:500],
                    published_at=format_ts_cn(item.get("created_at")),
                    likes=int(item.get("like_count") or item.get("fav_count") or 0),
                    replies=int(item.get("reply_count") or 0),
                    is_essence=int(item.get("like_count") or 0) >= 25,
                )
            )
        return out


class EastmoneyGubaAdapter(BasePublicForumAdapter):
    """Public read-only Eastmoney Guba adapter parsing SSR `var article_list = {...}`."""

    source_platform = "东财股吧"
    referer = "https://guba.eastmoney.com/"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 8) -> list[KolRawPost]:
        code, _, _ = symbol_to_market_codes(symbol)
        if not code:
            return []
        url = f"https://guba.eastmoney.com/list,{code},f.html"
        raw_html = self._get_text(url)
        if not raw_html:
            return []

        rows: list[Any] = []
        m = _EM_ARTICLE_LIST_RE.search(raw_html)
        if m:
            try:
                rows = extract_list_from_payload(json.loads(m.group(1)), ("re", "data", "list"))
            except Exception:
                rows = []
        elif raw_html.lstrip().startswith("{"):
            try:
                rows = extract_list_from_payload(json.loads(raw_html), ("re", "data", "list"))
            except Exception:
                rows = []

        out: list[KolRawPost] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            post_user = item.get("post_user") if isinstance(item.get("post_user"), dict) else {}
            author = clean_forum_text(
                item.get("user_nickname") or post_user.get("user_nickname") or "", 48
            )
            uid = clean_forum_text(item.get("user_id") or post_user.get("user_id") or author, 32)
            title = clean_forum_text(item.get("post_title") or item.get("title") or "", 120)
            body = clean_forum_text(item.get("post_content") or item.get("post_abstract") or title, 700)
            if not body:
                continue
            likes = int(item.get("post_like_count") or item.get("like_count") or 0)
            replies = int(item.get("post_comment_count") or item.get("reply_count") or 0)
            influ = int(post_user.get("user_influ_level") or 0)
            pid = clean_forum_text(item.get("post_id") or item.get("id") or "", 32)
            post_url = str(
                item.get("url") or (f"https://guba.eastmoney.com/news,{code},{pid}.html" if pid else url)
            )[:500]
            is_high_influ = influ >= 5 and len(body) >= 28
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "股吧高赞帖",
                    author_handle=uid or author,
                    title=title,
                    content=body,
                    source_url=post_url,
                    published_at=format_ts_cn(
                        item.get("post_publish_time") or item.get("post_display_time")
                    ),
                    likes=max(likes, 12) if is_high_influ else likes,
                    replies=replies,
                    is_essence=bool(
                        item.get("post_type") in (1, 2, 20)
                        or likes >= 15
                        or replies >= 10
                        or is_high_influ
                    ),
                )
            )
            if len(out) >= limit:
                break
        return out


class ThsHotStockAdapter(BasePublicForumAdapter):
    """Public read-only 10jqka hourly hot A-share stock ranking adapter."""

    source_platform = "同花顺热股"
    referer = "https://www.10jqka.com.cn/"
    HOT_URL = (
        "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock"
        "?stock_type=a&type=hour&list_type=normal"
    )

    def fetch_hot_stocks(self, *, limit: int = 40) -> list[tuple[str, str]]:
        payload = self._get_json(self.HOT_URL)
        rows = extract_list_from_payload(payload, ("data", "stock_list"))
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for item in rows:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            sym = normalize_symbol(code)
            if not sym or sym in seen:
                continue
            seen.add(sym)
            s_name = clean_forum_text(item.get("name") or "", 32)
            out.append((sym, s_name or sym.split(".")[0]))
            if len(out) >= limit:
                break
        return out


_TAOGUBA = TaogubaForumAdapter()
_JIUYAN = JiuyanPublicAdapter()
_XUEQIU = XueqiuPublicAdapter()
_EASTMONEY = EastmoneyGubaAdapter()
_THS_HOT = ThsHotStockAdapter()

ALL_PUBLIC_KOL_ADAPTERS: tuple[BasePublicForumAdapter, ...] = (
    _TAOGUBA,
    _JIUYAN,
    _XUEQIU,
    _EASTMONEY,
)


def reset_kol_source_breakers() -> None:
    """Reset per-platform rate limits, caches & circuit breakers."""
    for adapter in (*ALL_PUBLIC_KOL_ADAPTERS, _THS_HOT):
        adapter.resilience.reset()
    _JIUYAN.search_resilience.reset()
    with _TAOGUBA._cache_lock:
        _TAOGUBA._cached_essence = (0.0, [])
        _TAOGUBA._cached_bbs = (0.0, [])
    with _JIUYAN._cache_lock:
        _JIUYAN._cached_home = (0.0, [])


def fetch_ths_hot_stocks(*, limit: int = 35) -> list[tuple[str, str]]:
    try:
        return _THS_HOT.fetch_hot_stocks(limit=limit)
    except Exception:
        return []


def fetch_tgb_hot_stocks(*, limit: int = 25) -> list[tuple[str, str]]:
    try:
        return _TAOGUBA.fetch_hot_stock_symbols(limit=limit)
    except Exception:
        return []


def fetch_public_stock_posts(
    symbol: str,
    stock_name: str,
    *,
    limit_per_source: int = 6,
) -> list[KolRawPost]:
    posts: list[KolRawPost] = []
    for adapter in ALL_PUBLIC_KOL_ADAPTERS:
        try:
            posts.extend(adapter.fetch_stock_posts(symbol, stock_name, limit=limit_per_source))
        except Exception as exc:
            logger.debug("Adapter %s failed safely: %s", adapter.source_platform, type(exc).__name__)
    return posts


def fetch_public_author_feed(
    authors: list[dict[str, Any]],
    *,
    limit_per_source: int = 35,
) -> list[KolRawPost]:
    handles = [str(a.get("display_name") or "") for a in authors if a.get("display_name")]
    posts: list[KolRawPost] = []
    seen_urls: set[str] = set()

    def _extend_unique(items: list[KolRawPost]) -> None:
        for p in items:
            key = p.source_url or f"{p.source_platform}:{p.author_name}:{p.title}"
            if key in seen_urls:
                continue
            seen_urls.add(key)
            posts.append(p)

    for fn in (
        lambda: _JIUYAN.fetch_home_feed(limit=max(limit_per_source, 35)),
        lambda: _TAOGUBA.fetch_author_posts(handles, limit=max(limit_per_source, 24)),
        lambda: _TAOGUBA.fetch_bbs_hot_feed(limit=max(limit_per_source, 35)),
    ):
        try:
            _extend_unique(fn())
        except Exception as exc:
            logger.debug("Author feed fetch failed safely: %s", type(exc).__name__)
    return posts
