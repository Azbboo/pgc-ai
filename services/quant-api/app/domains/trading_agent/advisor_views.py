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
        "规则说明": market_gate.get("arbitration_decision") if market_gate.get("market_known") is not False else "资料不足",
        "风险提示": list(market_gate.get("hard_vetoes") or []),
    }


def _price(row: Row, key: str) -> float | None:
    return observed(row.get(key), positive=True)


def _has_price(row: Row) -> bool:
    return bool(not row.get("error") and row.get("as_of") and _price(row, "price"))


def _daily_line(row: Row) -> str:
    name = str(row.get("name") or row.get("symbol") or "这只股票")
    if not _has_price(row):
        return f"{name} 缺少带日期的有效日线，无法核对价格或走势。"
    change, amount = observed(row.get("pct_chg")), observed(row.get("turnover_yi"))
    parts = [f"{name} {row['as_of']} 日线参考价 {_price(row, 'price'):.2f} 元"]
    if change is not None:
        parts.append(f"涨跌 {change:+.2f}%")
    if amount is not None:
        parts.append(f"成交 {amount:.2f} 亿")
    value = observed(row.get("vol_mult"), positive=True)
    if value:
        parts.append(f"量比 {value:.2f} 倍")
    return "，".join(parts) + "。"


def _signals(row: Row) -> str:
    parts = []
    for span in (5, 10):
        change = observed(row.get(f"ret_{span}d"))
        if change is not None:
            parts.append(f"{span} 日累计 {change:+.2f}%")
    opening = row.get("auction_snapshot") or {}
    gap = observed(opening.get("auc_pct_chg"))
    if gap is not None:
        parts.append(f"同日竞价 {gap:+.2f}%")
    crowd = observed(row.get("crowd_score"))
    if crowd is not None:
        parts.append(f"拥挤度 {crowd:g} 分")
    if row.get("lhb_profile"):
        parts.append(f"龙虎榜 {row['lhb_profile']}")
    if row.get("anomaly_note"):
        parts.append(str(row["anomaly_note"]))
    return " · ".join(parts)


def _limits(row: Row) -> str:
    absent = []
    for key, label in (
        ("ma10", "十日线"), ("hot_rank", "人气排名"), ("lhb_profile", "龙虎榜"),
        ("anomaly_risk", "监管异动"), ("auction_snapshot", "竞价"),
    ):
        if not row.get(key):
            absent.append(label)
    if not row.get("top_catalyst"):
        absent.append("相关消息")
    if absent:
        return "缺少" + "、".join(absent) + "记录，无法据此判断。"
    return "消息与股价同时变化，仍须核对事件与公司的直接关系。"


def _build_persona_debate_views(
    market_gate: Row, stock_dossier: Row | None, *, deep_consult: bool = False,
) -> list[Row]:
    """Conditional hypotheses, not personalized orders or invented trigger prices."""
    row = stock_dossier or {}
    vetoes = market_gate.get("hard_vetoes") or []
    allow = bool(market_gate.get("allow_new_buy") and not vetoes)
    if row and not _has_price(row):
        support = _daily_line(row)
        challenge = "没有可比较的收盘价，不能确认趋势、成本区间或失效价。"
        allow = False
    elif row:
        ma5, ma10 = _price(row, "ma5"), _price(row, "ma10")
        support = (f"观察下一次收盘能否守住五日线 {ma5:.2f} 元，同时核对所在板块的涨跌家数。"
                   if ma5 else "五日线样本不足，等待连续日线后再判断短期走势。")
        if row.get("top_catalyst"):
            support += f"可追查的线索为「{row['top_catalyst']}」。"
        challenge = (f"若收盘跌破十日线 {ma10:.2f} 元，需重新核对趋势假设。"
                     if ma10 else "缺少十日线，暂时无法检查跌破条件。")
        challenge += _limits(row)
    else:
        support = "观察下一交易日的上涨家数和板块内跟涨范围。两者同时扩大才支持行情扩散的假设。"
        challenge = "如果仅少数股票拉升、板块跟涨减少，指数走强也无法确认板块行情延续。"
    if vetoes:
        challenge = "；".join(vetoes[:2]) + "。" + challenge
    return [
        {"persona_id": "bull_attack", "display_name": "支持理由", "archetype_label": "走势与板块",
         "stance": "待验证" if allow else "先观察", "view": support},
        {"persona_id": "bear_defense", "display_name": "反方检查", "archetype_label": "失效条件",
         "stance": "有风险提示" if vetoes else "核对反证", "view": challenge},
    ]


