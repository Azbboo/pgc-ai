"""Opening entries reserve cash before prior positions can settle at the close."""

from typing import Any

from app.utils.math_safe import safe_div, safe_float, safe_mean

from .benchmark import benchmark_days
from .models import EMOTION_CAP_MAP, EMOTION_LABEL_MAP, MarketHistoryBundle, derive_emotion_stage_from_pulse

Row = dict[str, Any]


def simulate_openings(bundle: MarketHistoryBundle, timeline: list[str], groups: dict[str, list[Row]],
                      limit: int, cost_pct: float) -> tuple[float, float, float, float, list[Row]]:
    cash = [100.0, 100.0]
    equity = cash.copy()
    peak = cash.copy()
    drawdown = [0.0, 0.0]
    held: list[list[Row]] = [[], []]
    curve = []
    for day, sh, cy in benchmark_days(bundle, timeline):
        i = bundle.date_to_idx[day]
        prev = bundle.dates[i - 1] if i else ""
        emotion = bundle.emotion_by_date.get(prev, {})
        stage, temp = derive_emotion_stage_from_pulse(
            bundle.pulse_by_date.get(prev), bundle.pulse_by_date.get(bundle.dates[i - 2]) if i > 1 else None,
        )
        ranked = sorted(groups.get(day, []), key=lambda p: (p.get("rank_idx") or 99, -safe_float(p.get("score"))))
        if emotion.get("emotion_stage"):
            stage, temp = emotion["emotion_stage"], emotion.get("emotion_score")
        elif not prev and ranked:
            stage, temp = ranked[0].get("emotion_stage", stage), ranked[0].get("emotion_temp")
        cap = EMOTION_CAP_MAP.get(stage, 0)
        chosen = ([p for p in ranked if p.get("grade") in ("S", "A")] or ranked)[:limit]
        realized = []
        for j, fraction in enumerate((cap / 100, 1.0)):
            base = cash[j] + sum(x["alloc"] for x in held[j])
            budget = min(cash[j], base * fraction / 2, max(0, base * fraction - (base - cash[j])))
            if chosen and budget > 0:
                for p in chosen:
                    held[j].append(dict(pick=p, alloc=budget / len(chosen), mark=1.0))
                cash[j] -= budget
            pending = []
            for pos in held[j]:
                pick, alloc = pos["pick"], pos["alloc"]
                if pick.get("exit_trade_date") == day and pick.get("exit_net_ret_pct") is not None:
                    net = pick["exit_net_ret_pct"]
                    cash[j] += alloc * (1 + net / 100)
                    if j == 1:
                        realized.append(net)
                    continue
                bar = bundle.bars_by_sym.get(pick["symbol"], {}).get(day, {})
                px = safe_float(bar.get("close"))
                if px > 0 and pick.get("entry_close", 0) > 0:
                    pos["mark"] = safe_div(px, pick["entry_close"]) / (1 + cost_pct / 200)
                pending.append(pos)
            held[j] = pending
            equity[j] = cash[j] + sum(x["alloc"] * x["mark"] for x in pending)
            peak[j] = max(peak[j], equity[j])
            drawdown[j] = max(drawdown[j], 100 * (1 - equity[j] / peak[j]))
        curve.append(dict(
            trade_date=day, mmdd=day[5:], stage_key=stage, stage_label=EMOTION_LABEL_MAP.get(stage, "待补"),
            temp=temp, pos_cap_pct=cap, picks_count=len(ranked), day_signal_pct=round(safe_mean(realized), 2),
            disc_return_pct=round(equity[0] - 100, 2), disc_equity_wan=round(equity[0], 2),
            raw_return_pct=round(equity[1] - 100, 2), sh_return_pct=sh, cy_return_pct=cy,
        ))
    return equity[0], drawdown[0], equity[1], drawdown[1], curve
