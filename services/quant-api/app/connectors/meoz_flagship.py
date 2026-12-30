"""MeoZ Flagship Extended Data Connector (QFQ adj_factor, 5m fund flow, minute emotion, auction ticks, ST/suspend/fundamentals).

Invariants:
- Reuses `MeoZAdapter` exclusively (zero direct API key handling or logging).
- Tracks HTTP 403 entitlement denials in Redis (6h TTL) for clean plan-aware graceful degradation.
- All numeric transforms guard against zero/NaN/Inf values.
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, MeoZForbiddenError, get_meoz_adapter
from app.infra.redis_client import get_redis_runtime
from app.utils.auction_observations import session_symbol, value_of
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_div, safe_float

logger = logging.getLogger("pgc_ai.meoz_flagship")
_CN_TZ = ZoneInfo("Asia/Shanghai")
_CAP_BLOCK_TTL = 6 * 3600.0


def _compact_td(td: str) -> str:
    return str(td or "").replace("-", "").strip()[:8]


def _iso_td(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return ""


def _is_cn_intraday() -> bool:
    now = datetime.now(_CN_TZ)
    if now.weekday() >= 5:
        return False
    hhmm = now.hour * 60 + now.minute
    return (9 * 60 + 15) <= hhmm <= (15 * 60 + 10)


def _cap_block_key(apiname: str) -> str:
    return f"pgc:meoz:cap:blocked:{apiname}"


def _safe_flagship_query(
    apiname: str,
    *,
    params: dict[str, Any],
    fields: str | None = None,
    settings: Settings | None = None,
    task_id: str | None = None,
    cache_writes: bool = True,
) -> tuple[list[dict[str, Any]], bool]:
    """Query a MeoZ flagship endpoint with 403 capability memory. Returns `(rows, ok)`."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return [], False
    rt = get_redis_runtime(cfg)
    if rt.get_json(_cap_block_key(apiname)):
        return [], False
    adapter = get_meoz_adapter(cfg)
    try:
        rows = adapter.query(
            apiname,
            fields=fields,
            params=params,
            task_id=task_id or f"flagship-{apiname}",
        )
        return (rows if isinstance(rows, list) else []), True
    except MeoZForbiddenError:
        if cache_writes:
            rt.set_json(_cap_block_key(apiname), {"blocked": True}, ttl_seconds=_CAP_BLOCK_TTL)
            logger.info("MeoZ endpoint %s returned 403; cached downgrade for 6h.", apiname)
        return [], False
    except MeoZError as exc:
        logger.debug("MeoZ flagship query %s failed: %s", apiname, exc)
        return [], False
    finally:
        adapter.close()


