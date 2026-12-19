"""Dated evidence and conditional viewpoints for the research advisor."""

from __future__ import annotations

from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.tool_registry import humanize_arb_rule_id

Row = dict[str, Any]


def _stage(gate: Row) -> str:
    return str(gate.get("market_stage") or gate.get("emotion_stage") or "待核验")


def _cap(gate: Row, key: str = "position_cap_pct") -> str:
    n = observed(gate.get(key))
    return "待核验" if gate.get("market_known") is False or n is None else f"{n:g}%"


def _format_gate_for_llm(market_gate: Row) -> Row:
    return {
        "交易日": market_gate.get("trade_date"),
        "情绪阶段": _stage(market_gate),
        "指数环境": market_gate.get("index_regime") or "待核验",
        "风控纪律": humanize_arb_rule_id(str(market_gate.get("arbitration_rule_id") or "")),
        "研究总仓上限": _cap(market_gate),
        "单只上限": _cap(market_gate, "single_pos_cap_pct"),
        "允许新增仓位建议": "是" if market_gate.get("allow_new_buy") else "否",
        "规则说明": market_gate.get("arbitration_decision")
        if market_gate.get("market_known") is not False
        else "资料不足",
        "风险提示": list(market_gate.get("hard_vetoes") or []),
    }


def facts_snapshot(gate: Row, stock: Row | None = None) -> Row:
    facts = {"trade_date": gate.get("trade_date") or ""}
    if facts["trade_date"] and gate.get("market_known") is not False:
        facts.update(
            {
                k: gate[k]
                for k in ("position_cap_pct", "single_pos_cap_pct", "emotion_stage", "zt_cnt", "dt_cnt")
                if gate.get(k) is not None
            }
        )
    if stock and stock.get("as_of") and stock.get("quote_available"):
        facts.update(
            {
                k: stock[k]
                for k in (
                    "as_of",
                    "price",
                    "pct_chg",
                    "ma5",
                    "ma10",
                    "vol_mult",
                    "name",
                    "symbol",
                    "lhb_profile",
                    "lhb_net_yi",
                    "hot_rank",
                )
                if stock.get(k) is not None
            }
        )
    return facts


def degraded_info(code, facts):
    reason = {
        "timeout": "模型响应超时",
        "quota_budget": "本次算力预算已达上限",
        "provider_error": "参谋暂时未能完成回答",
        "no_api_key": "参谋服务尚未启用",
        "truncated_empty": "单次输出达到上限，尚未形成有效分析",
    }[code]
    return dict(
        degraded=True,
        reason_code=code,
        reason_cn=reason + "，本次未扣除算力点。",
        retryable=True,
        facts_snapshot=facts,
    )
