"""Read-only MeoZ Flagship Live Enrichment Connector (no edits to `meoz_flagship.py` or `meoz_adapter.py`).

Wraps 4 unused flagship interfaces plus schema-compliant `emoindic_minute`:
- `interactive_qa` (history): 董秘互动易问答实锤
- `finance_top10_float_holder` (history): 十大流通股东
- `stock_ex_rights` (history): 除权除息与分红送转方案
- `theme_hot_kp` (live): 盘中实时热门题材榜
"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import (
    MeoZError,
    MeoZForbiddenError,
    MeoZUnauthorizedError,
    get_meoz_adapter,
)
from app.domains.market import sessions
from app.domains.market.live_enrichment_cache import (
    CACHE_VER,
    EX_CACHE_LIMIT,
    QA_CACHE_LIMIT,
    THEME_HOT_CACHE_LIMIT,
    safe_cache_get,
    safe_cache_set,
    ttl_until_cn_midnight,
    validate_cached_emotion_minute,
)
from app.domains.market.live_enrichment_validators import (
    CN_TZ,
    parse_cn_trade_minute,
    parse_strict_cn_date,
    parse_strict_cn_datetime,
    resolve_latest_disclosure_date,
    row_matches_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.utils.math_safe import safe_div, safe_float

logger = logging.getLogger("pgc_ai.meoz_live_enrichment")

_EMO_MINUTE_FIELDS = "tradedate,trademin,time,updated_at,s2,s6,u5,d3,u12,am"
_QA_FIELDS = "symbol,event_date,qa_id,question_time,question,answer_time,answer,revision_no,version_ambiguous"
_EX_RIGHTS_FIELDS = (
    "symbol,market,ex_date,cash_div_tax,bonus_ratio,transfer_ratio,"
    "rights_ratio,rights_price,is_share_reform,dr"
)
_THEME_HOT_FIELDS = "date,rank,theme_symbol,theme_name,updated_at"


def _compact_td(td: str | None) -> str:
    return str(td or "").replace("-", "").strip()[:8]


def _clean_str(val: Any, max_len: int = 2000) -> str:
    txt = str(val if val is not None else "").strip()
    return txt[:max_len] if len(txt) > max_len else txt


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or (isinstance(val, str) and not val.strip()):
        return None
    num = safe_float(val, float("nan"))
    return num if math.isfinite(num) else None


def _first_float(row: dict[str, Any], *keys: str) -> float | None:
    for k in keys:
        if row.get(k) is not None:
            v = _finite_float(row.get(k))
            if v is not None:
                return v
    return None


def _is_cn_intraday(now: datetime | None = None) -> bool:
    cur = now or sessions.now_cn()
    if cur.weekday() >= 5:
        return False
    hhmm = cur.hour * 60 + cur.minute
    return (9 * 60 + 15) <= hhmm <= (15 * 60 + 10)


def _safe_query(
    apiname: str,
    *,
    params: dict[str, Any],
    fields: str | None = None,
    force_history: bool = False,
    settings: Settings | None = None,
    task_id: str | None = None,
) -> tuple[list[dict[str, Any]], bool, str | None, dict[str, Any]]:
    """Read-only MeoZ query capturing envelope metadata (`data_is_null`, `is_stale`, `updated_at`)."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return [], False, "数据源凭据未配置", {}
    adapter = get_meoz_adapter(cfg)
    meta: dict[str, Any] = {}
    orig_parse = getattr(adapter, "_parse_rows", None)
    if callable(orig_parse):

        def _capturing_parse(resp: Any, api: str, key: str) -> list[dict[str, Any]]:
            try:
                body = resp.json()
                if isinstance(body, dict):
                    meta["data_is_null"] = ("data" in body and body.get("data") is None)
                    data_obj = body.get("data")
                    if isinstance(data_obj, dict):
                        if isinstance(data_obj.get("is_stale"), bool):
                            meta["is_stale"] = data_obj["is_stale"]
                        if data_obj.get("updated_at") is not None:
                            meta["updated_at"] = str(data_obj["updated_at"]).strip()
            except Exception:
                pass
            return orig_parse(resp, api, key)

        try:
            adapter._parse_rows = _capturing_parse  # type: ignore[method-assign]
        except Exception:
            orig_parse = None

    try:
        rows = adapter.query(
            apiname,
            fields=fields,
            params=params,
            task_id=task_id or f"live-enrich-{apiname}",
            force_history=force_history,
        )
        if meta.get("data_is_null"):
            return [], False, "上游返回空数据包", meta
        if not isinstance(rows, list):
            return [], False, "上游数据结构异常", meta
        return rows, True, None, meta
    except MeoZForbiddenError:
        logger.info("MeoZ live enrichment %s returned 403; degrading cleanly.", apiname)
        return [], False, "当前数据套餐暂未开通该项能力", meta
    except MeoZUnauthorizedError:
        logger.warning("MeoZ live enrichment %s unauthorized (401); degrading cleanly.", apiname)
        return [], False, "数据源凭据暂不可用", meta
    except (MeoZError, Exception) as exc:
        logger.debug("MeoZ live enrichment %s failed: %s", apiname, type(exc).__name__)
        return [], False, "上游数据源暂不可用", meta
    finally:
        if orig_parse is not None:
            try:
                adapter._parse_rows = orig_parse  # type: ignore[method-assign]
            except Exception:
                pass
        try:
            adapter.close()
        except Exception:
            pass


