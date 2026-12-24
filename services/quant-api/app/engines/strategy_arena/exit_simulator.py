"""Strategy-specific realistic multi-day exit simulator (ported from research/ step2 & step6c).

Replaces one-size-fits-all T+1 close liquidation for trend/pullback strategies with:
- Dual-layer structural stop: intraday hard floor + close-confirm structure stop (avoids intraday fake-out washouts)
- Split Take-Profit TP1: lock 50% at the profile threshold and raise remaining stop to breakeven (+0.3%)
- Trailing MA5/MA10 & peak-drawdown exit on remaining tranche (skipping sealed limit-up days)
- T+1 holding constraint, locked limit-down handling, 0.30% round-trip cost & max-1-per-industry slot cap
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import fsum
from typing import Any

from app.engines.call_auction.seal_state_machine import is_locked_lower as _is_locked_limit_down
from app.engines.strategy_arena.as_of import industries_on
from app.engines.strategy_arena.benchmark import benchmark_days
from app.engines.strategy_arena.models import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
)
from app.utils.math_safe import safe_div, safe_float, safe_mean

from .exit_risk import (
    capped_support,
    effective_hard_stop_pct,
    exit_version_tag,
    price_cmp,
    signal_atr_fraction,
    trailing_ma,
)
from .outcomes import entry_day, resolve_canonical_entry_price, traded, unbuyable
from .stock_dna import limit_up_threshold

COST_ONE_WAY = 0.0015  # 0.15% each side = 0.30% round-trip
_ATR_UNSET = object()

EXIT_REASON_CN: dict[str, str] = {
    "EARLY_WEAK": "早期弱势提前离场",
    "HARD_STOP": "盘中硬止损",
    "BE_STOP": "保本防守离场",
    "STRUCT_STOP": "收盘结构止损",
    "TRAIL_TP": "分批后移动止盈",
    "TIME": "周期到期兑现",
}


@dataclass(frozen=True)
class ExitProfile:
    mode: str  # "split_trail" | "t1_close"
    label: str
    hard_stop_pct: float = 0.08
    use_close_struct_stop: bool = True
    tp1_pct: float = 0.09
    tp1_fraction: float = 0.50
    trail_ma: str = "ma5"  # "ma5" | "ma10"
    trail_dd_pct: float = 0.065
    max_hold: int = 12
    dynamic: bool = True


DEFAULT_T1_PROFILE = ExitProfile(
    mode="t1_close", label="次日收盘兑现", use_close_struct_stop=False, dynamic=False,
)

BURST_PULLBACK_PROFILE = ExitProfile(
    mode="split_trail", label="短波分批止盈+5日防守",
    hard_stop_pct=0.07, use_close_struct_stop=True, tp1_pct=0.065, tp1_fraction=0.50,
    trail_ma="ma5", trail_dd_pct=0.05, max_hold=8,
)

TREND_CORE_PROFILE = ExitProfile(
    mode="split_trail", label="中军低吸分批止盈+均线防守",
    hard_stop_pct=0.075, use_close_struct_stop=False, tp1_pct=0.07, tp1_fraction=0.50,
    trail_ma="ma10", trail_dd_pct=0.055, max_hold=15,
)

TREND_ROTATION_PROFILE = ExitProfile(
    mode="split_trail", label="趋势突破分批止盈+10日防守",
    hard_stop_pct=0.08, use_close_struct_stop=True, tp1_pct=0.075, tp1_fraction=0.50,
    trail_ma="ma10", trail_dd_pct=0.055, max_hold=16,
)

DEFENSIVE_ROTATION_PROFILE = ExitProfile(
    mode="split_trail", label="防御轮动稳健止盈+10日防守",
    hard_stop_pct=0.065, use_close_struct_stop=False, tp1_pct=0.06, tp1_fraction=0.50,
    trail_ma="ma10", trail_dd_pct=0.045, max_hold=15,
)

STRATEGY_EXIT_PROFILES: dict[str, ExitProfile] = {
    "chan_structure_buy": replace(TREND_CORE_PROFILE, use_close_struct_stop=True),
    "breakout_pullback_vcp": TREND_ROTATION_PROFILE,
    "first_board_pullback": replace(BURST_PULLBACK_PROFILE, use_close_struct_stop=False),
    "mainline_leader_dip": TREND_CORE_PROFILE,
    "vol_breakout": BURST_PULLBACK_PROFILE,
    "sector_resonance_trend": TREND_ROTATION_PROFILE,
    "inst_vcp_breakout": TREND_ROTATION_PROFILE,
    "trend_core_dip_v2": TREND_CORE_PROFILE,
    "consumer_dividend_rotation": DEFENSIVE_ROTATION_PROFILE,
}


_V1_BURST_PULLBACK_PROFILE = ExitProfile(
    mode="split_trail",
    dynamic=False,
    label="分批止盈+5日结构防守",
    hard_stop_pct=0.075,
    use_close_struct_stop=True,
    tp1_pct=0.08,
    tp1_fraction=0.50,
    trail_ma="ma5",
    trail_dd_pct=0.06,
    max_hold=9,
)

_V1_TREND_CORE_PROFILE = ExitProfile(
    mode="split_trail",
    dynamic=False,
    label="分批止盈+10日趋势防守",
    hard_stop_pct=0.085,
    use_close_struct_stop=True,
    tp1_pct=0.10,
    tp1_fraction=0.50,
    trail_ma="ma10",
    trail_dd_pct=0.075,
    max_hold=18,
)

_V1_TREND_ROTATION_PROFILE = ExitProfile(
    mode="split_trail",
    dynamic=False,
    label="分批止盈+20日波段防守",
    hard_stop_pct=0.08,
    use_close_struct_stop=True,
    tp1_pct=0.12,
    tp1_fraction=0.50,
    trail_ma="ma20",
    trail_dd_pct=0.09,
    max_hold=25,
)

_V1_STRATEGY_EXIT_PROFILES: dict[str, ExitProfile] = {
    "first_board_pullback": _V1_BURST_PULLBACK_PROFILE,
    "mainline_leader_dip": _V1_TREND_CORE_PROFILE,
    "vol_breakout": _V1_TREND_CORE_PROFILE,
    "sector_resonance_trend": _V1_TREND_ROTATION_PROFILE,
    "inst_vcp_breakout": _V1_TREND_ROTATION_PROFILE,
    "trend_core_dip_v2": _V1_TREND_ROTATION_PROFILE,
    "consumer_dividend_rotation": _V1_TREND_ROTATION_PROFILE,
}


def inherit_exit_rules(strategy_id: str, parent_exit: str | None, params: dict[str, Any]) -> dict[str, Any]:
    """Persist the validated exit separately from the new version's display tag."""
    child = params.copy()
    child.pop("_exit_version_tag", None)
    if parent_exit == "v1.0" and strategy_id in _V1_STRATEGY_EXIT_PROFILES:
        child["_exit_version_tag"] = parent_exit
    return child


