"""One cash ledger per book. Opening allocations precede any closing settlements."""
from typing import Any

from app.utils.math_safe import safe_div, safe_float, safe_mean

from .as_of import industries_on
from .benchmark import benchmark_days
from .models import EMOTION_CAP_MAP, EMOTION_LABEL_MAP, MarketHistoryBundle, derive_emotion_stage_from_pulse
from .outcomes import portfolio_eligible, traded

Row = dict[str, Any]
_OPEN = {"AUCTION_OPEN", "NEXT_OPEN"}


def _reading(bundle: MarketHistoryBundle, i: int, batch: list[Row]) -> tuple[str, int | None]:
    if i < 0:
        first = batch[0] if batch else {}
        return first.get("emotion_stage") or "unknown", first.get("emotion_temp")
    day = bundle.dates[i]
    record = bundle.emotion_by_date.get(day) or {}
    pulse = bundle.pulse_by_date.get(day) or {}
    previous = bundle.pulse_by_date.get(bundle.dates[i - 1]) if i else None
    reading = {**pulse, **record}
    if reading.get("sentiment_temp") is None:
        reading["sentiment_temp"] = reading.get("emotion_score")
    return derive_emotion_stage_from_pulse(reading, previous)


def simulate_multiday_slot_portfolio(
    bundle: MarketHistoryBundle,
    timeline: list[str],
    by_date: dict[str, list[Row]],
    *,
    max_slots: int = 3,
    max_per_industry: int = 1,
    cost_pct: float = .30,
) -> Row:
    """Process each order on its own clock, without looking ahead to later order types."""
    cash = [100., 100.]
    equity = cash.copy()
    peak = cash.copy()
    drawdown = [0., 0.]
    held: list[list[Row]] = [[], []]
    curve = []
    signal_returns: dict[str, list[float]] = {}

    def mark(book: int, day: str, field: str) -> float:
        value = cash[book]
        for pos in held[book]:
            bar = bundle.bars_by_sym.get(pos["symbol"], {}).get(day)
            if traded(bar) and safe_float(bar.get(field)) > 0:
                pos["last"] = safe_float(bar[field])
            value += pos["alloc"] * max(.2, min(3., safe_div(pos["last"], pos["basis"], 1.)))
        return value

    def settle(book: int, day: str) -> None:
        pending = []
        for pos in held[book]:
            if pos["exit"] and pos["exit"] <= day:
                cash[book] += pos["alloc"] * (1 + pos["net"] / 100)
            else:
                pending.append(pos)
        held[book] = pending

    for td, sh_ret, cy_ret in benchmark_days(bundle, timeline):
        picks = sorted(
            (p for p in by_date.get(td, []) if portfolio_eligible(p) and not p.get("_metric_only")
             and (td not in bundle.bars_by_sym.get(p["symbol"], {}) or traded(bundle.bars_by_sym[p["symbol"]][td]))),
            key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score")), x["symbol"]),
        )
        for opening in (True, False):
            if not opening:
                settle(0, td)
                settle(1, td)
            batch = [p for p in picks if (p.get("entry_mode") in _OPEN) == opening]
            if not batch and (opening or picks):
                continue
            i = bundle.date_to_idx[td] - int(opening)
            stage, temp = _reading(bundle, i, batch)
            cap = EMOTION_CAP_MAP.get(stage, 0)
            if not batch:
                continue
            pool = [p for p in batch if p.get("grade") in ("S", "A")] or batch
            for p in pool[:max_slots]:
                if p.get("exit_trade_date") and p.get("exit_net_ret_pct") is not None:
                    signal_returns.setdefault(p["exit_trade_date"], []).append(safe_float(p["exit_net_ret_pct"]))

            industries = industries_on(bundle, bundle.dates[i] if i >= 0 else "")
            for book, fraction in enumerate((cap / 100, 1.)):
                positions = held[book]
                nav = mark(book, td, "open" if opening else "close")
                budget = min(cash[book], nav * fraction - (nav - cash[book]))
                if opening:
                    # T+1 opening orders reserve half a day's cap before today's sales.
                    budget = min(budget, nav * fraction / 2)
                    slot = budget / max(1, min(len(pool), max_slots))
                else:
                    slot = nav / max(1, max_slots)
                for p in (pool[:max_slots] if opening else pool):
                    if budget <= 0 or budget < slot * .35:
                        break
                    sym = p["symbol"].upper()
                    industry = p.get("industry") or industries.get(sym, "其他")
                    if not opening:
                        if len(positions) >= max_slots or any(x["symbol"] == sym for x in positions):
                            continue
                        if not book and sum(x["industry"] == industry for x in positions) >= max_per_industry:
                            continue
                    price = safe_float(p.get("entry_close") or p.get("price"))
                    if price <= 0:
                        continue
                    alloc = min(budget, slot)
                    cash[book] -= alloc
                    budget -= alloc
                    # The opening mark includes the entry leg. A settled net already includes both legs.
                    positions.append(dict(
                        symbol=sym, industry=industry, alloc=alloc, last=price,
                        basis=price * (1 + cost_pct / 200) if opening else price,
                        exit=p.get("exit_trade_date"), net=safe_float(p.get("exit_net_ret_pct")),
                    ))

        for book in (0, 1):
            equity[book] = mark(book, td, "close")
            peak[book] = max(peak[book], equity[book])
            drawdown[book] = max(drawdown[book], safe_div(peak[book] - equity[book], peak[book]) * 100)
        curve.append(dict(
            trade_date=td, mmdd=td[5:], stage_key=stage, stage_label=EMOTION_LABEL_MAP.get(stage, "待补"),
            temp=temp, pos_cap_pct=cap, picks_count=len(picks),
            day_signal_pct=round(safe_mean(signal_returns.pop(td, [])), 2),
            disc_return_pct=round(equity[0] - 100., 2), disc_equity_wan=round(equity[0], 2),
            raw_return_pct=round(equity[1] - 100., 2), sh_return_pct=sh_ret, cy_return_pct=cy_ret,
        ))
    return dict(eq_disc=equity[0], max_dd_disc=drawdown[0], eq_raw=equity[1],
                max_dd_raw=drawdown[1], equity_curve=curve)
