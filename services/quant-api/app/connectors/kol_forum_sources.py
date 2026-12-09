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
from typing import Any

from app.connectors.kol_forum_base import (
    BasePublicForumAdapter,
    KolRawPost,
    clean_forum_text,
    extract_list_from_payload,
    format_ts_cn,
    symbol_to_market_codes,
)

logger = logging.getLogger("pgc_ai.kol_forum_sources")

_EM_ARTICLE_LIST_RE = re.compile(r"var\s+article_list\s*=\s*(\{.*?\});", re.S)
_TGB_LIST_BLOCK_RE = re.compile(
    r'<div class="Nbbs-tiezi-lists">(.*?)<div class="clear"></div>', re.S
)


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
    """Public read-only Taoguba essence (/jinghua/) + notice-stock ranking adapter."""

    source_platform = "淘股吧"
    referer = "https://www.tgb.cn/"
    ESSENCE_PAGE_URL = "https://www.tgb.cn/jinghua/"
    HOT_NOTICE_URL = "https://www.tgb.cn/new/nrnt/getNoticeStock?type=H"

    def __init__(self) -> None:
        super().__init__()
        self._cache_lock = threading.Lock()
        self._cached_essence: tuple[float, list[KolRawPost]] = (0.0, [])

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
        detail_fetches = 0

        for page_idx, page_url in enumerate(page_urls):
            if page_idx > 0 and len(posts) >= target_cap:
                break
            html_text = self._get_text(page_url)
            if not html_text:
                if page_idx == 0:
                    return []
                break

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
                seen_urls.add(full_url)

                talk_m = re.search(r"middle-list-talk[^>]*>(\d+)\s*/\s*(\d+)", block)
                replies = int(talk_m.group(1)) if talk_m else 0
                views = int(talk_m.group(2)) if talk_m else 0

                time_m = re.search(r"middle-list-reply[^>]*>([^<]+)<", block)
                pub_ts = format_ts_cn(time_m.group(1).strip() if time_m else "")

                user_m = re.search(r'middle-list-user.*?href="/blog/(\d+)"[^>]*>(.*?)</a>', block, re.S)
                uid = user_m.group(1).strip() if user_m else ""
                author = clean_forum_text(user_m.group(2) if user_m else "", 48) or "淘股吧精华作者"

                content = title
                if detail_fetches < 14 and "/a/" in href:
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
                if len(posts) >= target_cap:
                    break

        with self._cache_lock:
            if posts:
                self._cached_essence = (time.time(), posts)
        return posts[:limit]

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
    """Public read-only Jiuyan Gongshe adapter (degrades to [] if 403/auth-gated)."""

    source_platform = "韭研公社"
    referer = "https://www.jiuyangongshe.com/"
    SEARCH_URL = "https://app.jiuyangongshe.com/jystock-app/api/v1/article/search"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = symbol_to_market_codes(symbol)
        kw = stock_name or code
        if not kw:
            return []
        payload = self._get_json(self.SEARCH_URL, params={"keyword": kw, "limit": limit})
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
                    likes=likes,
                    replies=replies,
                    is_essence=bool(
                        item.get("post_type") in (1, 2, 20)
                        or likes >= 15
                        or replies >= 10
                        or influ >= 5
                    ),
                )
            )
            if len(out) >= limit:
                break
        return out


_TAOGUBA = TaogubaForumAdapter()
_JIUYAN = JiuyanPublicAdapter()
_XUEQIU = XueqiuPublicAdapter()
_EASTMONEY = EastmoneyGubaAdapter()

ALL_PUBLIC_KOL_ADAPTERS: tuple[BasePublicForumAdapter, ...] = (
    _TAOGUBA,
    _JIUYAN,
    _XUEQIU,
    _EASTMONEY,
)


def reset_kol_source_breakers() -> None:
    """Reset per-platform rate limits, caches & circuit breakers."""
    for adapter in ALL_PUBLIC_KOL_ADAPTERS:
        adapter.resilience.reset()
    with _TAOGUBA._cache_lock:
        _TAOGUBA._cached_essence = (0.0, [])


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
    limit_per_source: int = 12,
) -> list[KolRawPost]:
    handles = [str(a.get("display_name") or "") for a in authors if a.get("display_name")]
    posts: list[KolRawPost] = []
    try:
        posts.extend(_TAOGUBA.fetch_author_posts(handles, limit=limit_per_source))
    except Exception as exc:
        logger.debug("Author feed fetch failed safely: %s", type(exc).__name__)
    return posts
