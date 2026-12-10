"""Universal multi-period & multi-range K-Line, MACD & chip distribution service."""

from __future__ import annotations

import math
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.connectors.meoz_flagship import apply_qfq_adjustment, fetch_adj_factors
from app.domains.market.directory_service import (
    RANGE_LOOKBACK_DAYS,
    ensure_starter_directory,
    fmt_iso_date,
    get_latest_real_trade_date,
    normalize_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

_KNOWN_INDEX_NAMES: dict[str, str] = {
    "000001.SH": "上证指数",
    "000016.SH": "上证50",
    "000300.SH": "沪深300",
    "000905.SH": "中证500",
    "000852.SH": "中证1000",
    "000688.SH": "科创50",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "399005.SZ": "中小100",
    "399300.SZ": "沪深300",
    "899050.BJ": "北证50",
}

_STALE_TTL_SECONDS = 604800.0
_INTRADAY_TTL_SECONDS = 60.0
_CLOSED_TTL_SECONDS = 43200.0


def _cst_now() -> datetime:
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + 8 * 3600, tz=UTC)


def _ashare_session_meta() -> tuple[bool, bool, str]:
    """Return (is_intraday_session, can_be_closed_final, today_cn_iso)."""
    cn_now = _cst_now()
    today_cn = cn_now.date().isoformat()
    if cn_now.weekday() >= 5:
        return False, True, today_cn
    hhmm = cn_now.hour * 60 + cn_now.minute
    if 9 * 60 + 15 <= hhmm < 15 * 60 + 5:
        return True, False, today_cn
    return False, hhmm >= 15 * 60 + 5, today_cn


