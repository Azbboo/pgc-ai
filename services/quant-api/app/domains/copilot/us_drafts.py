"""Build a single-expiry research draft from the same chain used to price its risks."""

from __future__ import annotations

from datetime import date, datetime
from itertools import pairwise
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.domains.market.pulse_fields import observed
from app.domains.us_options.observations import NY
from app.domains.us_options.schemas import OptionStrategyDraft, OptionStrategyLegDraft
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

Row = dict[str, Any]
UNAVAILABLE = "同一快照中缺少有效标的价、权利金或隐含波动率。可在沙盘手动输入假设。"


def priceable(snapshot: Row, symbol: str) -> Row:
    spot = observed(snapshot.get("spot_price"), positive=True)
    if (
        not spot
        or snapshot.get("underlying", symbol) != symbol
        or snapshot.get("source_mode") == "unavailable"
    ):
        raise HTTPException(422, UNAVAILABLE)
    try:
        expiration = date.fromisoformat(snapshot["expiration"])
    except (ValueError, TypeError, KeyError):
        raise HTTPException(422, "到期日待核对") from None
    dte = (expiration - datetime.now(NY).date()).days
    if dte < 0:
        raise HTTPException(422, "该合约已到期，请重新选择")
    out = {**snapshot, "underlying": symbol, "spot_price": spot, "dte": dte}
    for kind in ("call", "put"):
        rows = []
        for c in snapshot.get(kind + "s") or []:
            if (
                c.get("underlying") != symbol
                or c.get("expiration") != snapshot["expiration"]
                or c.get("contract_type") != kind
            ):
                continue
            if parse_occ_symbol(c.get("occ_symbol")) != (
                symbol,
                snapshot["expiration"],
                kind,
                c.get("strike"),
            ):
                continue
            iv = observed(c.get("implied_volatility"), c.get("iv"), positive=True)
            mid = observed(c.get("mid"), positive=True)
            ask = observed(c.get("ask"), positive=True)
            bid = observed(c.get("bid"), positive=True)
            if bid and ask and ask < bid:
                continue
            premium = mid or ask or observed(c.get("last"), positive=True)
            if not premium or not iv or not 0.01 <= iv <= 5 or round(premium, 2) <= 0:
                continue
            rows.append(
                {
                    **c,
                    "premium": round(premium, 2),
                    "iv": round(iv, 4),
                    "reference": "中间价" if mid else "卖一价" if ask else "最近成交价",
                }
            )
        out[kind + "s"] = sorted(rows, key=lambda r: r["strike"])
    if not (out["calls"] or out["puts"]):
        raise HTTPException(422, UNAVAILABLE)
    return out


def _leg(c: Row, side: str, dte: int, qty: int = 1) -> OptionStrategyLegDraft:
    return OptionStrategyLegDraft(
        occ_symbol=c["occ_symbol"],
        option_symbol=c["occ_symbol"],
        underlying=c["underlying"],
        option_type=c["contract_type"],
        side=side,
        strike=c["strike"],
        expiration=c["expiration"],
        dte=dte,
        quantity=qty,
        contracts=qty,
        ref_price=c["premium"],
        entry_price=c["premium"],
        iv=c["iv"],
        reference=c["reference"],
    )


def _build(
    snapshot: Row,
    legs: list[OptionStrategyLegDraft],
    budget: float | None,
    kind: str,
    name: str,
    view: str,
    engine: str,
) -> OptionStrategyDraft:
    spot = snapshot["spot_price"]
    strikes = [leg.strike for leg in legs]
    grid = [
        1e-6,
        *strikes,
        spot,
        max(strikes) + max(spot, sum(leg.contracts * leg.entry_price for leg in legs) + 1),
    ]
    sim = simulate_strategy_payoff([leg.model_dump() for leg in legs], grid, spot_current=spot)
    if sim.max_loss is None:
        raise HTTPException(422, "组合风险没有明确上限，无法生成限定风险草案")
    loss = round(max(0, -sim.max_loss), 2)
    if loss <= 0 or (sim.max_profit is not None and sim.max_profit <= 0):
        raise HTTPException(422, "报价无法形成可核对的损益区间，请尝试其他组合")
    if budget is not None and loss > budget:
        raise HTTPException(422, "按当前参考价计算，组合风险高于最大亏损预算。请调整组合。")
    mode = snapshot.get("source_mode", "unverified")
    day = snapshot.get("trade_date") or snapshot.get("as_of") or "时间待核"
    label = "历史快照" if mode == "historical" else "延迟报价" if snapshot.get("is_delayed") else "合约快照"
    if len(legs) == 1:
        single = legs[0]
        kind = ("LONG" if single.side == "BUY" else "SHORT") + "_" + single.option_type.upper()
        name = (
            ("买入" if single.side == "BUY" else "卖出")
            + ("看涨" if single.option_type == "call" else "看跌")
            + "期权"
        )
    return OptionStrategyDraft(
        draft_id="draft-" + uuid4().hex[:12],
        underlying=snapshot["underlying"],
        underlying_symbol=snapshot["underlying"],
        spot_price=spot,
        strategy_name=name,
        strategy_type=kind,
        market_view=view,
        max_loss_usd=loss,
        max_loss_estimate=loss,
        max_profit_usd=round(sim.max_profit, 2) if sim.max_profit is not None else None,
        breakevens=sim.breakevens,
        rationale=f"{label} {day} · 标的参考价 {spot:.2f}。按合约链逐腿取价，按每张 100 股重算到期损益。",
        risk_warnings=[
            "未计交易费用、滑点、提前行权和指派。参考价不保证成交。",
            "仅用于模拟推演，载入沙盘后可调整假设。",
        ],
        legs=legs,
        is_delayed=snapshot.get("is_delayed", True),
        delay_minutes=snapshot.get("delay_minutes", 0),
        engine_mode=engine,
        source_mode=mode,
        as_of=snapshot.get("as_of") or snapshot.get("trade_date") or "",
        snapshot_id=snapshot.get("snapshot_id") or "",
    )


