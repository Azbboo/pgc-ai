"""Four ADR-007 Trend-Rotation Strategy Evaluators (`strategy_track = 'TREND_ROTATION'`).

Strictly causal (`<= trade_date`), zero future lookahead, QFQ-aware, and enforces
Layer-1 fundamental-mine hard filtering (ST / suspended / earnings loss or >=50% drop / major risk).
All user-facing copy is 100% pure A-share trader Chinese with zero dev/vendor jargon.
"""

from __future__ import annotations

import math
from statistics import median
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.sector.super_sectors import resolve_super_sector_for_industry
from app.engines.strategy_arena.as_of import on_date
from app.engines.strategy_arena.models import (
    EvalContext,
    MarketHistoryBundle,
    _compute_symbol_rolling_stats,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change

from .board_scale import daily_limits
from .exit_risk import platform_support
from .exit_simulator import DEFENSIVE_ROTATION_PROFILE, TREND_ROTATION_PROFILE, ExitProfile
from .selection import daily_evidence, effective_params, legacy_rules, quality_note
from .signal_prices import original
from .stock_dna import close_position

_DEFENSIVE_SUPER_SECTORS = frozenset({"SUPER_DIVIDEND_UTIL", "SUPER_FIN_PROP", "SUPER_CONSUMER"})
_SEVERE_FORECASTS = frozenset({"首亏", "续亏"})
_POSITIVE_FORECASTS = frozenset({"预增", "略增", "扭亏", "续盈"})


def is_trend_fundamental_mine(bundle: MarketHistoryBundle, sym: str) -> bool:
    """Hard filter for TREND_ROTATION: block ST, suspended, loss/sharp-drop forecast, or major risk."""
    fr = bundle.fundamental_risk_by_sym.get(sym.upper())
    if not fr:
        return False
    if bool(fr.get("is_st_official")) or bool(fr.get("is_suspended")) or bool(fr.get("major_risk_flag")):
        return True
    ft = str(fr.get("forecast_type") or "").strip()
    if ft in _SEVERE_FORECASTS:
        return True
    fmin = fr.get("forecast_profit_min_pct")
    if ft in ("预减", "略减", "不确定") and fmin is not None and safe_float(fmin, 0.0) <= -50.0:
        return True
    return False


def _market_median_pct(day_bars: list[dict[str, Any]]) -> float:
    pcts = [safe_float(b.get("pct_chg"), 0.0) for b in day_bars if safe_float(b.get("close")) > 0]
    if not pcts:
        return 0.0
    return median(pcts)


def _benchmark_ret_pct(bundle: MarketHistoryBundle, date_idx: int, lookback: int, fallback_med: float) -> float:
    """Compute causal HS300 (`000300.SH`) return over `lookback` bars, falling back to market median."""
    td_now = bundle.dates[date_idx]
    bm_now = (bundle.benchmark_by_date.get(td_now) or {}).get("000300.SH")
    if bm_now and safe_float(bm_now.get("close")) > 0:
        if lookback <= 1:
            return safe_float(bm_now.get("pct_chg"), fallback_med)
        prev_idx = max(0, date_idx - lookback)
        bm_prev = (bundle.benchmark_by_date.get(bundle.dates[prev_idx]) or {}).get("000300.SH")
        if bm_prev and safe_float(bm_prev.get("close")) > 0:
            return safe_pct_change(safe_float(bm_now["close"]), safe_float(bm_prev["close"]), fallback_med)
    return fallback_med if lookback <= 1 else 0.0


def _resolve_symbol_sector_info(
    bundle: MarketHistoryBundle,
    sym: str,
    trade_date: str,
    ind: str,
) -> tuple[str, dict[str, Any]]:
    """Return `(super_sector_id, sector_universe_row)` for `sym` on `trade_date`."""
    su_today = bundle.sector_universe_by_date.get(trade_date) or {}
    sym_secs = (bundle.symbol_sectors_by_date.get(trade_date) or {}).get(sym) or []
    super_code = ""
    for item in sym_secs:
        if str(item.get("level") or "").upper() == "SUPER":
            super_code = str(item.get("sector_code") or "")
            break
    if not super_code:
        sup = resolve_super_sector_for_industry(ind)
        super_code = sup[0] if sup else ""

    row = su_today.get(f"SUPER:{super_code}") or su_today.get(super_code) or {}
    if not row and ind:
        row = su_today.get(f"INDUSTRY:IND:{ind}") or {}
    return super_code, row


def _legacy_trend_levels(close_p: float, ma10: float, ma20: float) -> dict[str, float]:
    """Swing-horizon trade levels anchored on MA10/MA20 (hard stop <= -8%, target +15%~+20%)."""
    base = _make_trade_levels(close_p, ma10, ma20)
    strike_low = round(min(ma10 * 0.99, ma20 * 1.01, close_p * 0.965), 2)
    strike_high = round(max(ma10 * 1.01, close_p * 0.995), 2)
    if strike_low > strike_high:
        strike_low, strike_high = round(strike_high * 0.97, 2), strike_low
    stop_price = round(max(close_p * 0.92, min(ma20 * 0.965, strike_low * 0.94)), 2)
    target_price = round(max(close_p * 1.18, strike_high * 1.20), 2)
    risk = max(0.01, (strike_low + strike_high) / 2.0 - stop_price)
    reward = max(0.0, target_price - (strike_low + strike_high) / 2.0)
    base.update(
        {
            "strike_low": strike_low,
            "strike_high": strike_high,
            "stop_price": stop_price,
            "target_price": target_price,
            "rr_ratio": round(safe_div(reward, risk, 2.0), 2),
            "ma20": round(ma20, 2),
        }
    )
    return base


def _make_trend_levels(
    close_p: float, ma10: float, ma20: float, profile: ExitProfile = TREND_ROTATION_PROFILE,
    *, ma5: float | None = None,
) -> dict[str, float]:
    """Use the same entry price and hard floor as the multi-day simulation."""
    base = _make_trade_levels(close_p, ma5 or ma10, ma10)
    stop_price = round(close_p * (1 - profile.hard_stop_pct), 2)
    target = 0.09 if profile == DEFENSIVE_ROTATION_PROFILE else clamp(1.7 * profile.tp1_pct, 0.10, 0.14)
    target_price = round(close_p * (1 + target), 2)
    strike_low = round(max(stop_price + 0.01, min(ma10 * 0.99, ma20 * 1.01, close_p * 0.965)), 2)
    strike_high = round(min(close_p * 1.01, max(ma10 * 1.01, close_p * 0.995)), 2)
    strike_low = min(strike_low, strike_high)
    risk = max(0.01, (strike_low + strike_high) / 2.0 - stop_price)
    reward = max(0.0, target_price - (strike_low + strike_high) / 2.0)
    base.update(
        {
            "strike_low": strike_low,
            "strike_high": strike_high,
            "stop_price": stop_price,
            "target_price": target_price,
            "rr_ratio": round(safe_div(reward, risk, 2.0), 2),
            "ma20": round(ma20, 2),
        }
    )
    return base


def _etf_inflow_for_super(bundle: MarketHistoryBundle, date_idx: int, super_code: str) -> float | None:
    """Native evidence, like the sector row, needs five consecutive published observations."""
    if not super_code or date_idx < 4:
        return None
    total = 0.0
    for day in bundle.dates[date_idx - 4:date_idx + 1]:
        values = [flow for row in bundle.etf_flow_by_date.get(day, ())
                  if row.get("super_sector_id") == super_code
                  and (flow := observed(row.get("est_net_inflow_yi"))) is not None]
        if not values:
            return None
        total += sum(values)
    return round(total, 2)


def _quality_bonus(evidence: dict[str, Any], params: dict[str, Any], *, close_bonus: float) -> float:
    if "mf_ratio" not in evidence:
        return 0.0
    bonus = clamp(safe_float(evidence["mf_ratio"]) * 60.0, 0.0, 8.0)
    if "clean_scumbag_rate" in params and evidence["depth"] >= 5:
        bonus += 6.0 if evidence["scumbag_rate_20d"] <= params["clean_scumbag_rate"] else 2.0
    if "strong_close_pos" in params and evidence["close_pos"] >= params["strong_close_pos"]:
        bonus += close_bonus
    return bonus


def eval_sector_resonance_trend(ctx: EvalContext) -> list[dict[str, Any]]:
    """Strategy 12: 板块共振·趋势启动 — active emerging/fermenting sector + QFQ trend + healthy volume."""
    bundle = on_date(ctx.bundle, ctx.trade_date)
    params = effective_params(ctx, "sector_resonance_trend")
    legacy = legacy_rules("sector_resonance_trend", params)
    limits_for = daily_limits(params)
    td = ctx.trade_date
    date_idx = ctx.date_idx
    min_amt = safe_float(params["min_amount_yi"])
    min_vm = safe_float(params["min_vol_mult"])
    max_vm = safe_float(params["max_vol_mult"])
    min_rs20 = safe_float(params["min_rs_20d"])

    med_pct = _market_median_pct(ctx.day_bars)
    bm_20d = _benchmark_ret_pct(bundle, date_idx, 20, 0.0)
    benchmark_available = date_idx >= 20 and all(
        safe_float((bundle.benchmark_by_date.get(d, {}).get("000300.SH") or {}).get("close")) > 0
        for d in (td, bundle.dates[date_idx - 20])
    )
    val_today = bundle.valuation_by_date.get(td) or {}
    picks: list[dict[str, Any]] = []

    for bar in ctx.day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"]).upper()
        limits = params if legacy else limits_for(sym)
        if is_trend_fundamental_mine(bundle, sym):
            continue
        amt = safe_float(bar.get("amount_yi"))
        c = safe_float(bar.get("close"))
        pct = safe_float(bar.get("pct_chg"))
        if amt < min_amt or c <= 0 or not limits.get("min_pct", 0.8) <= pct <= limits.get("max_pct", 11.2):
            continue
        if not legacy and c <= safe_float(bar.get("open")):
            continue

        ind = bundle.industry_map.get(sym, "A股")
        super_code, sec_row = _resolve_symbol_sector_info(bundle, sym, td, ind)
        sec_stage = str(sec_row.get("lifecycle_stage") or "NEUTRAL").upper()
        sec_score = safe_float(sec_row.get("resonance_score"), 0.0)
        sec_name = str(sec_row.get("sector_name") or ind)
        if sec_row:
            if sec_stage == "CROWDED" or (
                sec_stage not in ("EMERGING", "FERMENTING") and sec_score < params.get("min_resonance_score", 60)
            ):
                continue
        elif round(pct - med_pct, 8) < params.get("min_market_excess_pct", 2.2):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 5:
            continue
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], ma10)
        ma60 = safe_float(st["ma60"], ma20)
        if c < ma20 * (0.992 if legacy else 1.0) or ma20 < ma60 * params.get("min_ma20_ma60_ratio", 0.975):
            continue

        vm = safe_float(st["vol_mult_5d"], 1.0)
        if not (min_vm <= vm <= max_vm):
            continue

        val = val_today.get(sym) or {}
        turn = safe_float(val.get("turnover_rate_f") or val.get("turnover_rate"), 0.0)
        if turn > 0 and turn > params["max_turnover_pct"]:
            continue

        ret_20d = safe_float(st.get("ret_20d_pct"), safe_float(st.get("trend_5d_pct"), 0.0))
        rs_20d = round(ret_20d - bm_20d, 2)
        if rs_20d < min_rs20 or ret_20d > limits.get("max_ret_20d", ret_20d):
            continue

        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        if not legacy:
            evidence["struct_low"] = safe_float(original(bar).get("low"))
        mf_net = evidence["main_net_yi"] or 0.0
        etf_5d = _etf_inflow_for_super(bundle, date_idx - 1, super_code)

        score = 60.0
        if sec_stage == "EMERGING":
            score += 12.0
        elif sec_stage == "FERMENTING":
            score += 9.0
        else:
            score += min(8.0, sec_score * 0.1)
        score += min(10.0, max(0.0, rs_20d * 0.45))
        if 1.3 <= vm <= 2.5:
            score += 6.0
        if mf_net > 0.15:
            score += 5.0
        if (etf_5d is not None and etf_5d > 0.3):
            score += 4.0
        score += min(5.0, math.log1p(amt) * 1.4)
        score += _quality_bonus(evidence, params, close_bonus=5.0)
        score = round(clamp(score, 45.0, 97.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (1.3 <= vm <= 2.6) and (rs_20d >= 4.0) and (sec_stage in ("EMERGING", "FERMENTING"))
        stage_cn = "潜伏起势" if sec_stage == "EMERGING" else ("主线发酵" if sec_stage == "FERMENTING" else "板块走强")
        depth = int(st["bar_depth"])
        leading = f"{sec_name}·{stage_cn}（共振 {sec_score:.0f} 分）" if sec_row else "板块待核，当日跑赢市场中位数"
        gain = f"20 日超额 {rs_20d:+.1f}%" if benchmark_available and depth >= 21 else (
            f"近 {min(20, depth - 1)} 日涨跌 {ret_20d:+.1f}% · 缺完整对照"
        )

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": round(pct, 2),
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": ctx.stage_key,
                "emotion_temp": ctx.temp,
                "sector_zt_count": ctx.ind_zt_map.get(ind, 0),
                "strategy_track": "TREND_ROTATION",
                "signal_tag": f"{sec_name} · {stage_cn}" if sec_row else "量价走强 · 板块待核",
                "reason_brief": f"{leading}。{gain}，量比 {vm:.2f} 倍。" + quality_note(evidence),
                "insufficient_history": depth < 21 or not benchmark_available,
                "quadrant": {"x": vm, "y": rs_20d, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence,
                    "sector_name": sec_name,
                    "sector_stage": sec_stage,
                    "resonance_score": round(sec_score, 1),
                    "rs_20d_pct": rs_20d,
                    "vol_mult": vm,
                    "etf_net_5d_yi": etf_5d,
                },
                "levels": _legacy_trend_levels(c, ma10, ma20) if legacy else _make_trend_levels(c, ma10, ma20, ma5=st["ma5"]),
            }
        )
    return picks


