"""Ordered option repricing. Reconciliation uses actual fills, never model proceeds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC
from decimal import ROUND_HALF_UP, Decimal
from math import isfinite
from typing import Any

from app.domains.us_options.execution_inputs import eastern
from app.domains.us_options.trading_clock import regular_close
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

Row = dict[str, Any]


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP) or Decimal("0.00")


def amount(value: Decimal) -> float:
    return float(cents(value))


@dataclass
class LegAccrual:
    """Accumulate exact fills before rounding so splitting a sale cannot create or lose cents."""

    gross: Decimal = Decimal(0)
    exit_fees: Decimal = Decimal(0)
    booked: Decimal = Decimal(0)
    charged: Decimal = Decimal(0)

    def apply(self, leg: Row, gross: Decimal, exit_fee: Decimal) -> tuple[Decimal, Decimal]:
        self.gross += gross
        self.exit_fees += exit_fee
        original = Decimal(leg["quantity"])
        entry_fees = Decimal(leg["fee"]) * (original - leg["remaining"]) / original
        fees = entry_fees + self.exit_fees
        total, charges = cents(self.gross - fees), cents(-fees)
        net, fee = total - self.booked, charges - self.charged
        self.booked, self.charged = total, charges
        return net, fee

    def floating(self, gross: Decimal, entry_fee: Decimal) -> Decimal:
        return cents(self.gross + gross - self.exit_fees - entry_fee) - self.booked


def split_pnl(
    leg: Row,
    closed: Row,
    opened_at: str,
    entry_spot: str | None,
    scale: Decimal,
    gross: Decimal,
    net: Decimal,
    charged: Decimal,
) -> Row:
    def result(
        gap: str = "",
        direction: Decimal | None = None,
        time: Decimal | None = None,
        volatility: Decimal | None = None,
    ) -> Row:
        parts = [cents(z) if z is not None else None for z in (direction, time, volatility)]
        remaining = net - charged - sum((p for p in parts if p is not None), Decimal(0))
        return {
            "direction": float(parts[0]) if parts[0] is not None else None,
            "time": float(parts[1]) if parts[1] is not None else None,
            "volatility": float(parts[2]) if parts[2] is not None else None,
            "fees": amount(charged),
            "residual": amount(remaining),
            "net": amount(net),
            "gap": gap,
        }

    if not leg["occ"]:
        return result(direction=gross)
    details = parse_occ_symbol(leg["occ"])
    if not details or leg["multiplier"] != 100:
        return result("非标准合约，保留未分拆差额")
    if not entry_spot or not closed.get("spot"):
        return result("缺少开仓或平仓时的正股价")
    expiry = regular_close(details[1]).astimezone(UTC)

    def years(when: str) -> float:
        return max(0, (expiry - eastern(when).astimezone(UTC)).total_seconds() / (365 * 86400))

    before = years(opened_at)
    after = years(closed["at"])
    if not before:
        return result("开仓时已过模型到期时刻")
    if not leg["iv_pct"] or (after and not closed.get("iv_pct")):
        return result("缺少开仓或平仓时的隐含波动率")
    old_spot, new_spot = float(entry_spot), float(closed["spot"])
    old_vol = float(leg["iv_pct"]) / 100
    new_vol = float(closed["iv_pct"]) / 100 if after else old_vol

    def price(s: float, t: float, sigma: float) -> float:
        return bsm_price_and_greeks(s, details[3], t, 0, 0, sigma, details[2]).price

    try:
        v0 = price(old_spot, before, old_vol)
        v1 = price(new_spot, before, old_vol)
        v2 = price(new_spot, after, old_vol)
        v3 = price(new_spot, after, new_vol)
        if all(isfinite(x) for x in [v0, v1, v2, v3]):
            return result("", *(Decimal(str(x)) * scale for x in [v1 - v0, v2 - v1, v3 - v2]))
    except (ArithmeticError, ValueError):
        pass
    return result("重估条件不足，保留未分拆差额")