def reprice(
    candidate: OptionStrategyDraft, snapshot: Row, budget: float | None
) -> OptionStrategyDraft | None:
    by_code = {c["occ_symbol"]: c for c in snapshot["calls"] + snapshot["puts"]}
    legs = []
    if len(candidate.legs) > 8:
        return None
    if len({leg.occ_symbol for leg in candidate.legs}) != len(candidate.legs):
        return None
    for leg in candidate.legs:
        c = by_code.get(leg.occ_symbol)
        if (
            not c
            or leg.expiration != c["expiration"]
            or leg.quantity != leg.contracts
            or leg.contracts > 10000
            or leg.strike != c["strike"]
            or leg.option_type != c["contract_type"]
        ):
            return None
        legs.append(_leg(c, leg.side, snapshot["dte"], leg.quantity))
    try:
        return _build(snapshot, legs, budget, "CUSTOM", "多腿组合", "按提问推演", "大模型")
    except HTTPException:
        return None


def quant_strategy_draft(
    ctx: Row, chain: Row, prompt: str, budget_usd: float | None, engine_mode: str
) -> OptionStrategyDraft:
    snapshot = priceable(chain, ctx["underlying"])
    dte = snapshot["dte"]
    spot = snapshot["spot_price"]
    calls, puts = snapshot["calls"], snapshot["puts"]
    neutral = any(k in prompt.lower() for k in ("中性", "震荡", "铁鹰", "iron condor"))
    bearish = any(k in prompt.lower() for k in ("看跌", "看空", "做空", "bear", "put", "回调", "下跌"))

    def build(spec: list[tuple[Row, str]], kind: str, name: str, view: str) -> OptionStrategyDraft:
        return _build(snapshot, [_leg(c, s, dte) for c, s in spec], budget_usd, kind, name, view, engine_mode)

    if neutral:
        upper = [c for c in calls if c["strike"] > spot]
        lower = [c for c in puts if c["strike"] < spot]
        if len(upper) < 2 or len(lower) < 2:
            raise HTTPException(422, "同一到期日缺少足够的两侧报价，暂无法构建区间组合")
        return build(
            [(lower[-2], "BUY"), (lower[-1], "SELL"), (upper[0], "SELL"), (upper[1], "BUY")],
            "IRON_CONDOR",
            "铁鹰组合",
            "区间震荡",
        )
    pool = puts if bearish else calls
    pairs = sorted(pairwise(pool), key=lambda pair: abs(pair[1 if bearish else 0]["strike"] - spot))
    for a, b in pairs:
        long, short = (b, a) if bearish else (a, b)
        debit = long["premium"] - short["premium"]
        if not 0 < debit < b["strike"] - a["strike"] or (budget_usd and round(debit * 100, 2) > budget_usd):
            continue
        return build(
            [(long, "BUY"), (short, "SELL")],
            "BEAR_PUT_SPREAD" if bearish else "BULL_CALL_SPREAD",
            "看跌垂直价差" if bearish else "看涨垂直价差",
            "温和看跌" if bearish else "温和看涨",
        )
    if len(pool) == 1:
        return build([(pool[0], "BUY")], "", "", "看跌" if bearish else "看涨")
    if not calls and not bearish and puts:
        return build(
            [(min(puts, key=lambda p: abs(p["strike"] - spot)), "SELL")], "", "", "卖出看跌，留意指派"
        )
    raise HTTPException(422, "现有合约及预算下没有可核对的匹配组合，请调整条件")
