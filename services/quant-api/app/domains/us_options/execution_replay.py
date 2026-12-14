"""Replay each confirmed US strategy lot, respecting amendments and partial settlements."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException

from app.domains.us_options.execution_attribution import LegAccrual, amount, split_pnl
from app.domains.us_options.execution_inputs import eastern
from app.domains.us_options.marks import QuoteBook
from app.domains.us_options.observations import NY
from app.domains.us_options.trading_clock import regular_close
from app.engines.us_options.flow_detector import parse_occ_symbol

Row = dict[str, Any]


def _open(seq: int, start: Row) -> Row:
    legs = []
    for i, entry in enumerate(start["legs"], start=1):
        details = parse_occ_symbol(entry["occ"]) if entry["occ"] else None
        legs.append(
            {
                **entry,
                "leg": i,
                "expiration": details[1] if details else None,
                "strike": details[3] if details else None,
                "option_type": details[2] if details else None,
                "remaining": Decimal(entry["quantity"]),
                "_accrual": LegAccrual(),
                "exits": [],
            }
        )
    return {**start, "group": seq, "legs": legs, "reviews": []}


def _check_exit(leg: Row, fill: Row, when: str) -> None:
    qty = Decimal(fill["quantity"])
    px = Decimal(fill["price"])
    outcome = fill["outcome"]
    exp = leg["expiration"]
    if qty > leg["remaining"]:
        raise HTTPException(422, "平仓数量超过这条腿的剩余数量")
    if not exp:
        if outcome != "trade" or fill["iv_pct"] is not None or not px:
            raise HTTPException(422, "请核对正股退出方式和成交价")
        return
    if qty % 1:
        raise HTTPException(422, "期权平仓张数须为整数")
    if outcome == "trade" and (not px or when[:10] > exp):
        raise HTTPException(422, "成交平仓需有成交价，且不晚于到期日")
    if outcome in ("expire", "cash") and eastern(when) < regular_close(exp):
        raise HTTPException(422, "到期结算需在到期日美东收盘后记录")
    if outcome == "expire" and px:
        raise HTTPException(422, "作废到期的结算价应为零")
    if outcome == "exercise" and leg["side"] != "long" or outcome == "assigned" and leg["side"] != "short":
        raise HTTPException(422, "请核对行权或指派的持仓方向")
    if outcome in ("exercise", "assigned") and not px:
        raise HTTPException(422, "请填写实际交割折算的每股价值")


def _close(group: Row, seq: int, item: Row) -> None:
    if eastern(item["at"]) < eastern(group["at"]):
        raise HTTPException(422, "退出时间早于开仓时间")
    for fill in item["legs"]:
        if fill["leg"] > len(group["legs"]):
            raise HTTPException(422, "未找到该条持仓")
        leg = group["legs"][fill["leg"] - 1]
        _check_exit(leg, fill, item["at"])
        qty = Decimal(fill["quantity"])
        leg["remaining"] -= qty
        scale = qty * leg["multiplier"] * (1 if leg["side"] == "long" else -1)
        gross = (Decimal(fill["price"]) - Decimal(leg["price"])) * scale
        net, charged = leg["_accrual"].apply(leg, gross, Decimal(fill["fee"]))
        closed = {**fill, "seq": seq, "at": item["at"], "spot": item["spot"], "note": item["note"]}
        closed["pnl"] = split_pnl(leg, closed, group["at"], group["spot"], scale, gross, net, charged)
        leg["exits"].append(closed)


def _mark(group: Row, leg: Row, quotes: QuoteBook | None, enabled: set[str]) -> None:
    accrual = leg.pop("_accrual")
    left = leg["remaining"]
    leg.update(remaining=float(left), state="closed", mark=None, unrealized=None, exposure=None, cost=0)
    if not left:
        return
    sym = group["symbol"]
    qty = left * leg["multiplier"]
    basis = Decimal(leg["price"]) * qty
    leg.update(cost=amount(basis), state="open")
    expiry = leg["expiration"]
    if expiry and datetime.now(NY) >= regular_close(expiry):
        leg.update(state="settlement", mark={"reason": "已到期，按交割记录核对"})
        return
    if not quotes or sym not in enabled:
        leg["mark"] = {"reason": "未查行情" if sym in enabled else "该标的不在行情覆盖范围"}
        return
    last = max([group["at"], *(entry["at"] for entry in leg["exits"])])
    mark = quotes.mark(sym, leg["occ"], eastern(last).isoformat())
    leg["mark"] = mark
    if mark.get("price") is not None:
        market = Decimal(str(mark["price"])) * qty
        gross = (market - basis) * (1 if leg["side"] == "long" else -1)
        net = accrual.floating(gross, Decimal(leg["fee"]))
        leg.update(unrealized=amount(net), exposure=amount(market))


def replay(records: dict[int, Row], quotes: QuoteBook | None, enabled: set[str]) -> Row:
    active: dict[int, Row] = {}
    for seq, item in records.items():
        if item["kind"] == "void":
            if not active.pop(item["target"], None):
                raise HTTPException(409, "该笔已撤销或找不到原记录")
        else:
            active[seq] = item
    groups: dict[int, Row] = {}
    for seq, item in active.items():
        if item["kind"] == "open":
            groups[seq] = _open(seq, item)
            continue
        group = groups.get(item["group"])
        if not group:
            raise HTTPException(409, "请先核对关联记录，撤销开仓前需先撤销相关平仓和复盘")
        if item["kind"] == "review":
            group["reviews"].append({**item, "seq": seq})
        else:
            _close(group, seq, item)

    inventory = []
    realized = Decimal(0)
    for group in groups.values():
        net = Decimal(0)
        for leg in group["legs"]:
            _mark(group, leg, quotes, enabled)
            if leg["remaining"]:
                inventory.append(leg)
            net += sum((Decimal(str(c["pnl"]["net"])) for c in leg["exits"]), Decimal(0))
        realized += net
        pending = any(leg["state"] == "settlement" for leg in group["legs"])
        opened = any(leg["remaining"] for leg in group["legs"])
        group.update(realized=amount(net), state="settlement" if pending else "open" if opened else "closed")
    covered = [leg for leg in inventory if leg["unrealized"] is not None]
    full = len(covered) == len(inventory)

    def total(field: str) -> float:
        return amount(sum((Decimal(str(leg[field])) for leg in inventory), Decimal(0)))

    return {
        "groups": sorted(groups.values(), key=lambda g: (g["at"], g["group"]), reverse=True),
        "realized": amount(realized),
        "cost": total("cost"),
        "open_count": len(inventory),
        "marked_count": len(covered),
        "settlement_count": sum(1 for leg in inventory if leg["state"] == "settlement"),
        "unrealized": total("unrealized") if full else None,
        "gross_exposure": total("exposure") if full else None,
    }
