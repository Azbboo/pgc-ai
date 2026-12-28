"""Shared resilience, rate limiting, HTTP transport & text helpers for KOL forum adapters."""

from __future__ import annotations

import html
import json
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

from app.utils.market_symbols import normalize_symbol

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


def clean_forum_text(raw: Any, max_len: int = 800) -> str:
    txt = html.unescape(str(raw or ""))
    txt = _TAG_RE.sub(" ", txt)
    txt = _WS_RE.sub(" ", txt).strip()
    return txt[:max_len]


def symbol_to_market_codes(symbol: str) -> tuple[str, str, str]:
    raw = str(symbol or "").strip().upper()
    if raw[:2] in ("SH", "SZ", "BJ") or "." in raw:
        raw = normalize_symbol(symbol)
    m = re.search(r"(\d{6})", raw)
    code = m.group(1) if m else ""
    if raw.endswith(".SH") or (not raw.endswith((".BJ", ".SZ")) and code.startswith(("5", "6", "90"))):
        return code, f"sh{code}", f"SH{code}"
    if raw.endswith(".BJ") or code.startswith(("4", "8", "92")):
        return code, f"bj{code}", f"BJ{code}"
    return code, f"sz{code}", f"SZ{code}"


def format_ts_cn(raw_ts: Any) -> str:
    if isinstance(raw_ts, (int, float)) and raw_ts > 0:
        val = float(raw_ts) / 1000.0 if raw_ts > 1e12 else float(raw_ts)
        try:
            return datetime.fromtimestamp(val, tz=CN_TZ).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    txt = str(raw_ts or "").strip()
    if re.match(r"^\d{2}-\d{2}\s+\d{2}:\d{2}", txt):
        yr = datetime.now(CN_TZ).strftime("%Y")
        return f"{yr}-{txt[:11]}:00"
    if txt:
        return txt[:19]
    return datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def extract_list_from_payload(payload: Any, keys: tuple[str, ...]) -> list[Any]:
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


class SourceResilience:
    """Per-source rate limit + failure cooldown circuit breaker with single-probe recovery."""

    def __init__(
        self,
        platform_name: str,
        *,
        min_interval_sec: float = 0.8,
        cooldown_seconds: float = 180.0,
        max_cooldown_seconds: float | None = None,
        failure_threshold: int = 2,
    ) -> None:
        self.platform_name = platform_name
        self._min_interval = min_interval_sec
        self._cooldown_seconds = cooldown_seconds
        self._max_cooldown_seconds = max_cooldown_seconds
        self._failure_threshold = max(1, failure_threshold)
        self._lock = threading.Lock()
        self._last_req_ts: float = 0.0
        self._consecutive_failures: int = 0
        self._open_count: int = 0
        self._cooldown_until: float = 0.0
        self._probing: bool = False

    def is_open(self) -> bool:
        with self._lock:
            return time.time() < self._cooldown_until

    def try_enter(self) -> tuple[bool, bool]:
        """Return `(allowed, is_probe)`; allows only one concurrent probe after cooldown expires."""
        with self._lock:
            now = time.time()
            if now < self._cooldown_until:
                return False, False
            if self._cooldown_until > 0:
                if self._probing:
                    return False, False
                self._probing = True
                return True, True
            return True, False

    def cancel_probe(self) -> None:
        with self._lock:
            self._probing = False

    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._open_count = 0
            self._cooldown_until = 0.0
            self._last_req_ts = 0.0
            self._probing = False

    def record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._open_count = 0
            self._cooldown_until = 0.0
            self._probing = False

    def record_failure(self, *, immediate_open: bool = False) -> None:
        with self._lock:
            self._probing = False
            self._consecutive_failures += 1
            if immediate_open or self._consecutive_failures >= self._failure_threshold:
                self._open_count += 1
                if self._max_cooldown_seconds is not None:
                    cd = min(
                        self._max_cooldown_seconds,
                        self._cooldown_seconds * (2 ** (self._open_count - 1)),
                    )
                else:
                    cd = self._cooldown_seconds
                self._cooldown_until = time.time() + cd

    def wait_rate_slot(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait_s = self._min_interval - (now - self._last_req_ts)
            if wait_s > 0:
                time.sleep(min(wait_s, 1.0))
            self._last_req_ts = time.monotonic()


class BasePublicForumAdapter:
    """Base HTTP client wrapper enforcing 4.5s timeout and zero auth/captcha bypass."""

    source_platform: str = ""
    referer: str = "https://www.baidu.com/"

    def __init__(self) -> None:
        self.resilience = SourceResilience(self.source_platform or self.__class__.__name__)

    def _get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        accept: str = "text/html,application/json,text/plain,*/*",
        follow_redirects: bool = True,
        resilience: SourceResilience | None = None,
        defer_success: bool = False,
    ) -> str | None:
        res = resilience or self.resilience
        allowed, probing = res.try_enter()
        if not allowed:
            return None
        res.wait_rate_slot()
        headers = {"User-Agent": _BROWSER_UA, "Accept": accept, "Referer": self.referer}
        try:
            with httpx.Client(
                timeout=4.5, verify=certifi.where(), follow_redirects=follow_redirects
            ) as client:
                resp = client.get(url, params=params, headers=headers)
                if resp.status_code in (401, 403, 429):
                    res.record_failure(immediate_open=True)
                    return None
                if resp.status_code != 200:
                    res.record_failure(immediate_open=probing)
                    return None
                head_low = resp.text[:400].lower()
                if any(m in head_low for m in _CHALLENGE_MARKERS) and not head_low.lstrip().startswith("{"):
                    if "<!doctype html" in head_low and "article_list" not in resp.text[:60000]:
                        res.record_failure(immediate_open=True)
                        return None
                if not defer_success:
                    res.record_success()
                return resp.text
        except Exception as exc:
            logger.debug("%s public fetch failed safely: %s", res.platform_name, type(exc).__name__)
            res.record_failure(immediate_open=probing)
            return None

    def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        resilience: SourceResilience | None = None,
    ) -> Any | None:
        res = resilience or self.resilience
        raw = self._get_text(
            url,
            params=params,
            accept="application/json, text/plain, */*",
            follow_redirects=False,
            resilience=res,
            defer_success=True,
        )
        if not raw:
            if raw == "":
                res.record_failure(immediate_open=res._probing)
            return None
        try:
            payload = json.loads(raw)
        except Exception:
            res.record_failure(immediate_open=res._probing)
            return None
        if not isinstance(payload, (dict, list)):
            res.record_failure(immediate_open=res._probing)
            return None
        res.record_success()
        return payload

    def fetch_stock_posts(self, symbol: str, stock_name: str, *, limit: int = 6) -> list[KolRawPost]:
        raise NotImplementedError

    def fetch_author_posts(self, author_handles: list[str], *, limit: int = 10) -> list[KolRawPost]:
        return []
