"""Strict validators, Shanghai date/time parsers & symbol matchers for MeoZ Live Enrichment."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException

CN_TZ = ZoneInfo("Asia/Shanghai")

# Authoritative R1 A-share prefix contract:
# SH: 60/68 (excludes 90 B-shares); SZ: 00/30; BJ: 43/83/87/88/92.
_ASHARE_PREFIXES: dict[str, tuple[str, ...]] = {
    "SH": ("60", "68"),
    "SZ": ("00", "30"),
    "BJ": ("43", "83", "87", "88", "92"),
}
_STRICT_ASHARE_RE = re.compile(r"^([0-9]{6})\.(SH|SZ|BJ)$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_ISO_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,9})?)?(Z|z|[+-](?:(?:0\d|1[0-3]):?[0-5]\d|14:?00))?$"
)
_CLOCK_RE = re.compile(r"^([0-9]{2}):([0-9]{2}):00$")
_HHMM_RE = re.compile(r"^(\d{2})(\d{2})$")

MIN_MARKET_DATE = date(1990, 1, 1)
MAX_MARKET_DATE = date(2099, 12, 31)

DISCLOSURE_DATE_FIELDS: tuple[str, ...] = (
    "announce_date",
    "ann_date",
    "f_ann_date",
    "first_ann_date",
    "m_anntime",
    "declareDate",
    "pub_date",
    "publish_date",
    "notice_date",
)


def validate_ashare_symbol(raw_symbol: str) -> str:
    """Strictly validate raw A-share symbol `NNNNNN.(SH|SZ|BJ)` with zero implicit case folding."""
    if not isinstance(raw_symbol, str):
        raise HTTPException(status_code=422, detail="股票代码格式无效，请输入标准大写 A 股代码（如 600519.SH）")
    m = _STRICT_ASHARE_RE.fullmatch(raw_symbol)
    if not m:
        raise HTTPException(status_code=422, detail="股票代码格式无效，请输入标准大写 A 股代码（如 600519.SH）")
    code6, exch = m.group(1), m.group(2)
    if not code6.startswith(_ASHARE_PREFIXES[exch]):
        raise HTTPException(status_code=422, detail="股票代码与交易所 A 股号段不匹配")
    return f"{code6}.{exch}"


def parse_query_iso_date(raw: str | None, label: str = "截止日期") -> date | None:
    """Strictly validate optional query date (`None` -> live; empty/blank/invalid/out-of-range -> 422)."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not _ISO_DATE_RE.fullmatch(raw):
        raise HTTPException(status_code=422, detail=f"{label}格式无效，请使用 YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{label}不存在") from exc
    if parsed < MIN_MARKET_DATE or parsed > MAX_MARKET_DATE:
        raise HTTPException(status_code=422, detail=f"{label}超出有效范围（1990-01-01 至 2099-12-31）")
    return parsed


def parse_strict_cn_datetime(raw: Any) -> datetime | None:
    """Strictly parse a full datetime string into `Asia/Shanghai` aware datetime.

    Rejects pure dates (no midnight fabrication), malformed suffixes, and out-of-range/overflowing timestamps.
    """
    if not isinstance(raw, str):
        return None
    txt = raw.strip()
    if not txt or not _ISO_DATETIME_RE.fullmatch(txt):
        return None
    norm = txt.replace(" ", "T", 1) if (" " in txt and "T" not in txt) else txt
    if norm.endswith(("Z", "z")):
        norm = norm[:-1] + "+00:00"
    elif len(norm) >= 5 and norm[-5] in ("+", "-") and norm[-4:].isdigit():
        norm = norm[:-2] + ":" + norm[-2:]
    try:
        dt = datetime.fromisoformat(norm)
        dt = dt.replace(tzinfo=CN_TZ) if dt.tzinfo is None else dt.astimezone(CN_TZ)
    except (ValueError, OverflowError):
        return None
    return dt if (MIN_MARKET_DATE <= dt.date() <= MAX_MARKET_DATE) else None


