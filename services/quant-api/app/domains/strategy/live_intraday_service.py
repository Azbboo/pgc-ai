"""Real-time intraday MeoZ limit_pool & snapshot overlay for Strategy Arena."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter, normalize_limit_pool_rows
from app.engines.strategy_arena import MarketHistoryBundle
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import fmt_hhmm, normalize_symbol
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change


def _cst_now() -> datetime:
    return datetime.now(UTC) + timedelta(hours=8)


def is_ashare_intraday_session(now: datetime | None = None) -> bool:
    """Return True during A-share live trading & post-close settlement window (09:15~15:10 CST, Mon-Fri)."""
    cn = now or _cst_now()
    if cn.weekday() >= 5:
        return False
    hhmm = cn.hour * 60 + cn.minute
    return (9 * 60 + 15) <= hhmm <= (15 * 60 + 10)


def _fetch_live_limit_pool_cached(
    settings: Settings,
    today_cn: str,
    *,
    force_refresh: bool = False,
) -> dict[str, Any] | None:
    """Fetch today's real-time MeoZ `limit_pool` with a 20s Redis single-flight cache."""
    rt = get_redis_runtime(settings)
    hot_key = f"pgc:strategy:live_limit_pool:{today_cn}"
    if not force_refresh:
        existing = rt.get_json(hot_key)
        if isinstance(existing, dict) and existing.get("limits"):
            return existing

    def _loader() -> dict[str, Any]:
        adapter = get_meoz_adapter(settings)
        try:
            raw_rows = adapter.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": today_cn.replace("-", ""), "type": ["u", "d", "ub"]},
                task_id=f"live-lp-{today_cn}",
            )
            rows = normalize_limit_pool_rows(raw_rows)
        except MeoZError:
            return {}
        finally:
            adapter.close()

        if not rows:
            return {}

        limits: dict[str, dict[str, Any]] = {}
        for r in rows:
            sym = normalize_symbol(str(r.get("symbol") or "")).upper()
            if not sym:
                continue
            limits[sym] = {
                "symbol": sym,
                "name": str(r.get("name") or sym)[:32],
                "limit_type": str(r.get("type") or "u").lower()[:8],
                "is_break": bool(r.get("is_break")),
                "limit_times": int(safe_float(r.get("limit_times"), 1)),
                "fd_amount_yi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                "first_time": fmt_hhmm(str(r.get("first_time") or "")) or "15:00",
                "open_times": int(safe_float(r.get("open_times"), 0)),
                "close": round(safe_float(r.get("close"), 0.0), 2),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
            }

        if not limits:
            return {}

        return {
            "trade_date": today_cn,
            "fetched_at": _cst_now().strftime("%H:%M:%S"),
            "limits": limits,
        }

    sf_key = f"{hot_key}:f:{int(time.time() // 3)}" if force_refresh else hot_key
    res = rt.single_flight(
        sf_key,
        _loader,
        ttl_seconds=20.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("limits")),
    )
    if isinstance(res, dict) and res.get("limits"):
        if force_refresh:
            rt.set_json(hot_key, res, ttl_seconds=20.0)
        return res
    return None


