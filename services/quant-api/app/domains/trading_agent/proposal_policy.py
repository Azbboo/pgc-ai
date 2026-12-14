"""Validate research drafts at creation and again at the member's confirmation."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from app.domains.market import completed, sessions
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.stock_evidence import price_evidence
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
PLANS = {"BATTLE_PLAN_UPSERT", "RISK_BOOK_PLAN"}
ALERT = "MONITOR_RULE_CREATE"
RULES = {"PRICE_ABOVE", "PRICE_BELOW", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"}
PRICES = ("strike_low", "strike_high", "stop_price", "target_price")


def _number(raw: object, label: str) -> float:
    value = observed(raw)
    if value is None or not 0.01 <= value <= 999999:
        raise ValueError(f"请核对{label}，数值须在 0.01 至 999999 之间")
    return round(value, 2)


def _caps(gate: Row, individual: object) -> tuple[float, float]:
    if (
        gate.get("allow_new_buy") is not True
        or gate.get("market_known") is False
        or gate.get("hard_vetoes")
        or gate.get("passed") is False
    ):
        raise ValueError("触发风控红线，当前条件不允许制定新增仓位计划")
    total = observed(gate.get("position_cap_pct"))
    single = observed(gate.get("single_pos_cap_pct"))
    personal = observed(individual)
    if any(n is None or not 0 < n <= 100 for n in (total, single, personal)):
        raise ValueError("触发风控红线，仓位上限为零或资料缺失")
    # Never round a cap upwards.
    effective = math.floor(min(total, single, personal) * 100) / 100
    if effective < 0.01:
        raise ValueError("单只仓位上限不足，暂不生成计划")
    return total, effective


def _personal_cap(db: DuckDBClient, owner: str) -> float | None:
    lock = " FOR UPDATE" if hasattr(db, "oltp") else ""
    profile = db.fetchone_dict(
        "SELECT max_single_pos_pct FROM user_trading_profiles WHERE user_id=?" + lock, [owner]
    )
    return profile["max_single_pos_pct"] if profile else 25.0


def _range(payload: Row) -> None:
    for field in PRICES:
        payload[field] = _number(payload.get(field), "计划价位")
    low, high, stop, target = [payload[k] for k in PRICES]
    if not stop < low <= high < target:
        raise ValueError("请核对防守价、观察区间和目标价的先后顺序")
    spot = _number(payload.get("ref_price"), "参考价")
    if any(
        abs(value / spot - 1) > limit + 1e-9
        for value, limit in (
            (low, 0.25),
            (high, 0.25),
            (stop, 0.30),
            (target, 0.45),
        )
    ):
        raise ValueError("计划价位明显偏离快照，请回到个股核对")


def _scenario(quote: Row) -> Row:
    price, ma5, ma10 = (quote[k] for k in ("price", "ma5", "ma10"))
    if not ma5 or not ma10:
        raise ValueError("缺少十根有效日线，暂不估算计划价位")
    low = round(min(price, ma5) * 0.985, 2)
    high = round(max(ma5, price * 1.005), 2)
    return {
        "strike_low": low,
        "strike_high": high,
        "stop_price": round(min(ma10 * 0.96, price * 0.93), 2),
        "target_price": round(max(high, price) * 1.10, 2),
    }


def draft(db: DuckDBClient, owner: str, kind: str, symbol: str, raw: Row, gate: Row) -> tuple[Row, Row]:
    if kind not in PLANS | {ALERT}:
        raise ValueError("不支持的建议类型")
    sym = normalize_symbol(symbol)
    if not sym or (raw.get("symbol") and normalize_symbol(str(raw["symbol"])) != sym):
        raise ValueError("请核对建议中的股票代码")
    stock = db.fetchone_dict("SELECT name FROM stock_directory WHERE UPPER(symbol)=?", [sym])
    if not stock:
        raise ValueError("暂时无法核对这只股票")
    risk = {
        "passed": True,
        "arbitration_rule_id": gate.get("arbitration_rule_id", ""),
        "emotion_stage": gate.get("market_stage") or gate.get("emotion_stage", ""),
        "trade_date": gate.get("trade_date", ""),
        "allow_new_buy": gate.get("allow_new_buy") is True,
    }
    if kind in PLANS:
        total, single = _caps(gate, _personal_cap(db, owner))
        risk.update(position_cap_pct=total, single_pos_cap_pct=single)
    try:
        series = get_universal_kline(db, sym, period="day", range_key="3m")
        quote = price_evidence(series)
    except Exception as exc:
        raise ValueError("无法核对个股日线，请稍后重试") from exc
    if series.get("symbol") != sym or not quote["quote_available"]:
        raise ValueError("个股日线缺失或与所选股票不一致")
    if risk["trade_date"] and risk["trade_date"] != quote["as_of"]:
        raise ValueError("市场与个股的行情日期不一致，请先更新行情")
    payload = {
        "symbol": sym,
        "name": stock["name"] or sym[:6],
        "ref_price": quote["price"],
        "as_of": quote["as_of"],
        "basis": quote["basis"],
        "ma5": quote["ma5"],
        "ma10": quote["ma10"],
    }
    if kind == ALERT:
        rule = str(raw.get("rule_type") or "").strip().upper()
        if rule not in RULES:
            raise ValueError("请明确提醒条件")
        threshold = _number(raw.get("threshold"), "提醒阈值")
        payload.update(
            rule_type=rule,
            threshold=threshold,
            note=str(raw.get("note") or "")[:180],
            method=str(raw.get("method") or "按指定阈值设置，确认后启用")[:160],
        )
    else:
        defaults = _scenario(quote)
        payload.update(defaults)
        if all(k in raw for k in PRICES):
            proposed = {**payload, **{k: raw[k] for k in PRICES}}
            try:
                _range(proposed)
            except ValueError:
                pass  # Discard the whole invalid range, never mix parts of two independent scenarios.
            else:
                payload = proposed
        _range(payload)
        requested = observed(raw.get("planned_pct", min(15.0, single)))
        if requested is None or requested <= 0:
            raise ValueError("请明确计划比例")
        if requested > single:
            risk["requested_pct"] = requested
        planned = min(requested, single)
        planned = _number(planned, "计划比例")
        if planned > requested:
            raise ValueError("计划比例最多保留两位小数")
        method = (
            "情景估算。下沿取参考价与五日线中较低者的 98.5%，上沿取五日线与参考价的 100.5% 中较高者。"
            "防守价取十日线的 96% 与参考价的 93% 中较低者，目标价按上沿上浮 10%。"
        )
        payload.update(
            planned_pct=planned,
            theme=str(raw.get("theme") or "")[:80],
            method=method
            if all(payload[k] == defaults[k] for k in PRICES)
            else "采用明示的情景价位，已核对区间顺序与参考价。",
        )
    return payload, risk


def review(db: DuckDBClient, owner: str, kind: str, symbol: str, payload: Row, risk: Row, edits: Row) -> Row:
    if (
        risk.get("passed") is not True
        or not symbol
        or payload.get("symbol") != symbol
        or kind not in PLANS | {ALERT}
    ):
        raise ValueError("建议缺少核验依据，请重新生成")
    allowed = {"threshold", "note"} if kind == ALERT else {"planned_pct", *PRICES}
    if edits.keys() - allowed:
        raise ValueError("不可更改股票、规则类型或核验依据")
    value = {**payload, **edits}
    try:
        day = date.fromisoformat(payload.get("as_of", ""))
    except (TypeError, ValueError) as exc:
        raise ValueError("缺少行情日期，请重新生成") from exc
    if day > sessions.now_cn().date() or (risk.get("trade_date") and risk["trade_date"] != day.isoformat()):
        raise ValueError("行情日期异常，请重新生成")
    if kind == ALERT:
        if value.get("rule_type") not in RULES:
            raise ValueError("请选择有效的提醒条件")
        value["threshold"] = _number(value.get("threshold"), "提醒阈值")
        if not isinstance(value.get("note", ""), str) or len(value.get("note", "")) > 180:
            raise ValueError("提醒备注最多 180 字")
    else:
        _, cap = _caps(risk, _personal_cap(db, owner))
        if risk.get("trade_date"):
            latest = completed.latest(db)
            if latest and latest > day:
                raise ValueError("已有更新的收盘行情，请基于新资料重新生成")
        pct = _number(value.get("planned_pct"), "计划比例")
        if pct > cap:
            raise ValueError(f"当前单只上限为 {cap:g}%，请核对计划比例")
        value["planned_pct"] = pct
        _range(value)
    if edits.keys() - {"note", "planned_pct"}:
        value["method"] = "按确认时修改的数值记录，原建议保存在变更记录中。"
    return value