def _fmt_ratio_4(v: float) -> str:
    return f"{round(v, 4):.4f}".rstrip("0").rstrip(".")


def format_ex_rights_summary(
    cash_10: float,
    bonus_10: float,
    transfer_10: float,
    rights_10: float,
    rights_price: float | None,
    raw_plan: str = "",
) -> str:
    """Format dividend/split plan with the exact same 4-decimal precision as normalized per-10 fields."""
    if raw_plan:
        return raw_plan
    parts: list[str] = []
    if cash_10 > 0:
        parts.append(f"派{_fmt_ratio_4(cash_10)}元")
    if bonus_10 > 0:
        parts.append(f"送{_fmt_ratio_4(bonus_10)}股")
    if transfer_10 > 0:
        parts.append(f"转{_fmt_ratio_4(transfer_10)}股")
    if rights_10 > 0:
        rp = f"(配股价{_fmt_ratio_4(rights_price)}元)" if (rights_price is not None and rights_price > 0) else ""
        parts.append(f"配{_fmt_ratio_4(rights_10)}股{rp}")
    return ("每10股" + " ".join(parts)) if parts else "除权除息"


def _qa_sort_key(item: dict[str, Any]) -> tuple[int, datetime]:
    dt = parse_strict_cn_datetime(item.get("answer_time")) or parse_strict_cn_datetime(item.get("question_time"))
    if dt is not None:
        return (1, dt)
    ev = parse_strict_cn_date(item.get("event_date"))
    if ev is not None:
        return (0, datetime(ev.year, ev.month, ev.day, 0, 0, 0, tzinfo=CN_TZ))
    return (0, datetime(1990, 1, 1, 0, 0, 0, tzinfo=CN_TZ))


