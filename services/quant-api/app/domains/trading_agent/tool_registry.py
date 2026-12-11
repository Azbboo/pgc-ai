"""Standardized Multi-Market Tool Registry for the ReAct Trading Agent (ADR-005 / R3).

Provides 7 read-only evidence tools + 4 Human-in-the-Loop proposal tools scoped strictly by
`(market, asset_class)` and `user_id` isolation. Proposal tools validate ticker/strategy
whitelists and Layer-1 risk caps before creating PENDING records in `agent_proposals`.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.domains.trading_agent.tool_readers import (
    exec_auction_snapshot,
    exec_sector_echelon,
    exec_sector_resonance_radar,
    exec_stock_full_dossier,
    exec_strategy_arena_signals,
    exec_user_clips_and_memories,
    exec_user_portfolio_and_plan,
)
from app.domains.trading_agent.tool_schemas import (
    ARB_RULE_CN_LABELS,
    RULE_TYPE_CN_LABELS,
    TOOL_DISPLAY_LABELS,
    get_openai_tool_schemas,
    humanize_arb_rule_id,
)
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def infer_symbol_from_text(db: DuckDBClient, text: str) -> str:
    """Detect a 6-digit A-share code or exact stock name inside free-form user chat text."""
    clean = (text or "").strip()
    if not clean:
        return ""
    m = re.search(r"(?<!\d)((?:00|30|60|68|43|83|87|92)\d{4})(?:\.(?:SZ|SH|BJ))?(?!\d)", clean, re.IGNORECASE)
    if m:
        norm = normalize_symbol(m.group(0))
        if norm:
            exists = db.fetchone_dict("SELECT symbol FROM stock_directory WHERE UPPER(symbol) = ?", [norm.upper()])
            if exists:
                return str(exists["symbol"])
    try:
        rows = db.fetchall_dicts("SELECT symbol, name FROM stock_directory WHERE LENGTH(TRIM(name)) >= 2")
        best_sym = ""
        best_len = 0
        for r in rows:
            nm = str(r.get("name") or "").strip().replace(" ", "")
            if len(nm) >= 2 and nm in clean and len(nm) > best_len:
                best_sym = str(r["symbol"])
                best_len = len(nm)
        return normalize_symbol(best_sym) if best_sym else ""
    except Exception:
        return ""


def _verify_whitelist_and_anchor(db: DuckDBClient, symbol: str) -> dict[str, Any] | None:
    sym = normalize_symbol(symbol)
    if not sym:
        return None
    row = db.fetchone_dict("SELECT symbol, name, industry FROM stock_directory WHERE UPPER(symbol) = ?", [sym.upper()])
    if not row:
        return None
    try:
        k = get_universal_kline(db, sym, period="day", range_key="3m")
        q = k.get("quote") or {}
    except Exception:
        q = {}
    price = safe_float(q.get("price"), 0.0)
    ma5 = safe_float(q.get("ma5"), price)
    ma10 = safe_float(q.get("ma10"), price)
    return {
        "symbol": sym,
        "name": str(row["name"]),
        "industry": str(row.get("industry") or ""),
        "price": round(price, 2),
        "ma5": round(ma5, 2),
        "ma10": round(ma10, 2),
        "strike_low": round(min(price, ma5) * 0.985, 2) if price > 0 else 0.0,
        "strike_high": round(max(ma5, price * 1.005), 2) if price > 0 else 0.0,
        "stop_price": round(min(ma10 * 0.96, price * 0.93), 2) if price > 0 else 0.0,
    }


def create_validated_proposal(
    db: DuckDBClient,
    *,
    run_id: str,
    user_id: str,
    proposal_type: str,
    symbol: str,
    title: str,
    rationale: str,
    payload: dict[str, Any],
    market_gate: dict[str, Any],
    brief_id: str = "",
) -> dict[str, Any]:
    """Create a Layer-1 risk-checked PENDING action proposal (never writes directly to trade tables)."""
    if not user_id.strip() and proposal_type != "STRATEGY_EVOLUTION":
        return {"blocked": True, "reason": "需登录后才能生成个人行动提案"}

    clean_payload = dict(payload)
    name = str(clean_payload.get("name") or "")
    norm_sym = ""
    owner_uid = "" if proposal_type == "STRATEGY_EVOLUTION" else user_id.strip()

    if proposal_type == "STRATEGY_EVOLUTION":
        sid = str(clean_payload.get("strategy_id") or "").strip()
        if sid not in STRATEGY_BY_ID:
            return {"blocked": True, "reason": f"未知策略标识 {sid}，仅允许对已注册策略提交影子进化提案"}
        spec = STRATEGY_BY_ID[sid]
        name = str(spec["name"])
        raw_params = clean_payload.get("proposed_params")
        if not isinstance(raw_params, dict) or not raw_params:
            return {"blocked": True, "reason": "策略进化提案必须包含明确的 proposed_params 参数调整项"}
        clean_payload["strategy_id"] = sid
        clean_payload["strategy_name"] = name
        clean_payload["proposed_version_tag"] = str(clean_payload.get("proposed_version_tag") or "v-shadow")[:24]
    elif proposal_type in ("BATTLE_PLAN_UPSERT", "MONITOR_RULE_CREATE", "RISK_BOOK_PLAN"):
        anchor = _verify_whitelist_and_anchor(db, symbol)
        if not anchor or anchor["price"] <= 0:
            return {"blocked": True, "reason": f"标的 {symbol} 未通过站内白名单或真实行情校验，已拦截提案"}
        norm_sym = anchor["symbol"]
        name = anchor["name"]

        if proposal_type in ("BATTLE_PLAN_UPSERT", "RISK_BOOK_PLAN") and not market_gate.get("allow_new_buy", True):
            return {
                "blocked": True,
                "reason": f"触发风控红线（{humanize_arb_rule_id(str(market_gate.get('arbitration_rule_id') or ''))}）：当前周期禁止新建进攻买点提案",
            }

        pos_cap = int(market_gate.get("single_pos_cap_pct") or market_gate.get("position_cap_pct") or 20)
        req_pct = int(safe_float(clean_payload.get("planned_pct"), min(15, pos_cap)))
        clean_payload["planned_pct"] = max(5, min(req_pct, pos_cap))

        if proposal_type in ("BATTLE_PLAN_UPSERT", "RISK_BOOK_PLAN"):
            px = anchor["price"]
            s_low = safe_float(clean_payload.get("strike_low"), anchor["strike_low"])
            s_high = safe_float(clean_payload.get("strike_high"), anchor["strike_high"])
            stop = safe_float(clean_payload.get("stop_price"), anchor["stop_price"])
            if abs(s_low - px) / max(px, 0.01) > 0.25 or s_low <= 0:
                s_low = anchor["strike_low"]
            if abs(s_high - px) / max(px, 0.01) > 0.25 or s_high < s_low:
                s_high = anchor["strike_high"]
            if stop <= 0 or stop >= s_low or abs(stop - px) / max(px, 0.01) > 0.30:
                stop = anchor["stop_price"]
            target_px = safe_float(clean_payload.get("target_price"), round(max(s_high, px) * 1.10, 2))
            if target_px <= s_low or abs(target_px - px) / max(px, 0.01) > 0.45:
                target_px = round(max(s_high, px) * 1.10, 2)
            clean_payload.update(
                {
                    "symbol": norm_sym,
                    "name": name,
                    "strike_low": round(s_low, 2),
                    "strike_high": round(s_high, 2),
                    "stop_price": round(stop, 2),
                    "target_price": round(target_px, 2),
                    "ref_price": px,
                }
            )
        elif proposal_type == "MONITOR_RULE_CREATE":
            th = safe_float(clean_payload.get("threshold"), anchor["stop_price"])
            if th <= 0:
                th = anchor["stop_price"] or anchor["price"]
            clean_payload.update({"symbol": norm_sym, "name": name, "threshold": round(th, 2)})

    pid = f"prop_{uuid.uuid4().hex[:12]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    expires = now + timedelta(hours=24)
    risk_check = {
        "passed": True,
        "arbitration_rule_id": market_gate.get("arbitration_rule_id", ""),
        "emotion_stage": market_gate.get("emotion_stage", ""),
        "position_cap_pct": market_gate.get("position_cap_pct", 25),
    }

    db.execute(
        """
        INSERT INTO agent_proposals (
            proposal_id, run_id, brief_id, user_id, market, asset_class, symbol, name,
            proposal_type, title, rationale, payload_json, risk_check_json, status,
            target_ref_id, expires_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            pid,
            run_id,
            brief_id,
            owner_uid,
            "CN_A",
            "EQUITY",
            norm_sym or symbol[:32],
            name[:32],
            proposal_type,
            title[:160],
            rationale[:1150],
            json.dumps(clean_payload, ensure_ascii=False),
            json.dumps(risk_check, ensure_ascii=False),
            "PENDING",
            "",
            expires,
            now,
        ],
    )
    return {
        "proposal_id": pid,
        "proposal_type": proposal_type,
        "symbol": norm_sym or symbol,
        "name": name,
        "title": title[:160],
        "rationale": rationale[:600],
        "payload": clean_payload,
        "risk_check": risk_check,
        "status": "PENDING",
    }