def get_exit_profile(
    strategy_id: str | None, version_tag: str | None = None, params: dict[str, Any] | None = None,
) -> ExitProfile:
    version_tag = exit_version_tag(version_tag, params=params)
    profiles = _V1_STRATEGY_EXIT_PROFILES if version_tag == "v1.0" and strategy_id in _V1_STRATEGY_EXIT_PROFILES else STRATEGY_EXIT_PROFILES
    return profiles.get((strategy_id or "").strip(), DEFAULT_T1_PROFILE)


def _is_sealed_limit_up(bundle: MarketHistoryBundle, symbol: str, trade_date: str, bar: dict[str, Any]) -> bool:
    lp = (bundle.limits_by_date.get(trade_date) or {}).get(symbol.upper())
    if lp and lp.get("limit_type") == "u" and not lp.get("is_break"):
        return True
    pct = safe_float(bar.get("pct_chg"), 0.0)
    h = safe_float(bar.get("high"), 0.0)
    c = safe_float(bar.get("close"), 0.0)
    return h > 0 and price_cmp(c, h) == 0 and price_cmp(pct, limit_up_threshold(symbol)) >= 0


def simulate_trade_exit_on_bundle(
    bundle: MarketHistoryBundle,
    symbol: str,
    entry_td: str,
    entry_price: float,
    profile: ExitProfile,
    *,
    entry_mode: str = "",
    struct_low: float | None = None,
    atr_14_pct: object = _ATR_UNSET,
    one_way_cost: float = COST_ONE_WAY,
    fills: list[tuple[str, float, float]] | None = None,
) -> dict[str, Any] | None:
    """Simulate causal T+1..T+max_hold split TP1 + dual-layer structural stop exit on `MarketHistoryBundle`."""
    sym = symbol.upper()

    signal_idx = bundle.date_to_idx.get(entry_td)
    opening = entry_mode in {"NEXT_OPEN", "AUCTION_OPEN"}
    buy_px = (resolve_canonical_entry_price(bundle, sym, entry_td, entry_price, entry_mode=entry_mode)
              if opening else safe_float(entry_price))
    entry_td = entry_day(bundle, entry_td, entry_mode)
    d_idx = bundle.date_to_idx.get(entry_td)
    if unbuyable(bundle, sym, entry_td, opening):
        return None
    if d_idx is None or signal_idx is None or buy_px <= 0:
        return None

    sym_bars = bundle.bars_by_sym.get(sym, {})
    b0 = sym_bars.get(entry_td) or {}
    if not opening and safe_float(b0.get("close"), 0.0) > 0:
        buy_px = safe_float(b0.get("close"), buy_px)
    if profile.mode == "t1_close":
        for idx in range(d_idx + 1, len(bundle.dates)):
            day = bundle.dates[idx]
            bar = sym_bars.get(day, {})
            close = safe_float(bar.get("close"))
            if close > 0 and traded(bar) and not _is_locked_limit_down(sym, bar, at_close=True):
                if fills is not None:
                    fills.append((day, 1., close))
                net = (close * (1 - one_way_cost) / (buy_px * (1 + one_way_cost)) - 1) * 100
                return dict(exit_trade_date=day, exit_date_idx=idx, exit_reason="TIME", hold_days=idx - d_idx,
                            net_ret_pct=round(net, 2), exit_reason_cn=EXIT_REASON_CN["TIME"])
        return None
    stop_pct = profile.hard_stop_pct
    if profile.dynamic:
        # No entry-session range is known at an opening auction.
        cutoff = signal_idx - 1 if entry_mode == "AUCTION_OPEN" else signal_idx
        atr = signal_atr_fraction(bundle, sym, cutoff) if atr_14_pct is _ATR_UNSET else safe_float(atr_14_pct) / 100
        stop_pct = effective_hard_stop_pct(stop_pct, atr, sym)
    hard_stop_px = buy_px * (1.0 - stop_pct)
    struct_stop_px = 0.0
    if profile.use_close_struct_stop:
        if profile.dynamic:
            # Archived support is in unadjusted signal-day units. Convert it exactly once.
            signal_bar = sym_bars.get(bundle.dates[signal_idx]) or {}
            ratio = safe_float(signal_bar.get("qfq_ratio"), 1.0)
            struct_stop_px = capped_support(safe_float(struct_low) * ratio, buy_px)
        else:
            support = safe_float(struct_low)
            if support <= 0:
                ma = trailing_ma(bundle, sym, d_idx, "ma10", buy_px * 0.96)
                support = min(safe_float(b0.get("low"), buy_px * 0.97), ma * 0.985)
            struct_stop_px = min(buy_px * 0.965, max(hard_stop_px, support * 0.992))

    fwd: list[tuple[int, str, dict[str, Any]]] = []
    for i in range(d_idx + 1, len(bundle.dates)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if traded(b) and safe_float(b.get("close"), 0.0) > 0:
            fwd.append((i, td, b))
            if len(fwd) >= max(3, profile.max_hold) and not _is_locked_limit_down(sym, b, at_close=True):
                break
    if not fwd or profile.max_hold < 1:
        return None

    f3 = fwd[:3]
    min_low_3d = min(safe_float(b.get("low"), buy_px) for _, _, b in f3)
    max_high_3d = max(safe_float(b.get("high"), buy_px) for _, _, b in f3)
    max_close_3d = max(safe_float(b.get("close"), buy_px) for _, _, b in f3)
    mae_3d_pct = (min_low_3d / buy_px - 1.0) * 100.0
    mfe_3d_pct = (max_high_3d / buy_px - 1.0) * 100.0
    escape_3d = price_cmp(max_close_3d, buy_px * 1.02) >= 0 or price_cmp(max_high_3d, buy_px * 1.03) >= 0

    rem_weight = 1.0
    realized_pnl_frac = 0.0
    tp1_hit = False
    peak_px = buy_px
    pending = ""

    def _sell_ret(exit_p: float) -> float:
        return (exit_p * (1.0 - one_way_cost)) / (buy_px * (1.0 + one_way_cost)) - 1.0

    for pos, (b_idx, b_td, bar) in enumerate(fwd, 1):
        o = safe_float(bar.get("open"))
        c = safe_float(bar["close"])
        locked = _is_locked_limit_down(sym, bar)
        if pending:
            if locked or (o <= 0 and _is_locked_limit_down(sym, bar, at_close=True)):
                continue
            final_exit_reason = pending
            final_exit_px = o if o > 0 else c
            break

        h = safe_float(bar.get("high"), max(o, c))
        low = safe_float(bar.get("low"), min(o or c, c))
        peak_px = max(peak_px, h)
        if not locked:
            # A gap fills at the open. When both intraday thresholds trade, assume the stop first.
            active_hard = max(hard_stop_px, buy_px * 1.003) if tp1_hit else hard_stop_px
            if (o > 0 and price_cmp(o, active_hard) <= 0) or (low > 0 and price_cmp(low, active_hard) <= 0):
                final_exit_reason = "BE_STOP" if tp1_hit else "HARD_STOP"
                final_exit_px = min(o or active_hard, active_hard)
                break
            tp1_px = buy_px * (1.0 + profile.tp1_pct)
            if not tp1_hit and price_cmp(h, tp1_px) >= 0:
                realized_pnl_frac += profile.tp1_fraction * _sell_ret(max(o, tp1_px))
                if fills is not None:
                    fills.append((b_td, profile.tp1_fraction, max(o, tp1_px)))
                rem_weight -= profile.tp1_fraction
                tp1_hit = True

        close_locked = _is_locked_limit_down(sym, bar, at_close=True)
        reason = ""
        if not tp1_hit and price_cmp(c, struct_stop_px) < 0 and (profile.dynamic or not close_locked):
            reason = "STRUCT_STOP"
        elif (
            profile.dynamic and not tp1_hit and pos == 5 and price_cmp(c, buy_px) <= 0
            and price_cmp(c, fsum(safe_float(row["close"]) for _, _, row in fwd[:pos]) / pos) < 0
        ):
            reason = "EARLY_WEAK"
        elif not close_locked and (tp1_hit or price_cmp(peak_px, buy_px * 1.07) >= 0):
            ma_val = trailing_ma(bundle, sym, b_idx, profile.trail_ma, c)
            trail_dd_px = peak_px * (1.0 - profile.trail_dd_pct)
            trailing = price_cmp(c, ma_val * .992) < 0 or price_cmp(c, trail_dd_px) <= 0
            if trailing and not _is_sealed_limit_up(bundle, sym, b_td, bar):
                reason = "TRAIL_TP"
        if pos >= profile.max_hold and (not reason or close_locked):
            reason = "TIME"
        if reason:
            if close_locked:
                # Keep the decision even if the first tradable day rebounds above the trigger.
                pending = reason
                continue
            final_exit_reason, final_exit_px = reason, c
            break
    else:
        return None

    if fills is not None:
        fills.append((b_td, 1., final_exit_px))
    realized_pnl_frac += rem_weight * _sell_ret(final_exit_px)
    return {
        "exit_trade_date": b_td,
        "exit_date_idx": b_idx,
        "exit_reason": final_exit_reason,
        "exit_reason_cn": EXIT_REASON_CN.get(final_exit_reason, final_exit_reason),
        "hold_days": pos,
        "tp1_hit": tp1_hit,
        "net_ret_pct": round(realized_pnl_frac * 100.0, 2),
        "mae_3d_pct": round(mae_3d_pct, 2),
        "mfe_3d_pct": round(mfe_3d_pct, 2),
        "escape_3d": escape_3d,
    }


def simulate_multiday_slot_portfolio(
    bundle: MarketHistoryBundle,
    timeline: list[str],
    by_date: dict[str, list[dict[str, Any]]],
    *,
    max_slots: int = 3,
    max_per_industry: int = 1,
) -> dict[str, Any]:
    """Concentrated multi-day slot portfolio (disciplined emotion cap + industry cap vs unconstrained)."""
    cash_disc = 100.0
    pos_disc: dict[str, dict[str, Any]] = {}
    peak_disc = 100.0
    max_dd_disc = 0.0

    cash_raw = 100.0
    pos_raw: dict[str, dict[str, Any]] = {}
    peak_raw = 100.0
    max_dd_raw = 0.0

    equity_curve: list[dict[str, Any]] = []

    signal_returns: dict[str, list[float]] = {}

    def _mtm_equity(cash: float, positions: dict[str, dict[str, Any]], td: str) -> float:
        pv = 0.0
        for sym, pos in positions.items():
            b = bundle.bars_by_sym.get(sym, {}).get(td)
            if traded(b) and safe_float(b.get("close"), 0.0) > 0:
                pos["last_px"] = safe_float(b["close"], pos["last_px"])
            pv += pos["alloc"] * max(0.2, min(3.0, safe_div(pos["last_px"], pos["entry_px"], 1.0)))
        return cash + pv

    for td, sh_ret, cy_ret in benchmark_days(bundle, timeline):
        # 1. Settle positions exiting on or before td
        for sym in [s for s, p in pos_disc.items() if p["exit_td"] is not None and p["exit_td"] <= td]:
            p = pos_disc.pop(sym)
            cash_disc += p["alloc"] * max(0.2, min(2.5, 1.0 + p["net_ret_pct"] / 100.0))
        for sym in [s for s, p in pos_raw.items() if p["exit_td"] is not None and p["exit_td"] <= td]:
            p = pos_raw.pop(sym)
            cash_raw += p["alloc"] * max(0.2, min(2.5, 1.0 + p["net_ret_pct"] / 100.0))

        day_picks = sorted(
            (p for p in by_date.get(td, []) if p.get("outcome_status") != "UNBUYABLE"
             and (td not in bundle.bars_by_sym.get(p["symbol"], {}) or traded(bundle.bars_by_sym[p["symbol"]][td]))),
            key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score")), x["symbol"]),
        )
        pulse = bundle.pulse_by_date.get(td)
        d_idx = bundle.date_to_idx.get(td, 0)
        prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if d_idx > 0 else None
        stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)
        pos_cap = EMOTION_CAP_MAP.get(stage_key, 0)

        if day_picks:
            sa_picks = [x for x in day_picks if x.get("grade") in ("S", "A")]
            pool = sa_picks if sa_picks else day_picks
            # Report the signal return only when it becomes observable.
            for cand in pool[:max_slots]:
                exit_td = cand.get("exit_trade_date")
                if exit_td is not None and cand.get("exit_net_ret_pct") is not None:
                    signal_returns.setdefault(exit_td, []).append(safe_float(cand["exit_net_ret_pct"]))

            # Disciplined entries: respect emotion cap & max_per_industry
            cur_disc_eq = _mtm_equity(cash_disc, pos_disc, td)
            target_invested = cur_disc_eq * (pos_cap / 100.0)
            cur_invested = cur_disc_eq - cash_disc
            avail_budget = max(0.0, min(cash_disc, target_invested - cur_invested))
            slot_size = cur_disc_eq / max(1, max_slots)

            industries = industries_on(bundle, td)
            for cand in pool:
                if len(pos_disc) >= max_slots or avail_budget < slot_size * 0.35:
                    break
                sym = str(cand["symbol"]).upper()
                if sym in pos_disc:
                    continue
                ind = str(cand.get("industry") or industries.get(sym, "其他"))
                if sum(1 for p in pos_disc.values() if p["industry"] == ind) >= max_per_industry:
                    continue
                entry_px = safe_float(cand.get("entry_close") or cand.get("price"), 0.0)
                if entry_px <= 0:
                    continue
                alloc = min(avail_budget, slot_size)
                cash_disc -= alloc
                avail_budget -= alloc
                pos_disc[sym] = {
                    "industry": ind,
                    "entry_px": entry_px,
                    "last_px": entry_px,
                    "exit_td": cand.get("exit_trade_date"),
                    "net_ret_pct": safe_float(cand.get("exit_net_ret_pct")),
                    "alloc": alloc,
                }

            # Unconstrained entries: 100% cap, no industry cap
            cur_raw_eq = _mtm_equity(cash_raw, pos_raw, td)
            raw_slot = cur_raw_eq / max(1, max_slots)
            for cand in pool:
                if len(pos_raw) >= max_slots or cash_raw < raw_slot * 0.35:
                    break
                sym = str(cand["symbol"]).upper()
                if sym in pos_raw:
                    continue
                entry_px = safe_float(cand.get("entry_close") or cand.get("price"), 0.0)
                if entry_px <= 0:
                    continue
                alloc = min(cash_raw, raw_slot)
                cash_raw -= alloc
                pos_raw[sym] = {
                    "industry": "",
                    "entry_px": entry_px,
                    "last_px": entry_px,
                    "exit_td": cand.get("exit_trade_date"),
                    "net_ret_pct": safe_float(cand.get("exit_net_ret_pct")),
                    "alloc": alloc,
                }

        eq_disc = _mtm_equity(cash_disc, pos_disc, td)
        peak_disc = max(peak_disc, eq_disc)
        max_dd_disc = max(max_dd_disc, safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0)

        eq_raw = _mtm_equity(cash_raw, pos_raw, td)
        peak_raw = max(peak_raw, eq_raw)
        max_dd_raw = max(max_dd_raw, safe_div(peak_raw - eq_raw, peak_raw, 0.0) * 100.0)

        equity_curve.append(
            {
                "trade_date": td,
                "mmdd": td[5:],
                "stage_key": stage_key,
                "stage_label": EMOTION_LABEL_MAP.get(stage_key, "待补"),
                "temp": temp,
                "pos_cap_pct": pos_cap,
                "picks_count": len(day_picks),
                "day_signal_pct": round(safe_mean(signal_returns.pop(td, [])), 2),
                "disc_return_pct": round(eq_disc - 100.0, 2),
                "disc_equity_wan": round(eq_disc, 2),
                "raw_return_pct": round(eq_raw - 100.0, 2),
                "sh_return_pct": sh_ret,
                "cy_return_pct": cy_ret,
            }
        )

    final_disc = _mtm_equity(cash_disc, pos_disc, timeline[-1]) if timeline else 100.0
    final_raw = _mtm_equity(cash_raw, pos_raw, timeline[-1]) if timeline else 100.0
    return {
        "eq_disc": final_disc,
        "max_dd_disc": max_dd_disc,
        "eq_raw": final_raw,
        "max_dd_raw": max_dd_raw,
        "equity_curve": equity_curve,
    }