def eval_inst_vcp_breakout(ctx: EvalContext) -> list[dict[str, Any]]:
    """Strategy 13: 机构吸筹·缩量收敛突破 — range tightening near 60D high + clean volume breakout."""
    bundle = on_date(ctx.bundle, ctx.trade_date)
    params = effective_params(ctx, "inst_vcp_breakout")
    legacy = legacy_rules("inst_vcp_breakout", params)
    limits_for = daily_limits(params)
    td = ctx.trade_date
    date_idx = ctx.date_idx
    min_amt = safe_float(params["min_amount_yi"])
    min_vm = safe_float(params["min_vol_mult"])
    min_high60_ratio = safe_float(params["min_high60_ratio"])
    min_close_pos = safe_float(params["min_close_pos"])

    cf_today = bundle.capital_flow_by_date.get(td) or {}
    picks: list[dict[str, Any]] = []

    for bar in ctx.day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"]).upper()
        limits = params if legacy else limits_for(sym)
        if is_trend_fundamental_mine(bundle, sym):
            continue
        amt = safe_float(bar.get("amount_yi"))
        c = safe_float(bar.get("close"))
        pct = safe_float(bar.get("pct_chg"))
        if amt < min_amt or c <= 0 or not limits.get("min_pct", 1.8) <= pct <= limits.get("max_pct", 10.8):
            continue
        if not legacy and c <= safe_float(bar.get("open")):
            continue

        close_pos = close_position(bar)
        if close_pos < min_close_pos:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 8:
            continue
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], ma10)
        high_60d = safe_float(st.get("high_60d"), c)
        atr_14 = safe_float(st.get("atr_14_pct"), 4.0)
        vm = safe_float(st["vol_mult_5d"], 1.0)
        if c < ma20 or st["ma20"] < st["ma60"] * params.get("min_ma20_ma60_ratio", 0.0):
            continue
        if not min_vm <= vm <= params.get("max_vol_mult", vm) or atr_14 > limits["max_atr_pct"]:
            continue
        if high_60d > 0 and c < high_60d * min_high60_ratio:
            continue

        # Volatility contraction check: recent 5 pre-breakout bars tighter than prior 10 bars
        prev_bars = st.get("prev_bars") or []
        if "max_tight_ratio" in params and len(prev_bars) < 10:
            continue
        tight_ratio = 1.0
        if len(prev_bars) >= 10:
            recent5 = prev_bars[-5:]
            prior10 = prev_bars[-15:-5] if len(prev_bars) >= 15 else prev_bars[:-5]
            r5_rng = sum(safe_div(safe_float(b["high"]) - safe_float(b["low"]), max(safe_float(b["close"]), 0.01), 0.03) for b in recent5) / max(1, len(recent5))
            p10_rng = sum(safe_div(safe_float(b["high"]) - safe_float(b["low"]), max(safe_float(b["close"]), 0.01), 0.03) for b in prior10) / max(1, len(prior10))
            tight_ratio = round(safe_div(r5_rng, max(p10_rng, 0.005), 1.0), 2)
            if tight_ratio > params.get("max_tight_ratio", 1.15):
                continue

        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        if not legacy:
            evidence["struct_low"] = platform_support(st)
        cf = cf_today.get(sym) or {}
        mf_net = evidence["main_net_yi"] or 0.0
        nb_net = safe_float(cf.get("northbound_net_yi"), 0.0)
        fr = bundle.fundamental_risk_by_sym.get(sym) or {}
        holder_chg = fr.get("holder_num_chg_pct")
        ind = bundle.industry_map.get(sym, "A股")

        dist_high_pct = round(safe_pct_change(c, high_60d, 0.0), 2) if high_60d > 0 else 0.0
        score = 62.0
        if tight_ratio <= 0.80:
            score += 10.0
        elif tight_ratio <= 0.95:
            score += 6.0
        if close_pos >= 0.80:
            score += 6.0
        if mf_net > 0.2 or nb_net > 0.1:
            score += 8.0
        if holder_chg is not None and safe_float(holder_chg, 0.0) <= -3.0:
            score += 5.0
        score += min(6.0, math.log1p(amt) * 1.6)
        score = round(clamp(score, 45.0, 97.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (tight_ratio <= 0.85) and (close_pos >= 0.75) and (1.3 <= vm <= 3.0)

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": round(pct, 2),
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": ctx.stage_key,
                "emotion_temp": ctx.temp,
                "sector_zt_count": ctx.ind_zt_map.get(ind, 0),
                "strategy_track": "TREND_ROTATION",
                "signal_tag": f"收敛突破(振幅比{tight_ratio:.2f}) · 量比{vm:.1f}倍",
                "reason_brief": f"近5日振幅较前期收敛至 {tight_ratio:.2f} 倍并紧贴60日箱体上沿（距高点 {dist_high_pct:+.1f}%），今日实体阳线放量 {vm:.2f} 倍有效突破。" + quality_note(evidence),
                "quadrant": {"x": vm, "y": round(close_pos * 100.0, 1), "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence,
                    "close_pos_pct": round(close_pos * 100, 1),
                    "tight_ratio": tight_ratio,
                    "atr_14_pct": atr_14,
                    "dist_high60_pct": dist_high_pct,
                    "vol_mult": vm,
                    "northbound_net_yi": round(nb_net, 2),
                },
                "levels": _legacy_trend_levels(c, ma10, ma20) if legacy else _make_trend_levels(c, ma10, ma20, ma5=st["ma5"]),
            }
        )
    return picks
