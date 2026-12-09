"""Standardized Multi-Market Tool Registry for the ReAct Trading Agent (ADR-005).

Provides 7 read-only evidence tools + 2 Human-in-the-Loop proposal tools scoped strictly by
`(market, asset_class)` and `user_id` isolation. Proposal tools validate ticker whitelists
and Layer-1 risk caps before creating PENDING records in `agent_proposals`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.services.intel_service import get_stock_intel_dossier
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

ARB_RULE_CN_LABELS: dict[str, str] = {
    "ARB_01_BEAR_OR_EBB_LOCKDOWN": "退潮破位防守纪律",
    "ARB_02_CLIMAX_SELL_CONSENSUS": "高潮一致兑现纪律",
    "ARB_03_FREEZE_OBSERVE_AND_PREPARE": "冰点轻仓观察纪律",
    "ARB_04_MAIN_UP_SMALL_MID_CAPITAL": "主升核心进攻纪律",
    "ARB_05_MAIN_UP_LARGE_CAPITAL": "主升中军趋势纪律",
}

TOOL_DISPLAY_LABELS: dict[str, str] = {
    "get_market_regime_and_gate": "核验大盘情绪周期与仓位水位",
    "get_stock_full_dossier": "调取个股量价、筹码峰与龙虎榜席位",
    "get_auction_snapshot": "调取09:25集合竞价强度、封单变化与题材热度",
    "get_sector_echelon_and_anomalies": "扫描板块涨停梯队与盘面异动",
    "get_user_portfolio_and_plan": "核对个人自选与明日作战池持仓",
    "search_user_clips_and_memories": "检索历史同周期复盘得失教训",
    "propose_battle_plan_action": "生成明日低吸与止损作战提案",
    "propose_monitor_rule_action": "生成盘中关键价位盯盘提醒提案",
}

RULE_TYPE_CN_LABELS: dict[str, str] = {
    "PRICE_BELOW": "到价低吸",
    "PRICE_ABOVE": "突破追击",
    "STOP_LOSS": "破位止损",
    "PCT_SURGE": "盘中急拉",
    "VOL_SPIKE": "放量异动",
}


def humanize_arb_rule_id(rule_id: str) -> str:
    return ARB_RULE_CN_LABELS.get(str(rule_id or "").strip(), "盘面仓位风控纪律")


def infer_symbol_from_text(db: DuckDBClient, text: str) -> str:
    """Detect a 6-digit A-share code or exact stock name inside free-form user chat text."""
    import re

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


def get_openai_tool_schemas(market: str = "CN_A") -> list[dict[str, Any]]:
    """OpenAI-compatible tool specifications exposed to Layer-2 ReAct Trading Advisor."""
    if market != "CN_A":
        # Phase 2 US Options tools placeholder preserving clean contract
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": "get_market_regime_and_gate",
                "description": "获取当前A股情绪周期阶段、指数体制、仲裁规则(ARB_01~05)与硬仓位上限",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stock_full_dossier",
                "description": "获取指定A股标的的真实K线均线、MACD、筹码密集峰、5/10日涨幅、龙虎榜买卖席位、题材资金流、竞价快照、人气拥挤度与异动安全上限价",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "6位股票代码或标准代码如600519.SH"}},
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_auction_snapshot",
                "description": "获取09:25早盘集合竞价全市场精选、主线题材竞价强度或指定个股竞价涨幅/封单/AI综合评分",
                "parameters": {
                    "type": "object",
                    "properties": {"symbol": {"type": "string", "description": "可选股票代码，留空则返回全市场早盘强题材与高分候选"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sector_echelon_and_anomalies",
                "description": "获取当日板块涨停梯队活口数量与最新催化情报摘要",
                "parameters": {
                    "type": "object",
                    "properties": {"industry": {"type": "string", "description": "可选板块或行业关键字"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_user_portfolio_and_plan",
                "description": "读取当前登录用户的自选、明日作战计划与仓位槽位（仅限本人数据）",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_user_clips_and_memories",
                "description": "检索相关历史复盘错题教训卡（公共+本人）与本人复盘剪报",
                "parameters": {
                    "type": "object",
                    "properties": {"emotion_stage": {"type": "string", "description": "情绪阶段如主升/退潮/混沌"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_battle_plan_action",
                "description": "生成一条待用户审批的明日作战计划提案（不直接修改业务表，自动受风控仓位上限约束）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "strike_low": {"type": "number"},
                        "strike_high": {"type": "number"},
                        "stop_price": {"type": "number"},
                        "planned_pct": {"type": "integer"},
                        "rationale": {"type": "string"},
                    },
                    "required": ["symbol", "rationale"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_monitor_rule_action",
                "description": "生成一条待用户审批的盘中盯盘预警规则提案（回踩低吸/止损/放量突破）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "rule_type": {
                            "type": "string",
                            "enum": ["PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"],
                        },
                        "threshold": {"type": "number"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "rule_type", "threshold"],
                },
            },
        },
    ]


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

    if proposal_type in ("BATTLE_PLAN_UPSERT", "MONITOR_RULE_CREATE", "RISK_BOOK_PLAN"):
        anchor = _verify_whitelist_and_anchor(db, symbol)
        if not anchor or anchor["price"] <= 0:
            return {"blocked": True, "reason": f"标的 {symbol} 未通过站内白名单或真实行情校验，已拦截提案"}
        norm_sym = anchor["symbol"]
        name = anchor["name"]

        # Layer-1 hard veto check for new buy plans
        if proposal_type == "BATTLE_PLAN_UPSERT" and not market_gate.get("allow_new_buy", True):
            return {
                "blocked": True,
                "reason": f"触发风控红线（{humanize_arb_rule_id(str(market_gate.get('arbitration_rule_id') or ''))}）：当前周期禁止新建进攻买点提案",
            }

        # Clamp position size & anchor prices against hallucination
        pos_cap = int(market_gate.get("single_pos_cap_pct") or market_gate.get("position_cap_pct") or 20)
        req_pct = int(safe_float(clean_payload.get("planned_pct"), min(15, pos_cap)))
        clean_payload["planned_pct"] = max(5, min(req_pct, pos_cap))

        if proposal_type == "BATTLE_PLAN_UPSERT":
            px = anchor["price"]
            s_low = safe_float(clean_payload.get("strike_low"), anchor["strike_low"])
            s_high = safe_float(clean_payload.get("strike_high"), anchor["strike_high"])
            stop = safe_float(clean_payload.get("stop_price"), anchor["stop_price"])
            # Prevent wild hallucinated prices (>25% away from real price)
            if abs(s_low - px) / max(px, 0.01) > 0.25 or s_low <= 0:
                s_low = anchor["strike_low"]
            if abs(s_high - px) / max(px, 0.01) > 0.25 or s_high < s_low:
                s_high = anchor["strike_high"]
            if stop <= 0 or stop >= s_low or abs(stop - px) / max(px, 0.01) > 0.30:
                stop = anchor["stop_price"]
            clean_payload.update(
                {
                    "symbol": norm_sym,
                    "name": name,
                    "strike_low": round(s_low, 2),
                    "strike_high": round(s_high, 2),
                    "stop_price": round(stop, 2),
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
            user_id.strip(),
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
            k = get_universal_kline(db, sym, period="day", range_key="3m")
            q = k.get("quote") or {}
            bars = k.get("bars") or []
            chip_bins = k.get("chip_bins") or []
            peak_chip = round(safe_float(max(chip_bins, key=lambda b: b.get("weight", 0))["price"], 0.0), 2) if chip_bins else q.get("price")
            c_now = safe_float(q.get("price"), 0.0)
            ret_5d = round(((c_now / safe_float(bars[-6]["close"], 1.0)) - 1.0) * 100.0, 2) if len(bars) >= 6 and safe_float(bars[-6].get("close")) > 0 else 0.0
            ret_10d = round(((c_now / safe_float(bars[-11]["close"], 1.0)) - 1.0) * 100.0, 2) if len(bars) >= 11 and safe_float(bars[-11].get("close")) > 0 else 0.0

            dossier = get_stock_intel_dossier(db, sym, user_id=user_id)
            lhb_full = dossier.get("lhb") or {}
            lhb = lhb_full.get("latest") or {}
            crowd = dossier.get("crowding") or {}
            anom = dossier.get("anomaly") or {}
            cats = [
                {"title": c.get("title"), "strength": c.get("strength")}
                for c in (dossier.get("catalysts") or [])[:3]
                if isinstance(c, dict)
            ]
            theme_flow = db.fetchall_dicts(
                """
                SELECT f.theme_name, f.pct_chg, f.mf_net_yi, f.cum_5d_pct, f.zt_cnt
                FROM theme_kpl_members m
                JOIN theme_daily_flow f ON f.trade_date = m.trade_date AND f.theme_code = m.theme_code
                WHERE UPPER(m.symbol) = ?
                ORDER BY f.trade_date DESC, f.mf_net_yi DESC
                LIMIT 3
                """,
                [sym.upper()],
            )
            auc_row = db.fetchone_dict(
                """
                SELECT a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct, a.auc_net, a.kp_nuke_flag,
                       f.seal_state, f.ztwme_0920, f.ztwme_0925
                FROM daily_auction a
                LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
                WHERE UPPER(a.symbol) = ?
                ORDER BY a.trade_date DESC LIMIT 1
                """,
                [sym.upper()],
            )
            return {
                "symbol": sym,
                "name": k.get("name"),
                "industry": k.get("industry"),
                "price": q.get("price"),
                "pct_chg": q.get("pctChg"),
                "vol_mult": q.get("volMult"),
                "turnover_yi": q.get("turnoverYi"),
                "ma5": q.get("ma5"),
                "ma10": q.get("ma10"),
                "ma20": q.get("ma20"),
                "ma60": q.get("ma60"),
                "dif": q.get("dif"),
                "dea": q.get("dea"),
                "macd": q.get("macd"),
                "peak_chip_price": peak_chip,
                "ret_5d": ret_5d,
                "ret_10d": ret_10d,
                "crowd_label": crowd.get("signal_label"),
                "crowd_score": crowd.get("crowd_score"),
                "lhb_profile": lhb.get("seat_profile"),
                "lhb_net_yi": lhb.get("net_yi"),
                "lhb_buy_seats": (lhb_full.get("buy_seats") or [])[:3],
                "lhb_sell_seats": (lhb_full.get("sell_seats") or [])[:3],
                "catalysts": cats,
                "anomaly_risk": anom.get("risk_level"),
                "anomaly_room_pct": anom.get("room_to_trigger_pct"),
                "t1_safe_cap_price": anom.get("t1_safe_cap_price"),
                "dev_10d_pct": anom.get("dev_10d_pct"),
                "dev_30d_pct": anom.get("dev_30d_pct"),
                "theme_flow": theme_flow,
                "auction_snapshot": auc_row or {},
            }, None
        except Exception as exc:
            return {"error": f"查数失败: {exc}"}, None

    if tool_name == "get_auction_snapshot":
        raw_sym = str(arguments.get("symbol") or "").strip()
        if raw_sym:
            sym = normalize_symbol(raw_sym)
            row = db.fetchone_dict(
                """
                SELECT CAST(a.trade_date AS VARCHAR) AS trade_date, UPPER(a.symbol) AS symbol, a.name,
                       a.m_price, a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct,
                       a.auc_net, a.kp_nuke_flag, f.seal_state, f.ztwme_0920, f.ztwme_0925
                FROM daily_auction a
                LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
                WHERE UPPER(a.symbol) = ?
                ORDER BY a.trade_date DESC LIMIT 1
                """,
                [sym.upper()],
            )
            cand = db.fetchone_dict(
                """
                SELECT strategy_tags_json, hunter_score, sector_name, sector_score, dual_ai_prob, verdict_tier, dual_veto
                FROM auction_candidates_daily
                WHERE UPPER(symbol) = ?
                ORDER BY trade_date DESC LIMIT 1
                """,
                [sym.upper()],
            )
            return {"symbol": sym, "auction": row or {}, "matrix_candidate": cand or {}}, None
        top_themes = db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS trade_date, theme_name, sector_score, strong_cnt, stock_count, auc_net
            FROM theme_auction_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM theme_auction_daily)
            ORDER BY sector_score DESC, auc_net DESC LIMIT 6
            """
        )
        top_cands = db.fetchall_dicts(
            """
            SELECT symbol, name, hunter_score, dual_ai_prob, sector_name, sector_score, seal_state, verdict_tier
            FROM auction_candidates_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM auction_candidates_daily)
            ORDER BY dual_ai_prob DESC, hunter_score DESC LIMIT 8
            """
        )
        return {"top_themes": top_themes, "top_candidates": top_cands}, None

    if tool_name == "get_sector_echelon_and_anomalies":
        ind = str(arguments.get("industry") or "").strip()
        latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM limit_pool_history")
        if latest_td:
            if ind:
                rows = db.fetchall_dicts(
                    """
                    SELECT d.industry, COUNT(*) AS zt_cnt
                    FROM limit_pool_history lp
                    JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
                    WHERE lp.trade_date = ? AND lp.limit_type = 'u' AND lp.is_break = FALSE
                      AND d.industry LIKE ?
                    GROUP BY d.industry ORDER BY zt_cnt DESC LIMIT 8
                    """,
                    [latest_td, f"%{ind}%"],
                )
            else:
                rows = db.fetchall_dicts(
                    """
                    SELECT d.industry, COUNT(*) AS zt_cnt
                    FROM limit_pool_history lp
                    JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
                    WHERE lp.trade_date = ? AND lp.limit_type = 'u' AND lp.is_break = FALSE
                    GROUP BY d.industry ORDER BY zt_cnt DESC LIMIT 8
                    """,
                    [latest_td],
                )
        else:
            rows = []
        theme_flows = db.fetchall_dicts(
            """
            SELECT theme_name, pct_chg, mf_net_yi, cum_5d_pct, zt_cnt
            FROM theme_daily_flow
            WHERE trade_date = (SELECT MAX(trade_date) FROM theme_daily_flow)
            ORDER BY mf_net_yi DESC LIMIT 6
            """
        )
        return {"trade_date": str(latest_td or ""), "top_sectors": rows, "top_theme_flows": theme_flows}, None

    if tool_name == "get_user_portfolio_and_plan":
        if not user_id.strip():
            return {"authenticated": False, "watchlist": [], "research_pool": []}, None
        wl = db.fetchall_dicts(
            "SELECT symbol, group_name, origin_type FROM user_watchlists WHERE user_id = ? LIMIT 15",
            [user_id],
        )
        rp = db.fetchall_dicts(
            """
            SELECT p.symbol, p.name, p.ai_grade, p.strike_low, p.strike_high, p.stop_price,
                   COALESCE(m.plan_status, 'READY') AS plan_status
            FROM user_research_pool p
            LEFT JOIN user_battle_plan_meta m ON m.user_id = p.user_id AND UPPER(m.symbol) = UPPER(p.symbol)
            WHERE p.user_id = ?
            ORDER BY p.analyzed_at DESC LIMIT 12
            """,
            [user_id],
        )
        return {"authenticated": True, "watchlist": wl, "research_pool": rp}, None

    if tool_name == "search_user_clips_and_memories":
        stage = str(arguments.get("emotion_stage") or market_gate.get("emotion_stage") or "")
        mems = db.fetchall_dicts(
            """
            SELECT memory_id, scope, lesson_type, emotion_stage, persona_id, title, lesson_text, weight
            FROM agent_episodic_memories
            WHERE is_active = TRUE
              AND (scope = 'PLATFORM' OR (scope = 'USER' AND user_id = ?))
            ORDER BY CASE WHEN emotion_stage = ? THEN 0 ELSE 1 END, weight DESC, created_at DESC
            LIMIT 4
            """,
            [user_id.strip(), stage],
        )
        clips = (
            db.fetchall_dicts(
                "SELECT title, ai_summary AS summary, author_name FROM intel_clips WHERE user_id = ? ORDER BY created_at DESC LIMIT 3",
                [user_id.strip()],
            )
            if user_id.strip()
            else []
        )
        return {"memories": mems, "personal_clips": clips}, None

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

    return {"error": f"未知工具: {tool_name}"}, None
