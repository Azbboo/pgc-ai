"""Confirmed daily structures, using only bars through the signal session."""

from dataclasses import replace
from types import MappingProxyType
from typing import Any

from app.utils.math_safe import safe_float, safe_pct_change

from .board_scale import daily_limits, daily_scale
from .chan_structure import evaluate_chan_buy_signal
from .evaluators_trend import _make_trend_levels, _resolve_symbol_sector_info, is_trend_fundamental_mine
from .exit_simulator import get_exit_profile
from .models import EvalContext, _compute_symbol_rolling_stats
from .selection import daily_evidence, quality_note
from .signal_prices import original, through_signal
from .stock_dna import close_position

Row = dict[str, Any]


def breakout_pullback(bars: list[Row], *, max_box_ratio: float = 1.20) -> Row | None:
    if len(bars) < 22:
        return None
    today = bars[-1]
    close, low, vol = (safe_float(today.get(k)) for k in ("close", "low", "vol"))
    if not 0 < low <= safe_float(today.get("open")) < close or close_position(today) < 0.55 or vol <= 0:
        return None
    for k in range(1, min(5, len(bars) - 21) + 1):
        idx = len(bars) - 1 - k
        breakout = bars[idx]
        price, push = safe_float(breakout.get("close")), safe_float(breakout.get("vol"))
        if not (0 < safe_float(breakout.get("open")) < price and close_position(breakout) >= 0.7):
            continue
        if vol >= push * 0.75 or low >= price:
            continue
        prior = bars[max(0, idx - 60):idx]
        volumes = [safe_float(b.get("vol")) for b in prior]
        if min(volumes[-20:]) <= 0 or push < 1.5 * sum(volumes[-20:]) / 20:
            continue
        highs = [safe_float(b.get("high")) for b in prior]
        lows = [safe_float(b.get("low")) for b in prior]
        # Prefer the longest confirmed platform. A prior support failure invalidates a retest.
        for span in range(len(prior), 19, -1):
            ceiling, floor = max(highs[-span:]), min(lows[-span:])
            if floor <= 0 or ceiling <= floor or ceiling > floor * max_box_ratio or price < ceiling * 1.01:
                continue
            if not ceiling * 0.975 <= low <= ceiling * 1.035 or close < ceiling:
                continue
            if any(safe_float(b.get("close")) < ceiling * 0.975 for b in bars[idx + 1:-1]):
                continue
            half = span // 2
            early = max(highs[-span:-half]) - min(lows[-span:-half])
            late = max(highs[-half:]) - min(lows[-half:])
            if late >= early or min(volumes[-span:]) <= 0:
                continue
            if sum(volumes[-half:]) / half >= sum(volumes[-span:-half]) / (span - half):
                continue
            shrink = round((1 - vol / push) * 100, 1)
            return dict(support_price=ceiling, shrink_ratio_pct=shrink, box_low=floor, box_high=ceiling,
                        box_days=span, days_since_breakout=k,
                        summary_cn=f"放量突破{span}日收敛平台后第{k}日，回踩颈线 {ceiling:.2f} 元，"
                                   f"较突破日缩量 {shrink:g}%，收阳站稳。")
    return None


