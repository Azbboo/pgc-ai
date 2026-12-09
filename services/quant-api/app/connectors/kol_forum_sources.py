"""Public read-only forum & community post adapters for Notable Trader / KOL commentary.

Strictly complies with public access boundaries:
- Only reads unauthenticated public forum listings / stock bars.
- Never sends private cookies, never bypasses login walls, paywalls, or CAPTCHAs.
- Enforces 4.5s timeout, per-platform rate limit, and 180s cooldown circuit breaker.
- Gracefully degrades to an empty list on any error or challenge page.
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import certifi
import httpx

logger = logging.getLogger("pgc_ai.kol_forum_sources")
CN_TZ = ZoneInfo("Asia/Shanghai")

_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CHALLENGE_MARKERS = ("captcha", "verify", "waf", "请先登录", "安全验证", "人机验证")


@dataclass(frozen=True)
class KolRawPost:
    """Normalized post extracted from a public forum or community feed."""

    source_platform: str
    author_name: str
    author_handle: str
    title: str
    content: str
    source_url: str
    published_at: str
    likes: int = 0
    replies: int = 0
    is_essence: bool = False


def _clean_text(raw: Any, max_len: int = 800) -> str:
    txt = html.unescape(str(raw or ""))
    txt = _TAG_RE.sub(" ", txt)
    txt = _WS_RE.sub(" ", txt).strip()
    return txt[:max_len]


def _symbol_to_market_codes(symbol: str) -> tuple[str, str, str]:
    """Return (6_digit_code, sh_sz_lower_prefix, xq_prefix) from normalized symbol."""
    raw = str(symbol or "").strip().upper()
    m = re.search(r"(\d{6})", raw)
    code = m.group(1) if m else ""
    if raw.endswith(".SH") or code.startswith(("5", "6", "9")):
        return code, f"sh{code}", f"SH{code}"
    if raw.endswith(".BJ") or code.startswith(("4", "8", "92")):
        return code, f"bj{code}", f"BJ{code}"
    return code, f"sz{code}", f"SZ{code}"


def _format_ts_cn(raw_ts: Any) -> str:
    if isinstance(raw_ts, (int, float)) and raw_ts > 0:
        val = float(raw_ts) / 1000.0 if raw_ts > 1e12 else float(raw_ts)
        try:
            return datetime.fromtimestamp(val, tz=CN_TZ).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    txt = str(raw_ts or "").strip()
    if txt:
        return txt[:19]
    return datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S")


class _SourceResilience:
    """Per-platform rate limit + 180s failure cooldown circuit breaker (2 failures trip)."""

    def __init__(
        self,
        platform_name: str,
        *,
        min_interval_sec: float = 1.2,
        cooldown_seconds: float = 180.0,
        failure_threshold: int = 2,
    ) -> None:
        self.platform_name = platform_name
        self._min_interval = min_interval_sec
        self._cooldown_seconds = cooldown_seconds
        self._failure_threshold = max(1, failure_threshold)
        self._lock = threading.Lock()
        self._last_req_ts: float = 0.0
        self._consecutive_failures: int = 0
        self._cooldown_until: float = 0.0

    def is_open(self) -> bool:
        with self._lock:
            return time.time() < self._cooldown_until

    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._cooldown_until = 0.0
            self._last_req_ts = 0.0

    def record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._cooldown_until = 0.0

    def record_failure(self, *, immediate_open: bool = False) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if immediate_open or self._consecutive_failures >= self._failure_threshold:
                self._cooldown_until = time.time() + self._cooldown_seconds

    def wait_rate_slot(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait_s = self._min_interval - (now - self._last_req_ts)
            if wait_s > 0:
                time.sleep(min(wait_s, 1.5))
            self._last_req_ts = time.monotonic()


class _BasePublicForumAdapter:
    """Base HTTP client wrapper enforcing 4.5s timeout and zero auth/captcha bypass."""

    source_platform: str = ""
    referer: str = "https://www.baidu.com/"

    def __init__(self) -> None:
        self.resilience = _SourceResilience(self.source_platform or self.__class__.__name__)

    def _get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any | None:
        if self.resilience.is_open():
            return None
        self.resilience.wait_rate_slot()
        headers = {
            "User-Agent": _BROWSER_UA,
            "Accept": "application/json, text/plain, */*",
            "Referer": self.referer,
        }
        try:
            with httpx.Client(timeout=4.5, verify=certifi.where(), follow_redirects=False) as client:
                resp = client.get(url, params=params, headers=headers)
                if resp.status_code in (401, 403, 429):
                    self.resilience.record_failure(immediate_open=True)
                    return None
                if resp.status_code != 200:
                    self.resilience.record_failure()
                    return None
                raw_text = resp.text[:400].lower()
                if any(marker in raw_text for marker in _CHALLENGE_MARKERS) and not raw_text.lstrip().startswith("{"):
                    self.resilience.record_failure(immediate_open=True)
                    return None
                data = resp.json()
                self.resilience.record_success()
                return data
        except Exception as exc:
            logger.debug("%s public fetch failed safely: %s", self.source_platform, type(exc).__name__)
            self.resilience.record_failure()
            return None

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        raise NotImplementedError

    def fetch_author_posts(self, author_handles: list[str], *, limit: int = 10) -> list[KolRawPost]:
        return []


class TaogubaForumAdapter(_BasePublicForumAdapter):
    """Public read-only Taoguba essence & notice-stock feed adapter."""

    source_platform = "淘股吧"
    referer = "https://www.tgb.cn/"
    ESSENCE_URL = "https://www.tgb.cn/new/nrnt/getNoticeStock?type=H"
    PUBLIC_TOPIC_URL = "https://www.tgb.cn/api/public/topicList"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = _symbol_to_market_codes(symbol)
        payload = self._get_json(self.PUBLIC_TOPIC_URL, params={"keyword": stock_name or code, "pageSize": limit})
        rows = _extract_list_from_payload(payload, ("dto", "data", "list"))
        if not rows:
            # Graceful secondary public summary check filtered locally
            hot_payload = self._get_json(self.ESSENCE_URL)
            rows = _extract_list_from_payload(hot_payload, ("dto", "data"))
            rows = [
                r
                for r in rows
                if (code and code in str(r)) or (stock_name and stock_name in str(r))
            ]

        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            title = _clean_text(item.get("subject") or item.get("title") or item.get("reason") or "", 120)
            body = _clean_text(item.get("content") or item.get("summary") or item.get("gn") or title, 700)
            if not (title or body):
                continue
            author = _clean_text(item.get("userName") or item.get("author") or "淘股吧实盘精华", 48)
            uid = _clean_text(item.get("userID") or item.get("userId") or "", 32)
            tid = _clean_text(item.get("topicID") or item.get("id") or "", 32)
            url = str(item.get("url") or (f"https://www.tgb.cn/Article/{tid}/1" if tid else ""))[:500]
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "淘股吧实盘精华",
                    author_handle=uid or author,
                    title=title or f"{stock_name or code}社区探讨",
                    content=body,
                    source_url=url,
                    published_at=_format_ts_cn(item.get("postDate") or item.get("createdAt")),
                    likes=int(item.get("likeNum") or item.get("usefulNum") or 0),
                    replies=int(item.get("replyNum") or 0),
                    is_essence=bool(item.get("isEssence", True)),
                )
            )
        return out

    def fetch_author_posts(self, author_handles: list[str], *, limit: int = 10) -> list[KolRawPost]:
        out: list[KolRawPost] = []
        for handle in author_handles[:4]:
            payload = self._get_json(self.PUBLIC_TOPIC_URL, params={"userID": handle, "pageSize": min(5, limit)})
            for item in _extract_list_from_payload(payload, ("dto", "data", "list"))[:limit]:
                if not isinstance(item, dict):
                    continue
                title = _clean_text(item.get("subject") or item.get("title") or "", 120)
                body = _clean_text(item.get("content") or item.get("summary") or title, 700)
                if not body:
                    continue
                author = _clean_text(item.get("userName") or handle, 48)
                tid = _clean_text(item.get("topicID") or item.get("id") or "", 32)
                url = str(item.get("url") or (f"https://www.tgb.cn/Article/{tid}/1" if tid else ""))[:500]
                out.append(
                    KolRawPost(
                        source_platform=self.source_platform,
                        author_name=author,
                        author_handle=handle,
                        title=title,
                        content=body,
                        source_url=url,
                        published_at=_format_ts_cn(item.get("postDate") or item.get("createdAt")),
                        likes=int(item.get("likeNum") or item.get("usefulNum") or 0),
                        replies=int(item.get("replyNum") or 0),
                        is_essence=True,
                    )
                )
        return out[:limit]


class JiuyanPublicAdapter(_BasePublicForumAdapter):
    """Public read-only Jiuyan Gongshe (韭研公社) public research post adapter."""

    source_platform = "韭研公社"
    referer = "https://www.jiuyangongshe.com/"
    SEARCH_URL = "https://app.jiuyangongshe.com/jystock-app/api/v1/article/search"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = _symbol_to_market_codes(symbol)
        kw = stock_name or code
        if not kw:
            return []
        payload = self._get_json(self.SEARCH_URL, params={"keyword": kw, "limit": limit})
        rows = _extract_list_from_payload(payload, ("data", "list", "articles"))
        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            title = _clean_text(item.get("title") or "", 120)
            body = _clean_text(item.get("content") or item.get("summary") or title, 700)
            if not body:
                continue
            user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
            author = _clean_text(item.get("author") or user_obj.get("nickname") or "公社研选", 48)
            uid = _clean_text(item.get("user_id") or user_obj.get("user_id") or author, 32)
            aid = _clean_text(item.get("article_id") or item.get("id") or "", 36)
            url = str(item.get("url") or (f"https://www.jiuyangongshe.com/a/{aid}" if aid else ""))[:500]
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "公社研选",
                    author_handle=uid,
                    title=title,
                    content=body,
                    source_url=url,
                    published_at=_format_ts_cn(item.get("create_time") or item.get("published_at")),
                    likes=int(item.get("like_count") or item.get("likes") or 0),
                    replies=int(item.get("comment_count") or item.get("replies") or 0),
                    is_essence=bool(item.get("is_essence", int(item.get("like_count") or 0) >= 20)),
                )
            )
        return out


class XueqiuPublicAdapter(_BasePublicForumAdapter):
    """Public read-only Xueqiu (雪球) stock discussion adapter (degrades to [] if WAF-gated)."""

    source_platform = "雪球"
    referer = "https://xueqiu.com/"
    STATUS_URL = "https://xueqiu.com/query/v1/symbol/search/status"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        _, _, xq_sym = _symbol_to_market_codes(symbol)
        if not xq_sym:
            return []
        payload = self._get_json(
            self.STATUS_URL,
            params={"symbol": xq_sym, "count": limit, "sort": "alpha", "page": 1},
        )
        rows = _extract_list_from_payload(payload, ("list", "data", "statuses"))
        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
            author = _clean_text(user_obj.get("screen_name") or item.get("author") or "", 48)
            uid = _clean_text(user_obj.get("id") or item.get("user_id") or author, 32)
            title = _clean_text(item.get("title") or "", 120)
            body = _clean_text(item.get("text") or item.get("description") or title, 700)
            if not (author and body):
                continue
            target = str(item.get("target") or "")
            url = (
                f"https://xueqiu.com{target}"
                if target.startswith("/")
                else str(item.get("url") or "")
            )[:500]
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author,
                    author_handle=uid,
                    title=title or f"{stock_name or xq_sym}讨论",
                    content=body,
                    source_url=url,
                    published_at=_format_ts_cn(item.get("created_at")),
                    likes=int(item.get("like_count") or item.get("fav_count") or 0),
                    replies=int(item.get("reply_count") or 0),
                    is_essence=int(item.get("like_count") or 0) >= 25,
                )
            )
        return out


class EastmoneyGubaAdapter(_BasePublicForumAdapter):
    """Public read-only Eastmoney Guba (东财股吧) hot/essence post adapter."""

    source_platform = "东财股吧"
    referer = "https://guba.eastmoney.com/"
    GUBA_URL = "https://guba.eastmoney.com/interface/GetData.aspx"

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        code, _, _ = _symbol_to_market_codes(symbol)
        if not code:
            return []
        payload = self._get_json(
            self.GUBA_URL,
            params={"path": "newtopic/api/Topic/HomePageList", "code": code, "ps": limit, "p": 1},
        )
        rows = _extract_list_from_payload(payload, ("re", "data", "list"))
        out: list[KolRawPost] = []
        for item in rows[:limit]:
            if not isinstance(item, dict):
                continue
            author = _clean_text(item.get("user_nickname") or item.get("post_user", {}).get("user_nickname") or "", 48)
            uid = _clean_text(item.get("user_id") or author, 32)
            title = _clean_text(item.get("post_title") or item.get("title") or "", 120)
            body = _clean_text(item.get("post_content") or item.get("post_abstract") or title, 700)
            if not body:
                continue
            pid = _clean_text(item.get("post_id") or item.get("id") or "", 32)
            url = str(item.get("url") or (f"https://guba.eastmoney.com/news,{code},{pid}.html" if pid else ""))[:500]
            out.append(
                KolRawPost(
                    source_platform=self.source_platform,
                    author_name=author or "股吧高赞帖",
                    author_handle=uid or author,
                    title=title,
                    content=body,
                    source_url=url,
                    published_at=_format_ts_cn(item.get("post_publish_time") or item.get("post_display_time")),
                    likes=int(item.get("post_like_count") or item.get("like_count") or 0),
                    replies=int(item.get("post_comment_count") or item.get("reply_count") or 0),
                    is_essence=bool(item.get("post_type") in (1, 2) or int(item.get("post_like_count") or 0) >= 20),
                )
            )
        return out


def _extract_list_from_payload(payload: Any, keys: tuple[str, ...]) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in keys:
            val = payload.get(k)
            if isinstance(val, list):
                return val
            if isinstance(val, dict):
                for inner in keys:
                    nested = val.get(inner)
                    if isinstance(nested, list):
                        return nested
    return []


_TAOGUBA = TaogubaForumAdapter()
_JIUYAN = JiuyanPublicAdapter()
_XUEQIU = XueqiuPublicAdapter()
_EASTMONEY = EastmoneyGubaAdapter()

ALL_PUBLIC_KOL_ADAPTERS: tuple[_BasePublicForumAdapter, ...] = (
    _TAOGUBA,
    _JIUYAN,
    _XUEQIU,
    _EASTMONEY,
)


def reset_kol_source_breakers() -> None:
    """Reset per-platform rate limits & circuit breakers (primarily for test isolation)."""
    for adapter in ALL_PUBLIC_KOL_ADAPTERS:
        adapter.resilience.reset()


def fetch_public_stock_posts(
    symbol: str,
    stock_name: str,
    *,
    limit_per_source: int = 6,
) -> list[KolRawPost]:
    """Fetch public forum discussions for one stock across all 4 read-only adapters."""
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
    """Poll public posts for configured whitelist author handles."""
    import json

    tgb_handles: list[str] = []
    for a in authors:
        raw_h = a.get("platform_handles_json") or "{}"
        try:
            handles = json.loads(raw_h) if isinstance(raw_h, str) else dict(raw_h)
        except Exception:
            handles = {}
        tgb_uid = str(handles.get("淘股吧") or handles.get("taoguba") or "").strip()
        if tgb_uid:
            tgb_handles.append(tgb_uid)

    posts: list[KolRawPost] = []
    if tgb_handles:
        try:
            posts.extend(_TAOGUBA.fetch_author_posts(tgb_handles, limit=limit_per_source))
        except Exception as exc:
            logger.debug("Author feed fetch failed safely: %s", type(exc).__name__)
    return posts
