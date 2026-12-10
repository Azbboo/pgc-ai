"""Deterministic US Market Baseline & Fixture Helpers (Zero Random Jitter)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.connectors.us_market.base import (
    UsBar,
    UsExpirationMeta,
    UsOptionChainSnapshot,
    UsOptionContract,
    UsQuoteSnapshot,
)
from app.engines.us_options.pricing_bsm import bsm_price_and_greeks
from app.utils.math_safe import safe_div, safe_float

_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "connectors" / "us_market" / "fixtures"
_NY_TZ = ZoneInfo("America/New_York")
_BJT_TZ = ZoneInfo("Asia/Shanghai")

# Baseline reference prices (anchored to 2026-12-01 starter snapshots; deterministic fallback for offline mode)
_BASELINE_QUOTES: dict[str, tuple[float, float, int, float]] = {
    "SPY": (598.42, 595.10, 42_850_120, 0.16),
    "QQQ": (514.18, 509.90, 31_204_800, 0.21),
    "IWM": (238.75, 239.40, 19_450_300, 0.24),
    "VIX": (14.32, 14.85, 0, 0.75),
    "TLT": (92.40, 91.95, 18_200_000, 0.17),
    "GLD": (244.60, 243.10, 8_400_000, 0.16),
    "NVDA": (145.00, 141.60, 188_420_900, 0.45),
    "AAPL": (237.80, 235.40, 44_200_000, 0.24),
    "MSFT": (426.50, 423.10, 21_500_000, 0.23),
    "AMZN": (210.40, 207.80, 36_400_000, 0.29),
    "META": (592.10, 586.30, 14_300_000, 0.34),
    "GOOGL": (176.80, 174.90, 22_900_000, 0.28),
    "TSLA": (348.60, 342.10, 74_120_500, 0.56),
    "AMD": (141.20, 138.90, 45_600_000, 0.46),
    "AVGO": (172.40, 169.80, 28_100_000, 0.38),
    "NFLX": (895.00, 886.40, 4_200_000, 0.35),
    "PLTR": (66.80, 64.90, 58_300_000, 0.62),
    "SMCI": (38.40, 37.10, 64_500_000, 0.78),
    "ARM": (142.30, 139.60, 11_800_000, 0.54),
    "MU": (101.60, 99.80, 23_400_000, 0.44),
    "COIN": (314.20, 305.50, 15_900_000, 0.72),
    "MSTR": (386.50, 372.40, 27_400_000, 0.92),
    "HOOD": (39.10, 37.80, 29_100_000, 0.64),
    "BABA": (88.45, 87.20, 14_580_200, 0.41),
    "PDD": (102.30, 100.80, 12_600_000, 0.46),
    "BILI": (20.80, 20.15, 8_900_000, 0.58),
    "ORCL": (182.50, 180.00, 9_500_000, 0.34),
}


def _observed_us_holiday(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last_day = date(year, 12, 31) if month == 12 else date(year, month + 1, 1) - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def _easter_sunday(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _is_us_market_holiday(d: date) -> bool:
    year = d.year
    holidays: set[date] = {
        _observed_us_holiday(date(year, 1, 1)),
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _easter_sunday(year) - timedelta(days=2),
        _last_weekday(year, 5, 0),
        _observed_us_holiday(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4),
        _observed_us_holiday(date(year, 12, 25)),
    }
    if year >= 2022:
        holidays.add(_observed_us_holiday(date(year, 6, 19)))
    next_ny = _observed_us_holiday(date(year + 1, 1, 1))
    if next_ny.year == year:
        holidays.add(next_ny)
    return d in holidays


def get_ny_session_dict(now_utc: datetime | None = None) -> dict[str, Any]:
    """Compute DST-aware NY/BJT market session metadata for API and WebSocket frames."""
    aware = (now_utc or datetime.now(UTC)).astimezone(UTC)
    now_ny = aware.astimezone(_NY_TZ)
    now_bjt = aware.astimezone(_BJT_TZ)
    ny_t = now_ny.time()
    is_dst = bool(now_ny.dst())
    tz_abbr = "EDT" if is_dst else "EST"
    is_trading = now_ny.weekday() < 5 and not _is_us_market_holiday(now_ny.date())
    if not is_trading:
        sess, label = "CLOSED", "休市"
    elif time(4, 0) <= ny_t < time(9, 30):
        sess, label = "PRE_MARKET", "盘前"
    elif time(9, 30) <= ny_t < time(16, 0):
        sess, label = "REGULAR", "盘中"
    elif time(16, 0) <= ny_t < time(16, 15):
        sess, label = "INDEX_EXTENDED", "指数延展"
    elif time(16, 15) <= ny_t < time(20, 0):
        sess, label = "AFTER_HOURS", "盘后"
    else:
        sess, label = "CLOSED", "休市"
    return {
        "session": sess,
        "session_label_cn": label,
        "is_trading_day": is_trading,
        "is_market_open": sess in ("REGULAR", "INDEX_EXTENDED"),
        "is_extended_hours": sess in ("PRE_MARKET", "AFTER_HOURS"),
        "is_dst": is_dst,
        "timezone_abbr": tz_abbr,
        "trade_date": now_ny.date().isoformat(),
        "et_time_str": f"{now_ny.strftime('%Y-%m-%d %H:%M:%S')} {tz_abbr}",
        "bjt_time_str": f"{now_bjt.strftime('%Y-%m-%d %H:%M:%S')} BJT",
    }


def _baseline_params(symbol: str) -> tuple[float, float, int, float]:
    sym = symbol.strip().upper()
    if sym in _BASELINE_QUOTES:
        return _BASELINE_QUOTES[sym]
    seed = sum((idx + 1) * ord(ch) for idx, ch in enumerate(sym))
    px = round(45.0 + (seed % 260) + ((seed % 95) / 100.0), 2)
    prev = round(px / 1.014, 2)
    vol = 4_000_000 + (seed % 15) * 1_200_000
    iv = round(0.28 + (seed % 25) / 100.0, 2)
    return px, prev, vol, iv


def _load_nvda_fixture_bars() -> list[UsBar]:
    path = _FIXTURES_DIR / "starter_bars_NVDA_day.json"
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw.get("results") or []
        out: list[UsBar] = []
        for r in rows:
            ts_ms = int(r.get("t", 0))
            ts_str = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC).strftime("%Y-%m-%d") if ts_ms else "2026-12-01"
            out.append(
                UsBar(
                    timestamp=ts_str,
                    open=safe_float(r.get("o"), 140.0),
                    high=safe_float(r.get("h"), 145.0),
                    low=safe_float(r.get("l"), 139.0),
                    close=safe_float(r.get("c"), 143.8),
                    volume=int(safe_float(r.get("v"), 0)),
                    vwap=safe_float(r.get("vw"), 142.0),
                    transactions=int(safe_float(r.get("n"), 0)),
                )
            )
        return out
    except Exception:
        return []


def build_baseline_quote(symbol: str) -> UsQuoteSnapshot:
    sym = symbol.strip().upper()
    px, prev, vol, _ = _baseline_params(sym)
    chg = round(px - prev, 4)
    pct = round(safe_div(chg, prev, 0.0) * 100.0, 4)
    sess = get_ny_session_dict()
    spread = max(0.01, round(px * 0.0003, 2))
    return UsQuoteSnapshot(
        symbol=sym,
        price=px,
        prev_close=prev,
        change=chg,
        pct_chg=pct,
        bid=round(px - spread, 2),
        ask=round(px + spread, 2),
        volume=vol,
        timestamp_et=str(sess["et_time_str"]),
        updated_ts_ms=1_764_604_800_000,
        is_delayed=True,
        delay_minutes=15,
        source_mode="starter_delayed",
        session=str(sess["session"]),
    )


def build_baseline_bars(symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
    sym = symbol.strip().upper()
    px, prev, vol, _ = _baseline_params(sym)
    count = min(max(10, limit), 60)
    ny_today = datetime.now(_NY_TZ).date()
    bars: list[UsBar] = []

    if period == "intraday":
        base_dt = datetime.combine(ny_today, time(9, 30), tzinfo=_NY_TZ)
        steps = min(count, 26)
        for i in range(steps):
            frac = i / max(1, steps - 1)
            wave = ((i % 5) - 2) * 0.0018
            c_px = round(prev + (px - prev) * frac + px * wave, 2)
            o_px = round(c_px * (1.0 - 0.0012 if i % 2 == 0 else 1.0 + 0.001), 2)
            hi = round(max(o_px, c_px) * 1.0022, 2)
            lo = round(min(o_px, c_px) * 0.9978, 2)
            ts = (base_dt + timedelta(minutes=15 * i)).strftime("%Y-%m-%d %H:%M")
            bars.append(UsBar(timestamp=ts, open=o_px, high=hi, low=lo, close=c_px, volume=max(1000, vol // steps), vwap=round((hi + lo + c_px) / 3.0, 2)))
        return bars[-limit:]

    # Daily / weekly bars anchored cleanly to deterministic prev & latest close
    cur_d = ny_today
    trading_dates: list[date] = []
    while len(trading_dates) < count:
        if cur_d.weekday() < 5:
            trading_dates.append(cur_d)
        cur_d -= timedelta(days=1)
    trading_dates.reverse()

    n = len(trading_dates)
    for idx, td in enumerate(trading_dates):
        if idx == n - 1:
            c_px = px
            o_px = round((prev + px) * 0.5, 2)
        elif idx == n - 2:
            c_px = prev
            o_px = round(prev * 0.994, 2)
        else:
            drift = -0.05 + 0.05 * (idx / max(1, n - 2))
            cyc = ((idx % 7) - 3) * 0.0045
            c_px = round(max(1.0, prev * (1.0 + drift + cyc)), 2)
            o_px = round(c_px * (0.995 if idx % 2 == 0 else 1.004), 2)
        hi = round(max(o_px, c_px) * 1.012, 2)
        lo = round(min(o_px, c_px) * 0.988, 2)
        bars.append(
            UsBar(
                timestamp=td.isoformat(),
                open=o_px,
                high=hi,
                low=lo,
                close=c_px,
                volume=max(10_000, int(vol * (0.78 + (idx % 5) * 0.08))),
                vwap=round((o_px + hi + lo + c_px) / 4.0, 2),
                transactions=12_000 + (idx % 6) * 2_500,
            )
        )
    if sym == "NVDA" and not bars:
        return _load_nvda_fixture_bars()
    return bars[-limit:]


def _third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (4 - first.weekday()) % 7
    return first + timedelta(days=offset + 14)


def build_baseline_expirations(underlying: str) -> list[UsExpirationMeta]:
    _ = underlying
    ny_today = datetime.now(_NY_TZ).date()
    exp_dates: list[tuple[date, bool, bool, bool]] = []

    # 1. 0DTE (or today's trading date)
    exp_dates.append((ny_today, True, False, False))

    # 2. Next 2 Fridays (weekly)
    days_to_fri = (4 - ny_today.weekday()) % 7
    fri1 = ny_today + timedelta(days=days_to_fri if days_to_fri > 0 else 7)
    fri2 = fri1 + timedelta(days=7)
    exp_dates.append((fri1, False, True, fri1 == _third_friday(fri1.year, fri1.month)))
    exp_dates.append((fri2, False, True, fri2 == _third_friday(fri2.year, fri2.month)))

    # 3. Monthly 3rd Friday (current or next month)
    m_cur = _third_friday(ny_today.year, ny_today.month)
    if m_cur <= fri2:
        ny_m = ny_today.month + 1
        ny_y = ny_today.year + (1 if ny_m > 12 else 0)
        ny_m = 1 if ny_m > 12 else ny_m
        m_cur = _third_friday(ny_y, ny_m)
    exp_dates.append((m_cur, False, False, True))

    seen: set[date] = set()
    metas: list[UsExpirationMeta] = []
    for d, is_0, is_w, is_m in sorted(exp_dates, key=lambda x: x[0]):
        if d in seen:
            continue
        seen.add(d)
        dte = max(0, (d - ny_today).days)
        metas.append(
            UsExpirationMeta(
                expiration=d.isoformat(),
                dte=dte,
                is_0dte=(dte == 0 or is_0),
                is_weekly=is_w and not is_m,
                is_monthly=is_m,
                contract_count=14,
            )
        )
    return metas


def _strike_step(spot: float) -> float:
    if spot < 30.0:
        return 1.0
    if spot < 100.0:
        return 2.5
    if spot < 300.0:
        return 5.0
    return 10.0


def _format_occ(underlying: str, expiration: str, opt_type: str, strike: float) -> str:
    exp_d = date.fromisoformat(expiration)
    yymmdd = exp_d.strftime("%y%m%d")
    cp = "C" if opt_type == "call" else "P"
    milli = int(round(strike * 1000))
    return f"O:{underlying.upper()}{yymmdd}{cp}{milli:08d}"


def build_baseline_chain(underlying: str, expiration: str) -> UsOptionChainSnapshot:
    sym = underlying.strip().upper()
    spot, _, _, base_iv = _baseline_params(sym)
    ny_today = datetime.now(_NY_TZ).date()
    exp_d = date.fromisoformat(expiration)
    dte = max(0, (exp_d - ny_today).days)
    t_years = max(1.0, float(dte)) / 365.0

    step = _strike_step(spot)
    atm = round(spot / step) * step
    strikes = [round(atm + i * step, 2) for i in range(-3, 4) if (atm + i * step) > 0.5]

    calls: list[UsOptionContract] = []
    puts: list[UsOptionContract] = []
    for idx, k in enumerate(strikes):
        moneyness = abs(k - spot) / max(spot, 1.0)
        dist_weight = max(0.25, 1.0 - moneyness * 2.5)
        for opt_type in ("call", "put"):
            skew = (0.04 if k < spot else -0.02) if opt_type == "put" else (-0.01 if k > spot else 0.02)
            iv = round(max(0.10, base_iv + skew + (idx % 2) * 0.01), 4)
            bsm = bsm_price_and_greeks(spot, k, t_years, r=0.045, q=0.0, sigma=iv, option_type=opt_type)
            mid = round(max(0.05, bsm.price), 2)
            half_sp = round(max(0.02, mid * 0.025), 2)
            bid = round(max(0.01, mid - half_sp), 2)
            ask = round(bid + 2 * half_sp, 2)

            # Deterministic realistic OI concentrated at OTM walls so Call Wall > Spot > Put Wall
            if opt_type == "call":
                oi_base = 42_000 if round(k - atm, 2) == round(2 * step, 2) else (26_000 if k >= spot else 11_000)
            else:
                oi_base = 44_000 if round(atm - k, 2) == round(2 * step, 2) else (24_000 if k <= spot else 9_000)
            oi = int(oi_base * dist_weight)
            vol = int(oi * (0.35 if k >= spot and opt_type == "call" else 0.28))
            if sym == "NVDA" and opt_type == "call" and abs(k - 150.0) < 0.01:
                # Realistic unusual Vol>OI pocket for starter snapshot-delta flow
                oi = 500
                vol = 1600

            be = round(k + mid, 2) if opt_type == "call" else round(max(0.01, k - mid), 2)
            contract = UsOptionContract(
                occ_symbol=_format_occ(sym, expiration, opt_type, k),
                underlying=sym,
                expiration=expiration,
                contract_type=opt_type,
                strike=k,
                bid=bid,
                ask=ask,
                mid=mid,
                last=mid,
                volume=vol,
                open_interest=oi,
                implied_volatility=iv,
                delta=round(bsm.delta, 4),
                gamma=round(bsm.gamma, 5),
                theta=round(bsm.theta, 4),
                vega=round(bsm.vega, 4),
                break_even=be,
                is_delayed=True,
                delay_minutes=15,
            )
            if opt_type == "call":
                calls.append(contract)
            else:
                puts.append(contract)

    return UsOptionChainSnapshot(
        underlying=sym,
        expiration=expiration,
        spot_price=spot,
        as_of=f"{ny_today.isoformat()}T15:45:00Z",
        is_delayed=True,
        delay_minutes=15,
        source_mode="starter_delayed",
        calls=calls,
        puts=puts,
    )
