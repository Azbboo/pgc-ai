"""Dual-Frame (09:20 vs 09:25) Call-Auction Seal State Machine & Board Normalization."""

from __future__ import annotations

from app.utils.math_safe import safe_div, safe_float


def is_20cm_symbol(symbol: str) -> bool:
    """Return True for ChiNext / STAR Market 20%-limit stocks (300/301/688/689)."""
    code = str(symbol or "").upper().split(".")[0]
    return code.startswith(("300", "301", "688", "689"))


def is_locked_yizi(symbol: str, auc_pct: float, ztwme_0925: float = 0.0) -> bool:
    """Detect whether a stock is locked at limit-up one-word in 09:25 call auction."""
    pct = safe_float(auc_pct, 0.0)
    seal = safe_float(ztwme_0925, 0.0)
    if is_20cm_symbol(symbol):
        if pct >= 19.5:
            return True
        return pct >= 19.2 and seal >= 1e7
    if pct >= 9.7:
        return True
    return pct >= 9.5 and seal >= 1e7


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
