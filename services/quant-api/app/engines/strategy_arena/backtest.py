"""Multi-horizon pick outcome verification & 100w disciplined dual-track portfolio simulator."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.models import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
)
from app.engines.strategy_arena.registry import evaluate_strategy_on_date
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def compute_pick_outcome(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    entry_close: float,
) -> dict[str, Any]:
    """Compute strictly forward real T+1 / T+3 / T+5 performance for a pick made on `trade_date`."""
    d_idx = bundle.date_to_idx.get(trade_date)
    if d_idx is None or entry_close <= 0:
        return {"outcome_status": "PENDING"}

    sym_bars = bundle.bars_by_sym.get(symbol, {})
    b0 = sym_bars.get(trade_date)
    t0_o2c_pct: float | None = None
    if b0 is not None and safe_float(b0.get("open")) > 0 and safe_float(b0.get("close")) > 0:
        t0_o2c_pct = round(safe_pct_change(safe_float(b0["close"]), safe_float(b0["open"]), 0.0), 2)

    future_bars: list[tuple[str, dict[str, Any]]] = []
    for i in range(d_idx + 1, min(len(bundle.dates), d_idx + 6)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None and safe_float(b.get("close")) > 0:
            future_bars.append((td, b))

    if not future_bars:
        return {"t0_o2c_pct": t0_o2c_pct, "outcome_status": "PENDING"}

    nxt_td, b1 = future_bars[0]
    next_open_pct = round(safe_pct_change(safe_float(b1["open"]), entry_close, 0.0), 2)
    next_high_pct = round(safe_pct_change(safe_float(b1["high"]), entry_close, 0.0), 2)
    next_close_pct = round(safe_pct_change(safe_float(b1["close"]), entry_close, 0.0), 2)
    is_big_noodle = bool(
        next_close_pct <= -5.0
        or (next_high_pct - next_close_pct >= 7.0 and next_close_pct < 0.0)
        or (t0_o2c_pct is not None and t0_o2c_pct <= -5.0 and next_close_pct < 0.0)
    )

    t3_slice = future_bars[:3]
    t3_max_pct = round(max(safe_pct_change(safe_float(b["high"]), entry_close, 0.0) for _, b in t3_slice), 2) if len(t3_slice) >= 2 else None
    t3_close_pct = round(safe_pct_change(safe_float(t3_slice[-1][1]["close"]), entry_close, 0.0), 2) if len(t3_slice) >= 3 else None

    t5_slice = future_bars[:5]
    t5_max_pct = round(max(safe_pct_change(safe_float(b["high"]), entry_close, 0.0) for _, b in t5_slice), 2) if len(t5_slice) >= 4 else None
    t5_close_pct = round(safe_pct_change(safe_float(t5_slice[-1][1]["close"]), entry_close, 0.0), 2) if len(t5_slice) >= 5 else None

    status = "COMPLETE" if len(future_bars) >= 5 else "PARTIAL"
    return {
        "next_trade_date": nxt_td,
        "t0_o2c_pct": t0_o2c_pct,
        "next_open_pct": next_open_pct,
        "next_high_pct": next_high_pct,
        "next_close_pct": next_close_pct,
        "t3_max_pct": t3_max_pct,
        "t3_close_pct": t3_close_pct,
        "t5_max_pct": t5_max_pct,
        "t5_close_pct": t5_close_pct,
        "is_big_noodle": is_big_noodle,
        "outcome_status": status,
    }


def simulate_dual_track_metrics(
    bundle: MarketHistoryBundle,
    picks_with_outcomes: list[dict[str, Any]],
    *,
    max_daily_picks: int = 3,
    cost_pct: float = 0.20,
) -> dict[str, Any]:
    """Compute both Track A (pure signal stats + 6-emotion breakdown) and Track B (100万 disciplined portfolio vs unconstrained & benchmarks)."""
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
            "avg_t3_pct": 0.0,
            "avg_t5_pct": 0.0,
            "profit_loss_ratio": 0.0,
            "big_noodle_rate": 0.0,
            "portfolio_return_pct": 0.0,
            "portfolio_final_wan": 100.0,
            "portfolio_max_dd_pct": 0.0,
            "unconstrained_return_pct": 0.0,
            "saved_dd_pct": 0.0,
            "stage_matrix": empty_stages,
            "equity_curve": [],
        }

    opens = [safe_float(p["next_open_pct"]) for p in verified]
    highs = [safe_float(p["next_high_pct"]) for p in verified]
    closes = [safe_float(p["next_close_pct"]) for p in verified]
    t3s = [safe_float(p["t3_close_pct"]) for p in verified if p.get("t3_close_pct") is not None]
    t5s = [safe_float(p["t5_close_pct"]) for p in verified if p.get("t5_close_pct") is not None]

    wins = [c for c in closes if c > 0]
    losses = [abs(c) for c in closes if c < 0]
    win_rate = round(safe_div(len(wins), v_cnt, 0.0) * 100.0, 1)
    meat_rate = round(safe_div(sum(1 for h in highs if h >= 2.0), v_cnt, 0.0) * 100.0, 1)
    noodles = sum(1 for p in verified if bool(p.get("is_big_noodle")))
    noodle_rate = round(safe_div(noodles, v_cnt, 0.0) * 100.0, 1)

    avg_win = safe_div(sum(wins), len(wins), 0.0)
    avg_loss = safe_div(sum(losses), len(losses), 0.0)
    pl_ratio = round(safe_div(avg_win, max(avg_loss, 0.25), 0.0), 2) if wins else 0.0

    # Group by trade_date for Track B: 100万 disciplined portfolio vs unconstrained full-position
    by_date: dict[str, list[dict[str, Any]]] = {}
    for p in verified:
        by_date.setdefault(str(p["trade_date"]), []).append(p)

    # Timeline covers all dates with pulse data from earliest pick date to latest date with next_close
    sorted_pick_dates = sorted(by_date.keys())
    min_td = sorted_pick_dates[0]
    max_td = sorted_pick_dates[-1]
    timeline = [d for d in bundle.dates if min_td <= d <= max_td]

    eq_disc = 100.0
    peak_disc = 100.0
    max_dd_disc = 0.0

    eq_raw = 100.0
    peak_raw = 100.0
    max_dd_raw = 0.0

    sh_eq = 100.0
    cy_eq = 100.0

    equity_curve: list[dict[str, Any]] = []
    for td in timeline:
        day_picks = sorted(by_date.get(td, []), key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score"))))
        pulse = bundle.pulse_by_date.get(td)
        d_idx = bundle.date_to_idx.get(td, 0)
        prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if d_idx > 0 else None
        stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

        # Next day's benchmark move aligns with T+1 holding return
        nxt_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx + 1]) if (d_idx + 1) < len(bundle.dates) else None
        sh_chg = safe_float((nxt_pulse or {}).get("sh_pct"), 0.0)
        cy_chg = safe_float((nxt_pulse or {}).get("cy_pct"), 0.0)
        sh_eq *= max(0.5, 1.0 + sh_chg / 100.0)
        cy_eq *= max(0.5, 1.0 + cy_chg / 100.0)

        day_signal_avg = 0.0
        day_disc_ret = 0.0
        day_raw_ret = 0.0
        pos_cap = EMOTION_CAP_MAP.get(stage_key, 40)

        if day_picks:
            # Prefer S/A picks up to max_daily_picks
            sa_picks = [x for x in day_picks if x.get("grade") in ("S", "A")][:max_daily_picks]
            chosen = sa_picks if sa_picks else day_picks[:max_daily_picks]
            day_signal_avg = safe_div(sum(safe_float(x["next_close_pct"]) for x in chosen), len(chosen), 0.0)

            # Disciplined: emotion-capped position sizing + 0.2% round-trip cost
            if pos_cap > 0:
                weight = pos_cap / 100.0
                day_disc_ret = weight * (day_signal_avg - cost_pct)
            eq_disc *= max(0.3, 1.0 + day_disc_ret / 100.0)
            peak_disc = max(peak_disc, eq_disc)
            dd_disc = safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0
            max_dd_disc = max(max_dd_disc, dd_disc)

            # Unconstrained: 100% full position regardless of emotion stage + 0.2% cost
            day_raw_ret = day_signal_avg - cost_pct
            eq_raw *= max(0.3, 1.0 + day_raw_ret / 100.0)
            peak_raw = max(peak_raw, eq_raw)
            dd_raw = safe_div(peak_raw - eq_raw, peak_raw, 0.0) * 100.0
            max_dd_raw = max(max_dd_raw, dd_raw)

        equity_curve.append(
            {
                "trade_date": td,
                "mmdd": td[5:],
                "stage_key": stage_key,
                "stage_label": EMOTION_LABEL_MAP.get(stage_key, "启动"),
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
        sub = [p for p in verified if str(p.get("emotion_stage") or "start") == sk]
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
        sub_c = [safe_float(p["next_close_pct"]) for p in sub]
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

    return {
        "total_picks": total_picks,
        "verified_picks": v_cnt,
        "win_rate": win_rate,
        "meat_rate": meat_rate,
        "avg_open_pct": round(safe_div(sum(opens), v_cnt, 0.0), 2),
        "avg_high_pct": round(safe_div(sum(highs), v_cnt, 0.0), 2),
        "avg_close_pct": round(safe_div(sum(closes), v_cnt, 0.0), 2),
        "avg_t3_pct": round(safe_div(sum(t3s), len(t3s), 0.0), 2) if t3s else 0.0,
        "avg_t5_pct": round(safe_div(sum(t5s), len(t5s), 0.0), 2) if t5s else 0.0,
        "profit_loss_ratio": pl_ratio,
        "big_noodle_rate": noodle_rate,
        "portfolio_return_pct": round(eq_disc - 100.0, 2),
        "portfolio_final_wan": round(eq_disc, 2),
        "portfolio_max_dd_pct": round(max_dd_disc, 2),
        "unconstrained_return_pct": round(eq_raw - 100.0, 2),
        "saved_dd_pct": round(max(0.0, max_dd_raw - max_dd_disc), 2),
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
    for td in bundle.dates:
        picks = evaluate_strategy_on_date(bundle, strategy_id, params, td, limit=per_day_limit)
        for p in picks:
            out = compute_pick_outcome(bundle, p["symbol"], td, safe_float(p["price"]))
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
    )
    return all_rows, metrics


