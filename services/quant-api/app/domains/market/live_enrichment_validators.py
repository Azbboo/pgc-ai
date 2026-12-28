"""Strict validators, Shanghai date/time parsers & symbol matchers for MeoZ Live Enrichment."""

from __future__ import annotations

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
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,9})?)?(Z|z|[+-]\d{2}:?\d{2})?$"
)
_CLOCK_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")
_HHMM_RE = re.compile(r"^(\d{2})(\d{2})$")
_ROW_SYM_DOT_RE = re.compile(r"^([0-9]{6})\.(SH|SZ|BJ)$", re.IGNORECASE)
_ROW_SYM_PREF_RE = re.compile(r"^(SH|SZ|BJ)([0-9]{6})$", re.IGNORECASE)
_ROW_CODE6_RE = re.compile(r"^([0-9]{6})$")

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


def resolve_latest_disclosure_date(row: dict[str, Any]) -> tuple[date | None, bool]:
    """Inspect ALL disclosure date fields and return `(latest_valid_date, has_invalid_field)`.

    If any populated disclosure field fails strict parsing, `has_invalid_field` is True (fail-closed).
    """
    valid_dates: list[date] = []
    has_invalid = False
    for key in DISCLOSURE_DATE_FIELDS:
        if key not in row:
            continue
        raw_val = row.get(key)
        if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
            continue
        parsed = parse_strict_cn_date(raw_val)
        if parsed is None:
            has_invalid = True
        else:
            valid_dates.append(parsed)
    return (max(valid_dates) if valid_dates else None), has_invalid


def row_matches_symbol(row: dict[str, Any], expected_sym: str) -> bool:
    """Verify upstream row's explicit `symbol`/`ts_code`/`code` and `market` match `expected_sym`."""
    exp_code6, exp_exch = expected_sym.split(".")
    raw_mkt = row.get("market")
    if raw_mkt is not None and str(raw_mkt).strip():
        if str(raw_mkt).strip().upper() != exp_exch:
            return False

    raw_sym = None
    for k in ("symbol", "ts_code", "code"):
        v = row.get(k)
        if v is not None and str(v).strip():
            raw_sym = str(v).strip()
            break
    if raw_sym is None:
        return True

    m_dot = _ROW_SYM_DOT_RE.fullmatch(raw_sym)
    if m_dot:
        return f"{m_dot.group(1)}.{m_dot.group(2).upper()}" == expected_sym
    m_pref = _ROW_SYM_PREF_RE.fullmatch(raw_sym)
    if m_pref:
        return f"{m_pref.group(2)}.{m_pref.group(1).upper()}" == expected_sym
    m_code = _ROW_CODE6_RE.fullmatch(raw_sym)
    if m_code:
        return m_code.group(1) == exp_code6
    return False


def parse_cn_trade_minute(row: dict[str, Any]) -> tuple[str | None, int | None]:
    """Validate an A-share trading minute (`09:30–11:30` or `13:00–15:00`) and return `(HH:MM:SS, slot 0..240)`."""
    raw_time = row.get("time") or row.get("trade_time") or row.get("minute")
    hh = mm = ss = None
    if isinstance(raw_time, str) and raw_time.strip():
        txt = raw_time.strip()
        if " " in txt or "T" in txt:
            dt = parse_strict_cn_datetime(txt)
            if dt is None:
                return None, None
            hh, mm, ss = dt.hour, dt.minute, dt.second
        else:
            m_clk = _CLOCK_RE.fullmatch(txt)
            if not m_clk:
                return None, None
            hh, mm, ss = int(m_clk.group(1)), int(m_clk.group(2)), int(m_clk.group(3) or "0")
    else:
        raw_tm = row.get("trademin")
        if not isinstance(raw_tm, str) or not _HHMM_RE.fullmatch(raw_tm.strip()):
            return None, None
        m_tm = _HHMM_RE.fullmatch(raw_tm.strip())
        assert m_tm is not None
        hh, mm, ss = int(m_tm.group(1)), int(m_tm.group(2)), 0

    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None, None
    total_min = hh * 60 + mm
    morning_start, morning_end = 9 * 60 + 30, 11 * 60 + 30
    afternoon_start, afternoon_end = 13 * 60, 15 * 60
    if morning_start <= total_min <= morning_end:
        if total_min == morning_end and ss > 0:
            return None, None
        slot = total_min - morning_start
    elif afternoon_start <= total_min <= afternoon_end:
        if total_min == afternoon_end and ss > 0:
            return None, None
        slot = 120 + (total_min - afternoon_start)
    else:
        return None, None
    return f"{hh:02d}:{mm:02d}:{ss:02d}", slot