def fetch_adj_factors(
    symbol: str,
    start_date_iso: str,
    settings: Settings | None = None,
    *,
    cache_writes: bool = True,
) -> dict[str, float]:
    """Fetch MeoZ `adj_factor` daily adjustment factors (`YYYY-MM-DD -> factor`), Redis cached 12h."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return {}
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    compact_start = _compact_td(start_date_iso)
    cache_key = f"pgc:meoz:adj:{sym}:{compact_start}"
    rt = get_redis_runtime(cfg)
    cached = rt.get_json(cache_key)
    if isinstance(cached, dict) and cached:
        return {str(k): safe_float(v, 0.0) for k, v in cached.items() if safe_float(v, 0.0) > 0}

    rows, ok = _safe_flagship_query(
        "adj_factor",
        params={"symbols": code6, "startdate": compact_start},
        settings=cfg,
        task_id=f"adj-{code6}",
        cache_writes=cache_writes,
    )
    if not ok or not rows:
        return {}
    factors: dict[str, float] = {}
    for r in rows:
        iso = _iso_td(r.get("tradedate") or r.get("trade_date") or r.get("date"))
        f_val = safe_float(r.get("adj_factor") or r.get("factor"), 0.0)
        if iso and f_val > 0 and math.isfinite(f_val):
            factors[iso] = f_val
    if factors and cache_writes:
        rt.set_json(cache_key, factors, ttl_seconds=12 * 3600.0)
    return factors


def apply_qfq_adjustment(
    bars: list[dict[str, Any]],
    factors: dict[str, float],
) -> tuple[list[dict[str, Any]], bool]:
    """Apply Forward-Adjusted (前复权 QFQ) scaling to raw OHLC bars without distorting pct_chg/vol."""
    if not bars or not factors:
        return bars, False
    sorted_dates = sorted(factors.keys())
    if not sorted_dates:
        return bars, False

    def _lookup_factor(iso: str) -> float:
        if iso in factors:
            return factors[iso]
        # Nearest prior trading date factor
        best = 0.0
        for d in sorted_dates:
            if d <= iso:
                best = factors[d]
            else:
                break
        return best if best > 0 else factors[sorted_dates[0]]

    latest_iso = str(bars[-1].get("iso") or "")[:10]
    latest_factor = _lookup_factor(latest_iso)
    if latest_factor <= 0:
        return bars, False

    adjusted: list[dict[str, Any]] = []
    changed = False
    for b in bars:
        iso = str(b.get("iso") or "")[:10]
        f = _lookup_factor(iso)
        ratio = safe_div(f, latest_factor, 1.0)
        if ratio <= 0 or not math.isfinite(ratio):
            ratio = 1.0
        if abs(ratio - 1.0) > 1e-6:
            changed = True
        nb = dict(b)
        for col in ("open", "high", "low", "close", "prev_close"):
            raw_v = safe_float(b.get(col), 0.0)
            if raw_v > 0:
                nb[col] = round(raw_v * ratio, 4)
        adjusted.append(nb)
    return adjusted, changed


def fetch_intraday_5m_fund_flow(
    symbol: str,
    trade_date: str,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Fetch MeoZ 5-minute main capital flow points for a stock (Redis cached 60s intraday / 12h closed)."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return []
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    td = _compact_td(trade_date)
    cache_key = f"pgc:meoz:flow5m:{sym}:{td}"
    rt = get_redis_runtime(cfg)
    cached = rt.get_json(cache_key)
    if isinstance(cached, list):
        return cached

    rows, ok = _safe_flagship_query(
        "stock_main_fund_flow_5m_history",
        params={"symbols": code6, "tradedate": td},
        settings=cfg,
        task_id=f"flow5m-{code6}",
    )
    points: list[dict[str, Any]] = []
    if ok and rows:
        for r in rows[:60]:
            t_str = str(r.get("trade_time") or r.get("time") or r.get("dt") or "")[-8:]
            points.append(
                {
                    "time": t_str,
                    "price": round(safe_float(r.get("close") or r.get("price"), 0.0), 3),
                    "main_net_wan": round(safe_float(r.get("main_net") or r.get("net_mf_amount") or r.get("main_net_inflow"), 0.0), 2),
                    "super_net_wan": round(safe_float(r.get("super_net") or r.get("buy_elg_amount"), 0.0), 2),
                }
            )
    if points:
        rt.set_json(cache_key, points, ttl_seconds=60.0 if _is_cn_intraday() else 12 * 3600.0)
    return points


def fetch_minute_emotion_curve(
    trade_date: str,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Fetch MeoZ minute-level market emotion curve (`emoindic_minute`)."""
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return []
    td = _compact_td(trade_date)
    cache_key = f"pgc:meoz:emomin:{td}"
    rt = get_redis_runtime(cfg)
    cached = rt.get_json(cache_key)
    if isinstance(cached, list):
        return cached

    rows, ok = _safe_flagship_query(
        "emoindic_minute",
        params={"tradedate": td},
        settings=cfg,
        task_id=f"emomin-{td}",
    )
    curve: list[dict[str, Any]] = []
    if ok and rows:
        for r in rows:
            curve.append(
                {
                    "time": str(r.get("time") or r.get("trade_time") or r.get("minute") or "")[-8:],
                    "score": round(safe_float(r.get("score") or r.get("emotion_score") or r.get("emo_index"), 0.0), 2),
                    "up_count": int(safe_float(r.get("up_count") or r.get("rise_cnt"), 0)),
                    "down_count": int(safe_float(r.get("down_count") or r.get("fall_cnt"), 0)),
                    "zt_count": int(safe_float(r.get("zt_count") or r.get("limit_up_cnt"), 0)),
                    "dt_count": int(safe_float(r.get("dt_count") or r.get("limit_down_cnt"), 0)),
                }
            )
    if curve:
        rt.set_json(cache_key, curve, ttl_seconds=60.0 if _is_cn_intraday() else 12 * 3600.0)
    return curve


