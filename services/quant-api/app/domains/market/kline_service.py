"""Universal multi-period & multi-range K-Line, MACD & chip distribution service."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.connectors.meoz_flagship import apply_qfq_adjustment, fetch_adj_factors
from app.domains.market import sessions
from app.domains.market.chart_history import _enrich_ohlc_with_indicators, _load_duckdb_fallback_bars
from app.domains.market.chart_observations import normalize_rows
from app.domains.market.directory_service import (
    RANGE_LOOKBACK_DAYS,
    ensure_starter_directory,
    get_latest_real_trade_date,
    normalize_symbol,
)
from app.domains.market.minute_quotes import minute_snapshot
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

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

CHAN_FIXED_START = date(2015, 1, 1)
_STALE_TTL_SECONDS = 604800.0
_INTRADAY_TTL_SECONDS = 60.0
_CLOSED_TTL_SECONDS = 43200.0


def _cst_now() -> datetime:
    return sessions.now_cn()


def _ashare_session_meta() -> tuple[bool, bool, str]:
    now = _cst_now()
    today = now.date().isoformat()
    if not sessions.session_day(now.date()):
        return False, now.year in sessions.CONFIRMED, today
    minute = now.hour * 60 + now.minute
    return 555 <= minute < 905, minute >= 905, today


def _fetch_real_meoz_kline_uncached(
    symbol: str,
    period: str,
    lookback_days: int | date,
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

    if isinstance(lookback_days, date):
        start = lookback_days
    else:
        try:
            end_dt = date.fromisoformat(get_latest_real_trade_date(settings, db=db))
        except ValueError:
            end_dt = _cst_now().date()
        start = end_dt - timedelta(days=lookback_days)
    start_str = start.strftime("%Y%m%d")

    adapter = get_meoz_adapter(settings)
    try:
        rows = adapter.query(
            apiname,
            fields=fields,
            params={"symbols": query_symbol, "startdate": start_str},
            task_id=f"real-kline-{query_symbol}-{period}",
        )
        return normalize_rows(rows, is_index=is_index, symbol=symbol, through=_cst_now().date())
    except MeoZError:
        return []
    finally:
        adapter.close()


def _hot_cache_key(sym: str, base_period: str, lookback_days: int | date) -> str:
    return f"pgc:kline:hot:{sym}:{base_period}:{lookback_days}"


def _stale_cache_key(sym: str, base_period: str) -> str:
    return f"pgc:kline:stale:{sym}:{base_period}"


def _is_entry_closed_final(bars: list[dict[str, Any]], today_cn: str, can_be_closed_final: bool, is_intraday: bool) -> bool:
    if not bars or is_intraday:
        return False
    day = date.fromisoformat(today_cn)
    last = str(bars[-1].get("iso") or "")[:10]
    if day.year not in sessions.CONFIRMED:
        return False
    expected = today_cn if can_be_closed_final and sessions.session_day(day) else sessions.prior_session(today_cn)
    return last == expected


def _fetch_real_meoz_kline(
    symbol: str,
    period: str,
    lookback_days: int | date,
    settings: Settings,
    *,
    db: DuckDBClient | None = None,
    force_refresh: bool = False,
    cache_writes: bool = True,
) -> dict[str, Any] | None:
    """Resolve real MeoZ bars using Redis hot TTL (60s intraday / 12h closed) + Single-Flight."""
    if not settings.has_meoz_api_key():
        return None
    rt = get_redis_runtime(settings)
    is_intraday, can_be_closed_final, today_cn = _ashare_session_meta()
    # A 12-hour pre-open entry must not survive the first request after the opening auction.
    phase = "open" if is_intraday else "close" if can_be_closed_final else "before"
    if phase == "close" and sessions.session_day(date.fromisoformat(today_cn)) and _cst_now().hour == 15:
        phase = "settling"
    ttl = _INTRADAY_TTL_SECONDS if phase in {"open", "settling"} else _CLOSED_TTL_SECONDS
    hot_key = f"{_hot_cache_key(symbol, period, lookback_days)}:{today_cn}:{phase}"
    stale_key = _stale_cache_key(symbol, period)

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
            "is_current": closed_final or (is_intraday and bars[-1]["iso"] == today_cn),
        }
        if cache_writes:
            # Hot keys are range-specific. Compare the shared history again under the
            # memory lock / Redis WATCH and remerge on conflict. Never write unconditionally.
            for _ in range(3):
                cached = rt.get_json(stale_key)
                previous = (cached.get("bars") or []) if isinstance(cached, dict) else []
                history = {b["iso"]: b for b in previous if isinstance(b, dict) and b.get("iso")}
                history.update({b["iso"]: b for b in bars})
                merged = dict(payload, bars=[history[d] for d in sorted(history)])
                if rt.set_json_if(stale_key, merged, _STALE_TTL_SECONDS, lambda v, old=cached: v == old):
                    break
            if force_refresh:
                rt.set_json(hot_key, payload, ttl_seconds=ttl)
        return payload

    if not cache_writes:
        # Single-flight takes a distributed lock and writes the hot key, even on a GET.
        cached = None if force_refresh else rt.get_json(hot_key)
        fallback = cached if isinstance(cached, dict) and cached.get("bars") else None
        # A prior all-history chart can have cached an older print for this very session.
        if fallback and phase not in {"open", "settling"}:
            return fallback
        return _loader() or fallback

    # Coalesce simultaneous forced requests per window, never return the stale hot
    # value to a second reader while the first refresh is still in flight.
    res = rt.single_flight(
        f"{hot_key}:refresh" if force_refresh else hot_key,
        _loader,
        ttl_seconds=1 if force_refresh else ttl,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("bars")),
    )
    if isinstance(res, dict) and res.get("bars"):
        return res
    return None


def visible_range(bars: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """The indicator warm-up is independent of the requested calendar window."""
    if not bars or key == "all":
        return bars
    latest = date.fromisoformat(str(bars[-1]["iso"])[:10])
    months = {"6m": 6, "1y": 12, "3y": 36}[key]
    year, month = divmod(latest.year * 12 + latest.month - 1 - months, 12)
    cutoff = date(year, month + 1, min(latest.day, monthrange(year, month + 1)[1]))
    return [b for b in bars if str(b["iso"])[:10] >= cutoff.isoformat()]


def load_kline_raw_bars(
    db: DuckDBClient,
    symbol: str,
    period: str = "day",
    range_key: str = "1y",
    settings: Settings | None = None,
    *,
    cache_writes: bool = False,
    stable_history: bool = False,
    force_refresh: bool = False,
    adjust: str = "qfq",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Keep the warm-up history and displayed window on one price basis."""
    if cache_writes:
        ensure_starter_directory(db)
    sym = normalize_symbol(symbol)
    cfg = settings or get_settings()
    period_norm = period if period in ("intraday", "day", "week", "month") else "day"
    base_period = "day" if period_norm == "intraday" else period_norm
    r_key = range_key if range_key in RANGE_LOOKBACK_DAYS else "1y"
    adjust_norm = "none" if period_norm == "intraday" or adjust == "none" else "qfq"
    adj_applied = False

    # Pull sufficient earlier candles to compute full moving averages even on short ranges.
    extra = {"day": 112, "week": 460, "month": 1900}[base_period]
    # A rolling seed changes inclusion, fractals and every later confirmed stroke.
    lookback_days = CHAN_FIXED_START if stable_history or r_key == "all" else RANGE_LOOKBACK_DAYS[r_key] + extra

    meta = db.fetchone_dict(
        "SELECT symbol, code, name, industry, market FROM stock_directory WHERE UPPER(symbol) = ?",
        [sym],
    )
    stock_name = _KNOWN_INDEX_NAMES.get(sym, "") or (str(meta["name"]) if meta else "")
    if not stock_name and not as_of:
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

    if as_of:
        # Dated research must never fetch a current quote or apply later adjustments.
        raw_bars = _load_duckdb_fallback_bars(db, sym, base_period, as_of=as_of)
        data_origin = "offline" if raw_bars else "unavailable"
        adjust_norm = "none"
    elif cfg.has_meoz_api_key():
        live_pack = _fetch_real_meoz_kline(
            sym,
            base_period,
            lookback_days,
            cfg,
            db=db,
            force_refresh=force_refresh,
            cache_writes=cache_writes,
        )
        if live_pack and live_pack.get("bars"):
            raw_bars = list(live_pack["bars"])
            fetched_at = str(live_pack.get("fetched_at") or "") or None
            is_closed_final = bool(live_pack.get("is_closed_final", False))
            data_origin = "live" if live_pack.get("is_current") else "cached"
            if data_origin == "cached":
                stale_reason = "previous_session"
            if cache_writes and not getattr(db, "read_only", False):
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
            stale = stale_pack.get("bars") if isinstance(stale_pack, dict) else None
            raw_bars = _load_duckdb_fallback_bars(db, sym, base_period, stale)
            if raw_bars:
                # The combined observation set has no single verified receipt or closing stamp.
                data_origin = "cached"
                stale_reason = "upstream_timeout_or_empty"
            else:
                stale_reason = "no_data"
    else:
        db_bars = _load_duckdb_fallback_bars(db, sym, base_period)
        if db_bars:
            raw_bars = db_bars
            data_origin = "offline"
        else:
            data_origin = "unavailable"
            stale_reason = "offline_empty"

    if raw_bars and period_norm != "intraday" and adjust_norm == "qfq" and sym not in _KNOWN_INDEX_NAMES and cfg.has_meoz_api_key():
        try:
            # Sparse factors may have no observation between the short chart's first bar
            # and the next corporate action. Look up the same prior factor for both reads.
            factor_start = min(CHAN_FIXED_START.isoformat(), str(raw_bars[0]["iso"])[:10])
            factors = fetch_adj_factors(sym, factor_start, settings=cfg, cache_writes=cache_writes)
            if factors:
                original = raw_bars
                raw_bars, adj_applied = apply_qfq_adjustment(original, factors)
                # Only changes on the displayed prices determine the chart's adjustment badge.
                if adj_applied and r_key != "all":
                    start = len(raw_bars) - len(visible_range(raw_bars, r_key))
                    adj_applied = any(
                        original[i][field] != raw_bars[i][field]
                        for i in range(start, len(raw_bars)) for field in ("open", "high", "low", "close")
                    )
        except Exception:
            adj_applied = False

    return dict(
        symbol=sym, code=sym.split(".")[0], name=stock_name, industry=industry, period=period_norm,
        range=r_key, adjust_mode=adjust_norm, adj_applied=adj_applied,
        data_origin=data_origin if raw_bars else "unavailable", fetched_at=fetched_at,
        is_closed_final=is_closed_final, stale_reason=stale_reason,
        latest_trade_date=str(raw_bars[-1]["iso"])[:10] if raw_bars else None,
        raw_bars=raw_bars, visible_bars=visible_range(raw_bars, r_key),
    )


