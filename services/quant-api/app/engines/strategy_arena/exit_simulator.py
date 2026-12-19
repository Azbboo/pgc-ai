"""Strategy-specific realistic multi-day exit simulator (ported from research/ step2 & step6c).

Replaces one-size-fits-all T+1 close liquidation for trend/pullback strategies with:
- Dual-layer structural stop: intraday hard floor + close-confirm structure stop (avoids intraday fake-out washouts)
- Split Take-Profit TP1: lock 50% at the profile threshold and raise remaining stop to breakeven (+0.3%)
- Trailing MA5/MA10 & peak-drawdown exit on remaining tranche (skipping sealed limit-up days)
- T+1 holding constraint, locked limit-down handling, 0.30% round-trip cost & max-1-per-industry slot cap
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.engines.strategy_arena.as_of import industries_on
from app.engines.strategy_arena.benchmark import benchmark_days
from app.engines.strategy_arena.models import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    MarketHistoryBundle,
    _compute_symbol_rolling_stats,
    derive_emotion_stage_from_pulse,
)
from app.utils.math_safe import safe_div, safe_float, safe_mean, safe_pct_change

COST_ONE_WAY = 0.0015  # 0.15% each side = 0.30% round-trip

EXIT_REASON_CN: dict[str, str] = {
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


DEFAULT_T1_PROFILE = ExitProfile(mode="t1_close", label="次日收盘兑现")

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
    "chan_structure_buy": TREND_CORE_PROFILE,
    "breakout_pullback_vcp": TREND_ROTATION_PROFILE,
    "first_board_pullback": BURST_PULLBACK_PROFILE,
    "mainline_leader_dip": TREND_CORE_PROFILE,
    "vol_breakout": BURST_PULLBACK_PROFILE,
    "sector_resonance_trend": TREND_ROTATION_PROFILE,
    "inst_vcp_breakout": TREND_ROTATION_PROFILE,
    "trend_core_dip_v2": TREND_CORE_PROFILE,
    "consumer_dividend_rotation": DEFENSIVE_ROTATION_PROFILE,
}


_V1_BURST_PULLBACK_PROFILE = ExitProfile(
    mode="split_trail",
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


def get_exit_profile(strategy_id: str | None, version_tag: str | None = None) -> ExitProfile:
    profiles = _V1_STRATEGY_EXIT_PROFILES if version_tag == "v1.0" and strategy_id in _V1_STRATEGY_EXIT_PROFILES else STRATEGY_EXIT_PROFILES
    return profiles.get((strategy_id or "").strip(), DEFAULT_T1_PROFILE)


def _limit_threshold_pct(symbol: str) -> float:
    code = symbol.upper().split(".")[0]
    if code.startswith(("300", "301", "688", "689")):
        return 19.5
    if code.startswith(("8", "4", "92")):
        return 29.5
    return 9.5


def _is_locked_limit_down(symbol: str, bar: dict[str, Any], *, at_close: bool = False) -> bool:
    o = safe_float(bar.get("open"), 0.0)
    h = safe_float(bar.get("high"), 0.0)
    l_px = safe_float(bar.get("low"), 0.0)
    c = safe_float(bar.get("close"), 0.0)
    pct = safe_float(bar.get("pct_chg"), safe_pct_change(c, bar.get("prev_close")))
    if c <= 0:
        return False
    lim = _limit_threshold_pct(symbol)
    # A tradable morning does not let a close-only order fill through a sealed lower limit.
    if at_close:
        return pct <= -lim and abs(c - l_px) < 1e-4
    return abs(o - c) < 1e-4 and abs(h - l_px) < 1e-4 and pct <= -lim


def _is_sealed_limit_up(bundle: MarketHistoryBundle, symbol: str, trade_date: str, bar: dict[str, Any]) -> bool:
    lp = (bundle.limits_by_date.get(trade_date) or {}).get(symbol.upper())
    if lp and lp.get("limit_type") == "u" and not lp.get("is_break"):
        return True
    pct = safe_float(bar.get("pct_chg"), 0.0)
    h = safe_float(bar.get("high"), 0.0)
    c = safe_float(bar.get("close"), 0.0)
    return h > 0 and abs(c - h) < 1e-4 and pct >= _limit_threshold_pct(symbol)


def _trailing_ma(bundle: MarketHistoryBundle, symbol: str, date_idx: int, ma_kind: str, fallback: float) -> float:
    st = _compute_symbol_rolling_stats(bundle, symbol, date_idx)
    val = safe_float(st.get(ma_kind), 0.0)
    return val if val > 0 else fallback


def simulate_trade_exit_on_bundle(
    bundle: MarketHistoryBundle,
    symbol: str,
    entry_td: str,
    entry_price: float,
    profile: ExitProfile,
    *,
    entry_mode: str = "",
    struct_low: float | None = None,
    one_way_cost: float = COST_ONE_WAY,
) -> dict[str, Any] | None:
    """Simulate causal T+1..T+max_hold split TP1 + dual-layer structural stop exit on `MarketHistoryBundle`."""
    sym = symbol.upper()
    from .outcomes import entry_day, locked_entry, resolve_canonical_entry_price

    opening = entry_mode in {"NEXT_OPEN", "AUCTION_OPEN"}
    buy_px = (resolve_canonical_entry_price(bundle, sym, entry_td, entry_price, entry_mode=entry_mode)
              if opening else safe_float(entry_price))
    entry_td = entry_day(bundle, entry_td, entry_mode)
    d_idx = bundle.date_to_idx.get(entry_td)
    if locked_entry(bundle, sym, entry_td, opening):
        return None
    if d_idx is None or buy_px <= 0:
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
            if close > 0 and not _is_locked_limit_down(sym, bar, at_close=True):
                net = (close * (1 - one_way_cost) / (buy_px * (1 + one_way_cost)) - 1) * 100
                return dict(exit_trade_date=day, exit_date_idx=idx, exit_reason="TIME", hold_days=idx - d_idx,
                            net_ret_pct=round(net, 2), exit_reason_cn=EXIT_REASON_CN["TIME"])
        return None
    if struct_low is None or struct_low <= 0:
        ma10_0 = _trailing_ma(bundle, sym, d_idx, "ma10", buy_px * 0.96)
        b0_low = safe_float(b0.get("low"), buy_px * 0.97)
        struct_low = min(b0_low, ma10_0 * 0.985)

    fwd: list[tuple[int, str, dict[str, Any]]] = []
    for i in range(d_idx + 1, len(bundle.dates)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None and safe_float(b.get("close"), 0.0) > 0:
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
    escape_3d = (max_close_3d >= buy_px * 1.02) or (max_high_3d >= buy_px * 1.03)

    hard_stop_px = buy_px * (1.0 - profile.hard_stop_pct)
    struct_stop_px = min(buy_px * 0.965, max(hard_stop_px, struct_low * 0.992))

    rem_weight = 1.0
    realized_pnl_frac = 0.0
    tp1_hit = False
    peak_px = buy_px

    horizon = min(profile.max_hold, len(fwd))
    final_exit_reason = "TIME"
    final_exit_pos = horizon - 1
    final_exit_idx, final_exit_date, last_bar = fwd[final_exit_pos]
    final_exit_px = safe_float(last_bar.get("close"), buy_px)

    def _sell_ret(exit_p: float) -> float:
        return (exit_p * (1.0 - one_way_cost)) / (buy_px * (1.0 + one_way_cost)) - 1.0

    for pos in range(horizon):
        b_idx, b_td, bar = fwd[pos]
        o = safe_float(bar.get("open"), buy_px)
        h = safe_float(bar.get("high"), max(o, buy_px))
        l_px = safe_float(bar.get("low"), min(o, buy_px))
        c = safe_float(bar.get("close"), o)
        peak_px = max(peak_px, h)

        if _is_locked_limit_down(sym, bar):
            continue

        # 1. Hard intraday floor (upgrades to breakeven +0.3% after TP1 locks half)
        active_hard = max(hard_stop_px, buy_px * 1.003) if tp1_hit else hard_stop_px
        if o <= active_hard:
            realized_pnl_frac += rem_weight * _sell_ret(o)
            rem_weight = 0.0
            final_exit_reason = "BE_STOP" if tp1_hit else "HARD_STOP"
            final_exit_px, final_exit_pos, final_exit_idx, final_exit_date = o, pos, b_idx, b_td
            break
        if l_px <= active_hard:
            realized_pnl_frac += rem_weight * _sell_ret(active_hard)
            rem_weight = 0.0
            final_exit_reason = "BE_STOP" if tp1_hit else "HARD_STOP"
            final_exit_px, final_exit_pos, final_exit_idx, final_exit_date = active_hard, pos, b_idx, b_td
            break

        # 2. Split Take-Profit TP1 (lock 50% at the profile threshold)
        if profile.mode == "split_trail" and not tp1_hit:
            tp1_px = buy_px * (1.0 + profile.tp1_pct)
            if h >= tp1_px:
                ex1 = max(o, tp1_px)
                realized_pnl_frac += profile.tp1_fraction * _sell_ret(ex1)
                rem_weight -= profile.tp1_fraction
                tp1_hit = True

        if _is_locked_limit_down(sym, bar, at_close=True):
            continue
        # 3. Close-confirm structural stop before TP1 (refuses intraday washout fake-outs)
        if not tp1_hit and profile.use_close_struct_stop and c < struct_stop_px:
            realized_pnl_frac += rem_weight * _sell_ret(c)
            rem_weight = 0.0
            final_exit_reason = "STRUCT_STOP"
            final_exit_px, final_exit_pos, final_exit_idx, final_exit_date = c, pos, b_idx, b_td
            break

        # 4. Trailing MA / peak-drawdown exit for remaining position
        if tp1_hit or peak_px >= buy_px * 1.07:
            ma_val = _trailing_ma(bundle, sym, b_idx, profile.trail_ma, c)
            trail_dd_px = peak_px * (1.0 - profile.trail_dd_pct)
            if not _is_sealed_limit_up(bundle, sym, b_td, bar) and (c < ma_val * 0.992 or c <= trail_dd_px):
                realized_pnl_frac += rem_weight * _sell_ret(c)
                rem_weight = 0.0
                final_exit_reason = "TRAIL_TP"
                final_exit_px, final_exit_pos, final_exit_idx, final_exit_date = c, pos, b_idx, b_td
                break

    if rem_weight > 0.0:
        # The last available quote is not a time exit until the full holding period elapses.
        if horizon < profile.max_hold:
            return None
        if _is_locked_limit_down(sym, last_bar, at_close=True):
            for pos, (idx, day, bar) in enumerate(fwd[horizon:], start=horizon):
                if _is_locked_limit_down(sym, bar):
                    continue
                final_exit_pos, final_exit_idx, final_exit_date = pos, idx, day
                final_exit_px = safe_float(bar.get("open") or bar.get("close"), buy_px)
                break
            else:
                return None
        realized_pnl_frac += rem_weight * _sell_ret(final_exit_px)

    return {
        "exit_trade_date": final_exit_date,
        "exit_date_idx": final_exit_idx,
        "exit_reason": final_exit_reason,
        "exit_reason_cn": EXIT_REASON_CN.get(final_exit_reason, final_exit_reason),
        "hold_days": final_exit_pos + 1,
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
            if b is not None and safe_float(b.get("close"), 0.0) > 0:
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
            by_date.get(td, []),
            key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score"))),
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
