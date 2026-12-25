"""Causal, continuous market budgets. No dependence on the old six-stage classifier."""

from bisect import bisect_right
from statistics import fmean
from typing import Any

from app.domains.market.pulse_fields import observed
from app.utils.math_safe import clamp

Row = dict[str, Any]
INDICES = ("000300.SH", "000905.SH", "000852.SH", "399006.SZ")
EMOTION = {"zt_cnt": .25, "red_ratio": .25, "seal_rate": .20, "dt_cnt": -.15,
           "promotion_rate": .10, "max_board": .05}


def _value(row: Row, key: str) -> float | None:
    if key == "red_ratio" and row.get(key) is None:
        up, down = observed(row.get("up_cnt")), observed(row.get("down_cnt"))
        if up is not None and down is not None and min(up, down) >= 0 and up + down > 0:
            return up / (up + down)
    value = observed(row.get(key))
    return value if value is not None and value >= 0 else None


def emotion_percentile(rows: list[Row]) -> float:
    """Midranks give a flat series (including a singleton) exactly half weight."""
    total = norm = 0.
    for key, weight in EMOTION.items():
        current = _value(rows[-1], key) if rows else None
        if current is None:
            continue
        values = [x for r in rows[-61:-1] if (x := _value(r, key)) is not None]
        if not values:
            continue
        rank = (sum(v < current for v in values) + .5 * values.count(current)) / len(values)
        total += abs(weight) * (rank if weight > 0 else 1 - rank)
        norm += abs(weight)
    return total / norm if norm else .5


def _trend(days: list[str], indices: dict[str, Row]) -> tuple[float, int, float | None]:
    readings, returns = [], {}
    above = 0
    for symbol in INDICES:
        closes = [observed(indices.get(d, {}).get(symbol, {}).get("close"), positive=True)
                  for d in days[-25:]]
        if len(closes) < 20 or None in closes[-20:]:
            continue
        ma = fmean(closes[-20:])
        above += closes[-1] > ma
        deviation = clamp((closes[-1] / ma - 1) / .05, -1, 1)
        slope = 0.
        if len(closes) == 25 and None not in closes:
            slope = clamp((ma / fmean(closes[:-5]) - 1) / .02, -1, 1)
        readings.append(.65 * deviation + .35 * slope)
        if len(closes) >= 21 and closes[-21]:
            returns[symbol] = closes[-1] / closes[-21] - 1
    rs = returns[INDICES[2]] - returns[INDICES[0]] if {INDICES[0], INDICES[2]} <= returns.keys() else None
    return fmean(readings) if readings else 0., above, rs


def _linear(x: float, points: tuple[tuple[float, float], ...]) -> float:
    for (lo, a), (hi, b) in zip(points, points[1:], strict=False):
        if x <= hi:
            return a + (b - a) * clamp((x - lo) / (hi - lo), 0., 1.)
    return points[-1][1]


def route(dates: list[str], emotions: dict[str, Row], indices: dict[str, Row], day: str) -> Row:
    end = bisect_right(dates, day)
    days = dates[max(0, end - 61):end]
    mood = emotion_percentile([emotions.get(d, {}) for d in days])
    trend, above, rs = _trend(days, indices)
    # Fixed exposure bands. Mood rotates the short-term sleeve inside the overall cap.
    heat = _linear(mood, ((.1, .5), (.2, 1.), (.375, 1.1), (.55, 1.), (.8, .7)))
    cap = _linear(trend, ((-1., .18), (-.4, .35), (.4, .65), (1., .85)))
    defense = _linear(trend, ((-1., .55), (-.4, .50), (.4, .20)))
    short = (.26 + .09 * trend) * heat
    growth = 1 - defense - short
    defense = min(defense, .35)  # Leave the excess in cash. Do not enlarge either trend sleeve.
    small = .5 + .30 * clamp((rs or 0.) / .06, -1., 1.)
    style = "小盘占优" if (rs or 0) > .015 else "大盘偏强" if (rs or 0) < -.015 else "风格均衡"
    if trend <= -.4:
        label = "深熊控仓防守" if trend <= -.75 else "弱势防御轮动"
    elif trend >= .4:
        label = "大盘稳健趋势" if style == "大盘偏强" else "强势主升进攻"
    else:
        label = "小盘轮动震荡" if style == "小盘占优" else "震荡均衡轮动"
    zone = ("极度低迷控仓" if mood < .1 else "冰点分歧低吸区" if mood < .2 else
            "分歧回踩区" if mood <= .55 else "温和轮动区" if mood <= .8 else "情绪偏热防追高")
    return dict(trade_date=day, emo_pct_60d=mood, emotion_percentile=mood, emotion_multiplier=heat,
                regime_label=label, size_style_label=style, emotion_zone_label=zone,
                gross_cap=cap, mkt_trend=trend, above_cnt=above, size_rs_20d=rs,
                track_weights=dict(short_term=short, trend_large=growth * (1 - small),
                                   trend_small=growth * small, defensive=defense))


def regime_series(db, dates: list[str]) -> dict[str, Row]:
    """One bounded input read per window, including the preceding auction decision."""
    if not dates:
        return {}
    prior = db.fetchall_tuples(
        """SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date < ?
           ORDER BY trade_date DESC LIMIT 61""", [dates[0]],
    )
    calendar = sorted({str(d)[:10] for d, in prior} | set(dates))
    bounds = [calendar[0], dates[-1]]
    emotions = {str(row["trade_date"])[:10]: row for row in db.fetchall_dicts(
        "SELECT * FROM market_emotion_daily WHERE trade_date BETWEEN ? AND ?", bounds,
    )}
    indices: dict[str, Row] = {}
    for day, symbol, close in db.fetchall_tuples(
        """SELECT trade_date, symbol, close FROM index_benchmark_daily
           WHERE trade_date BETWEEN ? AND ? AND symbol IN (?, ?, ?, ?)""", [*bounds, *INDICES],
    ):
        indices.setdefault(str(day)[:10], {})[symbol] = {"close": close}
    return {day: route(calendar, emotions, indices, day) for day in calendar[-len(dates)-1:]}