class _AuctionTicks(list):
    """The iterable and JSON stay rounded. Only the scorer reads precision evidence."""
    def __init__(self, rows):
        super().__init__({k: v for k, v in t.items() if not k.startswith("_")} for t in rows)
        self._originals = [t for t in rows if t.get("_pct_source") == "daily_auc_detail"]


def _parse_auction_tick_rows(rows: list[dict[str, Any]], sym: str, trade_date: str) -> list[dict[str, Any]]:
    iso_td = _iso_td(trade_date)
    ticks: list[dict[str, Any]] = []
    for r in rows:
        if session_symbol(r, iso_td) != sym:
            continue
        t_str = str(r.get("time") or r.get("trade_time") or "")[-8:]
        if not "09:15:00" <= t_str <= "09:25:00":
            continue
        try:
            datetime.strptime(t_str, "%H:%M:%S")
        except ValueError:
            continue
        price_val = round(safe_float(r.get("m_price") or r.get("price") or r.get("match_price"), 0.0), 3)
        pct = value_of(r.get("auc_pct_chg", r.get("pct_chg")))
        if pct is None or price_val <= 0:
            continue
        pct_val = round(pct, 2)
        vol_val = int(safe_float(r.get("auc_vol") or r.get("vol") or r.get("volume") or r.get("match_vol"), 0))
        amt_val = round(safe_float(r.get("auc_amt") or r.get("amount"), 0.0), 1)
        um_vol = int(safe_float(r.get("um_vol") or r.get("unmatched_vol") or r.get("bid_vol") or 0, 0))
        um_side = str(r.get("um_side") or "").strip().lower()
        if um_side not in ("b", "s"):
            um_side = ""
        ticks.append(
            {
                "time": t_str,
                "price": price_val,
                "m_price": price_val,
                "auc_pct_chg": pct_val, "_raw_pct": pct, "_pct_source": "daily_auc_detail",
                "vol": vol_val,
                "auc_amt_wan": round(amt_val / 1e4, 1),
                "unmatched_vol": um_vol,
                "um_side": um_side,
                "auc_to_pre_vol_pct": round(safe_float(r.get("auc_to_pre_vol_pct"), 0.0), 2),
            }
        )
    return sorted(ticks, key=lambda r: r["time"])[-610:]


