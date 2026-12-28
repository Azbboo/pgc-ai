"""Read-only MeoZ Flagship Live Enrichment Connector (no edits to `meoz_flagship.py`).

Encapsulates 4 unused flagship interfaces plus schema-compliant `emoindic_minute`:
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
from zoneinfo import ZoneInfo

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import (
    MeoZError,
    MeoZForbiddenError,
    MeoZUnauthorizedError,
    get_meoz_adapter,
)
from app.infra.redis_client import get_redis_runtime
from app.utils.math_safe import safe_div, safe_float

logger = logging.getLogger("pgc_ai.meoz_live_enrichment")
_CN_TZ = ZoneInfo("Asia/Shanghai")

_EMO_MINUTE_FIELDS = "tradedate,trademin,time,updated_at,s2,s6,u5,d3,u12,am"
_QA_FIELDS = "symbol,event_date,qa_id,question_time,question,answer_time,answer,revision_no,version_ambiguous"
_EX_RIGHTS_FIELDS = (
    "symbol,market,ex_date,cash_div_tax,bonus_ratio,transfer_ratio,"
    "rights_ratio,rights_price,is_share_reform,dr"
)
_THEME_HOT_FIELDS = "date,rank,theme_symbol,theme_name,updated_at"


def _compact_td(td: str | None) -> str:
    return str(td or "").replace("-", "").strip()[:8]


def _iso_td(raw: Any) -> str | None:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = "".join(ch for ch in s if ch.isdigit())
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) >= 8 else None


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


def _is_cn_intraday() -> bool:
    now = datetime.now(_CN_TZ)
    if now.weekday() >= 5:
        return False
    hhmm = now.hour * 60 + now.minute
    return (9 * 60 + 15) <= hhmm <= (15 * 60 + 10)


def _safe_query(
    apiname: str,
    *,
    params: dict[str, Any],
    fields: str | None = None,
    force_history: bool = False,
    settings: Settings | None = None,
    task_id: str | None = None,
) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Read-only MeoZ query with full graceful degradation. Returns `(rows, ok, message)`."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return [], False, "数据源凭据未配置"
    adapter = get_meoz_adapter(cfg)
    try:
        rows = adapter.query(
            apiname,
            fields=fields,
            params=params,
            task_id=task_id or f"live-enrich-{apiname}",
            force_history=force_history,
        )
        return (rows if isinstance(rows, list) else []), True, None
    except MeoZForbiddenError:
        logger.info("MeoZ live enrichment %s returned 403; degrading cleanly.", apiname)
        return [], False, "当前数据套餐暂未开通该项能力"
    except MeoZUnauthorizedError:
        logger.warning("MeoZ live enrichment %s unauthorized (401); degrading cleanly.", apiname)
        return [], False, "数据源凭据暂不可用"
    except (MeoZError, Exception) as exc:
        logger.debug("MeoZ live enrichment %s failed: %s", apiname, type(exc).__name__)
        return [], False, "上游数据源暂不可用"
    finally:
        try:
            adapter.close()
        except Exception:
            pass


def format_ex_rights_summary(
    cash_10: float,
    bonus_10: float,
    transfer_10: float,
    rights_10: float,
    rights_price: float | None,
    raw_plan: str = "",
) -> str:
    if raw_plan:
        return raw_plan
    fmt = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")  # noqa: E731
    parts: list[str] = []
    if cash_10 > 0:
        parts.append(f"派{fmt(cash_10)}元")
    if bonus_10 > 0:
        parts.append(f"送{fmt(bonus_10)}股")
    if transfer_10 > 0:
        parts.append(f"转{fmt(transfer_10)}股")
    if rights_10 > 0:
        rp = f"(配股价{rights_price:.2f}元)" if (rights_price is not None and rights_price > 0) else ""
        parts.append(f"配{fmt(rights_10)}股{rp}")
    return ("每10股" + " ".join(parts)) if parts else "除权除息"


def fetch_interactive_qa(
    symbol: str,
    limit: int = 15,
    *,
    enddate: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch interactive Q&A (董秘互动易) rows from MeoZ `interactive_qa`."""
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    params: dict[str, Any] = {"symbols": sym, "limit": min(200, max(int(limit) * 3, 45)), "version": "latest"}
    if enddate:
        params["enddate"] = _compact_td(enddate)

    rows, ok, msg = _safe_query(
        "interactive_qa", fields=_QA_FIELDS, params=params, force_history=True, settings=settings, task_id=f"qa-{code6}"
    )
    if not ok:
        return {"status": "unavailable", "items": [], "note": msg}

    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        question = _clean_str(row.get("question") or row.get("q") or row.get("content"), 1200)
        answer = _clean_str(row.get("answer") or row.get("reply") or row.get("a"), 2000)
        if not question and not answer:
            continue
        q_time = _clean_str(row.get("question_time") or row.get("ask_time"), 32) or None
        a_time = _clean_str(row.get("answer_time") or row.get("reply_time") or row.get("pub_time"), 32) or None
        ev_date = _iso_td(row.get("event_date") or row.get("tradedate"))
        normalized.append(
            {
                "qa_id": _clean_str(row.get("qa_id") or row.get("id") or f"{code6}-{idx}", 64),
                "question": question,
                "answer": answer,
                "question_time": q_time,
                "answer_time": a_time,
                "event_date": ev_date,
                "published_at": a_time or q_time or (f"{ev_date} 00:00:00" if ev_date else None),
            }
        )
    normalized.sort(key=lambda r: str(r.get("published_at") or r.get("event_date") or ""), reverse=True)
    return {"status": "ok", "items": normalized[: max(1, int(limit))], "raw_items": normalized, "note": None}


