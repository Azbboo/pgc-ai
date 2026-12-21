"""Daily US bars. Keep provider credentials out of URLs, returned rows and logs."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from statistics import fmean
from zoneinfo import ZoneInfo

import httpx

from app.domains.cross_market.store import upsert
from app.domains.cross_market.subtheme_catalog import CATALOG, LEADER_NAMES
from app.domains.market.pulse_fields import observed

NY = ZoneInfo("America/New_York")
NYSE = {
    "NET",
    "ORCL",
    "ANET",
    "LMT",
    "LLY",
    "NVO",
    "VST",
    "ALB",
    "FCX",
    "UBER",
    "IONQ",
    "BABA",
    "XOM",
    "ZIM",
    "DIS",
}


def securities():
    assets = {}
    for t in CATALOG:
        assets[t.etf] = (t.secid, t.name + "ETF", "ETF", t.code)
        for sym in t.leaders:
            prefix = "107" if sym == "GLD" else "106" if sym in NYSE else "105"
            assets.setdefault(sym, (f"{prefix}.{sym}", LEADER_NAMES[sym], "LEADER", t.code))
    return assets


def _bars(client, source, symbol, secid, end, settings, key):
    start = end - timedelta(days=190)
    if source == "美股行情":
        url = f"{settings.massive_base_url.rstrip('/')}/v2/aggs/ticker/{symbol}/range/1/day/{start}/{end}"
        r = client.get(
            url, params={"adjusted": "true", "sort": "asc"}, headers={"Authorization": f"Bearer {key}"}
        )
        r.raise_for_status()
        for b in r.json().get("results", []):
            yield datetime.fromtimestamp(b["t"] / 1000, NY).date(), *(b.get(k) for k in "ohlcv")
    elif source == "东方财富":
        r = client.get(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={
                "secid": secid,
                "klt": 101,
                "fqt": 1,
                "beg": start.strftime("%Y%m%d"),
                "end": end.strftime("%Y%m%d"),
                "lmt": 130,
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56",
            },
        )
        r.raise_for_status()
        data = r.json().get("data") or {}
        if data.get("code", symbol) != symbol:
            return
        for line in data.get("klines", []):
            day, op, close, high, low, vol = line.split(",")[:6]
            yield date.fromisoformat(day), op, high, low, close, vol
    else:
        r = client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={
                "period1": int(datetime.combine(start, datetime.min.time(), NY).timestamp()),
                "period2": int(
                    datetime.combine(end + timedelta(days=1), datetime.min.time(), NY).timestamp()
                ),
                "interval": "1d",
            },
        )
        r.raise_for_status()
        result = r.json()["chart"]["result"][0]
        if result.get("meta", {}).get("symbol", symbol) != symbol:
            return
        prices = result["indicators"]["quote"][0]
        for i, stamp in enumerate(result["timestamp"]):
            yield (
                datetime.fromtimestamp(stamp, NY).date(),
                *(prices[k][i] for k in ("open", "high", "low", "close", "volume")),
            )


def daily_metrics(bars, end: date, count=90):
    clean = {}
    for day, *values in bars:
        op, high, low, close, volume = map(observed, values)
        if (
            day <= end
            and day.weekday() < 5
            and None not in (op, high, low, close, volume)
            and 0 < low <= min(op, close) <= max(op, close) <= high
            and volume >= 0
        ):
            clean[day] = op, high, low, close, volume
    result, closes, volumes = [], [], []
    for day, (op, high, low, close, volume) in sorted(clean.items()):

        def ret(n, price=close):
            return observed(round((price / closes[-n] - 1) * 100, 4)) if len(closes) >= n else None

        avg = fmean(volumes[-5:]) if len(volumes) >= 5 else None
        result.append(
            dict(
                trade_date=day,
                open=op,
                high=high,
                low=low,
                close=close,
                prev_close=closes[-1] if closes else None,
                pct_chg=ret(1),
                volume=volume,
                ret_5d=ret(5),
                ret_20d=ret(20),
                vol_ratio_5d=observed(round(volume / avg, 4)) if avg else None,
                above_ma10=close > fmean(closes[-9:] + [close]) if len(closes) >= 9 else None,
                above_ma20=close > fmean(closes[-19:] + [close]) if len(closes) >= 19 else None,
            )
        )
        closes.append(close)
        volumes.append(volume)
    return result[-count:]


def fetch_sector_history(settings, *, cn_date: date, count=90, symbols=None, stop=None):
    now = datetime.now(NY)
    end = min(cn_date - timedelta(days=1), now.date() - timedelta(days=int(now.hour < 16)))
    key = settings.resolve_massive_api_key()
    sources = (["美股行情"] if key else []) + ["东方财富", "海外财经"]
    failures = dict.fromkeys(sources, 0)
    output = []
    with httpx.Client(timeout=4, headers={"User-Agent": "Mozilla/5.0"}) as client:
        for sym, (secid, name, kind, code) in securities().items():
            if symbols is not None and sym not in symbols:
                continue
            best = []
            for source in sources:
                if failures[source] >= 4:
                    continue
                for attempt in range(2 if source == "东方财富" else 1):
                    if stop is not None and stop.is_set():
                        return []
                    time.sleep(0.12 if not attempt else 0.4)
                    try:
                        bars = _bars(client, source, sym, secid, end, settings, key)
                        data = daily_metrics(bars, end, count)
                    except (
                        httpx.HTTPError,
                        ValueError,
                        TypeError,
                        KeyError,
                        IndexError,
                        OverflowError,
                        OSError,
                    ):
                        data = []
                    if data:
                        failures[source] = 0
                        if not best or (data[-1]["trade_date"], len(data)) > (
                            best[-1]["trade_date"],
                            len(best),
                        ):
                            best = [
                                dict(
                                    r,
                                    symbol=sym,
                                    name_cn=name,
                                    asset_kind=kind,
                                    subtheme_code=code,
                                    source=source,
                                    updated_at=datetime.now(UTC).replace(tzinfo=None),
                                )
                                for r in data
                            ]
                        break
                if not data:
                    failures[source] += 1
                if len(best) >= count and (end - best[-1]["trade_date"]).days <= 3:
                    break
            output.extend(best)
    return output


def sync_sector_history(db, settings, **options):
    data = fetch_sector_history(settings, **options)
    upsert(db, "us_sector_etf_daily", data)
    return len(data)
