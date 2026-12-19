"""Dual-Frame (09:20 vs 09:25) Call-Auction Seal State Machine & Board Normalization."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.utils.math_safe import safe_div, safe_float


def is_20cm_symbol(symbol: str) -> bool:
    """Return True for ChiNext / STAR Market 20%-limit stocks (300/301/688/689)."""
    code = str(symbol or "").upper().split(".")[0]
    return code.startswith(("300", "301", "688", "689"))


def board_limit_pct(symbol: str) -> int:
    return 20 if is_20cm_symbol(symbol) else 30 if symbol.startswith(("8", "4", "92")) else 10


def limit_price(symbol: str, prior: float, *, lower: bool = False) -> float:
    """Round the exchange reference price to the nearest fen before adjusting prices."""
    change = board_limit_pct(symbol) * (-1 if lower else 1)
    return float((Decimal(str(prior)) * (100 + change) / 100)
                 .quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def upper_limit(symbol: str, prior: float) -> float:
    return limit_price(symbol, prior)


def is_locked_lower(symbol: str, bar: dict, *, at_close: bool = False) -> bool:
    """Compare raw cents. A close order cannot fill on a reseal after intraday trading."""
    ratio = safe_float(bar.get("qfq_ratio")) or 1.0
    if ratio <= 0:
        return False

    def raw(key: str) -> float:
        return safe_float(bar.get("raw_" + key)) or round(safe_float(bar.get(key)) / ratio, 2)

    close = raw("close")
    if close <= 0 or close != raw("low"):
        return False
    prior = raw("prev_close")
    if prior <= 0:
        pct = safe_float(bar.get("pct_chg"))
        prior = round(close / (1 + pct / 100), 2) if -100 < pct < 0 else 0
    if prior <= 0 or close != limit_price(symbol, prior, lower=True):
        return False
    return at_close or raw("open") == raw("high") == close


def is_locked_yizi(symbol: str, auc_pct: float, ztwme_0925: float = 0.0, *,
                   price: float = 0.0, prior: float = 0.0) -> bool:
    pct = safe_float(auc_pct)
    if price > 0:
        if prior <= 0 and pct > -100:
            prior = round(price / (1 + pct / 100), 2)
        if prior > 0:
            return round(price, 2) >= upper_limit(symbol, prior)
    # Legacy feeds without a quote can only provide percentage and seal evidence.
    limit = board_limit_pct(symbol)
    return pct >= limit or (safe_float(ztwme_0925) >= 1e7 and pct >= limit - .5)


def evaluate_seal_state(
    ztwme_0920: float,
    ztwme_0925: float,
    *,
    prev_amount_yi: float = 0.0,
    min_effective_seal_yuan: float = 1e7,
) -> tuple[str, int, float]:
    """Evaluate 09:20 vs 09:25 limit-up seal transition state machine.

    Returns `(seal_state, seal_score, fd_ratio)`.
    Micro seals (`< 1000万` AND `fd_ratio < 2%`) are ignored as noise.
    """
    s20 = max(0.0, safe_float(ztwme_0920, 0.0))
    s25 = max(0.0, safe_float(ztwme_0925, 0.0))
    prev_yuan = max(0.0, safe_float(prev_amount_yi, 0.0)) * 1e8
    fd_ratio = round(safe_div(s25, prev_yuan, 0.0), 4) if prev_yuan > 0 else 0.0

    # Filter out micro fake seal noise
    if 0 < s20 < min_effective_seal_yuan and (prev_yuan <= 0 or (s20 / prev_yuan) < 0.02):
        s20 = 0.0
    if 0 < s25 < min_effective_seal_yuan and (prev_yuan <= 0 or (s25 / prev_yuan) < 0.02):
        s25 = 0.0

    if s20 <= 0.0 and s25 > 0.0:
        return "new_seal", 30, fd_ratio
    if s20 > 0.0 and s25 <= 0.0:
        return "gone", 0, fd_ratio
    if s20 > 0.0 and s25 > 0.0:
        ratio = s25 / s20
        if ratio >= 1.1:
            return "add", 25, fd_ratio
        if ratio >= 0.9:
            return "stable", 20, fd_ratio
        return "reduce", 10, fd_ratio
    return "none", 20, fd_ratio