def fetch_top10_float_holders(
    symbol: str,
    *,
    as_of: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Fetch top-10 tradable shareholders (十大流通股东) from MeoZ `finance_top10_float_holder`."""
    code6 = symbol.strip().upper().split(".")[0]
    params: dict[str, Any] = {"symbols": code6, "limit": 100, "version": "latest"}
    if as_of:
        iso = _iso_td(as_of)
        if iso:
            params["as_of"] = f"{iso}T23:59:59+08:00"

    rows, ok, msg = _safe_query(
        "finance_top10_float_holder", params=params, force_history=True, settings=settings, task_id=f"top10-{code6}"
    )
    if not ok:
        return {"status": "unavailable", "rows": [], "note": msg}

    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        holder_name = _clean_str(row.get("name") or row.get("holder_name"), 160)
        if not holder_name:
            continue
        rank_raw = _finite_float(row.get("rank"))
        qty = _first_float(row, "quantity", "hold_amount")
        ratio = _first_float(row, "ratio", "hold_ratio")
        chg = _first_float(row, "change_shares", "hold_change")
        normalized.append(
            {
                "report_date": _iso_td(row.get("report_date") or row.get("endDate") or row.get("end_date")),
                "announce_date": _iso_td(row.get("announce_date") or row.get("declareDate") or row.get("ann_date")),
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
    code6 = symbol.strip().upper().split(".")[0]
    params: dict[str, Any] = {"symbol": code6, "limit": min(200, max(int(limit) * 3, 30))}
    if enddate:
        params["enddate"] = _compact_td(enddate)

    rows, ok, msg = _safe_query(
        "stock_ex_rights",
        fields=_EX_RIGHTS_FIELDS,
        params=params,
        force_history=True,
        settings=settings,
        task_id=f"exr-{code6}",
    )
    if not ok:
        return {"status": "unavailable", "items": [], "raw_items": [], "note": msg}

    normalized: list[dict[str, Any]] = []
    for row in rows:
        ex_date = _iso_td(row.get("ex_date") or row.get("tradedate"))
        if not ex_date:
            continue
        cash_10 = round(max(0.0, _finite_float(row.get("cash_div_tax")) or 0.0) * 10.0, 4)
        bonus_10 = round(max(0.0, _finite_float(row.get("bonus_ratio")) or 0.0) * 10.0, 4)
        transfer_10 = round(max(0.0, _finite_float(row.get("transfer_ratio")) or 0.0) * 10.0, 4)
        rights_10 = round(max(0.0, _finite_float(row.get("rights_ratio")) or 0.0) * 10.0, 4)
        rights_price = _finite_float(row.get("rights_price"))
        dr_val = _finite_float(row.get("dr"))
        raw_plan = _clean_str(row.get("plan_summary") or row.get("plan"), 120)
        normalized.append(
            {
                "ex_date": ex_date,
                "ann_date": _iso_td(row.get("ann_date") or row.get("announce_date") or row.get("declareDate")),
                "cash_div_per_10": cash_10,
                "bonus_per_10": bonus_10,
                "transfer_per_10": transfer_10,
                "rights_per_10": rights_10,
                "rights_price": round(rights_price, 3) if (rights_price is not None and rights_price > 0) else None,
                "dr": round(dr_val, 6) if (dr_val is not None and dr_val > 0) else None,
                "plan_summary": format_ex_rights_summary(cash_10, bonus_10, transfer_10, rights_10, rights_price, raw_plan),
            }
        )
    normalized.sort(key=lambda r: r["ex_date"], reverse=True)
    return {"status": "ok", "items": normalized[: max(1, int(limit))], "raw_items": normalized, "note": None}


def fetch_theme_hot_kp(limit: int = 20, *, settings: Settings | None = None) -> dict[str, Any]:
    """Fetch live intraday hot theme rankings from MeoZ `theme_hot_kp` (`params={}` strictly)."""
    rows, ok, msg = _safe_query(
        "theme_hot_kp", fields=_THEME_HOT_FIELDS, params={}, force_history=False, settings=settings, task_id="theme-hot-kp"
    )
    if not ok:
        return {"status": "unavailable", "items": [], "updated_at": None, "note": msg}

    normalized: list[dict[str, Any]] = []
    latest_updated: str | None = None
    for idx, row in enumerate(rows):
        theme_name = _clean_str(row.get("theme_name") or row.get("name"), 80)
        if not theme_name:
            continue
        rank_num = _finite_float(row.get("rank"))
        updated_at = _clean_str(row.get("updated_at"), 32) or None
        if updated_at and (latest_updated is None or updated_at > latest_updated):
            latest_updated = updated_at
        normalized.append(
            {
                "rank": int(rank_num) if (rank_num is not None and rank_num >= 1) else (idx + 1),
                "theme_symbol": _clean_str(row.get("theme_symbol") or row.get("code") or row.get("symbol"), 40) or theme_name,
                "theme_name": theme_name,
                "board_date": _iso_td(row.get("date") or row.get("tradedate")),
                "updated_at": updated_at,
                "heat_score": _first_float(row, "heat_score", "heat"),
                "pct_chg": _first_float(row, "pct_chg", "avg_pct"),
                "lead_stock_symbol": _clean_str(row.get("lead_stock_symbol") or row.get("lead_symbol"), 24) or None,
                "lead_stock_name": _clean_str(row.get("lead_stock_name") or row.get("lead_name"), 40) or None,
                "lead_stock_pct": _first_float(row, "lead_stock_pct", "lead_pct"),
            }
        )
    normalized.sort(key=lambda r: r["rank"])
    return {"status": "ok", "items": normalized[: max(1, int(limit))], "updated_at": latest_updated, "note": None}


def fetch_minute_emotion_curve_live(trade_date: str, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Fetch MeoZ `emoindic_minute` passing required `fields` and mapping official s2/s6/u5/d3 keys."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return []
    td = _compact_td(trade_date)
    cache_key = f"pgc:meoz:emomin:v2:{td}"
    rt = get_redis_runtime(cfg)
    try:
        cached = rt.get_json(cache_key)
        if isinstance(cached, list) and cached:
            return cached
    except Exception:
        pass

    rows, ok, _ = _safe_query(
        "emoindic_minute",
        fields=_EMO_MINUTE_FIELDS,
        params={"period": "1m", "tradedate": td},
        force_history=False,
        settings=cfg,
        task_id=f"emomin-{td}",
    )
    if not ok or not rows:
        return []

    curve: list[dict[str, Any]] = []
    for row in rows:
        t_raw = str(row.get("time") or row.get("trade_time") or row.get("minute") or "").strip()
        if not t_raw:
            tm = str(row.get("trademin") or "").strip()
            t_raw = f"{tm[:2]}:{tm[2:]}:00" if (len(tm) == 4 and tm.isdigit()) else ""
        t_str = t_raw[-8:] if len(t_raw) >= 5 else ""
        if not t_str:
            continue
        up_cnt = int(max(0.0, _first_float(row, "s2", "up_count", "rise_cnt") or 0.0))
        dn_cnt = int(max(0.0, _first_float(row, "s6", "down_count", "fall_cnt") or 0.0))
        zt_cnt = int(max(0.0, _first_float(row, "u5", "zt_count", "limit_up_cnt") or 0.0))
        dt_cnt = int(max(0.0, _first_float(row, "d3", "dt_count", "limit_down_cnt") or 0.0))
        explicit = _first_float(row, "score", "emotion_score", "emo_index")
        score = round(explicit, 2) if explicit is not None else (
            round(safe_div(up_cnt * 100.0, float(up_cnt + dn_cnt), 50.0), 2) if (up_cnt + dn_cnt) > 0 else 0.0
        )
        curve.append(
            {"time": t_str, "score": score, "up_count": up_cnt, "down_count": dn_cnt, "zt_count": zt_cnt, "dt_count": dt_cnt}
        )
    if curve:
        try:
            rt.set_json(cache_key, curve, ttl_seconds=60.0 if _is_cn_intraday() else 12 * 3600.0)
        except Exception:
            pass
    return curve
