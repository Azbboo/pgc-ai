"""Only explicit member requests can create reviewable action drafts."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.tool_registry import create_validated_proposal
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
# The model may look up observations but has no authority to produce persistent changes.
READERS = frozenset({
    "search_live_catalysts", "get_market_regime_and_gate", "get_stock_full_dossier", "get_stock_chan_structure", "get_auction_snapshot",
    "get_sector_echelon_and_anomalies", "get_sector_resonance_radar", "get_strategy_arena_signals",
})
NUMBER = r"(\d{1,6}(?:\.\d{1,2})?)"
RULES = (
    (r"(?:股价)?(?:跌破|跌到|跌至|回落到|低于|不高于|<=|≤)" + NUMBER + "元?", "PRICE_BELOW", "跌至"),
    (r"(?:止损线?|防守价)(?:设为|为|在|跌破|<=|≤)?" + NUMBER + "元?", "STOP_LOSS", "防守价"),
    (r"(?:股价)?(?:涨到|涨至|突破|高于|不低于|>=|≥)" + NUMBER + "元?", "PRICE_ABOVE", "涨至"),
    (r"涨幅(?:超过|达到|不低于|大于|>=|≥)?" + NUMBER + "%", "PCT_SURGE", "涨幅达到"),
    (r"量比(?:超过|达到|不低于|大于|>=|≥)?" + NUMBER + "倍?", "VOL_SPIKE", "量比达到"),
)


def _strip_symbol(text: str, symbol: str, name: str) -> str:
    for prefix in (symbol.upper(), name.upper(), symbol[:6]):
        if prefix and text.startswith(prefix):
            return text[len(prefix):].removeprefix("的")
    return text


def request(message: str, symbol: str, stock: Row) -> tuple[str, str, Row] | None:
    """Match a whole instruction. Questions, quotations and negations remain plain conversation."""
    text = unicodedata.normalize("NFKC", message).upper().strip()
    text = re.sub(r"\s|,(?!\d)", "", text).rstrip("。!")
    text = re.sub(r"^(?:请)?(?:帮我|给我)?(?:为|针对|当|如果)?", "", text)
    name = str(stock.get("name") or "")
    text = _strip_symbol(text, symbol, name)
    create = re.match(r"^(生成|制定|做一份|拟定|起草|建立|创建|设置|添加|新建|设一个|设个)(?:一份|一个|个)?", text)
    if create:
        text = _strip_symbol(text[create.end():], symbol, name)
        plan = re.fullmatch(
            r"(?:明日|明天)?(独立|五格|分仓|作战|观察|低吸|交易)?(?:计划|预案)(?:建议|提案|草稿)?"
            r"(?:(?:计划)?(?:仓位|比例)(?:为|设为)?" + NUMBER + r"%)?", text,
        )
        if plan:
            kind = "RISK_BOOK_PLAN" if plan[1] in {"五格", "分仓"} else "BATTLE_PLAN_UPSERT"
            return kind, "五格计划" if kind == "RISK_BOOK_PLAN" else "独立预案", (
                {"planned_pct": float(plan[2])} if plan[2] else {}
            )
        if text in ("止损提醒", "防守价提醒", "止损预警", "止损提醒提案"):
            line = observed(stock.get("ma10"), positive=True)
            if not line:
                raise ValueError("缺少有效的十日线，请写明提醒价位")
            return "MONITOR_RULE_CREATE", "防守价提醒", {
                "rule_type": "STOP_LOSS", "threshold": round(line * .96, 2),
                "method": "按十日线的 96% 估算提醒价，仅作观察。",
            }
    notify = re.search(r"(?:时)?(?:提醒我|通知我|提醒|通知|预警)$", text)
    if not notify:
        return None
    phrase = text[:notify.start()]
    for pattern, rule, label in RULES:
        match = re.fullmatch(pattern, phrase)
        if match:
            amount = float(match[1])
            unit = {"PCT_SURGE": "%", "VOL_SPIKE": " 倍"}.get(rule, " 元")
            return "MONITOR_RULE_CREATE", f"{label} {amount:g}{unit} 提醒", {
                "rule_type": rule, "threshold": amount, "method": "按问题中明确指定的阈值提醒。",
            }
    if create and not re.search("不要|不用|暂不|取消|关闭|暂停|如何|怎么|为什么|能否|是否", text):
        raise ValueError("未识别出单一提醒条件，请写明方向和数值，例如“涨幅达到 3% 提醒我”")
    return None


def prepare(
    db: DuckDBClient, owner: str, run_id: str, message: str, symbol: str, stock: Row | None, gate: Row,
) -> tuple[Row | None, str]:
    try:
        action = request(message, symbol, stock or {})
    except ValueError as exc:
        return None, str(exc)
    if not action:
        return None, ""
    if not owner or owner == "user-demo-trader":
        return None, "请先登录个人账户"
    if not symbol or not stock or stock.get("symbol") != symbol:
        return None, "请先选定一只股票，再生成建议"
    if not stock.get("quote_available") or stock.get("as_of") != gate.get("trade_date"):
        return None, "没有同日的个股行情，未生成建议"
    kind, intent, args = action
    rationale = str(args.get("method") or "依据日线和个人上限起草，估算价位仅用于情景核验。")
    result = create_validated_proposal(
        db, run_id=run_id, user_id=owner, proposal_type=kind, symbol=symbol,
        title=f"{stock.get('name') or symbol[:6]} · {intent}", rationale=rationale,
        payload=args, market_gate=gate,
    )
    if result.get("blocked"):
        return None, result["reason"]
    return result, "建议已起草，等待你核对并确认。"
