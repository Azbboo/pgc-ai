"""Multi-horizon pick outcome verification & 100w disciplined dual-track portfolio simulator."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.exit_simulator import (
    get_exit_profile,
    simulate_multiday_slot_portfolio,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.models import (
    AUCTION_STRATEGY_IDS,
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
    get_strategy_track,
)
from app.engines.strategy_arena.registry import evaluate_strategy_on_date
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change


def resolve_canonical_entry_price(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    stored_entry_close: float,
    *,
    strategy_id: str = "",
    entry_mode: str = "",
) -> float:
    """Resolve buy price on the EXACT same QFQ scale as `bundle.bars_by_sym`.

    Eliminates stale/unadjusted `entry_close` vs dynamic-QFQ `b1` ratio mismatches
    while preserving explicit intraday/open buy prices (e.g. 09:25 auction `m_price`).
    """
    sym = str(symbol or "").upper()
    b0 = bundle.bars_by_sym.get(sym, {}).get(trade_date)
    stored = safe_float(stored_entry_close, 0.0)
    is_auction = entry_mode == "AUCTION_OPEN" or strategy_id in AUCTION_STRATEGY_IDS
    if b0 is not None:
        qfq_ratio = safe_float(b0.get("qfq_ratio"), 1.0)
        o0 = safe_float(b0.get("open"), 0.0)
        h0 = safe_float(b0.get("high"), 0.0)
        l0 = safe_float(b0.get("low"), 0.0)
        c0 = safe_float(b0.get("close"), 0.0)
        if is_auction:
            auc_row = (bundle.auction_by_date.get(trade_date) or {}).get(sym)
            raw_mp = safe_float((auc_row or {}).get("m_price"), 0.0)
            if raw_mp > 0.0:
                return round(raw_mp * qfq_ratio, 4)
            if o0 > 0.0:
                return o0
        elif strategy_id:
            if c0 > 0.0:
                return c0
        else:
            # Direct caller without strategy_id: preserve in-bar custom entry prices (e.g. open price),
            # while snapping stale/unadjusted scale-corrupted prices onto current QFQ scale.
            lo_bound = min(x for x in (o0, l0, c0) if x > 0.0) * 0.95 if any(x > 0.0 for x in (o0, l0, c0)) else 0.0
            hi_bound = max(o0, h0, c0) * 1.05
            if stored > 0.0 and lo_bound <= stored <= hi_bound:
                return stored
            raw_o0 = safe_float(b0.get("raw_open"), 0.0)
            if stored > 0.0 and raw_o0 > 0.0 and abs(stored - raw_o0) / raw_o0 <= 0.03:
                return round(stored * qfq_ratio, 4)
            if c0 > 0.0:
                return c0
    return stored


def compute_pick_outcome(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    entry_close: float,
    *,
    strategy_id: str = "",
    entry_mode: str = "",
) -> dict[str, Any]:
    """Compute strictly forward real T+1 / T+3 / T+5 / T+10 / T+20 performance on unified QFQ scale."""
    d_idx = bundle.date_to_idx.get(trade_date)
    sym = str(symbol or "").upper()
    buy_px = resolve_canonical_entry_price(
        bundle, sym, trade_date, entry_close, strategy_id=strategy_id, entry_mode=entry_mode
    )
    if d_idx is None or buy_px <= 0:
        return {"outcome_status": "PENDING"}

    sym_bars = bundle.bars_by_sym.get(sym, {})
    b0 = sym_bars.get(trade_date)
    is_auction = entry_mode == "AUCTION_OPEN" or strategy_id in AUCTION_STRATEGY_IDS
    t0_o2c_pct: float | None = None
    if b0 is not None and safe_float(b0.get("close")) > 0:
        t0_base = buy_px if is_auction else safe_float(b0.get("open"), 0.0)
        if t0_base > 0:
            t0_o2c_pct = round(safe_pct_change(safe_float(b0["close"]), t0_base, 0.0), 2)

    future_bars: list[tuple[str, dict[str, Any]]] = []
    for i in range(d_idx + 1, min(len(bundle.dates), d_idx + 21)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None and safe_float(b.get("close")) > 0:
            future_bars.append((td, b))

    if not future_bars:
        return {"t0_o2c_pct": t0_o2c_pct, "canonical_entry_price": round(buy_px, 2), "outcome_status": "PENDING"}

    nxt_td, b1 = future_bars[0]
    next_open_pct = round(safe_pct_change(safe_float(b1["open"]), buy_px, 0.0), 2)
    next_high_pct = round(safe_pct_change(safe_float(b1["high"]), buy_px, 0.0), 2)
    next_close_pct = round(safe_pct_change(safe_float(b1["close"]), buy_px, 0.0), 2)
    is_big_noodle = bool(
        next_close_pct <= -5.0
        or (next_high_pct - next_close_pct >= 7.0 and next_close_pct < 0.0)
        or (t0_o2c_pct is not None and t0_o2c_pct <= -5.0 and next_close_pct < 0.0)
    )

    t3_slice = future_bars[:3]
    t3_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t3_slice), 2) if len(t3_slice) >= 2 else None
    t3_close_pct = round(safe_pct_change(safe_float(t3_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t3_slice) >= 3 else None

    t5_slice = future_bars[:5]
    t5_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t5_slice), 2) if len(t5_slice) >= 4 else None
    t5_close_pct = round(safe_pct_change(safe_float(t5_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t5_slice) >= 5 else None

    # ADR-007 T+10 / T+20 swing horizon & 20D max drawdown from entry
    t10_slice = future_bars[:10]
    t10_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t10_slice), 2) if len(t10_slice) >= 8 else None
    t10_close_pct = round(safe_pct_change(safe_float(t10_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t10_slice) >= 10 else None

    t20_slice = future_bars[:20]
    t20_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t20_slice), 2) if len(t20_slice) >= 15 else None
    t20_close_pct = round(safe_pct_change(safe_float(t20_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t20_slice) >= 20 else None

    peak_20 = buy_px
    max_dd_20 = 0.0
    for _, fb in t20_slice:
        hi = safe_float(fb.get("high"), buy_px)
        lo = safe_float(fb.get("low"), buy_px)
        peak_20 = max(peak_20, hi)
        if peak_20 > 0 and lo > 0:
            dd = max(0.0, (1.0 - lo / peak_20) * 100.0)
            max_dd_20 = max(max_dd_20, dd)
    max_dd_20d_pct = round(max_dd_20, 2) if len(t20_slice) >= 3 else None

    status = "COMPLETE" if len(future_bars) >= 5 else "PARTIAL"
    return {
        "next_trade_date": nxt_td,
        "canonical_entry_price": round(buy_px, 2),
        "t0_o2c_pct": t0_o2c_pct,
        "next_open_pct": next_open_pct,
        "next_high_pct": next_high_pct,
        "next_close_pct": next_close_pct,
        "t3_max_pct": t3_max_pct,
        "t3_close_pct": t3_close_pct,
        "t5_max_pct": t5_max_pct,
        "t5_close_pct": t5_close_pct,
        "t10_max_pct": t10_max_pct,
        "t10_close_pct": t10_close_pct,
        "t20_max_pct": t20_max_pct,
        "t20_close_pct": t20_close_pct,
        "max_dd_20d_pct": max_dd_20d_pct,
        "is_big_noodle": is_big_noodle,
        "outcome_status": status,
    }


def simulate_dual_track_metrics(
    bundle: MarketHistoryBundle,
    picks_with_outcomes: list[dict[str, Any]],
    *,
    max_daily_picks: int = 3,
    cost_pct: float = 0.20,
    strategy_id: str = "",
) -> dict[str, Any]:
    """Compute Track A (signal stats + 6-emotion breakdown) & Track B (100w portfolio; split-TP multi-day for trend strategies)."""
    profile = get_exit_profile(strategy_id)
    track = get_strategy_track(strategy_id)
    is_auction = strategy_id in AUCTION_STRATEGY_IDS
    eval_horizon = "T10_T20" if track == "TREND_ROTATION" else "T1_T3"
    use_multiday_label = profile.mode == "split_trail"
    primary_metric_label = (
        "策略平仓均益" if use_multiday_label else ("次日兑现均益" if is_auction else "次日收盘均益")
    )
    primary_win_label = (
        "策略平仓胜率" if use_multiday_label else ("次日兑现胜率" if is_auction else "次日收盘胜率")
    )
    verified = [p for p in picks_with_outcomes if p.get("next_close_pct") is not None]
    total_picks = len(picks_with_outcomes)
    v_cnt = len(verified)

    if v_cnt == 0:
        empty_stages = [
            {
                "stage_key": s["key"],
                "stage_label": s["label"],
                "count": 0,
                "win_rate": 0.0,
                "avg_close_pct": 0.0,
                "noodle_rate": 0.0,
                "advice": "样本不足",
            }
            for s in EMOTION_STAGES
        ]
        return {
            "total_picks": total_picks,
            "verified_picks": 0,
            "win_rate": 0.0,
            "meat_rate": 0.0,
            "avg_open_pct": 0.0,
            "avg_high_pct": 0.0,
            "avg_close_pct": 0.0,
            "avg_t1_close_pct": 0.0,
            "avg_t0_o2c_pct": 0.0,
            "is_auction_strategy": is_auction,
            "primary_metric_label": primary_metric_label,
            "primary_win_label": primary_win_label,
            "avg_t3_pct": 0.0,
            "avg_t5_pct": 0.0,
            "avg_t10_pct": 0.0,
            "avg_t20_pct": 0.0,
            "avg_max_dd_20d_pct": 0.0,
            "sharpe_proxy": 0.0,
            "strategy_track": track,
            "eval_horizon": eval_horizon,
            "profit_loss_ratio": 0.0,
            "big_noodle_rate": 0.0,
            "portfolio_return_pct": 0.0,
            "portfolio_final_wan": 100.0,
            "portfolio_max_dd_pct": 0.0,
            "unconstrained_return_pct": 0.0,
            "saved_dd_pct": 0.0,
            "exit_mode": profile.mode,
            "exit_mode_label": profile.label,
            "avg_hold_days": 1.0,
            "tp1_hit_rate": 0.0,
            "escape_3d_rate": 0.0,
            "stage_matrix": empty_stages,
            "equity_curve": [],
        }

    opens = [safe_float(p["next_open_pct"]) for p in verified]
    highs = [safe_float(p["next_high_pct"]) for p in verified]
    closes = [safe_float(p["next_close_pct"]) for p in verified]
    t0_o2cs = [safe_float(p["t0_o2c_pct"]) for p in verified if p.get("t0_o2c_pct") is not None]
    t3s = [safe_float(p["t3_close_pct"]) for p in verified if p.get("t3_close_pct") is not None]
    t5s = [safe_float(p["t5_close_pct"]) for p in verified if p.get("t5_close_pct") is not None]
    t10s = [safe_float(p["t10_close_pct"]) for p in verified if p.get("t10_close_pct") is not None]
    t20s = [safe_float(p["t20_close_pct"]) for p in verified if p.get("t20_close_pct") is not None]
    dd20s = [safe_float(p["max_dd_20d_pct"]) for p in verified if p.get("max_dd_20d_pct") is not None]

    # For trend/pullback strategies, compute realistic multi-day split-TP + structural stop exits
    use_multiday = profile.mode == "split_trail"
    multiday_rets: list[float] = []
    hold_days_list: list[int] = []
    tp1_hits = 0
    escape_3d_hits = 0
    enriched_verified: list[dict[str, Any]] = []
    if use_multiday:
        for p in verified:
            sym = str(p.get("symbol") or "").upper()
            td = str(p.get("trade_date") or "")[:10]
            ep = resolve_canonical_entry_price(
                bundle, sym, td, safe_float(p.get("entry_close") or p.get("price"), 0.0), strategy_id=strategy_id
            )
            ex = simulate_trade_exit_on_bundle(bundle, sym, td, ep, profile) if ep > 0 else None
            if ex is not None:
                multiday_rets.append(ex["net_ret_pct"])
                hold_days_list.append(int(ex["hold_days"]))
                if ex["tp1_hit"]:
                    tp1_hits += 1
                if ex["escape_3d"]:
                    escape_3d_hits += 1
                enriched_verified.append(
                    {
                        **p,
                        "entry_close": ep,
                        "exit_trade_date": ex["exit_trade_date"],
                        "exit_net_ret_pct": ex["net_ret_pct"],
                        "exit_reason": ex["exit_reason"],
                        "hold_days": ex["hold_days"],
                        "tp1_hit": ex["tp1_hit"],
                    }
                )
            else:
                fallback_ret = safe_float(p["next_close_pct"]) - cost_pct
                multiday_rets.append(fallback_ret)
                hold_days_list.append(1)
                enriched_verified.append({**p, "entry_close": ep, "exit_trade_date": td, "exit_net_ret_pct": fallback_ret})
    else:
        enriched_verified = verified

    eval_rets = multiday_rets if (use_multiday and multiday_rets) else closes
    wins = [c for c in eval_rets if c > 0]
    losses = [abs(c) for c in eval_rets if c < 0]
    win_rate = round(safe_div(len(wins), len(eval_rets), 0.0) * 100.0, 1)
    meat_rate = round(safe_div(sum(1 for h in highs if h >= 2.0), v_cnt, 0.0) * 100.0, 1)
    noodles = sum(1 for p in verified if bool(p.get("is_big_noodle")))
    noodle_rate = round(safe_div(noodles, v_cnt, 0.0) * 100.0, 1)

    avg_win = safe_div(sum(wins), len(wins), 0.0)
    avg_loss = safe_div(sum(losses), len(losses), 0.0)
    pl_ratio = round(safe_div(avg_win, max(avg_loss, 0.25), 0.0), 2) if wins else 0.0

    # Group by trade_date for Track B: 100万 disciplined portfolio vs unconstrained full-position
    by_date: dict[str, list[dict[str, Any]]] = {}
    for p in enriched_verified:
        by_date.setdefault(str(p["trade_date"]), []).append(p)

    sorted_pick_dates = sorted(by_date.keys())
    min_td = sorted_pick_dates[0]
    max_td = sorted_pick_dates[-1]
    timeline = [d for d in bundle.dates if min_td <= d <= max_td]

    if use_multiday and timeline:
        port_res = simulate_multiday_slot_portfolio(
            bundle,
            timeline,
            by_date,
            max_slots=max_daily_picks,
            max_per_industry=1,
        )
        eq_disc = port_res["eq_disc"]
        max_dd_disc = port_res["max_dd_disc"]
        eq_raw = port_res["eq_raw"]
        max_dd_raw = port_res["max_dd_raw"]
        equity_curve = port_res["equity_curve"]
    elif is_auction:
        # True 2-day overlapping T+1 capital occupancy for 09:25 auction entries (zero implicit 2x leverage):
        # Yesterday's 09:25 cohort settles at today's 15:00 close, so today's 09:25 buy only uses available cash
        # capped at half-tranche (<= pos_cap gross exposure across both overlapping cohorts).
        cash_disc = 100.0
        held_disc: dict[str, float] | None = None
        peak_disc = 100.0
        max_dd_disc = 0.0

        cash_raw = 100.0
        held_raw: dict[str, float] | None = None
        peak_raw = 100.0
        max_dd_raw = 0.0

        sh_eq = 100.0
        cy_eq = 100.0
        equity_curve = []
        for td in timeline:
            day_picks = sorted(by_date.get(td, []), key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score"))))
            pulse = bundle.pulse_by_date.get(td)
            d_idx = bundle.date_to_idx.get(td, 0)
            prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if d_idx > 0 else None
            stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

            nxt_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx + 1]) if (d_idx + 1) < len(bundle.dates) else None
            sh_chg = safe_float((nxt_pulse or {}).get("sh_pct"), 0.0)
            cy_chg = safe_float((nxt_pulse or {}).get("cy_pct"), 0.0)
            sh_eq *= max(0.5, min(1.5, 1.0 + sh_chg / 100.0))
            cy_eq *= max(0.5, min(1.5, 1.0 + cy_chg / 100.0))

            pos_cap = EMOTION_CAP_MAP.get(stage_key, 0)
            day_signal_avg = 0.0
            new_disc: dict[str, float] | None = None
            new_raw: dict[str, float] | None = None

            # 09:25 entry using available cash (cannot double-spend yesterday's unsettled cohort)
            if day_picks:
                sa_picks = [x for x in day_picks if x.get("grade") in ("S", "A")][:max_daily_picks]
                chosen = sa_picks if sa_picks else day_picks[:max_daily_picks]
                day_signal_avg = safe_div(
                    sum(clamp(safe_float(x["next_close_pct"]), -45.0, 65.0) for x in chosen),
                    len(chosen),
                    0.0,
                )
                est_eq_disc = cash_disc + (held_disc["alloc"] if held_disc else 0.0)
                if pos_cap > 0 and cash_disc > 0:
                    target_gross = est_eq_disc * (pos_cap / 100.0)
                    held_amt = held_disc["alloc"] if held_disc else 0.0
                    alloc_d = min(cash_disc, target_gross * 0.5, max(0.0, target_gross - held_amt))
                    if alloc_d > 0.01:
                        cash_disc -= alloc_d
                        new_disc = {"alloc": alloc_d, "net_ret_pct": day_signal_avg - cost_pct}

                est_eq_raw = cash_raw + (held_raw["alloc"] if held_raw else 0.0)
                if cash_raw > 0:
                    held_r = held_raw["alloc"] if held_raw else 0.0
                    alloc_r = min(cash_raw, est_eq_raw * 0.5, max(0.0, est_eq_raw - held_r))
                    if alloc_r > 0.01:
                        cash_raw -= alloc_r
                        new_raw = {"alloc": alloc_r, "net_ret_pct": day_signal_avg - cost_pct}

            # 15:00 settlement of yesterday's cohort (now T+1 close)
            if held_disc is not None:
                mult_d = max(0.3, min(1.8, 1.0 + held_disc["net_ret_pct"] / 100.0))
                cash_disc += held_disc["alloc"] * mult_d
            held_disc = new_disc

            if held_raw is not None:
                mult_r = max(0.3, min(1.8, 1.0 + held_raw["net_ret_pct"] / 100.0))
                cash_raw += held_raw["alloc"] * mult_r
            held_raw = new_raw

            eq_disc = cash_disc + (held_disc["alloc"] if held_disc else 0.0)
            peak_disc = max(peak_disc, eq_disc)
            max_dd_disc = max(max_dd_disc, safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0)

            eq_raw = cash_raw + (held_raw["alloc"] if held_raw else 0.0)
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
                    "day_signal_pct": round(day_signal_avg, 2),
                    "disc_return_pct": round(eq_disc - 100.0, 2),
                    "disc_equity_wan": round(eq_disc, 2),
                    "raw_return_pct": round(eq_raw - 100.0, 2),
                    "sh_return_pct": round(sh_eq - 100.0, 2),
                    "cy_return_pct": round(cy_eq - 100.0, 2),
                }
            )

        # Settle final open cohort at end of window so final equity reflects its realized T+1 outcome
        if held_disc is not None:
            eq_disc = cash_disc + held_disc["alloc"] * max(0.3, min(1.8, 1.0 + held_disc["net_ret_pct"] / 100.0))
            peak_disc = max(peak_disc, eq_disc)
            max_dd_disc = max(max_dd_disc, safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0)
            if equity_curve:
                equity_curve[-1]["disc_return_pct"] = round(eq_disc - 100.0, 2)
                equity_curve[-1]["disc_equity_wan"] = round(eq_disc, 2)
        if held_raw is not None:
            eq_raw = cash_raw + held_raw["alloc"] * max(0.3, min(1.8, 1.0 + held_raw["net_ret_pct"] / 100.0))
            peak_raw = max(peak_raw, eq_raw)
            max_dd_raw = max(max_dd_raw, safe_div(peak_raw - eq_raw, peak_raw, 0.0) * 100.0)
            if equity_curve:
                equity_curve[-1]["raw_return_pct"] = round(eq_raw - 100.0, 2)
    else:
        eq_disc = 100.0
        peak_disc = 100.0
        max_dd_disc = 0.0

        eq_raw = 100.0
        peak_raw = 100.0
        max_dd_raw = 0.0

        sh_eq = 100.0
        cy_eq = 100.0

        equity_curve = []
        for td in timeline:
            day_picks = sorted(by_date.get(td, []), key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score"))))
            pulse = bundle.pulse_by_date.get(td)
            d_idx = bundle.date_to_idx.get(td, 0)
            prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if d_idx > 0 else None
            stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

            nxt_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx + 1]) if (d_idx + 1) < len(bundle.dates) else None
            sh_chg = safe_float((nxt_pulse or {}).get("sh_pct"), 0.0)
            cy_chg = safe_float((nxt_pulse or {}).get("cy_pct"), 0.0)
            sh_eq *= max(0.5, min(1.5, 1.0 + sh_chg / 100.0))
            cy_eq *= max(0.5, min(1.5, 1.0 + cy_chg / 100.0))

            day_signal_avg = 0.0
            day_disc_ret = 0.0
            day_raw_ret = 0.0
            pos_cap = EMOTION_CAP_MAP.get(stage_key, 0)

            if day_picks:
                sa_picks = [x for x in day_picks if x.get("grade") in ("S", "A")][:max_daily_picks]
                chosen = sa_picks if sa_picks else day_picks[:max_daily_picks]
                day_signal_avg = safe_div(
                    sum(clamp(safe_float(x["next_close_pct"]), -35.0, 45.0) for x in chosen),
                    len(chosen),
                    0.0,
                )

                if pos_cap > 0:
                    weight = pos_cap / 100.0
                    day_disc_ret = weight * (day_signal_avg - cost_pct)
                eq_disc *= max(0.3, min(1.6, 1.0 + day_disc_ret / 100.0))
                peak_disc = max(peak_disc, eq_disc)
                dd_disc = safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0
                max_dd_disc = max(max_dd_disc, dd_disc)

                day_raw_ret = day_signal_avg - cost_pct
                eq_raw *= max(0.3, min(1.6, 1.0 + day_raw_ret / 100.0))
                peak_raw = max(peak_raw, eq_raw)
                dd_raw = safe_div(peak_raw - eq_raw, peak_raw, 0.0) * 100.0
                max_dd_raw = max(max_dd_raw, dd_raw)

            equity_curve.append(
                {
                    "trade_date": td,
                    "mmdd": td[5:],
                    "stage_key": stage_key,
                    "stage_label": EMOTION_LABEL_MAP.get(stage_key, "待补"),
                    "temp": temp,
                    "pos_cap_pct": pos_cap,
                    "picks_count": len(day_picks),
                    "day_signal_pct": round(day_signal_avg, 2),
                    "disc_return_pct": round(eq_disc - 100.0, 2),
                    "disc_equity_wan": round(eq_disc, 2),
                    "raw_return_pct": round(eq_raw - 100.0, 2),
                    "sh_return_pct": round(sh_eq - 100.0, 2),
                    "cy_return_pct": round(cy_eq - 100.0, 2),
                }
            )

    # 6-emotion-stage breakdown
    stage_matrix: list[dict[str, Any]] = []
    for st in EMOTION_STAGES:
        sk = st["key"]
        sub = [p for p in enriched_verified if str(p.get("emotion_stage") or "start") == sk]
        cnt = len(sub)
        if cnt == 0:
            stage_matrix.append(
                {
                    "stage_key": sk,
                    "stage_label": st["label"],
                    "count": 0,
                    "win_rate": 0.0,
                    "avg_close_pct": 0.0,
                    "noodle_rate": 0.0,
                    "advice": "暂无样本",
                }
            )
            continue
        sub_c = [
            safe_float(p["exit_net_ret_pct"]) if (use_multiday and p.get("exit_net_ret_pct") is not None) else safe_float(p["next_close_pct"])
            for p in sub
        ]
        sw = round(safe_div(sum(1 for c in sub_c if c > 0), cnt, 0.0) * 100.0, 1)
        sa = round(safe_div(sum(sub_c), cnt, 0.0), 2)
        sn = round(safe_div(sum(1 for p in sub if bool(p.get("is_big_noodle"))), cnt, 0.0) * 100.0, 1)
        if sa >= 1.2 and sw >= 55.0 and sn <= 18.0:
            adv = "黄金主推"
        elif sa > 0 and sw >= 48.0:
            adv = "适度参与"
        elif sn >= 28.0 or sa <= -1.2:
            adv = "建议空仓"
        else:
            adv = "谨慎轻仓"
        stage_matrix.append(
            {
                "stage_key": sk,
                "stage_label": st["label"],
                "count": cnt,
                "win_rate": sw,
                "avg_close_pct": sa,
                "noodle_rate": sn,
                "advice": adv,
            }
        )

    avg_eval_ret = safe_div(sum(eval_rets), len(eval_rets), 0.0)
    if len(eval_rets) >= 2:
        var_eval = sum((x - avg_eval_ret) ** 2 for x in eval_rets) / len(eval_rets)
        std_eval = var_eval ** 0.5
        sharpe_proxy = round(safe_div(avg_eval_ret, max(std_eval, 0.5), 0.0), 2)
    else:
        sharpe_proxy = 0.0

    return {
        "total_picks": total_picks,
        "verified_picks": v_cnt,
        "win_rate": win_rate,
        "meat_rate": meat_rate,
        "avg_open_pct": round(safe_div(sum(opens), v_cnt, 0.0), 2),
        "avg_high_pct": round(safe_div(sum(highs), v_cnt, 0.0), 2),
        "avg_close_pct": round(avg_eval_ret, 2),
        "avg_t1_close_pct": round(safe_div(sum(closes), v_cnt, 0.0), 2),
        "avg_t0_o2c_pct": round(safe_div(sum(t0_o2cs), len(t0_o2cs), 0.0), 2) if t0_o2cs else 0.0,
        "is_auction_strategy": is_auction,
        "primary_metric_label": primary_metric_label,
        "primary_win_label": primary_win_label,
        "avg_t3_pct": round(safe_div(sum(t3s), len(t3s), 0.0), 2) if t3s else 0.0,
        "avg_t5_pct": round(safe_div(sum(t5s), len(t5s), 0.0), 2) if t5s else 0.0,
        "avg_t10_pct": round(safe_div(sum(t10s), len(t10s), 0.0), 2) if t10s else 0.0,
        "avg_t20_pct": round(safe_div(sum(t20s), len(t20s), 0.0), 2) if t20s else 0.0,
        "avg_max_dd_20d_pct": round(safe_div(sum(dd20s), len(dd20s), 0.0), 2) if dd20s else 0.0,
        "sharpe_proxy": sharpe_proxy,
        "strategy_track": track,
        "eval_horizon": eval_horizon,
        "profit_loss_ratio": pl_ratio,
        "big_noodle_rate": noodle_rate,
        "portfolio_return_pct": round(eq_disc - 100.0, 2),
        "portfolio_final_wan": round(eq_disc, 2),
        "portfolio_max_dd_pct": round(max_dd_disc, 2),
        "unconstrained_return_pct": round(eq_raw - 100.0, 2),
        "saved_dd_pct": round(max(0.0, max_dd_raw - max_dd_disc), 2),
        "exit_mode": profile.mode,
        "exit_mode_label": profile.label,
        "avg_hold_days": round(safe_div(sum(hold_days_list), len(hold_days_list), 1.0), 1) if hold_days_list else 1.0,
        "tp1_hit_rate": round(safe_div(tp1_hits, v_cnt, 0.0) * 100.0, 1) if use_multiday else 0.0,
        "escape_3d_rate": round(safe_div(escape_3d_hits, v_cnt, 0.0) * 100.0, 1) if use_multiday else meat_rate,
        "stage_matrix": stage_matrix,
        "equity_curve": equity_curve,
    }


def backtest_strategy_params(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    *,
    per_day_limit: int = 12,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run full historical scan + T+1/T+3/T+5 verification + dual-track metrics for any strategy params."""
    all_rows: list[dict[str, Any]] = []
    for td in bundle.evaluation_dates:
        picks = evaluate_strategy_on_date(bundle, strategy_id, params, td, limit=per_day_limit)
        for p in picks:
            out = compute_pick_outcome(bundle, p["symbol"], td, safe_float(p["price"]), strategy_id=strategy_id)
            all_rows.append(
                {
                    **p,
                    "trade_date": td,
                    **out,
                }
            )
    metrics = simulate_dual_track_metrics(
        bundle,
        all_rows,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
        strategy_id=strategy_id,
    )
    return all_rows, metrics


