"""Versioned, Shanghai-day-scoped, positive-only Redis cache & strict payload validator for Live Enrichment."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from app.domains.market.live_enrichment_validators import (
    CN_TZ,
    finite_number,
    parse_cn_trade_minute,
    parse_strict_cn_date,
    unsigned_int,
)
from app.infra.redis_client import RedisRuntime

logger = logging.getLogger("pgc_ai.live_enrichment_cache")

CACHE_VER = "v4"
QA_CACHE_LIMIT = 50
EX_CACHE_LIMIT = 30
THEME_HOT_CACHE_LIMIT = 50


def ttl_until_cn_midnight(max_ttl_seconds: float, now_cn: datetime) -> float:
    """Clamp live cache TTL so entries never bleed past Shanghai midnight into the next trading day."""
    next_midnight = datetime(now_cn.year, now_cn.month, now_cn.day, 0, 0, 0, tzinfo=CN_TZ) + timedelta(days=1)
    remaining = (next_midnight - now_cn).total_seconds()
    return max(1.0, min(float(max_ttl_seconds), remaining))


def safe_cache_get(rt: RedisRuntime, key: str) -> Any | None:
    try:
        return rt.get_json(key)
    except Exception as exc:
        logger.debug("Redis get failed for %s (%s); degrading cleanly.", key, type(exc).__name__)
        return None


def safe_cache_set(rt: RedisRuntime, key: str, payload: Any, ttl_seconds: float) -> bool:
    try:
        return bool(rt.set_json(key, payload, ttl_seconds=max(1.0, float(ttl_seconds))))
    except Exception as exc:
        logger.debug("Redis set failed for %s (%s); continuing uncached.", key, type(exc).__name__)
        return False


def _is_opt_str(v: Any) -> bool:
    return v is None or isinstance(v, str)


def _is_opt_num(v: Any) -> bool:
    return v is None or (type(v) in (int, float) and finite_number(v) is not None)


def _is_pos_int(v: Any) -> bool:
    return type(v) is int and 1 <= v < 2**53


def validate_cached_qa(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None
    items = payload.get("raw_items")
    if not isinstance(items, list) or not items:
        return None
    for it in items:
        if not isinstance(it, dict):
            return None
        if not isinstance(it.get("qa_id"), str) or not it["qa_id"]:
            return None
        if not isinstance(it.get("question"), str) or not isinstance(it.get("answer"), str):
            return None
        if not (_is_opt_str(it.get("question_time")) and _is_opt_str(it.get("answer_time")) and _is_opt_str(it.get("event_date"))):
            return None
        rev = it.get("revision_no")
        if rev is not None and (type(rev) is not int or unsigned_int(rev) is None):
            return None
        if not isinstance(it.get("version_ambiguous", False), bool):
            return None
    return payload


def validate_cached_holders(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None
    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows:
        return None
    for row in rows:
        if not isinstance(row, dict):
            return None
        if not _is_pos_int(row.get("rank")) or row["rank"] > 10:
            return None
        if not isinstance(row.get("holder_name"), str) or not row["holder_name"].strip():
            return None
        if not (
            _is_opt_str(row.get("report_date"))
            and _is_opt_str(row.get("announce_date"))
            and _is_opt_str(row.get("holder_type"))
            and _is_opt_str(row.get("nature"))
            and _is_opt_str(row.get("change_label"))
        ):
            return None
        if not (_is_opt_num(row.get("hold_shares")) and _is_opt_num(row.get("hold_ratio_pct")) and _is_opt_num(row.get("change_shares"))):
            return None
        if (row.get("hold_shares") or 0) < 0 or not 0 <= (row.get("hold_ratio_pct") or 0) <= 100:
            return None
        if not isinstance(row.get("disclosure_invalid", False), bool):
            return None
    return payload


def validate_cached_ex_rights(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None
    items = payload.get("raw_items")
    if not isinstance(items, list) or not items:
        return None
    for it in items:
        if not isinstance(it, dict):
            return None
        if not isinstance(it.get("ex_date"), str) or parse_strict_cn_date(it["ex_date"]) is None:
            return None
        if not isinstance(it.get("plan_summary"), str) or not it["plan_summary"]:
            return None
        if not _is_opt_str(it.get("ann_date")) or not isinstance(it.get("ann_date_invalid", False), bool):
            return None
        for k in ("cash_div_per_10", "bonus_per_10", "transfer_per_10", "rights_per_10", "rights_price", "dr"):
            if not _is_opt_num(it.get(k)):
                return None
    return payload


def validate_cached_theme_hot(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return None
    if not _is_opt_str(payload.get("updated_at")):
        return None
    if payload.get("is_stale") is not None and not isinstance(payload.get("is_stale"), bool):
        return None
    for it in items:
        if not isinstance(it, dict):
            return None
        if not _is_pos_int(it.get("rank")):
            return None
        if not isinstance(it.get("theme_symbol"), str) or not it["theme_symbol"].strip():
            return None
        if not isinstance(it.get("theme_name"), str) or not it["theme_name"].strip():
            return None
        if not (_is_opt_str(it.get("board_date")) and _is_opt_str(it.get("updated_at"))):
            return None
        if not (_is_opt_str(it.get("lead_stock_symbol")) and _is_opt_str(it.get("lead_stock_name"))):
            return None
        if not (_is_opt_num(it.get("heat_score")) and _is_opt_num(it.get("pct_chg")) and _is_opt_num(it.get("lead_stock_pct"))):
            return None
    return payload


_COUNTS = ("up_count", "down_count", "zt_count", "dt_count")
_POINT_FIELDS = {"time", "trademin", "tradedate", "score", *_COUNTS}


def validate_cached_emotion_minute(payload: Any, day: str | None = None) -> list[dict[str, Any]] | None:
    """Only canonical points generated by this connector may be served from v4."""
    if not isinstance(payload, list) or not payload:
        return None
    prev_slot = -1
    for pt in payload:
        if not isinstance(pt, dict) or pt.keys() != _POINT_FIELDS:
            return None
        if parse_strict_cn_date(pt["tradedate"]) is None or (day is not None and pt["tradedate"] != day):
            return None
        _, slot = parse_cn_trade_minute(pt)
        if slot is None or slot <= prev_slot:
            return None
        prev_slot = slot
        score = pt["score"]
        if not _is_opt_num(score) or (score is not None and not 0 <= score <= 100):
            return None
        if any(pt[k] is not None and (type(pt[k]) is not int or unsigned_int(pt[k]) is None) for k in _COUNTS):
            return None
        if score is None and all(pt[k] is None for k in _COUNTS):
            return None
    return payload
