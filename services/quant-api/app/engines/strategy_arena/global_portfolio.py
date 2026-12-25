"""Ten shared slots, opening and closing decisions on separate clocks."""

from collections import defaultdict
from dataclasses import dataclass
from math import sqrt
from statistics import fmean, stdev
from typing import Any

from app.engines.call_auction.seal_state_machine import is_locked_lower
from app.utils.math_safe import clamp, safe_div, safe_float

from .backtest import entry_mode_for
from .exit_risk import risk_inputs, signal_atr_fraction
from .exit_simulator import COST_ONE_WAY, get_exit_profile, simulate_trade_exit_on_bundle
from .models import AUCTION_STRATEGY_IDS, EMOTION_CAP_MAP, MarketHistoryBundle
from .outcomes import entry_day, portfolio_eligible, resolve_canonical_entry_price, traded, unbuyable
from .scoring import clean_industry, risk_track

Row = dict[str, Any]
ACTIVE_5 = frozenset({"vol_breakout", "first_board", "r08_weak_to_strong",
                      "trend_core_dip_v2", "consumer_dividend_rotation"})
SHADOW_CORE8 = ACTIVE_5 | {"sector_resonance_trend", "inst_vcp_breakout", "mainline_leader_dip"}
SLOTS = 10


def atr_scale(atr: float | None) -> float:
    return clamp(.038 / atr, .85, 1.15) if atr and atr > 0 else 1.


def breaker(nav: list[float], active: bool) -> bool:
    """Called before today's first print. Include the previous ten closes only."""
    if not nav:
        return False
    ratio = safe_div(nav[-1], max(nav[-10:]), 1.)
    return ratio < .97 if active else ratio <= .94


@dataclass
class Holding:
    symbol: str
    track: str
    industry: str
    themes: set[str]
    bought: str
    units: float
    mark: float
    fills: list[tuple[str, float, float]]
    strategy_id: str = ""
    contributions: dict[str, float] | None = None

    @property
    def value(self) -> float:
        return self.units * self.mark

    def sell(self, fraction: float, price: float) -> float:
        quantity = self.units * fraction
        self.units -= quantity
        proceeds = quantity * price * (1 - COST_ONE_WAY)
        if self.contributions is not None:
            self.contributions[self.strategy_id] += proceeds
        return proceeds


def _rank(rows: list[Row], baseline: bool) -> list[Row]:
    """Consensus is observable only among candidates already known at this print."""
    by_symbol = defaultdict(set)
    for p in rows:
        by_symbol[p["symbol"]].add(p["strategy_id"])

    def key(p):
        bonus = 0 if baseline else 10 * (len(by_symbol[p["symbol"]]) - 1)
        return -(safe_float(p.get("score")) + bonus), p["symbol"], p["strategy_id"]

    return sorted(rows, key=key)


def _allowed(positions: list[Holding], symbol: str, industry: str, themes: set[str]) -> bool:
    if any(p.symbol == symbol for p in positions):
        return False
    if industry != "未分类" and sum(p.industry == industry for p in positions) >= 2:
        return False
    return all(sum(theme in p.themes for p in positions) < 2 for theme in themes)


def _orders(bundle, picks, allowed):
    orders = defaultdict(list)
    for p in picks:
        sid = p["strategy_id"]
        if sid not in allowed or not portfolio_eligible(p):
            continue
        mode = entry_mode_for(p) or ("AUCTION_OPEN" if sid in AUCTION_STRATEGY_IDS else "CLOSE")
        buy_day = entry_day(bundle, p["trade_date"], mode)
        opening = mode in {"NEXT_OPEN", "AUCTION_OPEN"}
        if buy_day and not unbuyable(bundle, p["symbol"], buy_day, opening, p.get("outcome_status")):
            orders[buy_day, opening].append({**p, "entry_mode": mode})
    return orders


def _enter(bundle, day, opening, rows, positions, cash, cap, weights, baseline, contributions=None):
    nav = cash + sum(p.value for p in positions)
    for row in _rank(rows, baseline):
        if len(positions) >= SLOTS or cash <= 0 or cap <= 0:
            break
        sym, sid, signal = row["symbol"], row["strategy_id"], row["trade_date"]
        f = row.get("factors") or {}
        industry = clean_industry(f.get("risk_industry", row.get("industry")))
        themes = set(f.get("risk_themes") or ())
        if not baseline and not _allowed(positions, sym, industry, themes):
            continue
        mode = row["entry_mode"]
        price = resolve_canonical_entry_price(bundle, sym, signal, 0, strategy_id=sid, entry_mode=mode)
        if price <= 0:
            continue
        track = risk_track(sid)
        risk = risk_inputs(f)
        if "atr_14_pct" not in risk and not baseline:
            idx = bundle.date_to_idx[signal] - int(mode == "AUCTION_OPEN")
            risk["atr_14_pct"] = signal_atr_fraction(bundle, sym, idx) * 100
        scale = 1. if baseline else atr_scale(safe_float(risk.get("atr_14_pct")) / 100)
        budget = nav * cap
        room = budget - sum(p.value for p in positions)
        if not baseline:
            room = min(room, budget * weights[track] - sum(p.value for p in positions if p.track == track))
        cost = min(cash, room, budget / SLOTS * scale)
        if cost <= nav * 1e-6:
            continue
        # Generate dated fills only after admission. Never inspect a final return or
        # require a completed exit. Even a still-open split can have a first sale.
        fills = []
        simulate_trade_exit_on_bundle(
            bundle, sym, signal, price, get_exit_profile(sid, row.get("version_tag")),
            entry_mode=mode, fills=fills, **risk,
        )
        cash -= cost
        if contributions is not None:
            contributions[sid] = contributions.get(sid, 0.) - cost
        units = cost / (price * (1 + COST_ONE_WAY))
        positions.append(Holding(sym, track, industry, themes, day, units, price, fills, sid, contributions))
    return cash


