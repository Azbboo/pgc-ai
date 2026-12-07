"""Continuous-dividend Black-Scholes-Merton pricing, IV solver, and multi-leg payoff simulator.

Self-contained numerical engine using Python stdlib ``math.erf`` and ``app.utils.math_safe``
(no ``scipy`` dependency). Every output field is guaranteed finite with strict singularity
protection for ``T <= 0``, ``sigma <= 0``, ``spot <= 0``, ``strike <= 0``, and deep wings.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.utils.math_safe import clamp, safe_div, safe_float

OptionType = Literal["call", "put"]
SideType = Literal["BUY", "SELL"]

CALENDAR_DAYS_PER_YEAR: float = 365.0
IV_MIN: float = 1e-4
IV_MAX: float = 5.0

_SQRT_2: float = math.sqrt(2.0)
_INV_SQRT_2PI: float = 1.0 / math.sqrt(2.0 * math.pi)
_MIN_VOL_SQRT_T: float = 1e-9
_VEGA_GUARD: float = 1e-8
_CONTRACT_MULTIPLIER: float = 100.0
_LEFT_BREAKPOINT_EPS: float = 1e-9


@dataclass(frozen=True)
class BsmResult:
    """BSM fair value and 1st/2nd-order Greeks for a single option contract."""

    price: float
    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float
    vanna: float
    charm: float


@dataclass(frozen=True)
class StrategyLegInput:
    """Single option leg input for multi-leg strategy simulation."""

    option_type: OptionType
    side: SideType
    strike: float
    contracts: int = 1
    entry_price: float = 0.0
    iv: float = 0.30
    dte: float = 30.0
    q: float = 0.0
    option_symbol: str = ""


@dataclass(frozen=True)
class PortfolioGreeks:
    """Position-weighted aggregate Greeks across all strategy legs (* contracts * 100)."""

    net_delta: float
    net_gamma: float
    net_theta: float
    net_vega: float
    net_rho: float


@dataclass(frozen=True)
class PayoffPoint:
    """Single spot-price point on expiration and T+N payoff curves."""

    spot: float
    expiration_pnl: float
    tn_pnl: float


@dataclass(frozen=True)
class PayoffSimulationResult:
    """Multi-leg payoff curves, breakevens, extrema, and aggregate Greeks."""

    points: list[PayoffPoint] = field(default_factory=list)
    spot_grid: list[float] = field(default_factory=list)
    expiration_pnl: list[float] = field(default_factory=list)
    tn_pnl: list[float] = field(default_factory=list)
    breakevens: list[float] = field(default_factory=list)
    max_profit: float | None = 0.0
    max_loss: float | None = 0.0
    grid_max_profit: float = 0.0
    grid_max_loss: float = 0.0
    net_greeks: PortfolioGreeks = field(default_factory=lambda: PortfolioGreeks(0.0, 0.0, 0.0, 0.0, 0.0))
    net_entry_cost: float = 0.0


@dataclass(frozen=True)
class _NormalizedLeg:
    option_type: OptionType
    sign: float
    strike: float
    contracts: int
    entry_price: float
    iv: float
    dte: float
    q: float


def _norm_pdf(x: float) -> float:
    return 0.0 if abs(x) > 38.0 else _INV_SQRT_2PI * math.exp(-0.5 * x * x)


def _norm_cdf(x: float) -> float:
    if x <= -38.0:
        return 0.0
    if x >= 38.0:
        return 1.0
    return 0.5 * (1.0 + math.erf(x / _SQRT_2))


def _normalize_option_type(option_type: str) -> OptionType:
    cleaned = str(option_type).strip().lower()
    if cleaned in {"c", "call"}:
        return "call"
    if cleaned in {"p", "put"}:
        return "put"
    raise ValueError(f"Unsupported option_type: {option_type!r}")


def _normalize_side_sign(side: str) -> float:
    cleaned = str(side).strip().upper()
    if cleaned in {"BUY", "LONG", "B"}:
        return 1.0
    if cleaned in {"SELL", "SHORT", "S"}:
        return -1.0
    raise ValueError(f"Unsupported side: {side!r}")


def _bsm_price_and_raw_vega(
    s: float, k: float, t: float, rate: float, div: float, vol: float, opt: OptionType
) -> tuple[float, float]:
    df_q = math.exp(clamp(-div * t, -700.0, 700.0))
    df_r = math.exp(clamp(-rate * t, -700.0, 700.0))
    sqrt_t = math.sqrt(t)
    vol_sqrt_t = vol * sqrt_t
    if vol_sqrt_t < _MIN_VOL_SQRT_T:
        fwd_s, disc_k = s * df_q, k * df_r
        px = max(fwd_s - disc_k, 0.0) if opt == "call" else max(disc_k - fwd_s, 0.0)
        return px, 0.0

    d1 = (math.log(s) - math.log(k) + (rate - div + 0.5 * vol * vol) * t) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    vega_raw = s * df_q * _norm_pdf(d1) * sqrt_t
    if opt == "call":
        price = max(0.0, s * df_q * _norm_cdf(d1) - k * df_r * _norm_cdf(d2))
    else:
        price = max(0.0, k * df_r * _norm_cdf(-d2) - s * df_q * _norm_cdf(-d1))
    return safe_float(price, 0.0), safe_float(vega_raw, 0.0)


def bsm_price_and_greeks(
    spot: float,
    strike: float,
    t_years: float,
    r: float = 0.045,
    q: float = 0.0,
    sigma: float = 0.30,
    option_type: str = "call",
) -> BsmResult:
    """Compute continuous-dividend BSM option price and 1st/2nd-order Greeks."""
    opt = _normalize_option_type(option_type)
    s, k = safe_float(spot, 0.0), safe_float(strike, 0.0)
    t, rate, div, vol = safe_float(t_years, 0.0), safe_float(r, 0.0), safe_float(q, 0.0), safe_float(sigma, 0.0)
    if s <= 0.0 or k <= 0.0:
        return BsmResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    if t <= 0.0:
        if opt == "call":
            intrinsic, delta = max(s - k, 0.0), (1.0 if s > k else (0.5 if abs(s - k) <= 1e-12 else 0.0))
        else:
            intrinsic, delta = max(k - s, 0.0), (-1.0 if s < k else (-0.5 if abs(s - k) <= 1e-12 else 0.0))
        return BsmResult(safe_float(intrinsic), delta, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    df_q, df_r = math.exp(clamp(-div * t, -700.0, 700.0)), math.exp(clamp(-rate * t, -700.0, 700.0))
    sqrt_t = math.sqrt(t)
    vol_sqrt_t = vol * sqrt_t

    if vol <= 0.0 or vol_sqrt_t < _MIN_VOL_SQRT_T:
        fwd_s, disc_k = s * df_q, k * df_r
        if opt == "call":
            price = max(fwd_s - disc_k, 0.0)
            delta = df_q if fwd_s > disc_k else (0.5 * df_q if abs(fwd_s - disc_k) <= 1e-12 else 0.0)
            rho = (k * t * df_r / 100.0) if fwd_s > disc_k else 0.0
        else:
            price = max(disc_k - fwd_s, 0.0)
            delta = -df_q if fwd_s < disc_k else (-0.5 * df_q if abs(fwd_s - disc_k) <= 1e-12 else 0.0)
            rho = (-k * t * df_r / 100.0) if fwd_s < disc_k else 0.0
        return BsmResult(safe_float(price), safe_float(delta), 0.0, 0.0, 0.0, safe_float(rho), 0.0, 0.0)

    d1 = (math.log(s) - math.log(k) + (rate - div + 0.5 * vol * vol) * t) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    pdf_d1 = _norm_pdf(d1)

    gamma = safe_div(df_q * pdf_d1, s * vol_sqrt_t, 0.0)
    vega = safe_float(s * df_q * pdf_d1 * sqrt_t / 100.0, 0.0)
    vanna = safe_div(-df_q * pdf_d1 * d2, vol, 0.0) / 100.0
    theta_common = safe_div(-s * df_q * pdf_d1 * vol, 2.0 * sqrt_t, 0.0)
    charm_common = safe_div(-df_q * pdf_d1 * (2.0 * (rate - div) * t - d2 * vol_sqrt_t), 2.0 * t * vol_sqrt_t, 0.0)

    if opt == "call":
        cdf_d1, cdf_d2 = _norm_cdf(d1), _norm_cdf(d2)
        price = max(0.0, s * df_q * cdf_d1 - k * df_r * cdf_d2)
        delta = df_q * cdf_d1
        theta = (theta_common - rate * k * df_r * cdf_d2 + div * s * df_q * cdf_d1) / CALENDAR_DAYS_PER_YEAR
        rho = (k * t * df_r * cdf_d2) / 100.0
        charm = (div * df_q * cdf_d1 + charm_common) / CALENDAR_DAYS_PER_YEAR
    else:
        cdf_neg_d1, cdf_neg_d2 = _norm_cdf(-d1), _norm_cdf(-d2)
        price = max(0.0, k * df_r * cdf_neg_d2 - s * df_q * cdf_neg_d1)
        delta = -df_q * cdf_neg_d1
        theta = (theta_common + rate * k * df_r * cdf_neg_d2 - div * s * df_q * cdf_neg_d1) / CALENDAR_DAYS_PER_YEAR
        rho = (-k * t * df_r * cdf_neg_d2) / 100.0
        charm = (-div * df_q * cdf_neg_d1 + charm_common) / CALENDAR_DAYS_PER_YEAR

    return BsmResult(
        safe_float(price), safe_float(delta), safe_float(gamma), safe_float(theta),
        safe_float(vega), safe_float(rho), safe_float(vanna), safe_float(charm),
    )


def _brent_root(fn: Any, a: float, b: float, fa: float, fb: float, tol: float, max_iter: int) -> float:
    c, fc = a, fa
    d = e = b - a
    eps = 2.220446049250313e-16

    for _ in range(max_iter):
        if (fb > 0.0 and fc > 0.0) or (fb < 0.0 and fc < 0.0):
            c, fc, d = a, fa, b - a
            e = d
        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb

        tol1 = 2.0 * eps * abs(b) + 0.5 * tol
        xm = 0.5 * (c - b)
        if abs(xm) <= tol1 or abs(fb) <= tol:
            return b

        if abs(e) >= tol1 and abs(fa) > abs(fb):
            s_ratio = fb / fa
            if a == c:
                p, q_val = 2.0 * xm * s_ratio, 1.0 - s_ratio
            else:
                q_ratio, r_ratio = fa / fc, fb / fc
                p = s_ratio * (2.0 * xm * q_ratio * (q_ratio - r_ratio) - (b - a) * (r_ratio - 1.0))
                q_val = (q_ratio - 1.0) * (r_ratio - 1.0) * (s_ratio - 1.0)
            if p > 0.0:
                q_val = -q_val
            p = abs(p)
            if 2.0 * p < min(3.0 * xm * q_val - abs(tol1 * q_val), abs(e * q_val)):
                e, d = d, safe_div(p, q_val, xm)
            else:
                d = e = xm
        else:
            d = e = xm

        a, fa = b, fb
        b += d if abs(d) > tol1 else (tol1 if xm >= 0.0 else -tol1)
        fb = fn(b)
    return b


def solve_implied_volatility(
    market_price: float,
    spot: float,
    strike: float,
    t_years: float,
    r: float = 0.045,
    q: float = 0.0,
    option_type: str = "call",
    *,
    initial_guess: float | None = None,
    tol: float = 1e-6,
    max_iter: int = 60,
    sigma_low: float = IV_MIN,
    sigma_high: float = IV_MAX,
) -> float | None:
    """Solve BSM implied volatility via safeguarded Newton-Raphson with Brent fallback."""
    opt = _normalize_option_type(option_type)
    mkt, s, k, t = safe_float(market_price, -1.0), safe_float(spot, -1.0), safe_float(strike, -1.0), safe_float(t_years, -1.0)
    rate, div = safe_float(r, 0.0), safe_float(q, 0.0)
    if mkt <= 0.0 or s <= 0.0 or k <= 0.0 or t <= 0.0:
        return None

    df_q, df_r = math.exp(clamp(-div * t, -700.0, 700.0)), math.exp(clamp(-rate * t, -700.0, 700.0))
    intrinsic = max(s * df_q - k * df_r, 0.0) if opt == "call" else max(k * df_r - s * df_q, 0.0)
    upper = s * df_q if opt == "call" else k * df_r
    if mkt <= intrinsic + 1e-12 or mkt >= upper - 1e-12:
        return None

    lo = max(IV_MIN, safe_float(sigma_low, IV_MIN))
    hi = max(lo + 1e-4, safe_float(sigma_high, IV_MAX))
    tol_eff = max(1e-12, safe_float(tol, 1e-6))
    tol_eff = min(tol_eff, max(1e-12, mkt * 1e-4))

    f_lo = _bsm_price_and_raw_vega(s, k, t, rate, div, lo, opt)[0] - mkt
    if f_lo >= 0.0:
        return lo
    f_hi = _bsm_price_and_raw_vega(s, k, t, rate, div, hi, opt)[0] - mkt
    if f_hi <= 0.0:
        return hi

    if initial_guess is not None:
        sigma = clamp(safe_float(initial_guess, 0.30), lo, hi)
    else:
        bs_approx = math.sqrt(2.0 * math.pi / t) * (mkt / s)
        sigma = clamp(bs_approx if bs_approx > 0.0 else 0.30, max(lo, 0.05), min(hi, 2.0))

    for _ in range(min(max(1, max_iter), 20)):
        px, vega_raw = _bsm_price_and_raw_vega(s, k, t, rate, div, sigma, opt)
        diff = px - mkt
        if abs(diff) <= tol_eff:
            return safe_float(clamp(sigma, lo, hi))
        if diff < 0.0 and sigma > lo:
            lo, f_lo = sigma, diff
        elif diff >= 0.0 and sigma < hi:
            hi, f_hi = sigma, diff
        if abs(vega_raw) <= _VEGA_GUARD:
            break
        cand = sigma - diff / vega_raw
        if not (lo < cand < hi):
            break
        if abs(cand - sigma) <= tol_eff * 0.1 and abs(diff) <= tol_eff * 10.0:
            return safe_float(clamp(cand, lo, hi))
        sigma = cand

    root = _brent_root(
        lambda sig: _bsm_price_and_raw_vega(s, k, t, rate, div, sig, opt)[0] - mkt,
        lo, hi, f_lo, f_hi, tol_eff, max(10, max_iter),
    )
    return safe_float(clamp(root, lo, hi))


def _get_leg_field(leg: Any, *names: str, default: Any = None) -> Any:
    if isinstance(leg, Mapping):
        for name in names:
            if name in leg and leg[name] is not None:
                return leg[name]
        return default
    for name in names:
        val = getattr(leg, name, None)
        if val is not None:
            return val
    return default


def _normalize_leg(leg: Any) -> _NormalizedLeg | None:
    if isinstance(leg, StrategyLegInput):
        opt, sign = _normalize_option_type(leg.option_type), _normalize_side_sign(leg.side)
        strike, contracts = safe_float(leg.strike, 0.0), max(0, int(safe_float(leg.contracts, 0.0)))
        entry, iv = max(0.0, safe_float(leg.entry_price, 0.0)), max(0.0, safe_float(leg.iv, 0.30))
        dte, q_val = max(0.0, safe_float(leg.dte, 0.0)), safe_float(leg.q, 0.0)
    else:
        opt = _normalize_option_type(str(_get_leg_field(leg, "option_type", "contract_type", "type", default="call")))
        sign = _normalize_side_sign(str(_get_leg_field(leg, "side", "position_side", default="BUY")))
        strike = safe_float(_get_leg_field(leg, "strike", "strike_price", default=0.0), 0.0)
        contracts = max(0, int(safe_float(_get_leg_field(leg, "contracts", "qty", default=0), 0.0)))
        entry = max(0.0, safe_float(_get_leg_field(leg, "entry_price", "ref_price", default=0.0), 0.0))
        iv = max(0.0, safe_float(_get_leg_field(leg, "iv", "implied_volatility", default=0.30), 0.30))
        dte = max(0.0, safe_float(_get_leg_field(leg, "dte", default=30.0), 30.0))
        q_val = safe_float(_get_leg_field(leg, "q", "dividend_yield", default=0.0), 0.0)
    return _NormalizedLeg(opt, sign, strike, contracts, entry, iv, dte, q_val) if strike > 0.0 and contracts > 0 else None


def _eval_exp_pnl(spot: float, legs: Sequence[_NormalizedLeg], min_dte: float, iv_shift: float, rate: float) -> float:
    total = 0.0
    for leg in legs:
        scale = leg.sign * leg.contracts * _CONTRACT_MULTIPLIER
        t_exp = max(0.0, leg.dte - min_dte) / CALENDAR_DAYS_PER_YEAR
        px = bsm_price_and_greeks(spot, leg.strike, t_exp, rate, leg.q, max(0.0, leg.iv + iv_shift), leg.option_type).price
        total += (px - leg.entry_price) * scale
    return safe_float(total, 0.0)


def simulate_strategy_payoff(
    legs: Sequence[StrategyLegInput | Mapping[str, Any] | Any],
    spot_grid: Sequence[float],
    iv_shift: float = 0.0,
    dte_offset: float = 0.0,
    r: float = 0.045,
    *,
    spot_current: float | None = None,
) -> PayoffSimulationResult:
    """Simulate expiration & T+N payoff curves, breakevens, extrema, and aggregate Greeks."""
    spots = sorted({s for raw in spot_grid if (s := safe_float(raw, -1.0)) > 0.0})
    if not spots:
        return PayoffSimulationResult()

    norm_legs = [nl for leg in legs if (nl := _normalize_leg(leg)) is not None]
    if not norm_legs:
        pts = [PayoffPoint(spot=s, expiration_pnl=0.0, tn_pnl=0.0) for s in spots]
        zeros = [0.0] * len(spots)
        return PayoffSimulationResult(points=pts, spot_grid=spots, expiration_pnl=zeros, tn_pnl=list(zeros))

    min_dte = min(leg.dte for leg in norm_legs)
    shift, elapsed, rate = safe_float(iv_shift, 0.0), max(0.0, safe_float(dte_offset, 0.0)), safe_float(r, 0.045)

    points: list[PayoffPoint] = []
    exp_list: list[float] = []
    tn_list: list[float] = []
    for s in spots:
        exp_pnl = tn_pnl = 0.0
        for leg in norm_legs:
            scale = leg.sign * leg.contracts * _CONTRACT_MULTIPLIER
            sigma_eff = max(0.0, leg.iv + shift)
            t_exp = max(0.0, leg.dte - min_dte) / CALENDAR_DAYS_PER_YEAR
            t_tn = max(0.0, leg.dte - elapsed) / CALENDAR_DAYS_PER_YEAR
            exp_px = bsm_price_and_greeks(s, leg.strike, t_exp, rate, leg.q, sigma_eff, leg.option_type).price
            tn_px = bsm_price_and_greeks(s, leg.strike, t_tn, rate, leg.q, sigma_eff, leg.option_type).price
            exp_pnl += (exp_px - leg.entry_price) * scale
            tn_pnl += (tn_px - leg.entry_price) * scale
        exp_f, tn_f = safe_float(exp_pnl), safe_float(tn_pnl)
        exp_list.append(exp_f)
        tn_list.append(tn_f)
        points.append(PayoffPoint(spot=s, expiration_pnl=exp_f, tn_pnl=tn_f))

    breakevens: list[float] = []
    for idx in range(len(spots)):
        s0, y0 = spots[idx], exp_list[idx]
        if abs(y0) <= 1e-9:
            if not breakevens or abs(s0 - breakevens[-1]) > 1e-4:
                breakevens.append(round(s0, 4))
            continue
        if idx + 1 < len(spots) and y0 * exp_list[idx + 1] < 0.0:
            s1, y1 = spots[idx + 1], exp_list[idx + 1]
            s_be = s0 - safe_div(y0 * (s1 - s0), y1 - y0, 0.0)
            if not breakevens or abs(s_be - breakevens[-1]) > 1e-4:
                breakevens.append(round(safe_float(s_be, s0), 4))

    unique_strikes = sorted({leg.strike for leg in norm_legs})
    bp_pnls = [_eval_exp_pnl(bp, norm_legs, min_dte, shift, rate) for bp in [_LEFT_BREAKPOINT_EPS, *unique_strikes, unique_strikes[-1] * 2.0 + 100.0]]
    net_call_qty = sum(int(leg.sign) * leg.contracts for leg in norm_legs if leg.option_type == "call")
    max_profit: float | None = None if net_call_qty > 0 else safe_float(max(bp_pnls), 0.0)
    max_loss: float | None = None if net_call_qty < 0 else safe_float(min(bp_pnls), 0.0)

    eval_spot = safe_float(spot_current, -1.0)
    if eval_spot <= 0.0:
        eval_spot = spots[len(spots) // 2]

    net_d = net_g = net_t = net_v = net_r = net_entry_cost = 0.0
    for leg in norm_legs:
        scale = leg.sign * leg.contracts * _CONTRACT_MULTIPLIER
        t_tn = max(0.0, leg.dte - elapsed) / CALENDAR_DAYS_PER_YEAR
        res = bsm_price_and_greeks(eval_spot, leg.strike, t_tn, rate, leg.q, max(0.0, leg.iv + shift), leg.option_type)
        net_d += res.delta * scale
        net_g += res.gamma * scale
        net_t += res.theta * scale
        net_v += res.vega * scale
        net_r += res.rho * scale
        net_entry_cost += leg.entry_price * scale

    return PayoffSimulationResult(
        points=points, spot_grid=spots, expiration_pnl=exp_list, tn_pnl=tn_list,
        breakevens=breakevens, max_profit=max_profit, max_loss=max_loss,
        grid_max_profit=safe_float(max(exp_list), 0.0), grid_max_loss=safe_float(min(exp_list), 0.0),
        net_greeks=PortfolioGreeks(safe_float(net_d), safe_float(net_g), safe_float(net_t), safe_float(net_v), safe_float(net_r)),
        net_entry_cost=safe_float(net_entry_cost),
    )