def fetch_auction_tick_evolution_batch(
    symbols: list[str], trade_date: str, *, settings: Settings | None = None, chunk_size: int = 15,
) -> dict[str, list[dict[str, Any]]]:
    """Share the single-stock cache and keep successful chunks on partial failure."""
    cfg = settings or get_settings()
    td = _compact_td(trade_date)
    iso_td = _iso_td(td)
    result: dict[str, list[dict[str, Any]]] = {}
    keys = {
        sym: f"pgc:meoz:aucdetail:v3:{sym}:{td}"
        for sym in map(normalize_symbol, symbols)
        if len(sym) == 9 and sym[:6].isdigit() and sym == normalize_symbol(sym[:6])
    }
    if not keys:
        return {}
    rt = get_redis_runtime(cfg)
    read_many = getattr(rt, "get_json_many", None)
    cache = read_many(list(keys.values())) if callable(read_many) else None
    if not isinstance(cache, dict):
        cache = {k: rt.get_json(k) for k in keys.values()}
    # A 15-second preview cache can outlive the auction. Refresh incomplete entries at the freeze.
    now = datetime.now(_CN_TZ)
    freezing = now.date().isoformat() == iso_td and (now.hour, now.minute) == (9, 25) and now.second < 15
    missing = []
    for sym, key in keys.items():
        cached = cache.get(key)
        if isinstance(cached, list) and cached and (not freezing or cached[-1].get("time") == "09:25:00"):
            result[sym] = _AuctionTicks(cached)
        else:
            missing.append(sym)
    if not missing or not cfg.has_meoz_api_key():
        return result

    size = max(1, chunk_size)
    queue: list[list[str]] = [missing[i : i + size] for i in range(0, len(missing), size)]
    while queue:
        chunk = queue.pop(0)
        batch_limit = min(5000, max(500, len(chunk) * 260))
        try:
            rows, ok = _safe_flagship_query(
                "daily_auc_detail",
                params={"symbols": ",".join(s[:6] for s in chunk), "tradedate": td, "limit": batch_limit},
                settings=cfg,
                task_id=f"aucdetail-{chunk[0][:6]}",
            )
        except MeoZError:
            continue
        if not ok or not rows:
            continue
        if len(rows) >= batch_limit and len(chunk) > 1:
            mid = len(chunk) // 2
            queue = [chunk[:mid], chunk[mid:], *queue]
            continue
        grouped: dict[str, list[dict[str, Any]]] = {sym: [] for sym in chunk}
        for row in rows:
            sym = session_symbol(row, iso_td)
            if sym in grouped:
                grouped[sym].append(row)
        for sym, group in grouped.items():
            ticks = _parse_auction_tick_rows(group, sym, iso_td)
            if ticks:
                result[sym] = _AuctionTicks(ticks)
                rt.set_json(keys[sym], ticks, ttl_seconds=15.0 if _is_cn_intraday() else 12 * 3600.0)
    return result