def _build_structured_verdict_card(market_gate: Row, stock_dossier: Row | None, matched_picks: list[Row]) -> Row:
    row = stock_dossier or {}
    vetoes = market_gate.get("hard_vetoes") or []
    stance = "回避" if vetoes else "观望"
    if row:
        ma5 = _price(row, "ma5") if _has_price(row) else None
        ma10 = _price(row, "ma10") if _has_price(row) else None
        trigger = f"观察收盘与五日线 {ma5:.2f} 元的相对位置" if ma5 else "日线样本暂不足"
        invalid = f"收盘低于十日线 {ma10:.2f} 元时重审趋势" if ma10 else "暂时无法确认趋势失效价"
        risk = _limits(row)
    elif matched_picks:
        pick = matched_picks[0]
        trigger = f"核对{pick.get('name') or '候选股'}与相关事件的直接关系"
        invalid = "原事件被澄清或关键依据发生变化时重新评估"
        risk = str((pick.get("risk_counterpoints") or ["需要补充与判断相反的证据"])[0])
    else:
        trigger, invalid = "等涨跌家数与板块范围确认", "观察板块跟涨范围是否缩小"
        risk = "缺少个股依据，不能据此制定个股计划"
    return {
        "stance": stance, "trigger_zone": trigger, "invalidation_rule": invalid,
        "bear_risk": "；".join(vetoes[:2]) if vetoes else risk,
    }


def _build_engine_b_four_section_reply(
    *, message: str, market_gate: Row, stock_dossier: Row | None, persona_views: list[Row],
    memories: list[Row], matched_picks: list[Row] | None = None, picking_note: str = "",
) -> str:
    """Preserve the four-section reply protocol while stating the limits of local evidence."""
    gate, row = market_gate, stock_dossier or {}
    date = str(gate.get("trade_date") or "日期待核")
    index = gate.get("index_regime") or "指数待确认"
    limits = gate.get("hard_vetoes") or []
    lines = [f"### 【天时定调】{date} · {_stage(gate)} · {index}"]
    if gate.get("market_known") is False:
        lines.append("- 当日情绪依据不足，暂不判断仓位。")
    else:
        lines.append(f"- 研究规则上限为总仓 {_cap(gate)}，单只 {_cap(gate, 'single_pos_cap_pct')}。")
    if row:
        lines.append("- " + _daily_line(row))
        if _has_price(row) and (details := _signals(row)):
            lines.append("- " + details)
        if row.get("as_of") and row["as_of"] != date:
            lines.append("- 个股和市场资料日期不一致，暂停合并判断。")
    lines.extend(["", "### 【主派研判】"])
    if picking_note and not matched_picks:
        lines.append(f"- {picking_note}")
    for pick in (matched_picks or [])[:3]:
        lines.append(f"- **{pick.get('name') or '候选股'}** {pick.get('conviction_summary') or '缺少具体依据'}")
    if persona_views:
        lines.append("- " + persona_views[0]["view"])
    if memories:
        lines.append(f"- **复盘参考** {memories[0].get('title') or ''} · {memories[0].get('lesson_text') or ''}")
    lines.extend(["", "### 【流派分歧】"])
    if len(persona_views) > 1:
        lines.append("- " + persona_views[1]["view"])
    else:
        lines.append("- 反方检查尚未完成。")
    lines.extend(["", "### 【风控红线】"])
    if limits:
        lines.extend("- " + str(item) for item in limits[:3])
    elif row:
        lines.append("- " + _build_structured_verdict_card(gate, row, [])["invalidation_rule"] + "。")
    else:
        lines.append("- 暂未核对个股资金与事件，不能从市场阶段直接推断个股风险。")
    if any(k in message for k in ("买点", "止损", "低吸", "计划", "提醒")):
        lines.append("- 讨论中的价位只用于验证假设。计划和提醒须由你逐项确认。")
    return "\n".join(lines)
