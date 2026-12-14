"""Reconcile a typed option leg, its OCC identity and the valuation clock."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import HTTPException

from app.domains.us_options.observations import NY
from app.domains.us_options.schemas import UsLabLegInput
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import (
    StrategyLegInput,
    bsm_price_and_greeks,
    solve_implied_volatility,
)


def resolve_leg(
    leg: UsLabLegInput, symbol: str, spot: float, rate: float, day: date | None = None
) -> StrategyLegInput:
    occ = (leg.occ_symbol or leg.option_symbol).strip().upper()
    parsed = parse_occ_symbol(occ) if occ else None
    if occ and not parsed:
        raise HTTPException(422, "合约代码无效")
    if leg.underlying and leg.underlying.strip().upper() != symbol:
        raise HTTPException(422, "合约与标的不一致")
    if leg.option_symbol and leg.occ_symbol and parse_occ_symbol(leg.option_symbol) != parsed:
        raise HTTPException(422, "请核对合约代码")
    kinds = {
        x.strip().lower() for x in (leg.option_type, leg.contract_type, parsed[2] if parsed else "") if x
    }
    kinds = {dict(c="call", p="put").get(x, x) for x in kinds}
    if len(kinds) != 1 or not kinds.issubset({"call", "put"}):
        raise HTTPException(422, "请核对合约方向")
    kind = kinds.pop()
    strike = leg.strike or (parsed[3] if parsed else None)
    expiry = leg.expiration or (parsed[1] if parsed else "")
    if parsed and parsed != (symbol, expiry, kind, strike):
        raise HTTPException(422, "标的、方向、行权价或到期日与合约不一致")
    if not strike:
        raise HTTPException(422, "请填写行权价")
    if expiry:
        try:
            dte = (date.fromisoformat(expiry) - (day or datetime.now(NY).date())).days
        except ValueError:
            raise HTTPException(422, "到期日无效") from None
        if dte < 0:
            raise HTTPException(422, "到期日早于估值日")
    elif leg.dte is not None:
        dte = leg.dte
    else:
        raise HTTPException(422, "请填写到期日或剩余天数")
    if dte > 3650:
        raise HTTPException(422, "剩余天数超过推演范围")
    if leg.quantity and leg.contracts and leg.quantity != leg.contracts:
        raise HTTPException(422, "请核对合约张数")
    entry = leg.entry_price
    iv = leg.iv
    if iv is None and entry is not None and entry > 0 and dte:
        iv = solve_implied_volatility(entry, spot, strike, dte / 365, r=rate, option_type=kind)
    if iv is None or not 0 < iv <= 5:
        raise HTTPException(422, "缺少可核对的隐含波动率，请手动填写")
    if entry is None:
        entry = bsm_price_and_greeks(spot, strike, dte / 365, r=rate, sigma=iv, option_type=kind).price
    if not entry or entry <= 0:
        raise HTTPException(422, "缺少有效权利金，请手动填写")
    return StrategyLegInput(
        option_type=kind,
        side=leg.side,
        strike=strike,
        contracts=leg.quantity or leg.contracts or 1,
        entry_price=entry,
        iv=iv,
        dte=dte,
        option_symbol=occ or f"{symbol}:{kind}:{strike}",
    )