def _compute_ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _enrich_ohlc_with_indicators(raw_bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not raw_bars:
        return []
    closes = [safe_float(b["close"], 1.0) for b in raw_bars]
    vols = [max(0.01, safe_float(b.get("vol") or b.get("amount_yi"), 1.0)) for b in raw_bars]

    ema12 = _compute_ema(closes, 12)
    ema26 = _compute_ema(closes, 26)
    dif_arr = [a - b for a, b in zip(ema12, ema26, strict=False)]
    dea_arr = _compute_ema(dif_arr, 9)
    hist_arr = [2.0 * (d - e) for d, e in zip(dif_arr, dea_arr, strict=False)]

    enriched: list[dict[str, Any]] = []
    for i, b in enumerate(raw_bars):
        c = closes[i]
        ma5 = sum(closes[max(0, i - 4) : i + 1]) / len(closes[max(0, i - 4) : i + 1])
        ma10 = sum(closes[max(0, i - 9) : i + 1]) / len(closes[max(0, i - 9) : i + 1])
        ma20 = sum(closes[max(0, i - 19) : i + 1]) / len(closes[max(0, i - 19) : i + 1])
        ma60 = sum(closes[max(0, i - 59) : i + 1]) / len(closes[max(0, i - 59) : i + 1])

        w20 = closes[max(0, i - 19) : i + 1]
        m20 = sum(w20) / max(1, len(w20))
        std20 = math.sqrt(sum((x - m20) ** 2 for x in w20) / max(1, len(w20)))

        prev_vols = vols[max(0, i - 5) : i]
        avg_prev_vol = sum(prev_vols) / len(prev_vols) if prev_vols else vols[i]
        v_mult = safe_div(vols[i], avg_prev_vol, 1.0)
        prev_c = safe_float(b.get("prev_close"), c)
        o_px = safe_float(b.get("open"), c)
        h_px = safe_float(b.get("high"), c)
        l_px = safe_float(b.get("low"), c)
        if o_px <= 0:
            o_px = c
        if h_px <= 0:
            h_px = max(o_px, c)
        if l_px <= 0:
            l_px = min(o_px, c)
        h_px = max(h_px, o_px, c)
        l_px = min(l_px, o_px, c)

        enriched.append(
            {
                "iso": str(b["iso"]),
                "o": round(o_px, 2),
                "h": round(h_px, 2),
                "l": round(l_px, 2),
                "c": round(c, 2),
                "prev": round(prev_c, 2),
                "pctChg": round(safe_float(b.get("pct_chg"), safe_pct_change(c, prev_c)), 2),
                "turnoverYi": round(safe_float(b.get("amount_yi"), 0.0), 2),
                "vMult": round(v_mult, 2),
                "ma5": round(ma5, 2),
                "ma10": round(ma10, 2),
                "ma20": round(ma20, 2),
                "ma60": round(ma60, 2),
                "bollU": round(m20 + 2.0 * std20, 2),
                "bollL": round(max(0.01, m20 - 2.0 * std20), 2),
                "dif": round(dif_arr[i], 3),
                "dea": round(dea_arr[i], 3),
                "macd": round(hist_arr[i], 3),
            }
        )
    return enriched


def _aggregate_daily_to_period(daily_bars: list[dict[str, Any]], period: str) -> list[dict[str, Any]]:
    """Aggregate real daily bars into weekly or monthly bars cleanly without fabricating prices."""
    if period == "day" or not daily_bars:
        return daily_bars
    buckets: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for b in daily_bars:
        try:
            d_obj = date.fromisoformat(str(b["iso"])[:10])
        except ValueError:
            continue
        if period == "week":
            iso_cal = d_obj.isocalendar()
            key = (int(iso_cal.year), int(iso_cal.week))
        else:
            key = (d_obj.year, d_obj.month)
        buckets.setdefault(key, []).append(b)

    out: list[dict[str, Any]] = []
    prev_close = 0.0
    for key in sorted(buckets.keys()):
        grp = sorted(buckets[key], key=lambda x: str(x["iso"]))
        o_px = safe_float(grp[0]["open"], safe_float(grp[0]["close"], 0.0))
        c_px = safe_float(grp[-1]["close"], 0.0)
        if c_px <= 0:
            continue
        h_px = max(safe_float(x["high"], c_px) for x in grp)
        l_px = min(safe_float(x["low"], c_px) for x in grp if safe_float(x["low"], 0.0) > 0) if any(
            safe_float(x["low"], 0.0) > 0 for x in grp
        ) else c_px
        base_prev = prev_close if prev_close > 0 else safe_float(grp[0].get("prev_close"), o_px)
        out.append(
            {
                "iso": str(grp[-1]["iso"])[:10],
                "open": o_px,
                "high": max(h_px, o_px, c_px),
                "low": min(l_px, o_px, c_px),
                "close": c_px,
                "prev_close": base_prev,
                "pct_chg": safe_pct_change(c_px, base_prev, 0.0),
                "vol": sum(safe_float(x.get("vol"), 0.0) for x in grp),
                "amount_yi": round(sum(safe_float(x.get("amount_yi"), 0.0) for x in grp), 2),
            }
        )
        prev_close = c_px
    return out


def _normalize_meoz_rows(rows: list[dict[str, Any]], *, is_index: bool) -> list[dict[str, Any]]:
    by_iso: dict[str, dict[str, Any]] = {}
    for r in rows:
        iso = fmt_iso_date(str(r.get("tradedate") or ""))
        if len(iso) != 10:
            continue
        c = safe_float(r.get("close"), 0.0)
        if c <= 0:
            continue
        o = safe_float(r.get("open"), c)
        h = safe_float(r.get("high"), c)
        lo = safe_float(r.get("low"), c)
        if o <= 0:
            o = c
        if h <= 0:
            h = max(o, c)
        if lo <= 0:
            lo = min(o, c)
        prev = safe_float(r.get("pre_close") or r.get("preclose"), 0.0)
        raw_amt = safe_float(r.get("amount"), 0.0)
        if is_index:
            if raw_amt >= 1e10:
                amt_yi = round(raw_amt / 1e8, 2)
            elif raw_amt >= 1e6:
                amt_yi = round(raw_amt / 1e5, 2)
            else:
                amt_yi = round(raw_amt, 2)
        else:
            amt_yi = round(raw_amt / 1e8, 2)
        by_iso[iso] = {
            "iso": iso,
            "open": o,
            "high": max(h, o, c),
            "low": min(lo, o, c),
            "close": c,
            "prev_close": prev,
            "pct_chg": safe_float(r.get("pct_chg"), 0.0),
            "vol": safe_float(r.get("vol"), 0.0),
            "amount_yi": amt_yi,
        }
    parsed = [by_iso[k] for k in sorted(by_iso.keys())]
    for idx, bar in enumerate(parsed):
        if bar["prev_close"] <= 0:
            bar["prev_close"] = parsed[idx - 1]["close"] if idx > 0 else bar["open"]
        if bar["pct_chg"] == 0.0 and bar["prev_close"] > 0 and bar["close"] != bar["prev_close"]:
            bar["pct_chg"] = safe_pct_change(bar["close"], bar["prev_close"], 0.0)
    return parsed


def _fetch_real_meoz_kline_uncached(
    symbol: str,
    period: str,
    lookback_days: int,
    settings: Settings,
    db: DuckDBClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch 100% real multi-year daily / weekly / monthly bars from MeoZ."""
    if not settings.has_meoz_api_key():
        return []
    is_index = symbol in _KNOWN_INDEX_NAMES
    code6 = symbol.split(".")[0]
    if is_index:
        apiname = "indexdaily" if period == "day" else ("index_weekly" if period == "week" else "index_monthly")
        fields = "symbol,code,name,tradedate,open,high,low,close,pre_close,pct_chg,amount"
        query_symbol = symbol
    else:
        apiname = "daily" if period == "day" else ("weekly" if period == "week" else "monthly")
        fields = (
            "tradedate,symbol,name,open,high,low,close,pre_close,pct_chg,vol,amount"
            if period == "day"
            else "tradedate,symbol,name,open,high,low,close,pct_chg,vol,amount"
        )
        query_symbol = code6

    anchor_td = get_latest_real_trade_date(settings, db=db)
    try:
        end_dt = date.fromisoformat(anchor_td)
    except ValueError:
        end_dt = _cst_now().date()
    start_str = (end_dt - timedelta(days=lookback_days)).strftime("%Y%m%d")

    adapter = get_meoz_adapter(settings)
    try:
        rows = adapter.query(
            apiname,
            fields=fields,
            params={"symbols": query_symbol, "startdate": start_str},
            task_id=f"real-kline-{query_symbol}-{period}",
        )
        return _normalize_meoz_rows(rows, is_index=is_index)
    except MeoZError:
        return []
    finally:
        adapter.close()


def _hot_cache_key(sym: str, base_period: str, lookback_days: int) -> str:
    return f"pgc:kline:hot:{sym}:{base_period}:{lookback_days}"


def _stale_cache_key(sym: str, base_period: str) -> str:
    return f"pgc:kline:stale:{sym}:{base_period}"


def _is_entry_closed_final(bars: list[dict[str, Any]], today_cn: str, can_be_closed_final: bool, is_intraday: bool) -> bool:
    if not bars or is_intraday:
        return False
    latest_iso = str(bars[-1].get("iso") or "")[:10]
    if latest_iso < today_cn:
        return True
    return bool(can_be_closed_final)


def _fetch_real_meoz_kline(
    symbol: str,
    period: str,
    lookback_days: int,
    settings: Settings,
    *,
    db: DuckDBClient | None = None,
    force_refresh: bool = False,
) -> dict[str, Any] | None:
    """Resolve real MeoZ bars using Redis hot TTL (60s intraday / 12h closed) + Single-Flight."""
    if not settings.has_meoz_api_key():
        return None
    rt = get_redis_runtime(settings)
    is_intraday, can_be_closed_final, today_cn = _ashare_session_meta()
    ttl = _INTRADAY_TTL_SECONDS if is_intraday else _CLOSED_TTL_SECONDS
    hot_key = _hot_cache_key(symbol, period, lookback_days)
    stale_key = _stale_cache_key(symbol, period)

    bypass_hot = False
    if force_refresh:
        if rt.acquire_single_flight(f"pgc:kline:refresh_db:{symbol}:{period}", ttl_seconds=5.0):
            bypass_hot = True
    else:
        existing = rt.get_json(hot_key)
        if isinstance(existing, dict) and existing.get("bars"):
            if not is_intraday and can_be_closed_final and not existing.get("is_closed_final", False):
                bypass_hot = True
            else:
                return existing

    def _loader() -> dict[str, Any]:
        bars = _fetch_real_meoz_kline_uncached(symbol, period, lookback_days, settings, db=db)
        if not bars:
            return {}
        fetched_at = _cst_now().strftime("%Y-%m-%d %H:%M")
        closed_final = _is_entry_closed_final(bars, today_cn, can_be_closed_final, is_intraday)
        payload = {
            "bars": bars,
            "fetched_at": fetched_at,
            "is_closed_final": closed_final,
        }
        rt.set_json(stale_key, payload, ttl_seconds=_STALE_TTL_SECONDS)
        return payload

    sf_key = f"{hot_key}:f:{int(time.time() // 5)}" if bypass_hot else hot_key
    res = rt.single_flight(
        sf_key,
        _loader,
        ttl_seconds=ttl,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("bars")),
    )
    if isinstance(res, dict) and res.get("bars"):
        if bypass_hot:
            rt.set_json(hot_key, res, ttl_seconds=ttl)
        return res
    return None


def _load_duckdb_fallback_bars(db: DuckDBClient, sym: str, base_period: str) -> list[dict[str, Any]]:
    cached = db.fetchall_dicts(
        """
        SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
        FROM kline_cache
        WHERE UPPER(symbol) = ? AND period = ?
        ORDER BY trade_date ASC
        """,
        [sym, base_period],
    )
    bars = [{**r, "iso": str(r["iso"])[:10]} for r in cached if safe_float(r.get("close"), 0.0) > 0]

    snap_rows = db.fetchall_dicts(
        """
        SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
        FROM screener_daily_snapshot
        WHERE UPPER(symbol) = ?
        ORDER BY trade_date ASC
        """,
        [sym],
    )
    snap_bars = [{**r, "iso": str(r["iso"])[:10]} for r in snap_rows if safe_float(r.get("close"), 0.0) > 0]

    if base_period == "day":
        if not bars:
            bars = snap_bars
        elif snap_bars:
            last_iso = bars[-1]["iso"]
            newer = [r for r in snap_bars if r["iso"] > last_iso]
            if newer:
                bars = [*bars, *newer]
    elif not bars and snap_bars:
        bars = _aggregate_daily_to_period(snap_bars, base_period)
    elif not bars:
        day_cached = db.fetchall_dicts(
            """
            SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
            FROM kline_cache
            WHERE UPPER(symbol) = ? AND period = 'day'
            ORDER BY trade_date ASC
            """,
            [sym],
        )
        day_bars = [{**r, "iso": str(r["iso"])[:10]} for r in day_cached if safe_float(r.get("close"), 0.0) > 0]
        if day_bars:
            bars = _aggregate_daily_to_period(day_bars, base_period)

    if not bars:
        dq_rows = db.fetchall_dicts(
            """
            SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg,
                   turnover_yi AS amount_yi, turnover_yi * 10000 AS vol
            FROM daily_quotes
            WHERE UPPER(symbol) = ?
            ORDER BY trade_date ASC
            """,
            [sym],
        )
        dq_bars = [{**r, "iso": str(r["iso"])[:10]} for r in dq_rows if safe_float(r.get("close"), 0.0) > 0]
        bars = dq_bars if base_period == "day" else _aggregate_daily_to_period(dq_bars, base_period)

    return bars


def _slice_bars_to_range(bars: list[dict[str, Any]], lookback_days: int) -> list[dict[str, Any]]:
    if not bars:
        return []
    latest_iso = str(bars[-1]["iso"])[:10]
    try:
        cutoff_iso = (date.fromisoformat(latest_iso) - timedelta(days=lookback_days)).isoformat()
        sliced = [b for b in bars if str(b["iso"])[:10] >= cutoff_iso]
        return sliced or bars
    except ValueError:
        return bars


def get_universal_kline(
    db: DuckDBClient,
    symbol: str,
    period: str = "day",
    range_key: str = "1y",
    settings: Settings | None = None,
    *,
    force_refresh: bool = False,
    adjust: str = "qfq",
) -> dict[str, Any]:
    """Return 100% REAL multi-year K-line + MA5/10/20/60 + MACD + Chip Distribution without fake sine bars."""
    ensure_starter_directory(db)
    sym = normalize_symbol(symbol)
    cfg = settings or get_settings()
    period_norm = period if period in ("intraday", "day", "week", "month") else "day"
    base_period = "day" if period_norm == "intraday" else period_norm
    r_key = range_key if range_key in RANGE_LOOKBACK_DAYS else "1y"
    adjust_norm = adjust if adjust in ("qfq", "none") else "qfq"
    adj_applied = False

    if base_period == "week":
        lookback_days = max(1120, RANGE_LOOKBACK_DAYS[r_key])
    elif base_period == "month":
        lookback_days = max(2100, RANGE_LOOKBACK_DAYS[r_key])
    else:
        lookback_days = RANGE_LOOKBACK_DAYS[r_key]

    meta = db.fetchone_dict(
        "SELECT symbol, code, name, industry, market FROM stock_directory WHERE UPPER(symbol) = ?",
        [sym],
    )
    stock_name = _KNOWN_INDEX_NAMES.get(sym, "") or (str(meta["name"]) if meta else "")
    if not stock_name:
        fallback_nm = db.fetch_scalar(
            "SELECT name FROM screener_daily_snapshot WHERE UPPER(symbol) = ? ORDER BY trade_date DESC LIMIT 1",
            [sym],
        ) or db.fetch_scalar(
            "SELECT name FROM daily_quotes WHERE UPPER(symbol) = ? ORDER BY trade_date DESC LIMIT 1",
            [sym],
        )
        stock_name = str(fallback_nm) if fallback_nm else sym
    industry = (
        "核心指数"
        if sym in _KNOWN_INDEX_NAMES
        else (str(meta["industry"]) if meta and meta.get("industry") else "A股个股")
    )

    raw_bars: list[dict[str, Any]] = []
    data_origin = "unavailable"
    fetched_at: str | None = None
    is_closed_final = False
    stale_reason: str | None = None

    if cfg.has_meoz_api_key():
        live_pack = _fetch_real_meoz_kline(
            sym,
            base_period,
            lookback_days,
            cfg,
            db=db,
            force_refresh=force_refresh,
        )
        if live_pack and live_pack.get("bars"):
            raw_bars = list(live_pack["bars"])
            fetched_at = str(live_pack.get("fetched_at") or "") or None
            is_closed_final = bool(live_pack.get("is_closed_final", False))
            data_origin = "live"
            if not getattr(db, "read_only", False):
                db.executemany(
                    """
                    INSERT OR REPLACE INTO kline_cache
                    (symbol, period, trade_date, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            sym,
                            base_period,
                            date.fromisoformat(b["iso"]),
                            b["open"],
                            b["high"],
                            b["low"],
                            b["close"],
                            b["prev_close"],
                            b["pct_chg"],
                            b["vol"],
                            b["amount_yi"],
                        )
                        for b in raw_bars
                    ],
                )
        else:
            rt = get_redis_runtime(cfg)
            stale_pack = rt.get_json(_stale_cache_key(sym, base_period))
            if isinstance(stale_pack, dict) and stale_pack.get("bars"):
                raw_bars = list(stale_pack["bars"])
                if base_period == "day" and raw_bars:
                    last_iso = str(raw_bars[-1].get("iso") or "")[:10]
                    newer_snap = db.fetchall_dicts(
                        """
                        SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
                        FROM screener_daily_snapshot
                        WHERE UPPER(symbol) = ? AND trade_date > ?
                        ORDER BY trade_date ASC
                        """,
                        [sym, last_iso],
                    )
                    for r in newer_snap:
                        if safe_float(r.get("close"), 0.0) > 0:
                            raw_bars.append({**r, "iso": str(r["iso"])[:10]})
                fetched_at = str(stale_pack.get("fetched_at") or "") or None
                is_closed_final = bool(stale_pack.get("is_closed_final", False))
                data_origin = "cached"
                stale_reason = "upstream_timeout_or_empty"
            else:
                db_bars = _load_duckdb_fallback_bars(db, sym, base_period)
                if db_bars:
                    raw_bars = db_bars
                    data_origin = "cached"
                    stale_reason = "upstream_timeout_or_empty"
                else:
                    stale_reason = "no_data"
    else:
        db_bars = _load_duckdb_fallback_bars(db, sym, base_period)
        if db_bars:
            raw_bars = db_bars
            data_origin = "offline"
            is_closed_final = True
        else:
            data_origin = "unavailable"
            stale_reason = "offline_empty"

    raw_bars = _slice_bars_to_range(raw_bars, lookback_days)
    if not raw_bars:
        return {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": stock_name,
            "industry": industry,
            "period": period_norm,
            "range": r_key,
            "adjust_mode": adjust_norm,
            "adj_applied": False,
            "bar_count": 0,
            "data_origin": "unavailable",
            "intraday_available": False,
            "fetched_at": fetched_at,
            "is_closed_final": False,
            "latest_trade_date": None,
            "stale_reason": stale_reason,
            "quote": {
                "price": 0.0,
                "prevClose": 0.0,
                "open": 0.0,
                "high": 0.0,
                "low": 0.0,
                "pctChg": 0.0,
                "turnoverYi": 0.0,
                "volMult": 1.0,
                "ma5": 0.0,
                "ma10": 0.0,
                "ma20": 0.0,
                "ma60": 0.0,
                "dif": 0.0,
                "dea": 0.0,
                "macd": 0.0,
            },
            "bars": [],
            "intraday_bars": [],
            "chip_bins": [],
            "curated": None,
        }

    if adjust_norm == "qfq" and sym not in _KNOWN_INDEX_NAMES and cfg.has_meoz_api_key():
        try:
            factors = fetch_adj_factors(sym, str(raw_bars[0]["iso"])[:10], settings=cfg)
            if factors:
                raw_bars, adj_applied = apply_qfq_adjustment(raw_bars, factors)
        except Exception:
            adj_applied = False

    bars = _enrich_ohlc_with_indicators(raw_bars)
    latest_bar = bars[-1]
    prev_close = latest_bar["prev"] if latest_bar["prev"] > 0 else latest_bar["o"]
    latest_td = str(latest_bar["iso"])[:10]

    # 16-bin Chip Distribution (筹码分布) over last 60 trading bars
    recent_window = bars[-60:]
    low_all = min(b["l"] for b in recent_window)
    high_all = max(b["h"] for b in recent_window)
    span = max(0.01, high_all - low_all)
    n_bins = 16
    weights = [0.0] * n_bins
    for b in recent_window:
        tp = (b["h"] + b["l"] + b["c"]) / 3.0
        idx = min(n_bins - 1, max(0, int(((tp - low_all) / span) * n_bins)))
        weights[idx] += max(0.1, b["turnoverYi"] or 1.0)
    max_w = max(weights) if weights else 1.0
    chip_bins = [
        {"price": round(low_all + (i + 0.5) * (span / n_bins), 2), "weight": round(safe_div(w, max_w, 0.0), 3)}
        for i, w in enumerate(weights)
    ]

    return {
        "symbol": sym,
        "code": sym.split(".")[0],
        "name": stock_name,
        "industry": industry,
        "period": period_norm,
        "range": r_key,
        "adjust_mode": adjust_norm,
        "adj_applied": adj_applied,
        "bar_count": len(bars),
        "data_origin": data_origin,
        "intraday_available": False,
        "fetched_at": fetched_at,
        "is_closed_final": is_closed_final,
        "latest_trade_date": latest_td,
        "stale_reason": stale_reason,
        "quote": {
            "price": latest_bar["c"],
            "prevClose": round(prev_close, 2),
            "open": latest_bar["o"],
            "high": latest_bar["h"],
            "low": latest_bar["l"],
            "pctChg": latest_bar["pctChg"],
            "turnoverYi": latest_bar["turnoverYi"],
            "volMult": latest_bar["vMult"],
            "ma5": latest_bar["ma5"],
            "ma10": latest_bar["ma10"],
            "ma20": latest_bar["ma20"],
            "ma60": latest_bar["ma60"],
            "dif": latest_bar["dif"],
            "dea": latest_bar["dea"],
            "macd": latest_bar["macd"],
        },
        "bars": bars,
        "intraday_bars": [],
        "chip_bins": chip_bins,
        "curated": None,
    }