def _fetch_live_daily_cached(
    settings: Settings,
    today_cn: str,
    *,
    force_refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Best-effort 30s Redis cached intraday full-market `daily` snapshot for accurate open/low/prev_close."""
    rt = get_redis_runtime(settings)
    hot_key = f"pgc:strategy:live_daily:{today_cn}"
    if not force_refresh:
        existing = rt.get_json(hot_key)
        if isinstance(existing, dict) and existing.get("bars"):
            return dict(existing["bars"])

    def _loader() -> dict[str, Any]:
        adapter = get_meoz_adapter(settings)
        try:
            rows = adapter.query(
                "daily",
                fields="tradedate,symbol,name,open,high,low,close,pre_close,pct_chg,vol,amount",
                params={"tradedate": today_cn.replace("-", "")},
                task_id=f"live-daily-{today_cn}",
            )
        except MeoZError:
            return {}
        finally:
            adapter.close()

        if not rows:
            return {}

        bars: dict[str, dict[str, Any]] = {}
        for r in rows:
            c = safe_float(r.get("close"), 0.0)
            if c <= 0:
                continue
            sym = normalize_symbol(str(r.get("symbol") or "")).upper()
            if not sym:
                continue
            pre = safe_float(r.get("pre_close") or r.get("preclose"), c)
            bars[sym] = {
                "trade_date": today_cn,
                "symbol": sym,
                "name": str(r.get("name") or sym)[:32],
                "open": safe_float(r.get("open"), c),
                "high": safe_float(r.get("high"), c),
                "low": safe_float(r.get("low"), c),
                "close": c,
                "prev_close": pre,
                "pct_chg": round(safe_float(r.get("pct_chg"), safe_pct_change(c, pre)), 2),
                "vol": safe_float(r.get("vol"), 0.0),
                "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 3),
            }
        return {"trade_date": today_cn, "bars": bars} if bars else {}

    sf_key = f"{hot_key}:f:{int(time.time() // 5)}" if force_refresh else hot_key
    res = rt.single_flight(
        sf_key,
        _loader,
        ttl_seconds=30.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("bars")),
    )
    if isinstance(res, dict) and res.get("bars"):
        if force_refresh:
            rt.set_json(hot_key, res, ttl_seconds=30.0)
        return dict(res["bars"])
    return {}


def overlay_live_intraday_data(
    bundle: MarketHistoryBundle,
    *,
    settings: Settings | None = None,
    force_refresh: bool = False,
    target_trade_date: str | None = None,
) -> tuple[MarketHistoryBundle, dict[str, Any], list[dict[str, Any]]]:
    """Overlay real-time intraday `limit_pool` & bars onto a shallow copy of `bundle` without DuckDB writes."""
    cfg = settings or get_settings()
    cn_now = _cst_now()
    today_cn = cn_now.date().isoformat()
    trading_session = is_ashare_intraday_session(cn_now)

    eff_bundle = bundle
    is_live = False
    updated_at = ""
    data_source = "收盘行情快照"

    if target_trade_date is None and cfg.has_meoz_api_key() and (trading_session or force_refresh):
        live_lp = _fetch_live_limit_pool_cached(cfg, today_cn, force_refresh=force_refresh)
        if live_lp and isinstance(live_lp.get("limits"), dict):
            live_td = str(live_lp.get("trade_date") or today_cn)[:10]
            live_limits: dict[str, dict[str, Any]] = dict(live_lp["limits"])
            live_bars_map = _fetch_live_daily_cached(cfg, live_td, force_refresh=force_refresh)

            dates = list(bundle.dates)
            if live_td not in bundle.date_to_idx:
                dates = sorted(set(dates) | {live_td})
            date_to_idx = {d: i for i, d in enumerate(dates)}

            limits_by_date = dict(bundle.limits_by_date)
            limits_by_date[live_td] = live_limits

            bars_by_date = dict(bundle.bars_by_date)
            bars_by_sym = dict(bundle.bars_by_sym)

            if live_bars_map:
                bars_by_date[live_td] = list(live_bars_map.values())
                for sym, bar in live_bars_map.items():
                    sym_hist = dict(bars_by_sym.get(sym, {}))
                    sym_hist[live_td] = bar
                    bars_by_sym[sym] = sym_hist
            elif live_td not in bars_by_date:
                # Synthesize minimal bars from live_limits when full daily snapshot is temporarily unavailable
                synth_bars: list[dict[str, Any]] = []
                for sym, lp in live_limits.items():
                    c = safe_float(lp.get("close"), 0.0)
                    pct = safe_float(lp.get("pct_chg"), 0.0)
                    denom = 1.0 + pct / 100.0
                    prev_c = round(c / denom, 2) if denom > 0 and c > 0 else c
                    bar = {
                        "trade_date": live_td,
                        "symbol": sym,
                        "name": str(lp.get("name") or sym),
                        "open": prev_c,
                        "high": c,
                        "low": prev_c,
                        "close": c,
                        "prev_close": prev_c,
                        "pct_chg": pct,
                        "vol": 0.0,
                        "amount_yi": safe_float(lp.get("amount_yi"), 0.0),
                    }
                    synth_bars.append(bar)
                    sym_hist = dict(bars_by_sym.get(sym, {}))
                    sym_hist[live_td] = bar
                    bars_by_sym[sym] = sym_hist
                bars_by_date[live_td] = synth_bars

            pulse_by_date = dict(bundle.pulse_by_date)
            sealed_u = sum(1 for lp in live_limits.values() if lp.get("limit_type") == "u" and not lp.get("is_break"))
            broken_u = sum(1 for lp in live_limits.values() if lp.get("limit_type") == "u" and bool(lp.get("is_break")))
            dt_cnt = sum(1 for lp in live_limits.values() if lp.get("limit_type") == "d" and not lp.get("is_break"))
            seal_rate = round(safe_div(sealed_u, max(1, sealed_u + broken_u), 0.75) * 100.0, 1) if (sealed_u + broken_u) > 0 else 75.0
            base_pulse = dict(pulse_by_date.get(live_td) or (pulse_by_date.get(bundle.dates[-1]) if bundle.dates else {}) or {})
            live_temp = round(
                clamp(
                    32.0 + min(38.0, sealed_u * 0.48) + (seal_rate - 65.0) * 0.35 - min(25.0, dt_cnt * 0.9),
                    8.0,
                    99.0,
                ),
                1,
            )
            base_pulse.update(
                {
                    "td": live_td,
                    "limit_up_cnt": sealed_u,
                    "limit_down_cnt": dt_cnt,
                    "seal_rate": seal_rate,
                    "sentiment_temp": live_temp,
                }
            )
            pulse_by_date[live_td] = base_pulse

            eff_bundle = MarketHistoryBundle(
                dates=dates,
                date_to_idx=date_to_idx,
                bars_by_date=bars_by_date,
                bars_by_sym=bars_by_sym,
                limits_by_date=limits_by_date,
                industry_map=bundle.industry_map,
                pulse_by_date=pulse_by_date,
                lhb_by_date=bundle.lhb_by_date,
                hot_by_date=bundle.hot_by_date,
                emotion_by_date=bundle.emotion_by_date,
                valuation_by_date=bundle.valuation_by_date,
                theme_flow_by_date=bundle.theme_flow_by_date,
                symbol_themes_by_date=bundle.symbol_themes_by_date,
                auction_by_date=bundle.auction_by_date,
                fd_frames_by_date=bundle.fd_frames_by_date,
                seat_winrate_map=bundle.seat_winrate_map,
                benchmark_by_date=bundle.benchmark_by_date,
                etf_flow_by_date=bundle.etf_flow_by_date,
                capital_flow_by_date=bundle.capital_flow_by_date,
                fundamental_risk_by_sym=bundle.fundamental_risk_by_sym,
                sector_universe_by_date=bundle.sector_universe_by_date,
                symbol_sectors_by_date=bundle.symbol_sectors_by_date,
            )
            is_live = True
            updated_at = str(live_lp.get("fetched_at") or cn_now.strftime("%H:%M:%S"))
            data_source = "盘中实时打板池"

    latest_td = (
        target_trade_date
        if (target_trade_date and target_trade_date in eff_bundle.date_to_idx)
        else (eff_bundle.dates[-1] if eff_bundle.dates else "")
    )
    lims = eff_bundle.limits_by_date.get(latest_td, {}) if latest_td else {}
    fb_sealed: list[dict[str, Any]] = []
    fb_broken: list[dict[str, Any]] = []
    sealed_u = 0
    broken_u = 0

    for lp in lims.values():
        nm = str(lp.get("name") or "")
        if "ST" in nm.upper() or "退" in nm:
            continue
        if lp.get("limit_type") != "u":
            continue
        is_brk = bool(lp.get("is_break"))
        ltimes = int(lp.get("limit_times") or 0)
        if is_brk:
            broken_u += 1
            if ltimes <= 1:
                fb_broken.append(lp)
        else:
            sealed_u += 1
            if ltimes == 1:
                fb_sealed.append(lp)

    fb_total = len(fb_sealed) + len(fb_broken)
    fb_brk_rate = round(safe_div(len(fb_broken), fb_total, 0.0) * 100.0, 1) if fb_total > 0 else 0.0

    pulse_today = eff_bundle.pulse_by_date.get(latest_td) if latest_td else None
    if (sealed_u + broken_u) > 0 and broken_u > 0:
        mkt_brk_rate = round(safe_div(broken_u, sealed_u + broken_u, 0.0) * 100.0, 1)
    elif pulse_today and pulse_today.get("seal_rate") is not None:
        mkt_brk_rate = round(max(0.0, 100.0 - safe_float(pulse_today.get("seal_rate"), 75.0)), 1)
    else:
        mkt_brk_rate = 0.0

    fb_broken.sort(key=lambda x: (-safe_float(x.get("amount_yi"), 0.0), -int(x.get("open_times") or 0)))
    broken_alerts: list[dict[str, Any]] = []
    for lp in fb_broken[:12]:
        sym = str(lp["symbol"])
        pct_c = round(safe_float(lp.get("pct_chg"), 0.0), 2)
        open_t = max(1, int(lp.get("open_times") or 1))
        amt = round(safe_float(lp.get("amount_yi"), 0.0), 2)
        ftime = str(lp.get("first_time") or "—")[:5] or "—"
        broken_alerts.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(lp.get("name") or sym),
                "industry": eff_bundle.industry_map.get(sym, "A股"),
                "price": round(safe_float(lp.get("close"), 0.0), 2),
                "pct_chg": pct_c,
                "first_time": ftime,
                "open_times": open_t,
                "amount_yi": amt,
                "status": "盘中炸板",
                "risk_note": f"原 {ftime} 首封后炸板未回封（开板 {open_t} 次，现 {pct_c:+.2f}%），防接飞刀",
            }
        )

    live_status = {
        "is_live": is_live,
        "is_trading_session": trading_session,
        "data_source": data_source,
        "updated_at": updated_at or latest_td,
        "refresh_interval_sec": 20,
        "first_board_sealed_cnt": len(fb_sealed),
        "first_board_broken_cnt": len(fb_broken),
        "first_board_break_rate": fb_brk_rate,
        "market_break_rate": mkt_brk_rate,
        "break_tide_warning": mkt_brk_rate >= 35.0,
    }
    return eff_bundle, live_status, broken_alerts