def _evaluate(ctx: EvalContext, sid: str) -> list[Row]:
    chan = sid == "chan_structure_buy"
    p, bundle, td = ctx.params, ctx.bundle, ctx.trade_date
    picks = []
    limits_for = daily_limits(p)
    cache = bundle.eval_cache
    memo = None
    if cache.accepts(bundle):
        memo = cache.chan_signals if chan else cache.breakout_pullback
    for bar in ctx.day_bars:
        bar = original(bar)
        sym = bar["symbol"]
        c, amt = safe_float(bar.get("close")), safe_float(bar.get("amount_yi"))
        if c <= safe_float(bar.get("open")) or amt < p["min_amount_yi"] or bar.get("is_volume_projected"):
            continue
        if close_position(bar) < max(0.55, p["min_close_pos"]) or is_trend_fundamental_mine(bundle, sym):
            continue
        ind = bundle.industry_map.get(sym, "未分类")
        _, sector = _resolve_symbol_sector_info(bundle, sym, td, ind)
        stage = sector.get("lifecycle_stage")
        if stage == "CROWDED":
            continue
        limits = limits_for(sym)
        max_box_ratio = 1 + safe_float(limits.get("max_box_amp_pct"), 20) / 100
        key = (bundle.decision_anchor, ctx.date_idx, sym)
        if not chan:
            key += (max_box_ratio,)
        if memo is not None and key in memo and memo[key] is None:
            continue
        history = bundle.bars_by_sym.get(sym, {})
        bars = [history[d] for d in bundle.dates[:ctx.date_idx + 1] if d in history]
        if len(bars) < 22 or td not in history:
            continue
        prefix = through_signal(bars)
        base = safe_float(prefix[-11].get("close"))
        if base <= 0 or (c / base - 1) * 100 >= min(65 * daily_scale(sym), limits["max_gain_10d_pct"]):
            continue
        if memo is not None and key in memo:
            signal = memo[key]
        else:
            signal = evaluate_chan_buy_signal(prefix) if chan else breakout_pullback(prefix, max_box_ratio=max_box_ratio)
            if memo is not None:
                memo[key] = MappingProxyType(signal) if signal is not None else None
        if not signal:
            continue
        view = bundle
        if prefix is not bars:
            days = (d for d in bundle.dates[:ctx.date_idx + 1] if d in history)
            view = replace(bundle, bars_by_sym={sym: dict(zip(days, prefix, strict=True))})
        stats = _compute_symbol_rolling_stats(view, sym, ctx.date_idx)
        ma10, ma20 = stats["ma10"], stats["ma20"]
        if chan and c < ma20 * 0.99:
            continue
        evidence = daily_evidence(ctx, sym, bar, p)
        if evidence is None:
            continue
        support = signal["support_price"]
        distance = safe_pct_change(c, support)
        shrink = signal["shrink_ratio_pct"]
        if chan:
            title = "日线三买 · 守中枢上沿" if signal["signal_type"] == "buy3" else "背驰二买 · 守一买低点"
        else:
            title = f"突破第{signal['days_since_breakout']}日缩量回踩 · 颈线"
        assists = ctx.ind_zt_map.get(ind, 0)
        score = 60 + min(8, shrink / 6) + evidence["dna_score"] * 0.14
        score += 5 if signal.get("signal_type") == "buy3" else 0
        score += 4 if stage in {"EMERGING", "FERMENTING"} or assists >= 2 else 0
        score += 3 if (evidence["main_net_yi"] or 0) > 0 else 0
        score = round(min(score, 98), 1)
        picks.append(dict(
            symbol=sym, code=sym.split(".")[0], name=bar["name"], industry=ind, price=round(c, 2),
            pct_chg=safe_float(bar.get("pct_chg")), amount_yi=amt, score=score,
            grade="S" if score >= 82 else ("A" if score >= 68 else "B"),
            emotion_stage=ctx.stage_key, emotion_temp=ctx.temp, sector_zt_count=assists,
            signal_tag=f"{title}{support:.2f}", reason_brief=signal["summary_cn"] + quality_note(evidence),
            factors={**signal, **evidence, "support_dev_pct": distance,
                     "struct_low": support if chan else safe_float(bar.get("low"))},
            quadrant=dict(x=distance, y=shrink, size=amt, sweet=0 <= distance <= 3.5 and 25 <= shrink <= 65),
            levels=_make_trend_levels(c, ma10, ma20, get_exit_profile(sid), ma5=stats["ma5"]),
        ))
    return picks


def eval_chan_structure_buy(ctx: EvalContext) -> list[Row]:
    return _evaluate(ctx, "chan_structure_buy")


def eval_breakout_pullback_vcp(ctx: EvalContext) -> list[Row]:
    return _evaluate(ctx, "breakout_pullback_vcp")
