"""Consolidate unadjusted observations before period grouping and indicator calculation."""

import math
from datetime import date
from typing import Any

from app.domains.market import sessions
from app.domains.market.chart_observations import valid_chart_day
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change


def _bucket(day: date, period: str) -> tuple[int, int]:
    if period == "week":
        return day.isocalendar()[:2]
    return day.year, day.month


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
    vols = [safe_float(b.get("vol"), 0.0) for b in raw_bars]

    ema12 = _compute_ema(closes, 12)
    ema26 = _compute_ema(closes, 26)
    dif_arr = [a - b for a, b in zip(ema12, ema26, strict=False)]
    dea_arr = _compute_ema(dif_arr, 9)
    hist_arr = [2.0 * (d - e) for d, e in zip(dif_arr, dea_arr, strict=False)]

    def mean(end: int, window: int) -> float:
        return sum(closes[end-window:end]) / window if end >= window else 0.0

    enriched: list[dict[str, Any]] = []
    for i, b in enumerate(raw_bars):
        c = closes[i]
        ma5, ma10, ma20, ma60 = (mean(i + 1, n) for n in (5, 10, 20, 60))
        w20 = closes[i-19:i+1] if i >= 19 else []
        std20 = math.sqrt(sum((x - ma20) ** 2 for x in w20) / 20) if w20 else 0.0

        prev_vols = vols[max(0, i - 5) : i]
        # Never mix turnover in yuan with traded volume. Require five actual observations.
        v_mult = None
        if len(prev_vols) == 5 and min(prev_vols) > 0 and vols[i] > 0:
            v_mult = round(vols[i] / (sum(prev_vols) / 5), 2)
        elif b.get("vol_mult_5d") is not None and safe_float(b["vol_mult_5d"]) > 0:
            v_mult = round(safe_float(b["vol_mult_5d"]), 2)
        prev_c = observed(b.get("prev_close"), positive=True) or 0.0
        amount = observed(b.get("amount_yi"))
        has_amount = amount is not None and amount >= 0
        # The legacy daily table records traded value but has no share-volume column.
        # Use that explicit value only to establish a trade, never as volume or to override a zero.
        traded = vols[i] > 0 or ("vol" not in b and b.get("value_only") is True and (amount or 0) > 0)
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
                "hasTrades": traded,
                "referenceRatio": observed(c / prev_c, positive=True) if prev_c and traded else None,
                "pctChg": round(safe_float(b.get("pct_chg"), safe_pct_change(c, prev_c)), 2),
                "turnoverYi": round(amount, 2) if has_amount else 0.0,
                "turnoverKnown": has_amount,
                "vMult": v_mult,
                "ma5": round(ma5, 2),
                "ma10": round(ma10, 2),
                "ma20": round(ma20, 2),
                "ma60": round(ma60, 2),
                "bollU": round(ma20 + 2.0 * std20, 2) if w20 else 0.0,
                "bollL": round(max(0.01, ma20 - 2.0 * std20), 2) if w20 else 0.0,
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
        key = _bucket(d_obj, period)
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
        l_px = (
            min(safe_float(x["low"], c_px) for x in grp if safe_float(x["low"], 0.0) > 0)
            if any(safe_float(x["low"], 0.0) > 0 for x in grp)
            else c_px
        )
        base_prev = prev_close if prev_close > 0 else safe_float(grp[0].get("prev_close"), 0.0)
        out.append(
            {
                "iso": str(grp[-1]["iso"])[:10],
                "open": o_px,
                "high": max(h_px, o_px, c_px),
                "low": min(l_px, o_px, c_px),
                "close": c_px,
                "prev_close": base_prev,
                "pct_chg": safe_pct_change(c_px, base_prev, 0.0),
                "vol": sum(safe_float(x.get("vol")) for x in grp)
                if all(safe_float(x.get("vol")) > 0 for x in grp)
                else None,
                "amount_yi": round(sum(safe_float(x.get("amount_yi")) for x in grp), 2)
                if all(safe_float(x.get("amount_yi"), -1.0) >= 0 for x in grp)
                else None,
            }
        )
        prev_close = c_px
    return out


def _by_day(*sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Sources in ascending precedence. Reject malformed observations instead of filling a price.
    unique = {}
    through = sessions.now_cn().date()
    for rows in sources:
        for row in rows:
            iso = str(row.get("iso", ""))[:10]
            try:
                day = date.fromisoformat(iso)
            except ValueError:
                continue
            if safe_float(row.get("close")) > 0 and valid_chart_day(day, through):
                unique[day] = {**row, "iso": day.isoformat()}
    return [unique[d] for d in sorted(unique)]


def _load_duckdb_fallback_bars(
    db: DuckDBClient, sym: str, base_period: str, stale: list[dict[str, Any]] | None = None,
    *, as_of: str | None = None,
) -> list[dict[str, Any]]:
    """Use the same full-market prints as search and screening for overlapping dates."""
    through = as_of or sessions.now_cn().date().isoformat()
    if as_of:
        stale = None

    def cached(period: str) -> list[dict[str, Any]]:
        return db.fetchall_dicts(
            """SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
               FROM kline_cache WHERE UPPER(symbol) = ? AND period = ? AND trade_date <= ?""",
            [sym, period, through],
        )

    snapshot = db.fetchall_dicts(
        """SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg, vol, amount_yi
           FROM screener_daily_snapshot WHERE UPPER(symbol) = ? AND trade_date <= ?""",
        [sym, through],
    )
    days = _by_day(cached("day"), (stale or []) if base_period == "day" else [], snapshot)
    if not days:
        days = _by_day(
            db.fetchall_dicts(
                """SELECT trade_date AS iso, open, high, low, close, prev_close, pct_chg,
                      turnover_yi AS amount_yi, vol_mult_5d, TRUE AS value_only
               FROM daily_quotes WHERE UPPER(symbol) = ? AND trade_date <= ?""",
                [sym, through],
            )
        )
    if base_period == "day":
        return days
    periods = _by_day(cached(base_period), stale or [])
    if not days:
        return periods

    def key(row: dict[str, Any]) -> tuple[int, int]:
        return _bucket(date.fromisoformat(row["iso"]), base_period)

    combined = {key(row): row for row in periods}
    for row in _aggregate_daily_to_period(days, base_period):
        old = combined.get(key(row))
        # The first window can start mid-period. Don't replace a longer observed bar with a partial one.
        if not old or (key(row) > key(days[0]) and row["iso"] >= old["iso"]):
            combined[key(row)] = row
    return [combined[k] for k in sorted(combined)]
