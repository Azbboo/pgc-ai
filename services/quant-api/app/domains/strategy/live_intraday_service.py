"""Real-time intraday MeoZ limit_pool & snapshot overlay for Strategy Arena."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from datetime import datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter, normalize_limit_pool_rows
from app.domains.market import sessions
from app.domains.market.live_cycle import intraday_pulse, live_bar, matches_day
from app.domains.market.sessions import session_day
from app.domains.strategy.intraday_projection import project_intraday_bars, with_previous_day
from app.engines.strategy_arena import MarketHistoryBundle
from app.engines.strategy_arena.observed import market_break_rate
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import fmt_hhmm, normalize_symbol
from app.utils.math_safe import safe_div, safe_float


def _cst_now() -> datetime:
    return sessions.now_cn()


def _local(value: datetime) -> datetime:
    return value.astimezone(sessions.CN).replace(tzinfo=None) if value.tzinfo else value


def observation_cutoff(start: datetime, realtime: bool) -> datetime:
    """Advance a live read through completion only within its starting session."""
    if not realtime:
        return start
    end = _cst_now()
    a, b = _local(start), _local(end)
    if a.date() != b.date() or b <= a:
        return start
    for boundary in ("09:25", "09:30", "11:30", "13:00", "15:00", "15:02"):
        if a.strftime("%H:%M") < boundary <= b.strftime("%H:%M"):
            return start
    return end


def _visible(snapshot: dict[str, Any], day: str, cutoff: datetime, *, pool: bool = False) -> bool:
    if snapshot.get("trade_date", day) != day:
        return False
    stamp = snapshot.get("observed_at")
    if pool and stamp is None and snapshot.get("fetched_at"):
        stamp = f"{day}T{snapshot['fetched_at']}"
    if not isinstance(stamp, str) or len(stamp) < 19:
        return False
    try:
        when = _local(datetime.fromisoformat(stamp))
    except ValueError:
        return False
    return when.date().isoformat() == day and when <= _local(cutoff)


def is_ashare_intraday_session(now: datetime | None = None) -> bool:
    """Return True during A-share live trading window (09:15 until 15:00 CST, Mon-Fri)."""
    cn = now or _cst_now()
    if not session_day(cn.date()):
        return False
    hhmm = cn.hour * 60 + cn.minute
    return (9 * 60 + 15) <= hhmm < 15 * 60


def _fetch_live_limit_pool_cached(
    settings: Settings,
    today_cn: str,
    *,
    force_refresh: bool = False,
    cache_only: bool = False,
    cutoff_cn: datetime | None = None,
) -> dict[str, Any] | None:
    """Fetch today's real-time MeoZ `limit_pool` with a 20s Redis single-flight cache."""
    rt = get_redis_runtime(settings)
    hot_key = f"pgc:strategy:live_limit_pool:v2:{today_cn}"
    if not force_refresh:
        existing = rt.get_json(hot_key)
        if isinstance(existing, dict) and existing.get("limits"):
            return existing if _visible(existing, today_cn, cutoff_cn or _cst_now(), pool=True) else None
    if cache_only:
        return None

    def _loader() -> dict[str, Any]:
        adapter = get_meoz_adapter(settings)
        try:
            raw_rows = adapter.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": today_cn.replace("-", ""), "type": ["u", "d", "ub"]},
                task_id=f"live-lp-{today_cn}",
            )
            rows = normalize_limit_pool_rows([
                row for row in raw_rows if matches_day(row, today_cn)
                and str(row.get("type") or row.get("limit_type") or "").lower() in {"u", "d", "ub"}
            ])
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
                "first_time": fmt_hhmm(str(r.get("first_time") or "")) or "",
                "open_times": int(n) if (n := safe_float(r.get("open_times"), -1)) >= 0 else None,
                "close": round(safe_float(r.get("close"), 0.0), 2),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
            }

        if not limits:
            return {}

        observed = _local(_cst_now())
        return {
            "trade_date": today_cn, "observed_at": observed.isoformat(),
            "fetched_at": observed.strftime("%H:%M:%S"),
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
        return res if _visible(res, today_cn, cutoff_cn or _cst_now(), pool=True) else None
    return None


def _fetch_live_daily_cached(
    settings: Settings,
    today_cn: str,
    *,
    force_refresh: bool = False,
    cache_only: bool = False,
    cutoff_cn: datetime | None = None,
    realtime: bool = False,
    opening_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Best-effort 30s Redis cached intraday full-market `daily` snapshot for accurate open/low/prev_close."""
    rt = get_redis_runtime(settings)
    hot_key = f"pgc:strategy:live_daily:v2:{today_cn}"

    def _bars(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
        cutoff = observation_cutoff(cutoff_cn, realtime) if cutoff_cn else _cst_now()
        if not _visible(snapshot, today_cn, cutoff):
            return {}
        if opening_quotes is not None:
            opening_quotes.update(snapshot.get("opening_quotes") or {})
        return dict(snapshot.get("bars") or {})

    if not force_refresh:
        existing = rt.get_json(hot_key)
        if isinstance(existing, dict) and existing.get("bars"):
            return _bars(existing)
    if cache_only:
        return {}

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
        opening: dict[str, dict[str, Any]] = {}
        for row in rows:
            if bar := live_bar(row, today_cn):
                bars[bar["symbol"]] = bar
            elif (matches_day(row, today_cn) and safe_float(row.get("open")) > 0
                  and safe_float(row.get("close")) <= 0):
                # A genuine uncrossing price can arrive before any continuous-session bar.
                # Keep it separate from candles and the market-wide pulse.
                sym = normalize_symbol(str(row.get("symbol") or ""))
                if sym:
                    opening[sym] = {
                        "symbol": sym, "trade_date": today_cn, "open": safe_float(row["open"]),
                        "prev_close": safe_float(row.get("pre_close")), "name": row.get("name"),
                    }
        return {"trade_date": today_cn, "bars": bars, "opening_quotes": opening,
                "observed_at": _local(_cst_now()).isoformat()} if bars or opening else {}

    sf_key = f"{hot_key}:f:{int(time.time() // 5)}" if force_refresh else hot_key
    res = rt.single_flight(
        sf_key,
        _loader,
        ttl_seconds=30.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("bars")),
    )
    if isinstance(res, dict):
        if force_refresh and res.get("bars"):
            rt.set_json(hot_key, res, ttl_seconds=30.0)
        return _bars(res)
    return {}


def _bars_fingerprint(bars: dict[str, dict[str, Any]]) -> str:
    digest = hashlib.blake2b(digest_size=16)
    fields = ("vol", "amount_yi", "open", "high", "low", "close", "prev_close", "pct_chg")
    for symbol, bar in sorted(bars.items()):
        values = tuple(safe_float(bar.get(key)) for key in fields)
        digest.update(repr((symbol, values)).encode())
    return digest.hexdigest()


def intraday_inputs(bundle: MarketHistoryBundle, live_td: str) -> dict[str, Any]:
    fallback_fields = ("valuation_by_date", "sector_universe_by_date", "symbol_sectors_by_date")
    # The historical cache may already contain an end-of-day refresh for this date.
    daily = (*fallback_fields, "lhb_by_date", "hot_by_date", "seat_profiles_by_date", "cross_strength_by_date",
             "etf_flow_by_date", "capital_flow_by_date", "benchmark_by_date", "theme_flow_by_date",
             "symbol_themes_by_date", "opening_etf_ranks")
    published = {key: {d: v for d, v in getattr(bundle, key).items() if d < live_td} for key in daily}
    originals = {k: published[k] for k in fallback_fields}
    overlays = {**published, **{k: with_previous_day(v, live_td) for k, v in originals.items()}}
    return dict(decision_anchor="", scan_dna_cache=None, intraday_day=live_td, intraday_fallbacks={live_td: originals}, **overlays)


def overlay_live_intraday_data(
    bundle: MarketHistoryBundle,
    *,
    settings: Settings | None = None,
    force_refresh: bool = False,
    target_trade_date: str | None = None,
    timeline_capture: bool = False,
    now_cn: datetime | None = None,
    realtime: bool | None = None,
    opening_quotes: dict[str, dict[str, Any]] | None = None,
) -> tuple[MarketHistoryBundle, dict[str, Any], list[dict[str, Any]]]:
    """Overlay real-time intraday `limit_pool` & bars onto a shallow copy of `bundle` without DuckDB writes."""
    cfg = settings or get_settings()
    cn_now = now_cn or _cst_now()
    if realtime is None:
        realtime = now_cn is None
    today_cn = cn_now.date().isoformat()
    trading_session = is_ashare_intraday_session(cn_now)

    eff_bundle = bundle
    pace = 1.0
    bars_fingerprint = ""
    is_live = False
    updated_at = ""
    data_source = "收盘行情快照"

    today_request = target_trade_date in (None, today_cn)
    # Only the timeline worker may record a closing print during its settlement grace period.
    closing_tick = (timeline_capture and cn_now.hour == 15 and cn_now.minute < 2
                    and session_day(cn_now.date()))
    if today_request and (cn_now.hour < 15 or closing_tick) and today_cn in bundle.date_to_idx:
        # Even a cache-only request must not expose a closing print or a cached final limit pool.
        eff_bundle = replace(
            bundle, **intraday_inputs(bundle, today_cn),
            bars_by_date={**bundle.bars_by_date, today_cn: []},
            bars_by_sym={sym: {d: v for d, v in rows.items() if d != today_cn} if today_cn in rows else rows
                         for sym, rows in bundle.bars_by_sym.items()},
            **{k: {d: v for d, v in getattr(bundle, k).items() if d < today_cn}
               for k in ("limits_by_date", "pulse_by_date", "emotion_by_date", "atr_reference")},
        )
    if today_request and (trading_session or closing_tick) and cfg.has_meoz_api_key():
        live_lp = _fetch_live_limit_pool_cached(cfg, today_cn, force_refresh=force_refresh)
        if live_lp and ("fetched_at" in live_lp or "observed_at" in live_lp) and not _visible(
            live_lp, today_cn, observation_cutoff(cn_now, realtime), pool=True,
        ):
            live_lp = None
        if not live_lp and opening_quotes is not None and cn_now.strftime("%H:%M") < "09:30":
            live_lp = {"trade_date": today_cn, "limits": {}}
        if live_lp and live_lp.get("trade_date", today_cn) == today_cn and isinstance(live_lp.get("limits"), dict):
            live_td = str(live_lp.get("trade_date") or today_cn)[:10]
            live_limits: dict[str, dict[str, Any]] = dict(live_lp["limits"])
            kwargs = {"opening_quotes": opening_quotes} if opening_quotes is not None else {}
            live_bars_map = _fetch_live_daily_cached(
                cfg, live_td, force_refresh=force_refresh, cutoff_cn=cn_now, realtime=realtime, **kwargs,
            )

            cn_now = observation_cutoff(cn_now, realtime)
            observed_bars = live_bars_map
            bars_fingerprint = _bars_fingerprint(observed_bars)
            if live_bars_map and live_td == today_cn:
                live_bars_map, pace = project_intraday_bars(observed_bars, cn_now)
            dates = list(bundle.dates)
            if live_td not in bundle.date_to_idx:
                dates = sorted(set(dates) | {live_td})
            date_to_idx = {d: i for i, d in enumerate(dates)}

            limits_by_date = dict(bundle.limits_by_date)
            limits_by_date[live_td] = live_limits

            bars_by_date = dict(bundle.bars_by_date)
            bars_by_sym = dict(eff_bundle.bars_by_sym)

            pulse_by_date = {d: v for d, v in bundle.pulse_by_date.items() if d < live_td}
            emotion_by_date = {d: v for d, v in bundle.emotion_by_date.items() if d < live_td}
            bars_by_date[live_td] = list(live_bars_map.values())
            for sym, bar in live_bars_map.items():
                bars_by_sym[sym] = {**bars_by_sym.get(sym, {}), live_td: bar}
            idx = date_to_idx[live_td]
            previous = pulse_by_date.get(dates[idx - 1], {}) if idx else {}
            pulse_by_date[live_td] = intraday_pulse(live_td, observed_bars, live_limits, previous)

            eff_bundle = replace(
                bundle, dates=dates, date_to_idx=date_to_idx,
                bars_by_date=bars_by_date, bars_by_sym=bars_by_sym, limits_by_date=limits_by_date,
                pulse_by_date=pulse_by_date, emotion_by_date=emotion_by_date,
                atr_reference={d: values for d, values in bundle.atr_reference.items() if d != live_td},
                **intraday_inputs(bundle, live_td),
            )
            is_live = True
            updated_at = str(live_lp.get("fetched_at") or cn_now.strftime("%H:%M:%S"))
            data_source = "盘中快照" if live_bars_map else "仅涨跌停池更新"

    latest_td = (
        target_trade_date
        if (target_trade_date and target_trade_date in eff_bundle.date_to_idx)
        else (eff_bundle.dates[-1] if eff_bundle.dates else "")
    )
    lims = eff_bundle.limits_by_date.get(latest_td, {}) if latest_td else {}
    fb_sealed: list[dict[str, Any]] = []
    fb_broken: list[dict[str, Any]] = []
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
            if ltimes == 1:
                fb_sealed.append(lp)

    fb_total = len(fb_sealed) + len(fb_broken)
    fb_brk_rate = round(safe_div(len(fb_broken), fb_total, 0.0) * 100.0, 1) if fb_total and (is_live or broken_u) else None

    pulse_today = eff_bundle.pulse_by_date.get(latest_td) if latest_td else None
    mkt_brk_rate = market_break_rate(eff_bundle, latest_td or "")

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
                "status": "盘中炸板" if is_live else "收盘未回封",
                "risk_note": f"原 {ftime} 首封后炸板未回封（开板 {open_t} 次，现 {pct_c:+.2f}%），防接飞刀",
            }
        )

    live_status = {
        "observation": (pulse_today or {}).get("observation"),
        "is_live": is_live,
        "bars_fingerprint": bars_fingerprint,
        "volume_projected": pace < 0.995,
        "volume_pace_fraction": round(pace, 3),
        "is_trading_session": trading_session,
        "data_source": data_source,
        "updated_at": updated_at or latest_td,
        "refresh_interval_sec": 20,
        "first_board_sealed_cnt": len(fb_sealed),
        "first_board_broken_cnt": len(fb_broken),
        "first_board_break_rate": fb_brk_rate,
        "market_break_rate": mkt_brk_rate,
        "break_tide_warning": mkt_brk_rate is not None and mkt_brk_rate >= 35.0,
    }
    return eff_bundle, live_status, broken_alerts