def get_universal_kline(
    db: DuckDBClient,
    symbol: str,
    period: str = "day",
    range_key: str = "1y",
    settings: Settings | None = None,
    *,
    force_refresh: bool = False,
    adjust: str = "qfq",
    as_of: str | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    meta = load_kline_raw_bars(db, symbol, period, range_key, cfg, cache_writes=True,
                               force_refresh=force_refresh, adjust=adjust, as_of=as_of)
    raw_bars, visible = meta.pop("raw_bars"), meta.pop("visible_bars")
    if not raw_bars:
        return {
            **meta, "bar_count": 0, "intraday_available": False,
            "quote": {
                "price": 0.0,
                "prevClose": 0.0,
                "open": 0.0,
                "high": 0.0,
                "low": 0.0,
                "pctChg": 0.0,
                "turnoverYi": 0.0,
                "turnoverKnown": False,
                "volMult": None,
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

    sym, period_norm = meta["symbol"], meta["period"]
    bars = _enrich_ohlc_with_indicators(raw_bars)[-len(visible):]
    latest_bar = bars[-1]
    prev_close = latest_bar["prev"]
    latest_td = str(latest_bar["iso"])[:10]
    points = []
    if period_norm == "intraday" and not as_of and not cfg.allow_market_demo_seed():
        points = minute_snapshot(db, sym, latest_td, safe_float(raw_bars[-1].get("prev_close")))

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
        weights[idx] += max(0.0, b["turnoverYi"])
    max_w = max(weights) if weights else 1.0
    chip_bins = [
        {"price": round(low_all + (i + 0.5) * (span / n_bins), 2), "weight": round(safe_div(w, max_w, 0.0), 3)}
        for i, w in enumerate(weights)
    ] if max_w > 0 else []

    return {
        **meta, "bar_count": len(bars), "intraday_available": bool(points),
        "quote": {
            "price": latest_bar["c"],
            "prevClose": round(prev_close, 2),
            "open": latest_bar["o"],
            "high": latest_bar["h"],
            "low": latest_bar["l"],
            "pctChg": latest_bar["pctChg"],
            "turnoverYi": latest_bar["turnoverYi"],
            "turnoverKnown": latest_bar["turnoverKnown"],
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
        "intraday_bars": points,
        "chip_bins": chip_bins,
        "curated": None,
    }
