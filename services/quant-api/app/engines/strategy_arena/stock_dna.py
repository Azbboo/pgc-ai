"""Point-in-time trading behaviour. One optional memo per evaluation, never global."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.utils.math_safe import clamp, safe_div, safe_float, safe_mean, safe_pct_change

from .board_scale import ScaleMode, auction_scale, board_scale_for_symbol, daily_scale
from .signal_prices import original

if TYPE_CHECKING:
    from .models import EvalContext, MarketHistoryBundle


def limit_up_threshold(symbol: str) -> float:
    return 10 * board_scale_for_symbol(symbol) - 0.5


def is_bar_touched_limit_up(symbol: str, bar: dict[str, Any]) -> bool:
    pc = safe_float(bar.get("prev_close"))
    return pc > 0 and safe_pct_change(safe_float(bar.get("high")), pc) >= limit_up_threshold(symbol) - 0.2


def is_bar_sealed_limit_up(symbol: str, bar: dict[str, Any], lp: dict[str, Any] | None = None) -> bool:
    if lp is not None and lp.get("limit_type") == "u":
        return not bool(lp.get("is_break"))
    c, h = safe_float(bar.get("close")), safe_float(bar.get("high"))
    pc = safe_float(bar.get("prev_close"))
    return pc > 0 and h > 0 and c >= h * 0.998 and safe_pct_change(c, pc) >= limit_up_threshold(symbol)


def is_bar_broken_board(symbol: str, bar: dict[str, Any], lp: dict[str, Any] | None = None) -> bool:
    if lp is not None and lp.get("limit_type") == "u":
        return bool(lp.get("is_break"))
    return is_bar_touched_limit_up(symbol, bar) and not is_bar_sealed_limit_up(symbol, bar)


def close_position(bar: dict[str, Any]) -> float:
    c, h, low = (safe_float(bar.get(k)) for k in ("close", "high", "low"))
    if low <= 0 or h < low:
        return 0.0
    return round(clamp(safe_div(c - low, max(h - low, 0.01)), 0.0, 1.0), 10)


def compute_stock_dna(
    bundle: MarketHistoryBundle, symbol: str, date_idx: int, *, scale_mode: ScaleMode = "daily",
) -> dict[str, Any]:
    history = bundle.bars_by_sym.get(symbol, {})
    seq = []
    seq20 = []
    streak = longest = 0
    last_idx = -2
    for i in range(max(0, date_idx - 40), min(date_idx, len(bundle.dates))):
        day = bundle.dates[i]
        bar = history.get(day)
        if not bar:
            continue
        bar = original(bar)
        o, h, low, c, pc = (safe_float(bar.get(k)) for k in ("open", "high", "low", "close", "prev_close"))
        if min(o, low, c, pc) <= 0 or h < low:
            continue
        pct = safe_float(bar.get("pct_chg"), safe_pct_change(c, pc))
        lp = bundle.limits_by_date.get(day, {}).get(symbol)
        sealed = is_bar_sealed_limit_up(symbol, bar, lp)
        broken = is_bar_broken_board(symbol, bar, lp)
        seq.append((o, h, low, c, pc, pct, sealed, broken))
        # Missing sessions must not pull pre-window bars in, or join two limit-up runs.
        if i >= date_idx - 20:
            seq20.append(seq[-1])
            streak = (streak + 1 if last_idx == i - 1 else 1) if sealed else 0
            longest = max(longest, streak)
            last_idx = i
    depth = len(seq)
    if depth < 5:
        return {
            "depth": depth, "zt_cnt_20d": 0, "zt_cnt_40d": 0, "broken_cnt_40d": 0,
            "seal_rate_40d": 0.0, "scumbag_rate_20d": 0.0, "big_yang_20d": 0, "noodle_cnt_20d": 0,
            "up_follow_avg": 0.0, "up_follow_wr": 0.0, "up_follow_cnt": 0, "avg_amp_20d": 0.0,
            "max_consec_boards_20d": longest, "noodle_cnt_20d_auction": 0,
            "avg_amp_20d_norm": 0.0, "avg_amp_20d_norm_auction": 0.0,
            "avg_up_cpos_20d": 0.0, "dna_score": 50.0, "dna_tag": "样本观察中",
        }

    zt40 = broken40 = 0
    follow = []
    previous_up = False
    for o, _, _, c, _, pct, sealed, broken in seq:
        zt40 += sealed
        broken40 += broken
        if previous_up:
            follow.append(pct)
        previous_up = pct >= 3.0 and c > o

    daily, auction = daily_scale(symbol), auction_scale(symbol)
    auction_noodles = 0
    amps, up_pos = [], []
    fades = noodles = big_yang = zt20 = 0
    for o, h, low, c, pc, pct, sealed, broken in seq20:
        zt20 += sealed
        retrace = round(safe_pct_change(h, pc) - pct, 8)
        pos = safe_div(c - low, max(h - low, 0.01))
        healthy = (daily > 1.0 and c > o and pct >= 2 * daily and round(pos, 10) >= 0.45
                   and not broken and retrace < 7 * daily)
        fades += not healthy and (safe_pct_change(h, max(o, c)) >= 3.0 or retrace >= 4.5)
        noodles += pct <= -6 * daily or (retrace >= 7 * daily and pct < 0)
        auction_noodles += pct <= -6 * auction or (retrace >= 7 * auction and pct < 0)
        amps.append(safe_pct_change(h, low))
        if pct >= 1.5 and c > o:
            up_pos.append(pos)
            big_yang += pct >= 4.5 and round(pos, 10) >= 0.65

    fade = safe_div(fades, len(seq20))
    seal = safe_div(zt40, zt40 + broken40)
    avg_follow = safe_mean(follow)
    avg_amp = safe_mean(amps)
    dna = {
        "depth": depth, "zt_cnt_20d": zt20, "zt_cnt_40d": zt40, "broken_cnt_40d": broken40,
        "seal_rate_40d": seal, "scumbag_rate_20d": fade, "big_yang_20d": big_yang,
        "max_consec_boards_20d": longest, "noodle_cnt_20d_auction": auction_noodles,
        "avg_amp_20d_norm": avg_amp / daily, "avg_amp_20d_norm_auction": avg_amp / auction,
        "noodle_cnt_20d": noodles, "up_follow_avg": avg_follow,
        "up_follow_wr": safe_div(sum(x > 0 for x in follow), len(follow)), "up_follow_cnt": len(follow),
        "avg_amp_20d": avg_amp, "avg_up_cpos_20d": safe_mean(up_pos),
    }
    return auction_dna(dna) if scale_mode == "auction" else _rated(dna)


def _rated(dna: dict[str, Any]) -> dict[str, Any]:
    """Use the same loss count and normalized range for gates, rank and display."""
    fade, noodles = safe_float(dna.get("scumbag_rate_20d")), safe_float(dna.get("noodle_cnt_20d"))
    big_yang, avg_follow = safe_float(dna.get("big_yang_20d")), safe_float(dna.get("up_follow_avg"))
    score = 65 + min(10, big_yang * 2) + 5 * safe_float(dna.get("seal_rate_40d")) + clamp(avg_follow * 3, -10, 10)
    score += 10 * ((safe_float(dna.get("avg_up_cpos_20d")) or .5) - .5) - fade * 80 - noodles * 9
    if fade > 0.2:
        tag = "冲高回落偏多"
    elif noodles >= 2 or score < 48:
        tag = "股性偏弱"
    elif safe_float(dna.get("avg_amp_20d_norm")) <= 3.2 and not noodles:
        tag = "低波抗跌股性"
    elif avg_follow >= 0.5 and big_yang:
        tag = "股性活跃有溢价"
    elif fade <= 0.1 and not noodles:
        tag = "股性干净稳健"
    else:
        tag = "股性活跃有分歧"
    return {**dna, "dna_score": round(clamp(score, 5, 98), 1), "dna_tag": tag}


def auction_dna(dna: dict[str, Any]) -> dict[str, Any]:
    """Opening scorers can also receive an already materialized daily context."""
    if dna.get("depth", 0) < 5 or "noodle_cnt_20d_auction" not in dna:
        return dna
    return _rated({
        **dna, "noodle_cnt_20d": dna["noodle_cnt_20d_auction"],
        "avg_amp_20d_norm": dna.get("avg_amp_20d_norm_auction", dna.get("avg_amp_20d", 0)),
    })


def scan_dna(ctx: EvalContext, symbol: str, *, scale_mode: ScaleMode = "daily") -> dict[str, Any]:
    key = (ctx.date_idx, symbol, scale_mode)
    if key not in ctx.dna_cache:
        ctx.dna_cache[key] = compute_stock_dna(ctx.bundle, symbol, ctx.date_idx, scale_mode=scale_mode)
    result = ctx.dna_cache[key]
    cache = ctx.bundle.eval_cache
    return result.copy() if cache.enabled and ctx.dna_cache is cache.dna_cache else result