def _close(bundle, positions, cash, cap, weights, day, baseline):
    liquid = []
    for p in positions:
        bar = bundle.bars_by_sym.get(p.symbol, {}).get(day, {})
        close = safe_float(bar.get("close"))
        if close <= 0 or not traded(bar):
            continue
        p.mark = close
        if p.bought == day:
            continue
        for when, fraction, price in p.fills:
            if when == day:
                cash += p.sell(fraction, price)
        if p.units and not is_locked_lower(p.symbol, bar, at_close=True):
            liquid.append(p)
    positions[:] = [p for p in positions if p.units > 0]
    # Only tradable T+1 lots can release risk. Carry locked excess; it blocks new buys.
    for track in (list(weights) if not baseline else []) + [None]:
        exposure = sum(p.value for p in positions if track is None or p.track == track)
        tradable = [p for p in liquid if track is None or p.track == track]
        target = cap * (weights[track] if track else 1.)
        excess = exposure - (cash + sum(p.value for p in positions)) * target
        if excess > 0:
            fraction = min(1., safe_div(excess, sum(p.value for p in tradable) * (1 - COST_ONE_WAY * target)))
            cash += sum(p.sell(fraction, p.mark) for p in tradable)
    positions[:] = [p for p in positions if p.units > 0]
    return cash


def simulate_global_portfolio(
    bundle: MarketHistoryBundle, dates: list[str], picks: list[Row], regimes: dict[str, Row],
    *, shadow: bool = False, baseline: bool = False, contributions: dict[str, float] | None = None,
) -> Row:
    """Daily closing NAV starts at one. The opening auction uses yesterday's budget."""
    if contributions is not None:
        contributions.clear()
    orders = _orders(bundle, picks, SHADOW_CORE8 if shadow else ACTIVE_5)
    positions: list[Holding] = []
    nav, curve, returns = [1.], [], []
    cash = peak = 1.
    drawdown = 0.
    active = False
    for day in dates:
        active = not baseline and breaker(nav, active)
        idx = bundle.date_to_idx[day]
        for opening in (True, False):
            asof = (bundle.dates[idx - 1] if idx else "") if opening else day
            state = regimes.get(asof, {})
            weights = state.get("track_weights", {})
            cap = state.get("gross_cap", 0.) * (.5 if active else 1.)
            if baseline:
                stage = bundle.emotion_by_date.get(asof, {}).get("emotion_stage")
                cap = EMOTION_CAP_MAP.get(stage, 0) / 100
            if opening:
                for p in positions:
                    bar = bundle.bars_by_sym.get(p.symbol, {}).get(day, {})
                    mark = safe_float(bar.get("open"))
                    if traded(bar) and mark > 0:
                        p.mark = mark
            else:
                cash = _close(bundle, positions, cash, cap, weights, day, baseline)
            cash = _enter(bundle, day, opening, orders[day, opening], positions, cash, cap, weights,
                          baseline, contributions)
        gross = sum(p.value for p in positions)
        equity = gross + cash
        returns.append(safe_div(equity, nav[-1], 1.) - 1)
        nav.append(equity)
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1.)
        curve.append(dict(trade_date=day, nav=round(equity, 9), exposure=safe_div(gross, equity),
                          gross_cap=cap, breaker_active=active, holdings=[p.symbol for p in positions]))
    if contributions is not None:
        # Attribute remaining marks to the admitted order, just like fees and cash flows.
        for p in positions:
            contributions[p.strategy_id] += p.value
    sharpe = safe_div(fmean(returns) * sqrt(250), stdev(returns)) if len(returns) > 1 else 0.
    return dict(name="p0" if baseline else "shadow_core8" if shadow else "active_5",
                total_return_pct=round((nav[-1] - 1) * 100, 3), max_drawdown_pct=round(drawdown * 100, 3),
                sharpe=round(sharpe, 3), breaker_active=active, breaker_days=sum(p["breaker_active"] for p in curve),
                avg_exposure_pct=round(100 * fmean(p["exposure"] for p in curve), 3) if curve else 0.,
                equity_curve=curve)