def fetch_auction_tick_evolution(
    symbol: str, trade_date: str, settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Fetch validated, time-ordered auction detail ticks for one symbol."""
    sym = normalize_symbol(symbol)
    ticks = fetch_auction_tick_evolution_batch([sym], trade_date, settings=settings).get(sym, [])
    return list(ticks)


def fetch_stock_risk_and_fundamentals(
    symbol: str,
    trade_date: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Assemble ST/suspend/pricelimit risk flags + core financial metrics + forecasts from MeoZ Flagship."""
    cfg = settings or get_settings()
    sym = symbol.strip().upper()
    code6 = sym.split(".")[0]
    td = _compact_td(trade_date or date.today().isoformat())
    cache_key = f"pgc:meoz:fundrisk:{sym}:{td}"
    rt = get_redis_runtime(cfg)
    cached = rt.get_json(cache_key)
    if isinstance(cached, dict) and cached.get("symbol") == sym:
        return cached

    result: dict[str, Any] = {
        "symbol": sym,
        "trade_date": _iso_td(td) or trade_date,
        "is_st": False,
        "is_suspended": False,
        "suspend_reason": "",
        "up_limit_price": None,
        "down_limit_price": None,
        "pe_ttm": None,
        "pb": None,
        "roe": None,
        "rev_yoy": None,
        "net_profit_yoy": None,
        "latest_forecast": None,
        "recent_announcements": [],
        "risk_alerts": [],
        "source": "meoz_flagship" if cfg.has_meoz_api_key() else "offline",
    }
    if not cfg.has_meoz_api_key():
        return result

    st_rows, st_ok = _safe_flagship_query("st", params={"symbols": code6, "tradedate": td}, settings=cfg)
    if st_rows:
        result["is_st"] = True
        result["risk_alerts"].append("风险警示(ST/*ST)标的，注意退市与涨跌幅约束")

    susp_rows, susp_ok = _safe_flagship_query("suspend", params={"symbols": code6, "tradedate": td}, settings=cfg)
    if susp_rows:
        result["is_suspended"] = True
        reason = str(susp_rows[0].get("suspend_reason") or susp_rows[0].get("reason") or "盘中停牌")
        result["suspend_reason"] = reason[:80]
        result["risk_alerts"].append(f"停牌提示：{result['suspend_reason']}")

    pl_rows, _ = _safe_flagship_query("pricelimit", params={"symbols": code6, "tradedate": td}, settings=cfg)
    if pl_rows:
        up_p = safe_float(pl_rows[0].get("up_limit") or pl_rows[0].get("high_limit"), 0.0)
        dn_p = safe_float(pl_rows[0].get("down_limit") or pl_rows[0].get("low_limit"), 0.0)
        if up_p > 0:
            result["up_limit_price"] = round(up_p, 2)
        if dn_p > 0:
            result["down_limit_price"] = round(dn_p, 2)

    start_90d = (date.today() - timedelta(days=90)).strftime("%Y%m%d")
    ind_rows, ind_ok = _safe_flagship_query(
        "finance_indicator",
        params={"symbols": code6, "startdate": start_90d},
        settings=cfg,
    )
    if ind_rows:
        latest = ind_rows[-1]
        for dst, keys in (
            ("pe_ttm", ("pe_ttm", "pe")),
            ("pb", ("pb", "pb_mrq")),
            ("roe", ("roe", "roe_dt", "roe_waa")),
            ("rev_yoy", ("or_yoy", "tr_yoy", "revenue_yoy")),
            ("net_profit_yoy", ("netprofit_yoy", "q_profit_yoy", "profit_yoy")),
        ):
            for k in keys:
                val = latest.get(k)
                if val is not None and math.isfinite(safe_float(val, float("nan"))):
                    result[dst] = round(safe_float(val, 0.0), 2)
                    break

    fc_rows, fc_ok = _safe_flagship_query(
        "finance_forecast",
        params={"symbols": code6, "startdate": start_90d},
        settings=cfg,
    )
    if fc_rows:
        fc = fc_rows[-1]
        fc_type = str(fc.get("type") or fc.get("forecast_type") or "")
        p_min = fc.get("p_change_min")
        p_max = fc.get("p_change_max")
        result["latest_forecast"] = {
            "ann_date": _iso_td(fc.get("ann_date") or fc.get("tradedate")),
            "type": fc_type,
            "p_change_min": safe_float(p_min, 0.0) if p_min is not None else None,
            "p_change_max": safe_float(p_max, 0.0) if p_max is not None else None,
            "summary": str(fc.get("summary") or fc.get("change_reason") or "")[:120],
        }
        if any(w in fc_type for w in ("预减", "首亏", "续亏", "略减")):
            result["risk_alerts"].append(f"业绩预警：{fc_type}")

    ann_rows, ann_ok = _safe_flagship_query(
        "finance_announcement",
        params={"symbols": code6, "startdate": (date.today() - timedelta(days=30)).strftime("%Y%m%d")},
        settings=cfg,
    )
    if ann_rows:
        anns = []
        for a in ann_rows:
            title = str(a.get("title") or a.get("ann_title") or "").strip()
            if not title:
                continue
            summary = str(a.get("summary") or a.get("content") or "").strip()
            anns.append({"date": _iso_td(a.get("ann_date") or a.get("tradedate")), "title": title, "summary": summary})
            if any(k in f"{title} {summary}" for k in ("减持", "解禁", "立案", "处罚", "问询", "风险提示", "退市")):
                result["risk_alerts"].append(f"公告排雷：{title[:60]}")
        result["recent_announcements"] = anns
    result["feed_status"] = {"st": st_ok, "suspend": susp_ok, "indicator": ind_ok, "forecast": fc_ok, "announcements": ann_ok}
    rt.set_json(cache_key, result, ttl_seconds=4 * 3600.0)
    return result
