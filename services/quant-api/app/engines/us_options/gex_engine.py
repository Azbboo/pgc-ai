"""Dealer Gamma Exposure (GEX), Gamma Walls, Zero Gamma Flip & Max Pain Engine.

Computes per-strike net dealer GEX (Call +, Put -), linearly interpolated
``zero_gamma_flip``, OI-weighted ``call_wall`` / ``put_wall``, and per-expiration
``max_pain`` with deterministic tie-breaking. Falls back to BSM analytical gamma
when upstream contract gamma is missing/non-positive and IV/expiry are available.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import CALENDAR_DAYS_PER_YEAR, bsm_price_and_greeks
from app.utils.math_safe import safe_div, safe_float

OptionType = Literal["call", "put"]
_CONTRACT_MULTIPLIER: float = 100.0


def _normalize_option_type(raw: Any) -> OptionType | None:
    if raw is None:
        return None
    cleaned = str(raw).strip().lower()
    if cleaned in {"c", "call"}:
        return "call"
    if cleaned in {"p", "put"}:
        return "put"
    return None


class GexContractInput(BaseModel):
    """Typed option contract input for GEX and Max Pain calculation."""

    option_symbol: str = ""
    option_type: OptionType
    strike: float = Field(gt=0.0)
    expiration: str = ""
    open_interest: int = Field(default=0, ge=0)
    gamma: float | None = None
    iv: float | None = None
    dte: float | None = None
    t_years: float | None = None
    contract_multiplier: float = 100.0

    @field_validator("option_type", mode="before")
    @classmethod
    def _validate_option_type(cls, v: Any) -> OptionType:
        norm = _normalize_option_type(v)
        if norm is None:
            raise ValueError(f"Unsupported option_type: {v!r}")
        return norm


class GexStrikePoint(BaseModel):
    """Aggregated dealer GEX and open interest at a single strike."""

    strike: float
    call_oi: int = 0
    put_oi: int = 0
    call_gex: float = 0.0
    put_gex: float = 0.0
    net_gex: float = 0.0
    abs_gex: float = 0.0


class GexStructureResult(BaseModel):
    """Complete GEX profile, gamma walls, zero-gamma flip, and Max Pain summary."""

    spot: float
    expiration_filter: str | None = None
    per_strike: list[GexStrikePoint] = Field(default_factory=list)
    total_net_gex: float = 0.0
    zero_gamma_flip: float | None = None
    call_wall: float | None = None
    put_wall: float | None = None
    max_pain: float | None = None
    max_pain_by_expiration: dict[str, float] = Field(default_factory=dict)
    total_call_oi: int = 0
    total_put_oi: int = 0


def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        val = getattr(obj, name, None)
        if val is not None:
            return val
    return default


def _normalize_expiration(raw_exp: Any, option_symbol: str) -> str:
    if isinstance(raw_exp, (date, datetime)):
        return raw_exp.isoformat()[:10]
    exp_str = str(raw_exp or "").strip()[:10]
    if exp_str:
        return exp_str
    if option_symbol:
        parsed = parse_occ_symbol(option_symbol)
        if parsed:
            return parsed[1]
    return ""


def _resolve_t_years(raw_t: Any, raw_dte: Any, exp_str: str, ref_date: date) -> float:
    t_val = safe_float(raw_t, -1.0)
    if t_val > 0.0:
        return t_val
    if raw_dte is not None:
        dte_val = safe_float(raw_dte, -1.0)
        if dte_val > 0.0:
            return dte_val / CALENDAR_DAYS_PER_YEAR
        return 0.0
    if exp_str:
        try:
            days = max(0, (date.fromisoformat(exp_str) - ref_date).days)
            return days / CALENDAR_DAYS_PER_YEAR
        except ValueError:
            return 0.0
    return 0.0


def compute_max_pain(
    strikes_oi: Mapping[float, tuple[int, int]],
    spot: float = 0.0,
) -> float | None:
    """Compute Max Pain settlement strike minimizing aggregate option-buyer intrinsic payout.

    Tie-breaking order:
    1. Minimum total intrinsic payout (rounded to ``1e-6``),
    2. Strike closest to ``spot``,
    3. Lower strike price.
    """
    if not strikes_oi:
        return None
    clean_oi: dict[float, tuple[int, int]] = {}
    total_oi = 0
    for raw_k, (c_raw, p_raw) in strikes_oi.items():
        k = safe_float(raw_k, -1.0)
        if k <= 0.0:
            continue
        c_oi = max(0, int(safe_float(c_raw, 0.0)))
        p_oi = max(0, int(safe_float(p_raw, 0.0)))
        total_oi += c_oi + p_oi
        clean_oi[k] = (c_oi, p_oi)

    if total_oi == 0 or not clean_oi:
        return None

    spot_f = max(0.0, safe_float(spot, 0.0))
    candidates = sorted(clean_oi.keys())
    best_strike = candidates[0]
    best_key: tuple[float, float, float] | None = None

    for p in candidates:
        pain = sum(
            (c_oi * max(p - k, 0.0) + p_oi * max(k - p, 0.0)) * _CONTRACT_MULTIPLIER
            for k, (c_oi, p_oi) in clean_oi.items()
        )
        score = (round(safe_float(pain, 0.0), 6), abs(p - spot_f), p)
        if best_key is None or score < best_key:
            best_key = score
            best_strike = p

    return best_strike


def _compute_zero_gamma_flip(per_strike: Sequence[GexStrikePoint], spot_f: float) -> float | None:
    active = [pt for pt in per_strike if pt.abs_gex > 1e-12]
    if len(active) < 2:
        return None

    candidates: list[float] = []
    idx, n = 0, len(active)
    while idx < n:
        pt = active[idx]
        if abs(pt.net_gex) <= 1e-12:
            end = idx
            while end + 1 < n and abs(active[end + 1].net_gex) <= 1e-12:
                end += 1
            if idx > 0 and end + 1 < n and (active[idx - 1].net_gex < 0.0) != (active[end + 1].net_gex < 0.0):
                candidates.append(0.5 * (active[idx].strike + active[end].strike))
            idx = end + 1
            continue
        if idx + 1 < n:
            p1 = active[idx + 1]
            if abs(p1.net_gex) > 1e-12 and (pt.net_gex < 0.0) != (p1.net_gex < 0.0):
                frac = safe_div(-pt.net_gex, p1.net_gex - pt.net_gex, 0.5)
                flip = pt.strike + frac * (p1.strike - pt.strike)
                candidates.append(safe_float(flip, pt.strike))
        idx += 1

    if not candidates:
        return None
    closest = min(candidates, key=lambda x: (abs(x - spot_f), x))
    return round(safe_float(closest, spot_f), 4)


def compute_gex_structure(
    spot: float,
    contracts: Sequence[GexContractInput | Mapping[str, Any] | Any],
    expiration_filter: str | None = None,
    *,
    r: float = 0.045,
    q: float = 0.0,
    as_of_date: date | None = None,
) -> GexStructureResult:
    """Compute dealer GEX strike profile, zero-gamma flip, call/put walls, and Max Pain."""
    spot_f = safe_float(spot, 0.0)
    exp_filter = expiration_filter.strip()[:10] if expiration_filter and expiration_filter.strip() else None
    if spot_f <= 0.0 or not contracts:
        return GexStructureResult(spot=max(0.0, spot_f), expiration_filter=exp_filter)

    ref_date = as_of_date or datetime.now(UTC).date()
    rate = safe_float(r, 0.045)
    div = safe_float(q, 0.0)

    strike_buckets: dict[float, dict[str, float | int]] = {}
    oi_by_exp: dict[str, dict[float, list[int]]] = {}
    total_call_oi = 0
    total_put_oi = 0

    for raw in contracts:
        option_symbol = str(_get_field(raw, "option_symbol", "occ_symbol", "symbol", "ticker", default="")).strip().upper()
        parsed = parse_occ_symbol(option_symbol) if option_symbol else None

        opt_type = _normalize_option_type(_get_field(raw, "option_type", "contract_type", "type"))
        if opt_type is None and parsed:
            opt_type = parsed[2]
        if opt_type is None:
            continue

        strike_f = safe_float(_get_field(raw, "strike", "strike_price", default=0.0), 0.0)
        if strike_f <= 0.0 and parsed:
            strike_f = parsed[3]
        if strike_f <= 0.0:
            continue

        exp_str = _normalize_expiration(_get_field(raw, "expiration", "expiration_date"), option_symbol)
        if exp_filter is not None and exp_str != exp_filter:
            continue

        oi = max(0, int(safe_float(_get_field(raw, "open_interest", "oi", default=0), 0.0)))
        raw_gamma = _get_field(raw, "gamma")
        gamma_f = safe_float(raw_gamma, 0.0)
        if raw_gamma is None or gamma_f <= 0.0:
            iv_f = safe_float(_get_field(raw, "iv", "implied_volatility"), 0.0)
            t_yrs = _resolve_t_years(_get_field(raw, "t_years"), _get_field(raw, "dte"), exp_str, ref_date)
            if iv_f > 0.0 and t_yrs > 0.0:
                bsm_res = bsm_price_and_greeks(
                    spot=spot_f,
                    strike=strike_f,
                    t_years=t_yrs,
                    r=rate,
                    q=div,
                    sigma=iv_f,
                    option_type=opt_type,
                )
                gamma_f = max(0.0, safe_float(bsm_res.gamma, 0.0))
            else:
                gamma_f = 0.0

        mult = safe_float(_get_field(raw, "contract_multiplier", default=_CONTRACT_MULTIPLIER), _CONTRACT_MULTIPLIER)
        if mult <= 0.0:
            mult = _CONTRACT_MULTIPLIER

        gex_mag = safe_float(oi * gamma_f * mult * (spot_f**2) * 0.01, 0.0)
        bucket = strike_buckets.setdefault(
            strike_f,
            {"call_oi": 0, "put_oi": 0, "call_gex": 0.0, "put_gex": 0.0},
        )
        if opt_type == "call":
            bucket["call_oi"] = int(bucket["call_oi"]) + oi
            bucket["call_gex"] = float(bucket["call_gex"]) + gex_mag
            total_call_oi += oi
        else:
            bucket["put_oi"] = int(bucket["put_oi"]) + oi
            bucket["put_gex"] = float(bucket["put_gex"]) - gex_mag
            total_put_oi += oi

        exp_key = exp_str or "__NO_EXP__"
        exp_strikes = oi_by_exp.setdefault(exp_key, {})
        pair = exp_strikes.setdefault(strike_f, [0, 0])
        if opt_type == "call":
            pair[0] += oi
        else:
            pair[1] += oi

    if not strike_buckets:
        return GexStructureResult(spot=spot_f, expiration_filter=exp_filter)

    per_strike: list[GexStrikePoint] = []
    for k in sorted(strike_buckets.keys()):
        b = strike_buckets[k]
        c_gex = round(safe_float(b["call_gex"], 0.0), 4)
        p_gex = round(safe_float(b["put_gex"], 0.0), 4)
        net = round(safe_float(c_gex + p_gex, 0.0), 4)
        ab = round(safe_float(abs(c_gex) + abs(p_gex), 0.0), 4)
        per_strike.append(
            GexStrikePoint(
                strike=k,
                call_oi=int(b["call_oi"]),
                put_oi=int(b["put_oi"]),
                call_gex=c_gex,
                put_gex=p_gex,
                net_gex=net,
                abs_gex=ab,
            )
        )

    total_net_gex = round(safe_float(sum(pt.net_gex for pt in per_strike), 0.0), 4)
    zero_gamma_flip = _compute_zero_gamma_flip(per_strike, spot_f)

    call_candidates = [pt for pt in per_strike if pt.call_oi > 0]
    call_wall = (
        max(call_candidates, key=lambda pt: (pt.call_oi, pt.call_gex, -abs(pt.strike - spot_f), -pt.strike)).strike
        if call_candidates
        else None
    )

    put_candidates = [pt for pt in per_strike if pt.put_oi > 0]
    put_wall = (
        max(put_candidates, key=lambda pt: (pt.put_oi, abs(pt.put_gex), -abs(pt.strike - spot_f), -pt.strike)).strike
        if put_candidates
        else None
    )

    max_pain_by_expiration: dict[str, float] = {}
    for exp_key in sorted(oi_by_exp.keys()):
        if exp_key == "__NO_EXP__":
            continue
        mapped = {k: (pair[0], pair[1]) for k, pair in oi_by_exp[exp_key].items()}
        mp = compute_max_pain(mapped, spot=spot_f)
        if mp is not None:
            max_pain_by_expiration[exp_key] = mp

    top_max_pain: float | None = None
    if exp_filter is not None:
        top_max_pain = max_pain_by_expiration.get(exp_filter)
    elif max_pain_by_expiration:
        ref_iso = ref_date.isoformat()
        upcoming = [exp for exp in sorted(max_pain_by_expiration.keys()) if exp >= ref_iso]
        chosen_exp = upcoming[0] if upcoming else sorted(max_pain_by_expiration.keys())[0]
        top_max_pain = max_pain_by_expiration[chosen_exp]
    elif "__NO_EXP__" in oi_by_exp:
        mapped = {k: (pair[0], pair[1]) for k, pair in oi_by_exp["__NO_EXP__"].items()}
        top_max_pain = compute_max_pain(mapped, spot=spot_f)

    return GexStructureResult(
        spot=spot_f,
        expiration_filter=exp_filter,
        per_strike=per_strike,
        total_net_gex=total_net_gex,
        zero_gamma_flip=zero_gamma_flip,
        call_wall=call_wall,
        put_wall=put_wall,
        max_pain=top_max_pain,
        max_pain_by_expiration=max_pain_by_expiration,
        total_call_oi=total_call_oi,
        total_put_oi=total_put_oi,
    )
