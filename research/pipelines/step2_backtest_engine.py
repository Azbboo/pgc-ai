"""Step 2: Zero-Lookahead State-Machine Backtest Engine, 3-Execution-Mode Benchmark & Factor Ablation.

Strict A-share realism:
- Zero look-ahead bias (every signal uses strictly causal data available before execution)
- Locked limit-up cannot be bought; locked limit-down cannot be sold
- T+1 holding constraint (earliest exit is buy_td + 1)
- Round-trip transaction cost + slippage = 0.30% (0.15% each side)
- Primary exit: Dual-Layer Structural Stop (close-confirm structure + intraday hard floor)
                + Split Take-Profit (50% lock at +TP1 & move stop to breakeven, 50% MA/trail)
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

RESEARCH_DIR = Path(__file__).resolve().parent
if str(RESEARCH_DIR) not in sys.path:
    sys.path.insert(0, str(RESEARCH_DIR))

from data_prep import IS_END_DATE, OUT_DIR, load_and_prepare_data

COST_ONE_WAY = 0.0015  # 0.15% buy + 0.15% sell = 0.30% round trip


@dataclass
class ExitConfig:
    name: str
    mode: str  # "split_trail" | "struct_trail" | "fixed" | "time_stop"
    hard_stop_pct: float = 0.08
    use_close_struct_stop: bool = True
    tp1_pct: float = 0.09
    tp1_fraction: float = 0.50
    trail_ma: str = "ma5"  # "ma5" | "ma10"
    trail_dd_pct: float = 0.07
    fixed_tp_pct: float = 0.18
    time_stop_days: int = 0
    max_hold: int = 12


@dataclass
class FilterConfig:
    name: str
    t0_clean: bool = False          # L1: exclude T0 red / long upper shadow fade
    meta_clean: bool = False        # L1: exclude extreme crowding (>32), repeat>=2, high pre5d (burst)
    auc_confirm: bool = False       # L2: require non-weak auction / intraday flow confirmation
    mkt_regime: str = "none"        # L3: "none" | "ma10_or_temp" | "sh_ma20_cy" | "strict_trend"
    sector_protect: int = 0         # L4: min ind_zt_cnt on trigger or T0 day


def _is_entry_buyable(bar: pd.Series, exec_type: str) -> bool:
    if int(bar["locked_up"]) == 1:
        return False
    if exec_type == "EOD" and int(bar["close_limit_up"]) == 1:
        return False
    if exec_type == "AUC":
        lim = 9.0 if bar["board"] == "MAIN" else 18.0
        auc_pct = float(bar["auc_pct_chg"]) if pd.notna(bar["auc_pct_chg"]) else 0.0
        if auc_pct >= lim:
            return False
    return True


def _passes_market_filter(bar: pd.Series, prev_bar: pd.Series | None, mkt_regime: str, exec_type: str) -> bool:
    if mkt_regime == "none":
        return True
    # Causal: for AUC/COND (decided before/at open), use t-1 market state! For EOD (14:50), can use day t!
    ref = bar if exec_type == "EOD" else (prev_bar if prev_bar is not None else bar)
    sh_m10 = int(ref["sh_above_ma10"]) if pd.notna(ref["sh_above_ma10"]) else 1
    sh_m20 = int(ref["sh_above_ma20"]) if pd.notna(ref["sh_above_ma20"]) else 1
    cy_m10 = int(ref["cy_above_ma10"]) if pd.notna(ref["cy_above_ma10"]) else 1
    dt_cnt = float(ref["dt_cnt"]) if pd.notna(ref["dt_cnt"]) else 0.0
    temp = float(ref["mkt_temp"]) if pd.notna(ref["mkt_temp"]) else 50.0
    up_r = float(ref["up_ratio"]) if pd.notna(ref["up_ratio"]) else 0.5

    if mkt_regime == "no_crash":
        # Avoid panic crash / limit-down wave
        return dt_cnt < 25 and not (sh_m20 == 0 and cy_m10 == 0 and temp < 38)
    if mkt_regime == "index_trend":
        # At least one major index above MA10, and not limit-down panic
        return (sh_m10 == 1 or cy_m10 == 1) and dt_cnt < 25
    if mkt_regime == "strict_trend":
        # Both sh above MA20 (or MA10) AND cy not crashing, plus breadth ok
        return (sh_m20 == 1 or (sh_m10 == 1 and cy_m10 == 1)) and dt_cnt < 20 and up_r >= 0.35
    if mkt_regime == "cy_guard":
        # Guard against ChiNext bear collapse (sh_ma10 & cy_ma10 or strong bounce breadth)
        return ((sh_m10 == 1 and cy_m10 == 1) or (sh_m20 == 1 and temp >= 48)) and dt_cnt < 20
    return True


def _passes_t0_filters(ev: pd.Series, pool_bucket: str, flt: FilterConfig) -> bool:
    if flt.t0_clean:
        # Exclude T0 red close or ugly long-upper-shadow fade below entry price
        body = float(ev["body_pct"]) if pd.notna(ev["body_pct"]) else 0.0
        ushad = float(ev["upper_shadow_pct"]) if pd.notna(ev["upper_shadow_pct"]) else 0.0
        evc = float(ev["entry_vs_close_pct"]) if pd.notna(ev["entry_vs_close_pct"]) else 0.0
        cpos = float(ev["close_pos"]) if pd.notna(ev["close_pos"]) else 0.5
        if body < -1.0:
            return False
        if ushad >= 3.0 and evc < -1.0:
            return False
        if cpos < 0.45 and int(ev["close_limit_up"]) == 0:
            return False

    if flt.meta_clean:
        if float(ev["day_pool_total"]) > 32:
            return False
        if int(ev["repeat_10d"]) >= 2:
            return False
        if pool_bucket == "爆发池":
            pre5 = float(ev["pre_ret_5d"]) if pd.notna(ev["pre_ret_5d"]) else 0.0
            if pre5 > 18.0:
                return False
        # Exclude broken limit-up on T0
        if int(ev.get("is_break_zt", 0)) == 1:
            return False
    return True


def find_signal_for_event(
    ev: pd.Series,
    sb: pd.DataFrame,
    strategy: str,
    pool_bucket: str,
    obs_window: int,
    flt: FilterConfig,
) -> dict[str, Any] | None:
    """Run causal state machine: T0 -> OBSERVING (T+1..T+W) -> BUY TRIGGER or ELIMINATE."""
    if not _passes_t0_filters(ev, pool_bucket, flt):
        return None

    t0 = int(ev["td_idx"])
    if t0 not in sb.index:
        return None

    bar0 = sb.loc[t0]
    t0_open = float(bar0["open"])
    t0_high = float(bar0["high"])
    t0_low = float(bar0["low"])
    t0_close = float(bar0["close"])
    t0_vol = float(bar0["vol"])
    t0_mid = (t0_open + t0_close) / 2.0
    ep = float(ev["entry_price_qfq"]) if pd.notna(ev["entry_price_qfq"]) else t0_close

    # Strategy 1: EOD_T0_STRONG (Wait until T0 close confirmation, buy at T0 close!)
    if strategy == "EOD_T0_STRONG":
        if not _is_entry_buyable(bar0, "EOD"):
            return None
        if not _passes_market_filter(bar0, None, flt.mkt_regime, "EOD"):
            return None
        if flt.sector_protect > 0 and float(bar0.get("ind_zt_cnt", 0) or 0) < flt.sector_protect:
            return None
        cpos = float(bar0["close_pos"]) if pd.notna(bar0["close_pos"]) else 0.0
        ushad = float(bar0["upper_shadow_pct"]) if pd.notna(bar0["upper_shadow_pct"]) else 99.0
        pct = float(bar0["pct_chg"])
        vm = float(bar0["vol_mult_5d"]) if pd.notna(bar0["vol_mult_5d"]) else 1.0
        if bar0["close"] > bar0["open"] and cpos >= 0.72 and ushad <= 2.0 and 2.0 <= pct <= 8.5 and 1.1 <= vm <= 3.5:
            if flt.auc_confirm and (pd.isna(bar0["auc_pct_chg"]) or float(bar0["auc_pct_chg"]) < -1.0):
                return None
            return {
                "buy_td": t0,
                "buy_date": str(bar0["trade_date"]),
                "buy_px": t0_close,
                "exec_type": "EOD",
                "obs_days": 0,
                "struct_low": min(t0_low, float(bar0["ma5"]) if pd.notna(bar0["ma5"]) else t0_low),
                "trigger_bar": bar0,
            }
        return None

    # Walk observation window T+1 .. T+W
    obs_bars = sb[sb["td_idx"] > t0].head(obs_window)
    if len(obs_bars) == 0:
        return None

    had_pullback = False
    had_red = False
    max_high_so_far = t0_high
    min_low_so_far = t0_low
    obs_highs: list[float] = []
    prev_bar = bar0

    for step_i in range(len(obs_bars)):
        bar = obs_bars.iloc[step_i]
        obs_day = step_i + 1
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        v = float(bar["vol"])
        pct = float(bar["pct_chg"])
        ma5 = float(bar["ma5"]) if pd.notna(bar["ma5"]) else c
        ma10 = float(bar["ma10"]) if pd.notna(bar["ma10"]) else c
        ma20 = float(bar["ma20"]) if pd.notna(bar["ma20"]) else c
        cpos = float(bar["close_pos"]) if pd.notna(bar["close_pos"]) else 0.5
        vm = float(bar["vol_mult_5d"]) if pd.notna(bar["vol_mult_5d"]) else 1.0
        vol_vs_t0 = v / t0_vol if t0_vol > 0 else 1.0

        p_o, p_h, p_l, p_c, p_v = float(prev_bar["open"]), float(prev_bar["high"]), float(prev_bar["low"]), float(prev_bar["close"]), float(prev_bar["vol"])
        p_ma5 = float(prev_bar["ma5"]) if pd.notna(prev_bar["ma5"]) else p_c
        p_ma10 = float(prev_bar["ma10"]) if pd.notna(prev_bar["ma10"]) else p_c
        p_vol_vs_t0 = p_v / t0_vol if t0_vol > 0 else 1.0
        p_pct = float(prev_bar["pct_chg"])
        p_cpos = float(prev_bar["close_pos"]) if pd.notna(prev_bar["close_pos"]) else 0.5

        # ---- PRE-OPEN / INTRADAY SIGNALS (AUC & COND) checked BEFORE end-of-day elimination on day t ----
        if strategy.startswith(("COND_", "AUC_")):
            exec_type = "COND" if strategy.startswith("COND_") else "AUC"
            sec_ref = max(float(bar0.get("ind_zt_cnt", 0) or 0), float(prev_bar.get("ind_zt_cnt", 0) or 0))
            mkt_ok = _passes_market_filter(bar, prev_bar, flt.mkt_regime, exec_type)
            sec_ok = (flt.sector_protect == 0) or (sec_ref >= flt.sector_protect)

            if mkt_ok and sec_ok and _is_entry_buyable(bar, exec_type):
                auc_pct = float(bar["auc_pct_chg"]) if pd.notna(bar["auc_pct_chg"]) else (o / p_c - 1.0) * 100.0
                auc_vpct = float(bar["auc_to_pre_vol_pct"]) if pd.notna(bar["auc_to_pre_vol_pct"]) else 0.0
                auc_vrat = float(bar["auc_to_pre_auc_vol_ratio"]) if pd.notna(bar["auc_to_pre_auc_vol_ratio"]) else 0.0

                if strategy == "COND_DIP_MA5":
                    # Pre-set limit order at support after prior day shows healthy hold & shrink
                    if obs_day >= 1 and p_c >= p_ma10 * 0.99 and p_c >= t0_low * 0.99 and p_vol_vs_t0 <= 0.90:
                        trig = round(max(p_ma5 * 0.995, p_ma10 * 1.005, t0_mid * 0.995), 2)
                        if trig < p_c * 0.995 and o >= trig * 0.965 and l <= trig:
                            if not flt.auc_confirm or auc_pct >= -2.5:
                                fill_px = min(o, trig)
                                return {
                                    "buy_td": int(bar["td_idx"]),
                                    "buy_date": str(bar["trade_date"]),
                                    "buy_px": fill_px,
                                    "exec_type": "COND",
                                    "obs_days": obs_day,
                                    "struct_low": min(t0_low, p_ma10 * 0.985),
                                    "trigger_bar": bar,
                                }

                elif strategy == "COND_BRK_HIGH":
                    # After >=1 washout/red/down day holding support & shrinking volume, breakout above yesterday's high!
                    p_was_wash = (p_c < p_o) or (p_pct < 0) or (p_c < max_high_so_far * 0.97)
                    if obs_day >= 2 and p_was_wash and p_c >= p_ma10 * 0.985 and p_c >= t0_low * 0.98 and p_vol_vs_t0 <= 0.90:
                        trig = p_h * 1.003
                        if o <= trig * 1.035 and h >= trig:
                            if not flt.auc_confirm or (auc_pct >= -1.0 and auc_vrat >= 0.8):
                                fill_px = max(o, trig)
                                return {
                                    "buy_td": int(bar["td_idx"]),
                                    "buy_date": str(bar["trade_date"]),
                                    "buy_px": fill_px,
                                    "exec_type": "COND",
                                    "obs_days": obs_day,
                                    "struct_low": min(p_l, p_ma10 * 0.985),
                                    "trigger_bar": bar,
                                }

                elif strategy == "COND_BRK_OPEN":
                    # Shrunk red candle yesterday -> reclaim yesterday's open (turn green!)
                    if obs_day >= 2 and p_c < p_o and p_c >= p_ma10 * 0.985 and p_c >= t0_low * 0.98 and p_vol_vs_t0 <= 0.85:
                        trig = p_o * 1.003
                        if o <= trig * 1.035 and h >= trig:
                            if not flt.auc_confirm or auc_pct >= -1.0:
                                fill_px = max(o, trig)
                                return {
                                    "buy_td": int(bar["td_idx"]),
                                    "buy_date": str(bar["trade_date"]),
                                    "buy_px": fill_px,
                                    "exec_type": "COND",
                                    "obs_days": obs_day,
                                    "struct_low": min(p_l, p_ma10 * 0.985),
                                    "trigger_bar": bar,
                                }

                elif strategy == "AUC_W2S":
                    # Weak-to-strong auction after washout day holding support
                    p_was_wash = (p_c < p_o) or (p_pct <= 0.5)
                    if obs_day >= 2 and p_was_wash and p_c >= p_ma10 * 0.985 and p_c >= t0_low * 0.98 and p_vol_vs_t0 <= 0.95:
                        v_ok = (auc_vpct >= 2.0) or (auc_vrat >= 1.2)
                        if flt.auc_confirm:
                            v_ok = (auc_vpct >= 2.5) and (auc_vrat >= 1.2)
                        if 0.5 <= auc_pct <= 4.5 and v_ok:
                            return {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": o,
                                "exec_type": "AUC",
                                "obs_days": obs_day,
                                "struct_low": min(p_l, p_ma10 * 0.985),
                                "trigger_bar": bar,
                            }

                elif strategy == "AUC_STRONG_T1":
                    # T0 closed strong (>=5% or limit-up) -> T+1 controlled strong open with auction volume
                    t0_strong = (int(bar0["close_limit_up"]) == 1) or (float(bar0["pct_chg"]) >= 5.0 and float(bar0["close_pos"]) >= 0.78)
                    if obs_day == 1 and t0_strong:
                        min_vpct = 4.0 if flt.auc_confirm else 2.5
                        if 0.5 <= auc_pct <= 4.5 and auc_vpct >= min_vpct:
                            return {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": o,
                                "exec_type": "AUC",
                                "obs_days": obs_day,
                                "struct_low": min(t0_mid, p_ma5 * 0.985),
                                "trigger_bar": bar,
                            }

                elif strategy == "AUC_POST_STAB":
                    # Day t-1 printed shrunk-vol stabilization bar -> day t gentle green open
                    p_stab = (p_c >= p_o) and (p_cpos >= 0.55) and (p_vol_vs_t0 <= 0.85) and (p_c >= p_ma10 * 0.985) and (p_c >= t0_low * 0.985)
                    if obs_day >= 2 and p_stab and had_pullback:
                        v_ok = (auc_vrat >= 1.2) if flt.auc_confirm else (auc_vrat >= 0.9)
                        if 0.3 <= auc_pct <= 3.5 and v_ok:
                            return {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": o,
                                "exec_type": "AUC",
                                "obs_days": obs_day,
                                "struct_low": min(p_l, p_ma10 * 0.985),
                                "trigger_bar": bar,
                            }

        # ---- Update pullback / washout state with bar t ----
        if c < o or pct < 0 or l <= ma5 * 1.005 or l < t0_close * 0.99:
            had_pullback = True
        if c < o or pct < -0.5:
            had_red = True

        # ---- EOD SIGNALS (checked at day t close, 14:50) ----
        if strategy.startswith("EOD_"):
            mkt_ok = _passes_market_filter(bar, prev_bar, flt.mkt_regime, "EOD")
            sec_val = max(float(bar0.get("ind_zt_cnt", 0) or 0), float(bar.get("ind_zt_cnt", 0) or 0))
            sec_ok = (flt.sector_protect == 0) or (sec_val >= flt.sector_protect)
            auc_ok = True
            if flt.auc_confirm:
                ap = float(bar["auc_pct_chg"]) if pd.notna(bar["auc_pct_chg"]) else 0.0
                auc_ok = ap >= -2.5

            if mkt_ok and sec_ok and auc_ok and _is_entry_buyable(bar, "EOD"):
                if strategy == "EOD_DIP_STAB":
                    # Pullback to MA5/MA10 with shrunk volume + stabilizing bullish close
                    touched_sup = (l <= ma5 * 1.015) or (l <= ma10 * 1.02) or (min_low_so_far <= t0_close * 0.98)
                    held_sup = (c >= ma10 * 0.985) and (c >= t0_low * 0.985)
                    vol_ok = (vol_vs_t0 <= 0.90) or (vm <= 1.35)
                    bar_ok = (c > o) and (cpos >= 0.60) and (0.5 <= pct <= 7.5)
                    if had_pullback and touched_sup and held_sup and vol_ok and bar_ok:
                        return {
                            "buy_td": int(bar["td_idx"]),
                            "buy_date": str(bar["trade_date"]),
                            "buy_px": c,
                            "exec_type": "EOD",
                            "obs_days": obs_day,
                            "struct_low": min(l, ma10 * 0.985),
                            "trigger_bar": bar,
                        }

                elif strategy == "EOD_RECLAIM":
                    # Right-side bullish reclaim (阳包阴/反包转强) after washout
                    reclaimed = (c > max(p_o, p_c)) and (c >= ma5 * 0.995) and (c >= ma10 * 0.99)
                    held = c >= t0_low * 0.98
                    bar_ok = (c > o) and (cpos >= 0.65) and (1.5 <= pct <= 8.5)
                    vol_ok = (v >= p_v * 0.85) and (vm <= 3.0)
                    if obs_day >= 2 and had_red and reclaimed and held and bar_ok and vol_ok:
                        return {
                            "buy_td": int(bar["td_idx"]),
                            "buy_date": str(bar["trade_date"]),
                            "buy_px": c,
                            "exec_type": "EOD",
                            "obs_days": obs_day,
                            "struct_low": min(l, p_l, ma10 * 0.985),
                            "trigger_bar": bar,
                        }

                elif strategy == "EOD_PIN_LOWVOL":
                    # Sharp dry-up + dip absorption close in upper half (缩量企稳/长下影)
                    dry_up = (vol_vs_t0 <= 0.70) and (vm <= 1.15)
                    touched_sup = (l <= ma5 * 1.015) or (l <= ma10 * 1.02)
                    held_sup = (c >= ma10 * 0.985) and (c >= t0_low * 0.985)
                    absorb = (cpos >= 0.60) and (-2.0 <= pct <= 4.5)
                    if touched_sup and held_sup and dry_up and absorb:
                        return {
                            "buy_td": int(bar["td_idx"]),
                            "buy_date": str(bar["trade_date"]),
                            "buy_px": c,
                            "exec_type": "EOD",
                            "obs_days": obs_day,
                            "struct_low": min(l, ma10 * 0.985),
                            "trigger_bar": bar,
                        }

                elif strategy == "EOD_BASE_BRK":
                    # 2+ days tight consolidation above T0 mid/MA10 -> moderate volume breakout
                    if obs_day >= 3 and len(obs_highs) >= 2:
                        base_hi = max(obs_highs[-3:])
                        if (
                            c > base_hi
                            and c > o
                            and cpos >= 0.65
                            and 2.0 <= pct <= 8.5
                            and p_vol_vs_t0 <= 0.85
                            and 1.0 <= vm <= 2.8
                            and c >= ma5
                        ):
                            return {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, ma5 * 0.98),
                                "trigger_bar": bar,
                            }

                elif strategy == "EOD_T1_ZT_DIP":
                    # Only for T0 strong/ZT -> shrunk dip stabilization in T+1..T+5
                    t0_strong = (int(bar0["close_limit_up"]) == 1) or (float(bar0["pct_chg"]) >= 5.0 and float(bar0["close_pos"]) >= 0.78)
                    if t0_strong and obs_day <= 5:
                        shrunk = vol_vs_t0 <= 0.85
                        held = (c >= ma5 * 0.98) and (c >= t0_low * 0.99)
                        stab = (c > o and cpos >= 0.55 and pct <= 7.0) or (cpos >= 0.68 and pct >= -1.5)
                        if had_pullback and shrunk and held and stab:
                            return {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, ma5 * 0.98),
                                "trigger_bar": bar,
                            }

        # ---- OBSERVATION ELIMINATION RULES (checked at day t close -> eliminate for t+1 onward) ----
        # 1. Structure broken: closes significantly below both MA10 and T0 low (or heavy-vol break below MA10)
        if c < ma10 * 0.965 and c < t0_low * 0.97:
            return None
        # 2. Climax distribution bar: huge volume long bearish candle
        if vm >= 2.8 and pct <= -3.5:
            return None
        # 3. Ran away without giving entry (> +18% above entry price)
        if c >= ep * 1.18:
            return None

        max_high_so_far = max(max_high_so_far, h)
        min_low_so_far = min(min_low_so_far, l)
        obs_highs.append(h)
        prev_bar = bar

    return None


def simulate_trade_exit(
    sig: dict[str, Any],
    sb: pd.DataFrame,
    ecfg: ExitConfig,
) -> dict[str, Any] | None:
    """Simulate exit from buy_td + 1 onward with T+1, locked-down handling, 0.30% cost & regret."""
    buy_td = int(sig["buy_td"])
    buy_px = float(sig["buy_px"])
    struct_low = float(sig["struct_low"])
    if buy_px <= 0:
        return None

    fwd = sb[sb["td_idx"] > buy_td].head(ecfg.max_hold + 12)
    if len(fwd) < 1:
        return None

    # Post-entry 3d MAE & cost escape metrics (User's #1 priority!)
    f3 = fwd.head(3)
    mae_3d = (float(f3["low"].min()) / buy_px - 1.0) * 100.0
    mfe_3d = (float(f3["high"].max()) / buy_px - 1.0) * 100.0
    escape_3d_close = int(float(f3["close"].max()) >= buy_px * 1.02)
    escape_3d_high = int(float(f3["high"].max()) >= buy_px * 1.03)

    hard_stop_px = buy_px * (1.0 - ecfg.hard_stop_pct)
    # Structural stop anchored near entry structure low, bounded within [-hard_stop, -3.5%]
    struct_stop_px = min(buy_px * 0.965, max(hard_stop_px, struct_low * 0.992))

    rem_weight = 1.0
    realized_pnl_frac = 0.0
    tp1_hit = False
    peak_px = buy_px
    final_exit_reason = "TIME"
    final_exit_px = float(fwd.iloc[min(ecfg.max_hold, len(fwd)) - 1]["close"])
    final_exit_pos = min(ecfg.max_hold, len(fwd)) - 1
    final_exit_td = int(fwd.iloc[final_exit_pos]["td_idx"])
    final_exit_date = str(fwd.iloc[final_exit_pos]["trade_date"])

    def _sell_ret(exit_p: float) -> float:
        return (exit_p * (1.0 - COST_ONE_WAY)) / (buy_px * (1.0 + COST_ONE_WAY)) - 1.0

    for i in range(min(ecfg.max_hold, len(fwd))):
        bar = fwd.iloc[i]
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
        ma_val = float(bar[ecfg.trail_ma]) if pd.notna(bar[ecfg.trail_ma]) else c
        peak_px = max(peak_px, h)

        if int(bar["locked_down"]) == 1:
            continue

        # 1. Hard catastrophic floor (intraday or open gap)
        active_hard = max(hard_stop_px, buy_px * 1.003) if tp1_hit else hard_stop_px
        if o <= active_hard:
            realized_pnl_frac += rem_weight * _sell_ret(o)
            rem_weight = 0.0
            final_exit_reason = "BE_STOP" if tp1_hit else "HARD_STOP"
            final_exit_px, final_exit_pos, final_exit_td, final_exit_date = o, i, int(bar["td_idx"]), str(bar["trade_date"])
            break
        if l <= active_hard:
            realized_pnl_frac += rem_weight * _sell_ret(active_hard)
            rem_weight = 0.0
            final_exit_reason = "BE_STOP" if tp1_hit else "HARD_STOP"
            final_exit_px, final_exit_pos, final_exit_td, final_exit_date = active_hard, i, int(bar["td_idx"]), str(bar["trade_date"])
            break

        # 2. Fixed TP mode
        if ecfg.mode == "fixed":
            tp_px = buy_px * (1.0 + ecfg.fixed_tp_pct)
            if h >= tp_px:
                ex = max(o, tp_px)
                realized_pnl_frac += rem_weight * _sell_ret(ex)
                rem_weight = 0.0
                final_exit_reason = "TP"
                final_exit_px, final_exit_pos, final_exit_td, final_exit_date = ex, i, int(bar["td_idx"]), str(bar["trade_date"])
                break

        # 3. Split Take-Profit Tranche 1 (sell 50% at +TP1 to lock calm psychology!)
        if ecfg.mode == "split_trail" and not tp1_hit:
            tp1_px = buy_px * (1.0 + ecfg.tp1_pct)
            if h >= tp1_px:
                ex1 = max(o, tp1_px)
                realized_pnl_frac += ecfg.tp1_fraction * _sell_ret(ex1)
                rem_weight -= ecfg.tp1_fraction
                tp1_hit = True

        # 4. Close-confirm structural stop (before TP1) -> refuses intraday fake-out washouts!
        if not tp1_hit and ecfg.use_close_struct_stop and c < struct_stop_px:
            realized_pnl_frac += rem_weight * _sell_ret(c)
            rem_weight = 0.0
            final_exit_reason = "STRUCT_STOP"
            final_exit_px, final_exit_pos, final_exit_td, final_exit_date = c, i, int(bar["td_idx"]), str(bar["trade_date"])
            break

        # 5. Time stop (optional)
        if ecfg.time_stop_days > 0 and (i + 1) == ecfg.time_stop_days and not tp1_hit and c < buy_px * 1.015:
            realized_pnl_frac += rem_weight * _sell_ret(c)
            rem_weight = 0.0
            final_exit_reason = "TIME_STOP"
            final_exit_px, final_exit_pos, final_exit_td, final_exit_date = c, i, int(bar["td_idx"]), str(bar["trade_date"])
            break

        # 6. Trailing exit on remaining position (after profit established or day >= 2)
        if ecfg.mode in ("split_trail", "struct_trail"):
            in_trail = tp1_hit or (peak_px >= buy_px * 1.07)
            if in_trail:
                trail_dd_px = peak_px * (1.0 - ecfg.trail_dd_pct)
                # Close below trailing MA or drawdown threshold (skip if still sealed limit-up!)
                if int(bar["close_limit_up"]) == 0 and (c < ma_val * 0.992 or c <= trail_dd_px):
                    realized_pnl_frac += rem_weight * _sell_ret(c)
                    rem_weight = 0.0
                    final_exit_reason = "TRAIL_TP"
                    final_exit_px, final_exit_pos, final_exit_td, final_exit_date = c, i, int(bar["td_idx"]), str(bar["trade_date"])
                    break

        # 7. Max hold exit
        if i == min(ecfg.max_hold, len(fwd)) - 1:
            realized_pnl_frac += rem_weight * _sell_ret(c)
            rem_weight = 0.0
            final_exit_reason = "MAX_HOLD"
            final_exit_px, final_exit_pos, final_exit_td, final_exit_date = c, i, int(bar["td_idx"]), str(bar["trade_date"])

    # Handle locked-down rollover if still open
    if rem_weight > 0:
        for i in range(min(ecfg.max_hold, len(fwd)), len(fwd)):
            bar = fwd.iloc[i]
            if int(bar["locked_down"]) == 0:
                ex = float(bar["open"])
                realized_pnl_frac += rem_weight * _sell_ret(ex)
                rem_weight = 0.0
                final_exit_reason = "HARD_STOP"
                final_exit_px, final_exit_pos, final_exit_td, final_exit_date = ex, i, int(bar["td_idx"]), str(bar["trade_date"])
                break
        if rem_weight > 0:
            ex = float(fwd.iloc[-1]["close"])
            realized_pnl_frac += rem_weight * _sell_ret(ex)
            final_exit_px = ex
            final_exit_pos = len(fwd) - 1
            final_exit_td = int(fwd.iloc[-1]["td_idx"])
            final_exit_date = str(fwd.iloc[-1]["trade_date"])

    net_ret_pct = realized_pnl_frac * 100.0

    # Stop-out regret rate (if stopped at a loss, did it rally >= +10% in next 10d?)
    regret_10 = np.nan
    if final_exit_reason in ("HARD_STOP", "STRUCT_STOP") and net_ret_pct < 0:
        after = fwd.iloc[final_exit_pos + 1 : final_exit_pos + 11]
        if len(after) >= 5:
            regret_10 = int((float(after["high"].max()) / final_exit_px - 1.0) * 100.0 >= 10.0)

    return {
        "buy_td": buy_td,
        "buy_date": sig["buy_date"],
        "buy_px": buy_px,
        "exit_td": final_exit_td,
        "exit_date": final_exit_date,
        "exit_px": final_exit_px,
        "exit_reason": final_exit_reason,
        "obs_days": sig["obs_days"],
        "hold_days": final_exit_pos + 1,
        "net_ret": net_ret_pct,
        "mae_3d": mae_3d,
        "mfe_3d": mfe_3d,
        "escape_3d": escape_3d_close,
        "escape_3d_hi": escape_3d_high,
        "tp1_hit": int(tp1_hit),
        "regret_10": regret_10,
    }


def run_strategy_backtest(
    events: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    pool_bucket: str,
    strategy: str,
    obs_window: int,
    flt: FilterConfig,
    ecfg: ExitConfig,
) -> pd.DataFrame:
    """Run strategy on all events of a pool_bucket, avoiding overlapping trades on the same stock."""
    sub = events[events["pool_bucket"] == pool_bucket].sort_values(["td_idx", "code"])
    rows = []
    # Track last active exit_td per stock to prevent double-counting overlapping pool entries
    last_exit_by_code: dict[str, int] = {}

    for _, ev in sub.iterrows():
        code = str(ev["code"])
        if code not in stock_bars:
            continue
        t0 = int(ev["td_idx"])
        sb = stock_bars[code]
        sig = find_signal_for_event(ev, sb, strategy, pool_bucket, obs_window, flt)
        if sig is None:
            continue
        if code in last_exit_by_code and int(sig["buy_td"]) <= last_exit_by_code[code]:
            continue
        res = simulate_trade_exit(sig, sb, ecfg)
        if res is None:
            continue
        last_exit_by_code[code] = int(res["exit_td"])

        tbar = sig["trigger_bar"]
        res.update(
            {
                "code": code,
                "name": str(ev["name"]),
                "board": str(ev["board"]),
                "in_univ_sub100": int(ev["in_univ_sub100"]),
                "t0_date": str(ev["trade_date"]),
                "pool_bucket": pool_bucket,
                "split": "IS" if str(res["buy_date"]) <= IS_END_DATE else "OOS",
                # Strictly causal ranking score features at trigger moment (for Step 4 2~3 slot ranking!)
                "t0_is_zt": int(ev.get("close_limit_up", 0) or 0),
                "t0_pct": float(ev.get("pct_chg", 0.0) or 0.0),
                "t0_ind_zt": float(ev.get("ind_zt_cnt", 0.0) or 0.0),
                "trig_ind_zt": float(tbar.get("ind_zt_cnt", 0.0) or 0.0),
                "trig_ind_avg": float(tbar.get("ind_avg_pct", 0.0) or 0.0),
                "trig_vol_mult": float(tbar.get("vol_mult_5d", 1.0) or 1.0),
                "trig_cpos": float(tbar.get("close_pos", 0.5) or 0.5),
                "trig_auc_pct": float(tbar.get("auc_pct_chg", 0.0) or 0.0),
                "trig_auc_vpct": float(tbar.get("auc_to_pre_vol_pct", 0.0) or 0.0),
                "dual_3d": int(ev.get("dual_3d", 0) or 0),
                "day_pool_total": float(ev.get("day_pool_total", 15.0) or 15.0),
                "mkt_temp": float(tbar.get("mkt_temp", 50.0) or 50.0),
            }
        )
        rows.append(res)
    return pd.DataFrame(rows)


def summarize_trades(tdf: pd.DataFrame) -> dict[str, Any]:
    if len(tdf) == 0:
        return {"n": 0}
    wins = tdf[tdf["net_ret"] > 0]
    losses = tdf[tdf["net_ret"] <= 0]
    pf = float(wins["net_ret"].sum() / abs(losses["net_ret"].sum())) if len(losses) > 0 and losses["net_ret"].sum() != 0 else 99.0
    reg = tdf["regret_10"].dropna()
    return {
        "n": int(len(tdf)),
        "win_pct": round(float((tdf["net_ret"] > 0).mean() * 100.0), 1),
        "avg_ret": round(float(tdf["net_ret"].mean()), 2),
        "med_ret": round(float(tdf["net_ret"].median()), 2),
        "pf": round(pf, 2),
        "mae3_med": round(float(tdf["mae_3d"].median()), 2),
        "mae3_p75": round(float(tdf["mae_3d"].quantile(0.25)), 2),
        "esc3_pct": round(float(tdf["escape_3d"].mean() * 100.0), 1),
        "tp1_pct": round(float(tdf["tp1_hit"].mean() * 100.0), 1),
        "regret_pct": round(float(reg.mean() * 100.0), 1) if len(reg) >= 3 else None,
        "hold_med": round(float(tdf["hold_days"].median()), 1),
    }


def main() -> None:
    bundle = load_and_prepare_data()
    ev = bundle["events"]
    ev_all = ev[ev["in_univ_all"] == 1].copy()
    stock_bars = bundle["stock_bars"]

    strategies = [
        # EOD
        "EOD_T0_STRONG",
        "EOD_DIP_STAB",
        "EOD_RECLAIM",
        "EOD_PIN_LOWVOL",
        "EOD_BASE_BRK",
        "EOD_T1_ZT_DIP",
        # COND
        "COND_DIP_MA5",
        "COND_BRK_HIGH",
        "COND_BRK_OPEN",
        # AUC
        "AUC_W2S",
        "AUC_STRONG_T1",
        "AUC_POST_STAB",
    ]

    exit_burst = ExitConfig(
        name="爆发池_结构止损+分批移动止盈",
        mode="split_trail",
        hard_stop_pct=0.075,
        use_close_struct_stop=True,
        tp1_pct=0.08,
        tp1_fraction=0.50,
        trail_ma="ma5",
        trail_dd_pct=0.06,
        max_hold=9,
    )
    exit_trend = ExitConfig(
        name="趋势池_结构止损+分批移动止盈",
        mode="split_trail",
        hard_stop_pct=0.085,
        use_close_struct_stop=True,
        tp1_pct=0.10,
        tp1_fraction=0.50,
        trail_ma="ma10",
        trail_dd_pct=0.075,
        max_hold=18,
    )

    flt_l0 = FilterConfig(name="L0_纯量价底座")
    flt_l1 = FilterConfig(name="L1_+T0质检与元特征", t0_clean=True, meta_clean=True)

    # Part 1: Horizontal Benchmark of all 12 buy-point archetypes (L0 and L1) on IS (and OOS preview logged separately)
    bench_results: dict[str, Any] = {"burst_l0": {}, "burst_l1": {}, "trend_l0": {}, "trend_l1": {}}
    print("=== PART 1: 12 BUY-POINT ARCHETYPES BENCHMARK (IS STRICT DISCOVERY) ===")
    for pb, obs_w, ecfg, key_pfx in [
        ("爆发池", 5, exit_burst, "burst"),
        ("趋势池", 10, exit_trend, "trend"),
    ]:
        for flt, flt_tag in [(flt_l0, "l0"), (flt_l1, "l1")]:
            print(f"\n--- {pb} | {flt.name} (IS <= {IS_END_DATE}) ---")
            print(f"{'Strategy':16s} {'N_IS':>5s} {'Win%':>6s} {'Avg%':>7s} {'PF':>5s} {'MAE3m':>7s} {'MAE3p':>7s} {'Esc3%':>6s} {'TP1%':>6s} {'Reg%':>6s} | {'N_OOS':>5s} {'OOS_Avg':>7s} {'OOS_PF':>6s} {'OOS_M3':>7s}")
            for st in strategies:
                tdf = run_strategy_backtest(ev_all, stock_bars, pb, st, obs_w, flt, ecfg)
                is_m = summarize_trades(tdf[tdf["split"] == "IS"]) if len(tdf) else {"n": 0}
                oos_m = summarize_trades(tdf[tdf["split"] == "OOS"]) if len(tdf) else {"n": 0}
                bench_results[f"{key_pfx}_{flt_tag}"][st] = {"IS": is_m, "OOS": oos_m}
                if is_m["n"] >= 5:
                    oos_avg = f"{oos_m['avg_ret']:+6.2f}%" if oos_m["n"] else "    — "
                    oos_pf = f"{oos_m['pf']:5.2f}" if oos_m["n"] else "   — "
                    oos_m3 = f"{oos_m['mae3_med']:+6.2f}%" if oos_m["n"] else "    — "
                    reg_s = f"{is_m['regret_pct']:5.1f}%" if is_m["regret_pct"] is not None else "   — "
                    print(
                        f"{st:16s} {is_m['n']:5d} {is_m['win_pct']:5.1f}% {is_m['avg_ret']:+6.2f}% {is_m['pf']:5.2f} "
                        f"{is_m['mae3_med']:+6.2f}% {is_m['mae3_p75']:+6.2f}% {is_m['esc3_pct']:5.1f}% {is_m['tp1_pct']:5.1f}% {reg_s} | "
                        f"{oos_m['n']:5d} {oos_avg} {oos_pf} {oos_m3}"
                    )

    # Part 2: Factor Ablation Ladder (L0 -> L1 -> L2 -> L3 -> L4) on top IS candidates per execution mode
    ablation_layers = [
        FilterConfig("L0_纯量价结构"),
        FilterConfig("L1_+T0质检与元特征", t0_clean=True, meta_clean=True),
        FilterConfig("L2_+竞价承接确认", t0_clean=True, meta_clean=True, auc_confirm=True),
        FilterConfig("L3a_+大盘防崩盘(no_crash)", t0_clean=True, meta_clean=True, mkt_regime="no_crash"),
        FilterConfig("L3b_+大盘均线趋势(index_trend)", t0_clean=True, meta_clean=True, mkt_regime="index_trend"),
        FilterConfig("L3c_+创业板防熊(cy_guard)", t0_clean=True, meta_clean=True, mkt_regime="cy_guard"),
        FilterConfig("L4a_L1+板块活口(zt>=2)", t0_clean=True, meta_clean=True, sector_protect=2),
        FilterConfig("L4b_L3b+板块活口(zt>=2)", t0_clean=True, meta_clean=True, mkt_regime="index_trend", sector_protect=2),
        FilterConfig("L4c_L3c+板块活口(zt>=2)", t0_clean=True, meta_clean=True, mkt_regime="cy_guard", sector_protect=2),
        FilterConfig("L4d_L3c+板块强主线(zt>=3)", t0_clean=True, meta_clean=True, mkt_regime="cy_guard", sector_protect=3),
    ]

    # Pick top candidates strictly by IS performance across each execution family
    def pick_top_is(bucket_key: str) -> list[str]:
        res = bench_results[f"{bucket_key}_l1"]
        ranked = sorted(
            [(st, v["IS"]) for st, v in res.items() if v["IS"]["n"] >= 15],
            key=lambda x: (x[1]["pf"], x[1]["avg_ret"]),
            reverse=True,
        )
        # Ensure we include best from EOD, COND, AUC
        chosen = []
        for pfx in ("EOD_", "COND_", "AUC_"):
            for st, _ in ranked:
                if st.startswith(pfx) and st not in chosen:
                    chosen.append(st)
                    break
        for st, _ in ranked[:4]:
            if st not in chosen:
                chosen.append(st)
        return chosen

    ablation_out: dict[str, Any] = {}
    print("\n=== PART 2: LAYERED FACTOR ABLATION (IS & OOS BLIND CHECK) ===")
    for pb, obs_w, ecfg, bkey in [("爆发池", 5, exit_burst, "burst"), ("趋势池", 10, exit_trend, "trend")]:
        top_sts = pick_top_is(bkey)
        print(f"\n*** {pb} Top IS Candidates for Ablation: {top_sts} ***")
        ablation_out[pb] = {}
        for st in top_sts:
            ablation_out[pb][st] = {}
            print(f"\n  Strategy: {st}")
            print(f"  {'Layer':28s} {'N_IS':>5s} {'Win%':>6s} {'Avg%':>7s} {'PF':>5s} {'MAE3m':>7s} {'Esc3%':>6s} | {'N_OOS':>5s} {'Win%':>6s} {'Avg%':>7s} {'PF':>5s} {'MAE3m':>7s} {'Esc3%':>6s}")
            for flt in ablation_layers:
                tdf = run_strategy_backtest(ev_all, stock_bars, pb, st, obs_w, flt, ecfg)
                is_m = summarize_trades(tdf[tdf["split"] == "IS"]) if len(tdf) else {"n": 0}
                oos_m = summarize_trades(tdf[tdf["split"] == "OOS"]) if len(tdf) else {"n": 0}
                ablation_out[pb][st][flt.name] = {"IS": is_m, "OOS": oos_m}
                if is_m["n"] >= 5:
                    if oos_m["n"] >= 1:
                        oos_str = f"{oos_m['n']:5d} {oos_m['win_pct']:5.1f}% {oos_m['avg_ret']:+6.2f}% {oos_m['pf']:5.2f} {oos_m['mae3_med']:+6.2f}% {oos_m['esc3_pct']:5.1f}%"
                    else:
                        oos_str = "    0      —       —     —       —      —"
                    print(
                        f"  {flt.name:28s} {is_m['n']:5d} {is_m['win_pct']:5.1f}% {is_m['avg_ret']:+6.2f}% {is_m['pf']:5.2f} "
                        f"{is_m['mae3_med']:+6.2f}% {is_m['esc3_pct']:5.1f}% | {oos_str}"
                    )

    # Part 3: Exit Mechanism Comparison on top IS candidate (Fixed vs Struct Trail vs Split Trail vs Time Stop)
    exit_compare_out: dict[str, Any] = {}
    print("\n=== PART 3: EXIT MECHANISM COMPARISON (on best IS signal + L3c/L4b) ===")
    for pb, obs_w, bkey in [("爆发池", 5, "burst"), ("趋势池", 10, "trend")]:
        st = pick_top_is(bkey)[0]
        flt = FilterConfig("L3c", t0_clean=True, meta_clean=True, mkt_regime="cy_guard")
        exits = [
            ExitConfig("固定止损-6%_止盈+15%", "fixed", hard_stop_pct=0.06, use_close_struct_stop=False, fixed_tp_pct=0.15, max_hold=10 if pb == "爆发池" else 18),
            ExitConfig("纯结构止损+均线移动止盈", "struct_trail", hard_stop_pct=0.08, use_close_struct_stop=True, trail_ma="ma5" if pb == "爆发池" else "ma10", trail_dd_pct=0.07, max_hold=10 if pb == "爆发池" else 18),
            ExitConfig("主方案_结构止损+分批减半+移动止盈", "split_trail", hard_stop_pct=0.08, use_close_struct_stop=True, tp1_pct=0.08 if pb == "爆发池" else 0.10, tp1_fraction=0.50, trail_ma="ma5" if pb == "爆发池" else "ma10", trail_dd_pct=0.065, max_hold=10 if pb == "爆发池" else 18),
            ExitConfig("主方案+3日时间止损", "split_trail", hard_stop_pct=0.08, use_close_struct_stop=True, tp1_pct=0.08 if pb == "爆发池" else 0.10, tp1_fraction=0.50, trail_ma="ma5" if pb == "爆发池" else "ma10", trail_dd_pct=0.065, time_stop_days=3, max_hold=10 if pb == "爆发池" else 18),
        ]
        exit_compare_out[pb] = {"strategy": st, "exits": {}}
        print(f"\n  [{pb} | {st} | L3c]")
        for ec in exits:
            tdf = run_strategy_backtest(ev_all, stock_bars, pb, st, obs_w, flt, ec)
            is_m = summarize_trades(tdf[tdf["split"] == "IS"]) if len(tdf) else {"n": 0}
            oos_m = summarize_trades(tdf[tdf["split"] == "OOS"]) if len(tdf) else {"n": 0}
            exit_compare_out[pb]["exits"][ec.name] = {"IS": is_m, "OOS": oos_m}
            print(f"    {ec.name:32s} | IS: n={is_m.get('n',0):3d}, win={is_m.get('win_pct')}, avg={is_m.get('avg_ret')}, pf={is_m.get('pf')}, reg={is_m.get('regret_pct')} | OOS: n={oos_m.get('n',0):3d}, win={oos_m.get('win_pct')}, avg={oos_m.get('avg_ret')}, pf={oos_m.get('pf')}")

    (OUT_DIR / "step2_backtest_results.json").write_text(
        json.dumps({"benchmark": bench_results, "ablation": ablation_out, "exit_compare": exit_compare_out}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