def parse_strict_cn_date(raw: Any) -> date | None:
    """Strictly parse a calendar date (`YYYY-MM-DD` / `YYYYMMDD`) or full timestamp converted to Shanghai date.

    Rejects trailing junk (e.g. `20261010bad`) and never truncates raw strings with `[:10]`.
    """
    if isinstance(raw, datetime):
        try:
            dt = raw.replace(tzinfo=CN_TZ) if raw.tzinfo is None else raw.astimezone(CN_TZ)
            d = dt.date()
            return d if (MIN_MARKET_DATE <= d <= MAX_MARKET_DATE) else None
        except (ValueError, OverflowError):
            return None
    if isinstance(raw, date):
        return raw if (MIN_MARKET_DATE <= raw <= MAX_MARKET_DATE) else None
    if not isinstance(raw, str):
        return None
    txt = raw.strip()
    if not txt:
        return None
    if _ISO_DATE_RE.fullmatch(txt):
        try:
            d = date.fromisoformat(txt)
        except ValueError:
            return None
        return d if (MIN_MARKET_DATE <= d <= MAX_MARKET_DATE) else None
    m_comp = _COMPACT_DATE_RE.fullmatch(txt)
    if m_comp:
        try:
            d = date(int(m_comp.group(1)), int(m_comp.group(2)), int(m_comp.group(3)))
        except ValueError:
            return None
        return d if (MIN_MARKET_DATE <= d <= MAX_MARKET_DATE) else None
    dt = parse_strict_cn_datetime(txt)
    return dt.date() if dt is not None else None


def resolve_latest_disclosure_date(row: dict[str, Any], *, require_agreement: bool = False) -> tuple[date | None, bool]:
    """Inspect ALL disclosure date fields and return `(latest_valid_date, has_invalid_field)`.

    If any populated disclosure field fails strict parsing, `has_invalid_field` is True (fail-closed).
    """
    valid_dates: list[date] = []
    has_invalid = False
    for key in DISCLOSURE_DATE_FIELDS:
        if key not in row:
            continue
        raw_val = row.get(key)
        if not require_agreement and (raw_val is None or (isinstance(raw_val, str) and not raw_val.strip())):
            continue
        parsed = parse_strict_cn_date(raw_val)
        if parsed is None:
            has_invalid = True
        else:
            valid_dates.append(parsed)
    if require_agreement and len(set(valid_dates)) > 1:
        has_invalid = True
    return (max(valid_dates) if valid_dates else None), has_invalid


def row_matches_symbol(row: dict[str, Any], expected_sym: str) -> bool:
    """Verify upstream row's explicit `symbol`/`ts_code`/`code` and `market` match `expected_sym`."""
    exp_code6, exp_exch = expected_sym.split(".")
    raw_mkt = row.get("market")
    if raw_mkt is not None and str(raw_mkt).strip():
        if str(raw_mkt).strip().upper() != exp_exch:
            return False

    accepted = {exp_code6, expected_sym, exp_exch + exp_code6}
    return all(
        str(row[key]).strip().upper() in accepted
        for key in ("symbol", "ts_code", "code")
        if row.get(key) is not None and str(row[key]).strip()
    )


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def unsigned_int(value: Any) -> int | None:
    number = finite_number(value)
    if number is None or not number.is_integer() or not 0 <= number < 2**53:
        return None
    return int(number)


def parse_cn_trade_minute(row: dict[str, Any], target: date | None = None) -> tuple[str | None, int | None]:
    """Match both source labels. Keep two distinct endpoints even if only 241 buckets arrive."""
    clock, label = row.get("time"), row.get("trademin")
    if not isinstance(label, str) or not _HHMM_RE.fullmatch(label) or not isinstance(clock, str):
        return None, None
    match = _CLOCK_RE.fullmatch(clock)
    if not match:
        # Only a wire timestamp can carry a date. Cached clocks must already be canonical.
        if target is None or not re.search(r"[T ][0-9]{2}:[0-9]{2}:00(?:[.]0+)?(?:[Zz]|[+-][0-9]{2}:?[0-9]{2})?$", clock):
            return None, None
        dt = parse_strict_cn_datetime(clock)
        if dt is None or dt.date() != target or dt.second or dt.microsecond:
            return None, None
        clock = dt.strftime("%H:%M:%S")
    if clock[:2] + clock[3:5] != label or int(label[2:]) > 59:
        return None, None
    if "0930" <= label <= "1130":
        offset = 9 * 60 + 30
    elif "1300" <= label <= "1500":
        offset = 13 * 60 - 121
    else:
        return None, None
    return clock, int(label[:2]) * 60 + int(label[2:]) - offset
