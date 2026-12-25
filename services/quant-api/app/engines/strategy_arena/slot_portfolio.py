"""Settle each phase of multi-day portfolios on its own execution clock."""
from typing import Any

from app.utils.math_safe import safe_div, safe_float, safe_mean

from .as_of import industries_on
from .benchmark import benchmark_days
from .models import EMOTION_CAP_MAP, EMOTION_LABEL_MAP, MarketHistoryBundle, derive_emotion_stage_from_pulse
from .outcomes import portfolio_eligible, traded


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

    def _mtm_equity(cash: float, positions: dict[str, dict[str, Any]], td: str, mark: str = "close") -> float:
        pv = 0.0
        for sym, pos in positions.items():
            b = bundle.bars_by_sym.get(sym, {}).get(td)
            if traded(b) and safe_float(b.get(mark), 0.0) > 0:
                pos["last_px"] = safe_float(b[mark], pos["last_px"])
            pv += pos["alloc"] * max(0.2, min(3.0, safe_div(pos["last_px"], pos["entry_px"], 1.0)))
        return cash + pv

    for td, sh_ret, cy_ret in benchmark_days(bundle, timeline):
        day_picks = sorted(
            (p for p in by_date.get(td, []) if portfolio_eligible(p)
             and (td not in bundle.bars_by_sym.get(p["symbol"], {}) or traded(bundle.bars_by_sym[p["symbol"]][td]))),
            key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score")), x["symbol"]),
        )
        idx = bundle.date_to_idx[td]
        for opening in (True, False):
            if not opening:
                # 1. Settle positions exiting on or before td
                for sym in [s for s, p in pos_disc.items() if p["exit_td"] is not None and p["exit_td"] <= td]:
                    p = pos_disc.pop(sym)
                    cash_disc += p["alloc"] * max(0.2, min(2.5, 1.0 + p["net_ret_pct"] / 100.0))
                for sym in [s for s, p in pos_raw.items() if p["exit_td"] is not None and p["exit_td"] <= td]:
                    p = pos_raw.pop(sym)
                    cash_raw += p["alloc"] * max(0.2, min(2.5, 1.0 + p["net_ret_pct"] / 100.0))

            batch = [p for p in day_picks if (p.get("entry_mode") in ("AUCTION_OPEN", "NEXT_OPEN")) == opening]
            if not batch and (opening or any(p.get("entry_mode") in ("AUCTION_OPEN", "NEXT_OPEN") for p in day_picks)):
                continue
            mark = "open" if opening else "close"
            i = idx - int(opening)
            asof = bundle.dates[i] if i >= 0 else ""
            pulse = bundle.emotion_by_date.get(asof) or bundle.pulse_by_date.get(asof)
            previous = bundle.pulse_by_date.get(bundle.dates[i - 1]) if i > 0 else None
            stage_key, temp = derive_emotion_stage_from_pulse(pulse, previous)
            pos_cap = EMOTION_CAP_MAP.get(stage_key, 0)

            if batch:
                sa_picks = [x for x in batch if x.get("grade") in ("S", "A")]
                pool = sa_picks if sa_picks else batch
                # Report the signal return only when it becomes observable.
                for cand in pool[:max_slots]:
                    exit_td = cand.get("exit_trade_date")
                    if exit_td is not None and cand.get("exit_net_ret_pct") is not None:
                        signal_returns.setdefault(exit_td, []).append(safe_float(cand["exit_net_ret_pct"]))

                # Disciplined entries: respect emotion cap & max_per_industry
                cur_disc_eq = _mtm_equity(cash_disc, pos_disc, td, mark)
                target_invested = cur_disc_eq * (pos_cap / 100.0)
                cur_invested = cur_disc_eq - cash_disc
                avail_budget = max(0.0, min(cash_disc, target_invested - cur_invested))
                slot_size = cur_disc_eq / max(1, max_slots)

                industries = industries_on(bundle, asof)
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
                cur_raw_eq = _mtm_equity(cash_raw, pos_raw, td, mark)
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
