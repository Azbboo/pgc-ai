"""Price scales for historical decisions, independent of the settlement horizon."""
import math
from dataclasses import replace
from typing import Any

from app.domains.strategy.compact_rows import BarRow
from app.utils.math_safe import safe_float, safe_pct_change

from .eval_cache import DecisionBars

Bar = dict[str, Any]
PRICE_FIELDS = ("open", "high", "low", "close", "prev_close")


def step_split_ratio(
    prev_bar: dict[str, Any],
    cur_bar: dict[str, Any],
) -> float:
    """Compute exact single-step split/ex-dividend multiplier mapping `prev_bar` onto `cur_bar`'s scale.

    Uses exchange-published `cur_bar.prev_close / prev_bar.raw_close` first (which is immune to
    missing `stock_adj_factors`, default `1.0` placeholders, and BSE `920xxx` adj_factor cliffs).
    Falls back to `adj_factor` ratio only when `prev_close` is unavailable AND `adj_factor` is
    present on both bars and cross-checks cleanly against `cur_bar.pct_chg`.
    """
    # Freshly loaded compact quotes alias the original prices. Avoid seven
    # mapping lookups per pair, while keeping all split validation below.
    if isinstance(prev_bar, BarRow) and isinstance(cur_bar, BarRow) and prev_bar.prices_aliased and cur_bar.prices_aliased:
        prev_c, cur_c = safe_float(prev_bar.close), safe_float(cur_bar.close)
        cur_pc, cur_pct = safe_float(cur_bar.prev_close), safe_float(cur_bar.pct_chg)
    else:
        prev_c = safe_float(prev_bar.get("raw_close"), safe_float(prev_bar.get("close"), 0.0))
        cur_c = safe_float(cur_bar.get("raw_close"), safe_float(cur_bar.get("close"), 0.0))
        cur_pc = safe_float(cur_bar.get("raw_prev_close"), safe_float(cur_bar.get("prev_close"), 0.0))
        cur_pct = safe_float(cur_bar.get("pct_chg"), 0.0)

    if prev_c > 0.0 and cur_pc > 0.0:
        ratio = cur_pc / prev_c
        if 0.05 <= ratio <= 5.0 and math.isfinite(ratio):
            # Cross-verify `cur_pc` is genuinely today's ex-rights reference price via `pct_chg`
            if cur_c > 0.0 and cur_pct != 0.0:
                implied_pct = ((cur_c - cur_pc) / cur_pc) * 100.0
                if abs(implied_pct - cur_pct) <= 2.5:
                    return 1.0 if abs(ratio - 1.0) <= 1e-4 else ratio
            elif abs(ratio - 1.0) <= 0.65:
                return 1.0 if abs(ratio - 1.0) <= 1e-4 else ratio

    # Fallback: use explicit `stock_adj_factors` only if both days have non-missing positive factors
    # and the resulting return matches `cur_bar.pct_chg` (rejects BSE 920xxx cliff resets).
    f_prev = safe_float(prev_bar.get("adj_factor"), 0.0)
    f_cur = safe_float(cur_bar.get("adj_factor"), 0.0)
    if f_prev > 0.0 and f_cur > 0.0 and prev_c > 0.0 and cur_c > 0.0:
        ratio = f_prev / f_cur
        if 0.05 <= ratio <= 5.0 and math.isfinite(ratio) and abs(ratio - 1.0) > 1e-4:
            implied_pct = ((cur_c - prev_c * ratio) / (prev_c * ratio)) * 100.0
            if abs(implied_pct - cur_pct) <= 2.5:
                return ratio

    return 1.0


def original(bar: Bar) -> Bar:
    if "raw_open" not in bar or bar.get("qfq_ratio", 1.) == 1.:
        return bar
    return {**bar, **{k: bar["raw_" + k] for k in PRICE_FIELDS}, "qfq_ratio": 1.}


def through_signal(bars: list[Bar]) -> list[Bar]:
    """Only compound ex-rights steps between adjacent observed bars in this prefix."""
    if not bars or bars[-1].get("qfq_ratio", 1.) == 1.:
        return bars
    result = []
    scale = 1.
    for i in range(len(bars)-1, -1, -1):
        bar = original(bars[i])
        if i + 1 < len(bars):
            scale *= step_split_ratio(bar, bars[i+1])
        if abs(scale - 1.) > 1e-6:
            bar = {**bar, **{k: safe_float(bar.get(k)) * scale for k in PRICE_FIELDS if safe_float(bar.get(k)) > 0},
                   "qfq_ratio": scale}
        result.append(bar)
    return result[::-1]


def _uncached_prefixes(histories, day):
    changed = {}
    for symbol, history in histories.items():
        last = history.get(day)
        if last is None:
            last = history.get(max((d for d in history if d <= day), default=""))
        if last is None or last.get("qfq_ratio", 1.) == 1.:
            continue
        dates = sorted(d for d in history if d <= day)
        bars = through_signal([history[d] for d in dates])
        changed[symbol] = dict(zip(dates, bars, strict=True))
    return changed


def decision_prices(bundle, day: str):
    """Re-anchor only affected prefixes. Never mutate the settlement tape or share a future scale."""
    if bundle.decision_anchor == day:
        return bundle
    histories = bundle.bars_by_sym
    cache = bundle.eval_cache
    active = cache.accepts(bundle) and histories is cache.bars and not bundle.decision_anchor
    changed = cache.prefixes(day) if active else _uncached_prefixes(histories, day)
    daily = bundle.bars_by_date
    if changed:
        daily = dict(daily)
        histories = DecisionBars(histories, changed, day, daily) if active else dict(histories) | changed
        # Evaluators enumerate only their decision session. Lookbacks use bars_by_sym.
        daily[day] = [changed.get(bar["symbol"], {}).get(day, bar) for bar in daily.get(day, ())]
    elif active and day != cache.latest:
        histories = DecisionBars(histories, changed, day, daily)
    return replace(bundle, bars_by_sym=histories, bars_by_date=daily, decision_anchor=day)


def prior_return_10d(history: dict[str, Bar], days: list[str]) -> float | None:
    """Eleven market sessions ending yesterday. A suspension adds no quote or return."""
    bars = [history[d] for d in days[-11:] if d in history and safe_float(history[d].get("close")) > 0]
    if len(bars) < 2:
        return None
    start = safe_float(bars[0].get("raw_close", bars[0]["close"]))
    for earlier, later in zip(bars, bars[1:], strict=False):
        start *= step_split_ratio(earlier, later)
    end = safe_float(bars[-1].get("raw_close", bars[-1]["close"]))
    return round(safe_pct_change(end, start), 2) if start > 0 else None
