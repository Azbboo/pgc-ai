"""Standardized RawIntelRecord, deduplication fingerprint, circuit breaker & materiality gate."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.cross_market.subtheme_catalog import match_codes

_CB_LOCK = threading.Lock()
_CB_UNTIL: dict[str, float] = {}

_HIGH_IMPACT_KEYWORDS: tuple[str, ...] = (
    "重大合同",
    "中标",
    "业绩预增",
    "业绩大增",
    "净利润同比",
    "算力",
    "液冷",
    "英伟达",
    "NVIDIA",
    "NVDA",
    "光模块",
    "人形机器人",
    "固态电池",
    "商业航天",
    "低空经济",
    "半导体",
    "光刻机",
    "国产替代",
    "华为",
    "特斯拉",
    "Tesla",
    "OpenAI",
    "AI芯片",
    "涨价",
    "缺货",
    "停产",
    "国务院",
    "发改委",
    "工信部",
    "证监会",
    "央行",
    "降准",
    "降息",
    "美联储",
    "重组",
    "并购",
    "回购",
    "增持",
    # ADR-007: Domestic demand, consumer policy & dividend/defensive catalysts
    "促消费",
    "扩内需",
    "以旧换新",
    "消费券",
    "消费补贴",
    "育儿补贴",
    "首发经济",
    "银发经济",
    "社零",
    "大消费",
    "免税",
    "百货",
    "零售",
    "商超",
    "餐饮",
    "文旅",
    "白酒",
    "食品饮料",
    "高股息",
    "红利",
    "商务部",
    "财政部",
)

_RISK_NEGATIVE_KEYWORDS: tuple[str, ...] = (
    "减持",
    "立案调查",
    "警示函",
    "业绩预亏",
    "亏损",
    "停牌核查",
    "严重异动",
    "退市风险",
    "终止重组",
    "质押违约",
    "监管问询",
    "利空",
    "profit warning",
    "cuts guidance",
    "fraud investigation",
    "files for bankruptcy",
)

_NOISE_PATTERNS = re.compile(r"^(?:早安|午间公告汇总|例行提示|交易所休市安排)")


def publication_utc(value: Any, *, domestic: bool = False) -> datetime | None:
    """Only accept a reported instant. Domestic exchange clocks use Shanghai local time."""
    raw = str(value or "").strip()
    try:
        if raw.isdigit() and len(raw) in (10, 13):
            instant = datetime.fromtimestamp(int(raw) / (1000 if len(raw) == 13 else 1), UTC)
        else:
            if ":" not in raw:
                return None
            instant = datetime.fromisoformat(raw)
            if not instant.tzinfo:
                if not domestic:
                    return None
                instant = instant.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        return instant.astimezone(UTC).replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        return None


@dataclass
class RawIntelRecord:
    item_id: str
    trade_date: str
    source_tier: str  # INTERNAL | PUBLIC_FEED | WEB_SEARCH
    source_name: str
    category: str  # FLASH | ANNOUNCEMENT | OVERSEAS | LHB | CLIP
    title: str
    summary: str = ""
    url: str = ""
    content_hash: str = ""
    published_at: datetime = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None))
    market: str = "CN_A"
    symbols: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    atlas_tracks: list[str] = field(default_factory=list)
    importance_score: int = 0
    materiality_passed: bool = False
    # A feed's reported publication instant. Default/fetch times never qualify.
    release_utc: datetime | None = None
    subtheme_codes: list[str] = field(default_factory=list)
    observed_utc: datetime | None = None

    def __post_init__(self) -> None:
        self.title = re.sub(r"\s+", " ", str(self.title or "")).strip()[:250]
        self.summary = re.sub(r"\s+", " ", str(self.summary or "")).strip()[:1450]
        if not self.content_hash:
            self.content_hash = compute_content_hash(self.title, self.source_name, self.url)
        if not self.item_id:
            self.item_id = make_item_id(self.content_hash)


def compute_content_hash(title: str, source_name: str = "", url: str = "") -> str:
    """Compute stable deduplication fingerprint from normalized title + optional canonical url."""
    norm_title = re.sub(r"[\s\W_]+", "", str(title or "").lower())
    base = f"{norm_title[:96]}|{str(url or '').strip().lower()[:180]}" if not norm_title else norm_title[:120]
    if not base:
        base = f"{source_name}|{time.time_ns()}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def make_item_id(content_hash: str) -> str:
    return f"raw_{content_hash[:24]}"


def is_source_in_cooldown(source_name: str) -> bool:
    now = time.monotonic()
    with _CB_LOCK:
        until = _CB_UNTIL.get(source_name, 0.0)
        return until > now


def mark_source_failure(source_name: str, cooldown_seconds: float = 180.0) -> None:
    with _CB_LOCK:
        _CB_UNTIL[source_name] = time.monotonic() + max(10.0, cooldown_seconds)


def reset_source_cooldowns() -> None:
    with _CB_LOCK:
        _CB_UNTIL.clear()


def evaluate_materiality(
    title: str,
    summary: str = "",
    *,
    category: str = "FLASH",
    source_tier: str = "PUBLIC_FEED",
    symbols: list[str] | None = None,
    atlas_tracks: list[str] | None = None,
) -> tuple[int, bool, str]:
    """Deterministic Materiality Gate (0..100) preventing intraday noise wires from burning LLM tokens.

    Returns (importance_score, materiality_passed, direction_hint).
    """
    text = f"{title} {summary}".strip()
    if not text or _NOISE_PATTERNS.search(title.strip()):
        return 10, False, "MIXED"

    score = 22
    pos_hits = sum(1 for kw in _HIGH_IMPACT_KEYWORDS if kw.lower() in text.lower())
    neg_hits = sum(1 for kw in _RISK_NEGATIVE_KEYWORDS if kw.lower() in text.lower())

    specific = bool(match_codes(text))
    score += min(36, pos_hits * 12)
    if specific:
        score += 34
    score += min(28, neg_hits * 14)

    if category == "ANNOUNCEMENT":
        score += 18
    elif category == "OVERSEAS":
        score += 14
    elif category == "LHB":
        score += 16

    if source_tier == "WEB_SEARCH":
        score += 10

    if symbols:
        score += min(14, len(symbols) * 6)
    if atlas_tracks:
        score += min(14, len(atlas_tracks) * 7)

    score = max(0, min(100, int(score)))
    if neg_hits > 0 and (specific or neg_hits >= pos_hits):
        direction = "BEAR"
    elif pos_hits > 0 or specific:
        direction = "BULL"
    else:
        direction = "MIXED"

    # High-signal threshold >= 55 passes gate to trigger fast_model/LLM evaluation intraday
    passed = score >= 55
    return score, passed, direction


def serialize_raw_record_row(rec: RawIntelRecord) -> dict[str, Any]:
    return {
        "item_id": rec.item_id,
        "market": rec.market,
        "trade_date": rec.trade_date,
        "source_tier": rec.source_tier,
        "source_name": rec.source_name,
        "category": rec.category,
        "title": rec.title,
        "summary": rec.summary,
        "url": rec.url,
        "content_hash": rec.content_hash,
        "published_at": rec.published_at.isoformat(sep=" ", timespec="seconds"),
        "symbols": rec.symbols,
        "themes": rec.themes,
        "subtheme_codes": rec.subtheme_codes,
        "atlas_tracks": rec.atlas_tracks,
        "importance_score": rec.importance_score,
        "materiality_passed": rec.materiality_passed,
    }