def execute_tool_call(
    db: DuckDBClient,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    user_id: str,
    run_id: str,
    market_gate: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Execute one registered tool safely and return (compact_result, optional_created_proposal)."""
    if tool_name == "get_market_regime_and_gate":
        return market_gate, None

    if tool_name == "get_stock_full_dossier":
        sym = normalize_symbol(str(arguments.get("symbol") or ""))
        if not sym:
            return {"error": "无效股票代码"}, None
        try:
            return exec_stock_full_dossier(db, sym, user_id), None
        except Exception as exc:
            return {"error": f"查数失败: {exc}"}, None

    if tool_name == "get_auction_snapshot":
        return exec_auction_snapshot(db, arguments), None

    if tool_name == "get_sector_echelon_and_anomalies":
        return exec_sector_echelon(db, arguments), None

    if tool_name == "get_sector_resonance_radar":
        try:
            return exec_sector_resonance_radar(db, arguments), None
        except Exception as exc:
            return {"error": f"双引擎板块共振读取失败: {exc}"}, None

    if tool_name == "get_strategy_arena_signals":
        try:
            return exec_strategy_arena_signals(db, arguments), None
        except Exception as exc:
            return {"error": f"策略赛马信号读取失败: {exc}"}, None

    if tool_name == "get_user_portfolio_and_plan":
        return exec_user_portfolio_and_plan(db, user_id), None

    if tool_name == "search_user_clips_and_memories":
        stage = str(arguments.get("emotion_stage") or market_gate.get("emotion_stage") or "")
        return exec_user_clips_and_memories(db, user_id, stage), None

    if tool_name == "propose_battle_plan_action":
        sym = str(arguments.get("symbol") or "")
        prop = create_validated_proposal(
            db,
            run_id=run_id,
            user_id=user_id,
            proposal_type="BATTLE_PLAN_UPSERT",
            symbol=sym,
            title=f"明日作战计划建议 · {sym}",
            rationale=str(arguments.get("rationale") or "结合当前周期与量价结构建议关注回踩低吸"),
            payload=dict(arguments),
            market_gate=market_gate,
        )
        return prop, (None if prop.get("blocked") else prop)

    if tool_name == "propose_monitor_rule_action":
        sym = str(arguments.get("symbol") or "")
        rt = str(arguments.get("rule_type") or "STOP_LOSS")
        rt_cn = RULE_TYPE_CN_LABELS.get(rt, "关键价位提醒")
        prop = create_validated_proposal(
            db,
            run_id=run_id,
            user_id=user_id,
            proposal_type="MONITOR_RULE_CREATE",
            symbol=sym,
            title=f"盯盘规则建议 · {sym}（{rt_cn}）",
            rationale=str(arguments.get("note") or "自动配套关键价位风控提醒"),
            payload=dict(arguments),
            market_gate=market_gate,
        )
        return prop, (None if prop.get("blocked") else prop)

    if tool_name == "propose_risk_book_slot":
        sym = str(arguments.get("symbol") or "")
        prop = create_validated_proposal(
            db,
            run_id=run_id,
            user_id=user_id,
            proposal_type="RISK_BOOK_PLAN",
            symbol=sym,
            title=f"风控账本分仓槽位建议 · {sym}",
            rationale=str(arguments.get("rationale") or "按当前情绪仓位上限预留单票进攻槽位与止损红线"),
            payload=dict(arguments),
            market_gate=market_gate,
        )
        return prop, (None if prop.get("blocked") else prop)

    if tool_name == "propose_strategy_evolution_shadow":
        sid = str(arguments.get("strategy_id") or "").strip()
        title = str(arguments.get("title") or f"{sid} 参数影子优化建议").strip()
        prop = create_validated_proposal(
            db,
            run_id=run_id,
            user_id="",
            proposal_type="STRATEGY_EVOLUTION",
            symbol="",
            title=title,
            rationale=str(arguments.get("rationale") or "基于近期回测与实盘账本归因建议先入影子池跟测"),
            payload=dict(arguments),
            market_gate=market_gate,
        )
        return prop, (None if prop.get("blocked") else prop)

    return {"error": f"未知工具: {tool_name}"}, None


__all__ = [
    "ARB_RULE_CN_LABELS",
    "RULE_TYPE_CN_LABELS",
    "TOOL_DISPLAY_LABELS",
    "create_validated_proposal",
    "execute_tool_call",
    "get_openai_tool_schemas",
    "humanize_arb_rule_id",
    "infer_symbol_from_text",
]