def fetch_interactive_qa(
    symbol: str,
    limit: int = 15,
    *,
    enddate: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch interactive Q&A (董秘互动易) rows from MeoZ `interactive_qa` with full-window normalization."""
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    fetch_cap = min(200, max(int(limit), QA_CACHE_LIMIT))
    params: dict[str, Any] = {"symbols": sym, "limit": fetch_cap, "version": "latest"}
    if enddate:
        params["enddate"] = _compact_td(enddate)

    rows, ok, msg, _meta = _safe_query(
        "interactive_qa", fields=_QA_FIELDS, params=params, force_history=True, settings=settings, task_id=f"qa-{code6}"
    )
    if not ok:
        return {"status": "unavailable", "items": [], "raw_items": [], "note": msg}

    matched_rows = [r for r in rows if isinstance(r, dict) and row_matches_symbol(r, sym)]
    if rows and not matched_rows:
        return {"status": "unavailable", "items": [], "raw_items": [], "note": "上游返回问答标的不匹配"}

    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(matched_rows):
        question = _clean_str(row.get("question") or row.get("q") or row.get("content"), 1200)
        answer = _clean_str(row.get("answer") or row.get("reply") or row.get("a"), 2000)
        if not question and not answer:
            continue
        q_time = _clean_str(row.get("question_time") or row.get("ask_time"), 40) or None
        a_time = _clean_str(row.get("answer_time") or row.get("reply_time") or row.get("pub_time"), 40) or None
        ev_raw = row.get("event_date") if row.get("event_date") is not None else row.get("tradedate")
        ev_d = parse_strict_cn_date(ev_raw)
        ev_invalid = bool(ev_raw is not None and str(ev_raw).strip() and ev_d is None)
        rev_raw = _finite_float(row.get("revision_no"))
        rev_no = int(rev_raw) if (rev_raw is not None and rev_raw >= 0) else None
        pub_at = a_time if a_time else (q_time if (not answer and q_time) else None)
        normalized.append(
            {
                "qa_id": _clean_str(row.get("qa_id") or row.get("id") or f"{code6}-{idx}", 64),
                "question": question,
                "answer": answer,
                "question_time": q_time,
                "answer_time": a_time,
                "event_date": ev_d.isoformat() if ev_d else None,
                "event_date_invalid": ev_invalid,
                "published_at": pub_at,
                "revision_no": rev_no,
                "version_ambiguous": bool(row.get("version_ambiguous")),
            }
        )
    normalized.sort(key=_qa_sort_key, reverse=True)
    return {"status": "ok", "items": normalized[: max(1, int(limit))], "raw_items": normalized, "note": None}


def fetch_top10_float_holders(
    symbol: str,
    *,
    as_of: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch top-10 tradable shareholders (十大流通股东) from MeoZ `finance_top10_float_holder`."""
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    params: dict[str, Any] = {"symbols": code6, "limit": 100, "version": "latest"}
    if as_of:
        iso_d = parse_strict_cn_date(as_of)
        if iso_d:
            params["as_of"] = f"{iso_d.isoformat()}T23:59:59+08:00"

    rows, ok, msg, _meta = _safe_query(
        "finance_top10_float_holder", params=params, force_history=True, settings=settings, task_id=f"top10-{code6}"
    )
    if not ok:
        return {"status": "unavailable", "rows": [], "note": msg}

    matched_rows = [r for r in rows if isinstance(r, dict) and row_matches_symbol(r, sym)]
    if rows and not matched_rows:
        return {"status": "unavailable", "rows": [], "note": "上游返回股东标的不匹配"}

    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(matched_rows):
        holder_name = _clean_str(row.get("name") or row.get("holder_name"), 160)
        if not holder_name:
            continue
        rep_d = (
            parse_strict_cn_date(row.get("report_date"))
            or parse_strict_cn_date(row.get("endDate"))
            or parse_strict_cn_date(row.get("end_date"))
        )
        ann_d, disc_invalid = resolve_latest_disclosure_date(row)
        rank_raw = _finite_float(row.get("rank"))
        qty = _first_float(row, "quantity", "hold_amount")
        ratio = _first_float(row, "ratio", "hold_ratio")
        chg = _first_float(row, "change_shares", "hold_change")
        normalized.append(
            {
                "report_date": rep_d.isoformat() if rep_d else None,
                "announce_date": ann_d.isoformat() if ann_d else None,
                "disclosure_invalid": disc_invalid,
                "rank": int(rank_raw) if (rank_raw is not None and rank_raw >= 1) else (idx + 1),
                "holder_name": holder_name,
                "holder_type": _clean_str(row.get("type") or row.get("cType") or row.get("holder_type"), 64) or None,
                "nature": _clean_str(row.get("nature"), 64) or None,
                "hold_shares": round(qty, 2) if qty is not None else None,
                "hold_ratio_pct": round(ratio, 4) if ratio is not None else None,
                "change_shares": round(chg, 2) if chg is not None else None,
                "change_label": _clean_str(row.get("reason") or row.get("change_type"), 48) or None,
            }
        )
    return {"status": "ok", "rows": normalized, "note": None}


def fetch_stock_ex_rights(
    symbol: str,
    limit: int = 10,
    *,
    enddate: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch dividend/split ex-rights history & upcoming events from MeoZ `stock_ex_rights`."""
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    fetch_cap = min(200, max(int(limit), EX_CACHE_LIMIT))
    params: dict[str, Any] = {"symbol": code6, "limit": fetch_cap}
    if enddate:
        params["enddate"] = _compact_td(enddate)

    rows, ok, msg, _meta = _safe_query(
        "stock_ex_rights",
        fields=_EX_RIGHTS_FIELDS,
        params=params,
        force_history=True,
        settings=settings,
        task_id=f"exr-{code6}",
    )
    if not ok:
        return {"status": "unavailable", "items": [], "raw_items": [], "note": msg}

    matched_rows = [r for r in rows if isinstance(r, dict) and row_matches_symbol(r, sym)]
    if rows and not matched_rows:
        return {"status": "unavailable", "items": [], "raw_items": [], "note": "上游返回除权标的不匹配"}

    normalized: list[dict[str, Any]] = []
    for row in matched_rows:
        ex_d = parse_strict_cn_date(row.get("ex_date") if row.get("ex_date") is not None else row.get("tradedate"))
        if ex_d is None:
            continue
        ann_d, ann_invalid = resolve_latest_disclosure_date(row)
        cash_10 = round(max(0.0, _finite_float(row.get("cash_div_tax")) or 0.0) * 10.0, 4)
        bonus_10 = round(max(0.0, _finite_float(row.get("bonus_ratio")) or 0.0) * 10.0, 4)
        transfer_10 = round(max(0.0, _finite_float(row.get("transfer_ratio")) or 0.0) * 10.0, 4)
        rights_10 = round(max(0.0, _finite_float(row.get("rights_ratio")) or 0.0) * 10.0, 4)
        rights_price = _finite_float(row.get("rights_price"))
        dr_val = _finite_float(row.get("dr"))
        raw_plan = _clean_str(row.get("plan_summary") or row.get("plan"), 120)
        normalized.append(
            {
                "ex_date": ex_d.isoformat(),
                "ann_date": ann_d.isoformat() if ann_d else None,
                "ann_date_invalid": ann_invalid,
                "cash_div_per_10": cash_10,
                "bonus_per_10": bonus_10,
                "transfer_per_10": transfer_10,
                "rights_per_10": rights_10,
                "rights_price": round(rights_price, 4) if (rights_price is not None and rights_price > 0) else None,
                "dr": round(dr_val, 6) if (dr_val is not None and dr_val > 0) else None,
                "plan_summary": format_ex_rights_summary(cash_10, bonus_10, transfer_10, rights_10, rights_price, raw_plan),
            }
        )
    normalized.sort(key=lambda r: r["ex_date"], reverse=True)
    return {"status": "ok", "items": normalized[: max(1, int(limit))], "raw_items": normalized, "note": None}


def fetch_theme_hot_kp(limit: int = 20, *, settings: Settings | None = None) -> dict[str, Any]:
    """Fetch live intraday hot theme rankings from MeoZ `theme_hot_kp` (`params={}` strictly)."""
    rows, ok, msg, meta = _safe_query(
        "theme_hot_kp", fields=_THEME_HOT_FIELDS, params={}, force_history=False, settings=settings, task_id="theme-hot-kp"
    )
    if not ok:
        return {"status": "unavailable", "items": [], "updated_at": None, "is_stale": False, "note": msg}

    normalized: list[dict[str, Any]] = []
    latest_updated: str | None = meta.get("updated_at")
    row_stale = False
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        theme_name = _clean_str(row.get("theme_name") or row.get("name"), 80)
        if not theme_name:
            continue
        if row.get("is_stale") is True:
            row_stale = True
        rank_num = _finite_float(row.get("rank"))
        updated_at = _clean_str(row.get("updated_at"), 32) or None
        if updated_at and (latest_updated is None or updated_at > latest_updated):
            latest_updated = updated_at
        bd = parse_strict_cn_date(row.get("date") if row.get("date") is not None else row.get("tradedate"))
        normalized.append(
            {
                "rank": int(rank_num) if (rank_num is not None and rank_num >= 1) else (idx + 1),
                "theme_symbol": _clean_str(row.get("theme_symbol") or row.get("code") or row.get("symbol"), 40) or theme_name,
                "theme_name": theme_name,
                "board_date": bd.isoformat() if bd else None,
                "updated_at": updated_at,
                "heat_score": _first_float(row, "heat_score", "heat"),
                "pct_chg": _first_float(row, "pct_chg", "avg_pct"),
                "lead_stock_symbol": _clean_str(row.get("lead_stock_symbol") or row.get("lead_symbol"), 24) or None,
                "lead_stock_name": _clean_str(row.get("lead_stock_name") or row.get("lead_name"), 40) or None,
                "lead_stock_pct": _first_float(row, "lead_stock_pct", "lead_pct"),
            }
        )
    normalized.sort(key=lambda r: r["rank"])
    cap = max(int(limit), THEME_HOT_CACHE_LIMIT)
    return {
        "status": "ok",
        "items": normalized[:cap],
        "updated_at": latest_updated,
        "is_stale": bool(meta.get("is_stale") is True or row_stale),
        "note": None,
    }


def fetch_minute_emotion_curve_live(trade_date: str, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Fetch MeoZ `emoindic_minute` with strict tradedate/minute checks and zero fabricated nulls."""
    cfg = settings or get_settings()
    target_day = parse_strict_cn_date(trade_date)
    if target_day is None or not cfg.has_meoz_api_key():
        return []
    td = target_day.strftime("%Y%m%d")
    cache_key = f"pgc:meoz:emomin:{CACHE_VER}:{td}"
    rt = get_redis_runtime(cfg)
    cached = validate_cached_emotion_minute(safe_cache_get(rt, cache_key))
    if cached is not None:
        return cached

    rows, ok, _msg, _meta = _safe_query(
        "emoindic_minute",
        fields=_EMO_MINUTE_FIELDS,
        params={"period": "1m", "tradedate": td},
        force_history=False,
        settings=cfg,
        task_id=f"emomin-{td}",
    )
    if not ok or not rows:
        return []

    by_slot: dict[int, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_day = parse_strict_cn_date(
            row.get("tradedate") if row.get("tradedate") is not None else (row.get("trade_date") or row.get("date"))
        )
        if row_day != target_day:
            continue
        t_str, slot = parse_cn_trade_minute(row)
        if t_str is None or slot is None:
            continue
        up_raw = _first_float(row, "s2", "up_count", "rise_cnt")
        dn_raw = _first_float(row, "s6", "down_count", "fall_cnt")
        zt_raw = _first_float(row, "u5", "zt_count", "limit_up_cnt")
        dt_raw = _first_float(row, "d3", "dt_count", "limit_down_cnt")
        up_cnt = int(max(0.0, up_raw)) if up_raw is not None else None
        dn_cnt = int(max(0.0, dn_raw)) if dn_raw is not None else None
        zt_cnt = int(max(0.0, zt_raw)) if zt_raw is not None else None
        dt_cnt = int(max(0.0, dt_raw)) if dt_raw is not None else None
        explicit = _first_float(row, "score", "emotion_score", "emo_index")
        if explicit is not None:
            score: float | None = round(explicit, 2)
        elif up_cnt is not None and dn_cnt is not None and (up_cnt + dn_cnt) > 0:
            score = round(safe_div(up_cnt * 100.0, float(up_cnt + dn_cnt), 50.0), 2)
        else:
            score = None
        if score is None and up_cnt is None and dn_cnt is None and zt_cnt is None and dt_cnt is None:
            continue
        by_slot[slot] = {
            "time": t_str,
            "score": score,
            "up_count": up_cnt,
            "down_count": dn_cnt,
            "zt_count": zt_cnt,
            "dt_count": dt_cnt,
        }

    curve = [by_slot[s] for s in sorted(by_slot.keys())]
    if curve:
        now_cn = sessions.now_cn()
        ttl = ttl_until_cn_midnight(60.0 if _is_cn_intraday(now_cn) else 3600.0, now_cn) if target_day == now_cn.date() else 12 * 3600.0
        safe_cache_set(rt, cache_key, curve, ttl_seconds=ttl)
    return curve
