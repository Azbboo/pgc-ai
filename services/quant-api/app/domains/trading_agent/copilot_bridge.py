"""Unified AI Bridge uniting RightCopilotPane (`agent_service`) with Layer-1 Gate, Playbooks & Memory."""

from __future__ import annotations

import json
from typing import Any

from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.domains.sector.super_sectors import resolve_super_sector_for_industry
from app.domains.trading_agent.funnel_engine import get_current_market_gate
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.domains.trading_agent.playbook_loader import format_playbooks_prompt_block
from app.domains.trading_agent.tool_registry import humanize_arb_rule_id
from app.engines.unified_selection import evaluate_unified_stock
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _load_sector_resonance_summary(db: DuckDBClient, trade_date: str | None = None) -> dict[str, Any]:
    """Safely load Top 5 emerging/fermenting super-sectors + crowded warnings for AI grounding."""
    try:
        board = get_dual_engine_sector_board(db, level="SUPER", trade_date=trade_date, limit=12)
        focus = [
            {
                "板块": s.get("sector_name"),
                "阶段": s.get("lifecycle_label"),
                "共振分": s.get("resonance_score"),
                "红盘率": f"{safe_float(s.get('red_ratio_pct')):.0f}%",
                "5日超额": f"{safe_float(s.get('rs_5d_pct')):+.2f}%",
                "领涨核心": [c.get("name") for c in (s.get("core_leaders") or [])[:3]],
            }
            for s in (board.get("focus_top5") or [])[:5]
        ]
        crowded = [
            f"{s.get('sector_name')}（共振过热警示，防高位追涨）"
            for s in (board.get("sectors") or [])
            if str(s.get("lifecycle_stage") or "").upper() == "CROWDED"
        ][:3]
        return {"focus_top5": focus, "crowded_warnings": crowded, "all_rows": board.get("sectors") or []}
    except Exception:
        return {"focus_top5": [], "crowded_warnings": [], "all_rows": []}


def load_recent_agent_history(
    db: DuckDBClient,
    user_id: str,
    agent_role: str,
    symbol: str = "",
    *,
    limit: int = 6,
) -> list[dict[str, str]]:
    """Load recent chronological user/assistant pairs from `agent_messages` for multi-turn memory."""
    uid = (user_id or "").strip()
    if not uid:
        return []
    sym = (symbol or "").strip().upper()
    rows = db.fetchall_dicts(
        """
        SELECT role, content
        FROM agent_messages
        WHERE user_id = ? AND agent_role = ? AND UPPER(COALESCE(symbol, '')) = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        [uid, agent_role, sym, max(2, min(12, limit))],
    )
    out: list[dict[str, str]] = []
    for r in reversed(rows):
        role = str(r.get("role") or "")
        txt = str(r.get("content") or "").strip()[:900]
        if role in ("user", "assistant") and txt:
            out.append({"role": role, "content": txt})
    return out


def _safe_gate_snapshot(db: DuckDBClient) -> dict[str, Any]:
    try:
        return get_current_market_gate(db)
    except Exception:
        return {
            "emotion_stage": "混沌",
            "index_regime": "震荡",
            "position_cap_pct": 30,
            "single_pos_cap_pct": 25,
            "allow_new_buy": True,
            "hard_vetoes": [],
            "arbitration_rule_id": "",
        }


def _load_auction_brief(db: DuckDBClient, symbol: str) -> dict[str, Any]:
    if not symbol:
        return {}
    row = db.fetchone_dict(
        """
        SELECT a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct, a.auc_net, a.kp_nuke_flag,
               f.seal_state
        FROM daily_auction a
        LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
        WHERE UPPER(a.symbol) = ?
        ORDER BY a.trade_date DESC LIMIT 1
        """,
        [symbol.upper()],
    )
    return dict(row) if row else {}


def _load_top_memories(db: DuckDBClient, stage: str, user_id: str) -> list[dict[str, str]]:
    rows = db.fetchall_dicts(
        """
        SELECT title, lesson_text
        FROM agent_episodic_memories
        WHERE is_active = TRUE AND (scope = 'PLATFORM' OR (scope = 'USER' AND user_id = ?))
        ORDER BY CASE WHEN emotion_stage = ? THEN 0 ELSE 1 END, weight DESC, created_at DESC
        LIMIT 2
        """,
        [(user_id or "").strip(), stage],
    )
    return [{"title": str(r.get("title") or ""), "lesson": str(r.get("lesson_text") or "")[:240]} for r in rows]


def format_intel_prompt_block(ctx: dict[str, Any]) -> str:
    intel = ctx.get("intel") or {}
    if not intel:
        return ""
    parts: list[str] = []
    if intel.get("hot_rank"):
        parts.append(f"全网人气第{intel['hot_rank']}名（{intel.get('crowd_label', '')}，拥挤度{intel.get('crowd_score', 0)}分）")
    else:
        parts.append(f"舆情定性：{intel.get('crowd_label', '常态关注')}")
    if intel.get("lhb_profile"):
        parts.append(f"龙虎榜：{intel['lhb_profile']}（净额 {safe_float(intel.get('lhb_net_yi')):+.2f}亿，{intel.get('lhb_note', '')}）")
    if intel.get("anomaly_risk") in ("DANGER", "WATCH"):
        parts.append(f"监管异动：{intel.get('anomaly_note', '')}")
    if intel.get("top_catalyst"):
        parts.append(f"核心催化：{intel['top_catalyst']}")
    if intel.get("clip_count"):
        parts.append(f"已有 {intel['clip_count']} 篇社区/大V复盘剪藏提及该股")
    if intel.get("agent_summary"):
        parts.append(f"最新情报研判（{intel.get('agent_grade', '')}级）：{intel['agent_summary']}")
    return "；".join(parts)


def build_unified_stock_diagnosis(
    db: DuckDBClient,
    user_id: str,
    ctx: dict[str, Any],
    question: str,
    *,
    base_system_prompt: str,
) -> tuple[str, str]:
    """Assemble grounded prompt combining Layer-1 Gate, distilled playbooks, auction, LHB & memories."""
    base_gate = _safe_gate_snapshot(db)
    intel = ctx.get("intel") or {}
    intel_block = format_intel_prompt_block(ctx)
    sym = str(ctx.get("symbol") or "")
    stock_gate = evaluate_hard_risk_gate(
        emotion_stage=str(base_gate.get("emotion_stage") or "混沌"),
        index_regime=str(base_gate.get("index_regime") or ""),
        stock_ret_10d=safe_float(ctx.get("pctChg"), 0.0),
        anomaly_risk=str(intel.get("anomaly_risk") or "SAFE"),
        lhb_profile=str(intel.get("lhb_profile") or ""),
        auction_open_pct=safe_float(_load_auction_brief(db, sym).get("auc_pct_chg"), 0.0),
    )
    auc_brief = _load_auction_brief(db, sym)
    memories = _load_top_memories(db, str(stock_gate.get("emotion_stage") or ""), user_id)
    playbook_block = format_playbooks_prompt_block(str(stock_gate.get("emotion_stage") or ""), "stock")

    # ADR-007 Dual-Engine Sector Resonance + Trend-Track Gate & Fundamental Risk Grounding
    sec_summary = _load_sector_resonance_summary(db)
    stock_ind = str(ctx.get("industry") or "")
    sup = resolve_super_sector_for_industry(stock_ind)
    super_id = sup[0] if sup else ""
    matched_sec_row = next(
        (r for r in sec_summary.get("all_rows", []) if str(r.get("sector_code") or "") == super_id),
        None,
    )
    trend_verdict_fact: dict[str, Any] = {}
    if sym:
        try:
            tv = evaluate_unified_stock(
                db,
                sym,
                base_score=70.0,
                user_id=user_id,
                strategy_track="TREND_ROTATION",
                preloaded_ctx={"sector_ctx": matched_sec_row} if matched_sec_row else None,
            )
            trend_verdict_fact = {
                "趋势轨评级": tv.final_grade,
                "允许新开仓": tv.allow_new_buy,
                "高低切换逆势豁免": bool(tv.layer1 and tv.layer1.sector_countertrend_exempt),
                "基本面排雷提示": tv.fundamental_warnings,
                "趋势轨拦截原因": tv.veto_reasons,
                "机构北向与共振加分": round(
                    tv.layer2.inst_northbound_bonus + tv.layer2.capital_etf_bonus + tv.layer2.sector_resonance_bonus,
                    1,
                ),
            }
        except Exception:
            trend_verdict_fact = {}

    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    facts = {
        "market_gate": {
            "情绪阶段": stock_gate.get("emotion_stage"),
            "指数环境": stock_gate.get("index_regime"),
            "风控纪律": humanize_arb_rule_id(str(stock_gate.get("arbitration_rule_id") or "")),
            "总仓上限": f"{stock_gate.get('position_cap_pct', 30)}%",
            "硬性排雷": stock_gate.get("hard_vetoes") or [],
        },
        "dual_engine_sector_context": {
            "所属超级主线": (
                {
                    "主线": matched_sec_row.get("sector_name"),
                    "阶段": matched_sec_row.get("lifecycle_label"),
                    "四维共振分": matched_sec_row.get("resonance_score"),
                    "5日超额": f"{safe_float(matched_sec_row.get('rs_5d_pct')):+.2f}%",
                    "摘要": matched_sec_row.get("reason_brief"),
                }
                if matched_sec_row
                else "未归属强势超级主线"
            ),
            "当日共振主线Top5": sec_summary["focus_top5"],
            "拥挤过热警示": sec_summary["crowded_warnings"],
            "趋势轮动轨核验": trend_verdict_fact,
        },
        "stock": {
            "代码": sym,
            "名称": ctx.get("name"),
            "板块": ctx.get("industry"),
            "现价": ctx.get("price"),
            "涨跌幅": ctx.get("pctChg"),
            "量比": ctx.get("volMult"),
            "均线": f"MA5={ctx.get('ma5')}/MA10={ctx.get('ma10')}/MA20={ctx.get('ma20')}/MA60={ctx.get('ma60')}({ctx.get('ma_trend')})",
            "MACD": ctx.get("macd_state"),
            "筹码密集峰": ctx.get("peak_chip_price"),
            "低吸参考区间": f"{ctx.get('strike_low')}~{ctx.get('strike_high')}",
            "止损价": ctx.get("stop_price"),
        },
        "intel_summary": intel_block or "暂无最新龙虎榜或异动事件",
        "auction_snapshot": auc_brief,
        "memories": memories,
    }
    user_prompt = (
        f"结构化盘面与风控事实：{json.dumps(facts, ensure_ascii=False)}\n"
        f"用户提问：{question}"
    )
    return system_prompt, user_prompt


def build_unified_sentinel_prompt(
    db: DuckDBClient,
    sym: str | None,
    event_text: str,
    stock_ctx: dict[str, Any] | None,
    *,
    base_system_prompt: str,
) -> tuple[str, str]:
    """Build context-rich intraday sentinel prompt (eliminates zero-context naked prompt calls)."""
    gate = _safe_gate_snapshot(db)
    auc = _load_auction_brief(db, sym or "") if sym else {}
    playbook_block = format_playbooks_prompt_block(str(gate.get("emotion_stage") or ""), "stock")
    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    facts: dict[str, Any] = {
        "event": event_text,
        "emotion_stage": gate.get("emotion_stage"),
        "position_cap_pct": gate.get("position_cap_pct"),
        "hard_vetoes": gate.get("hard_vetoes") or [],
        "auction_snapshot": auc,
    }
    if stock_ctx:
        intel = stock_ctx.get("intel") or {}
        facts["stock"] = {
            "symbol": stock_ctx.get("symbol"),
            "name": stock_ctx.get("name"),
            "price": stock_ctx.get("price"),
            "pct_chg": stock_ctx.get("pctChg"),
            "vol_mult": stock_ctx.get("volMult"),
            "ma_trend": stock_ctx.get("ma_trend"),
            "strike_zone": f"{stock_ctx.get('strike_low')}~{stock_ctx.get('strike_high')}",
            "stop_price": stock_ctx.get("stop_price"),
            "crowd_label": intel.get("crowd_label"),
            "anomaly_risk": intel.get("anomaly_risk"),
            "lhb_profile": intel.get("lhb_profile"),
        }
    user_prompt = (
        "请结合以下盘中异动与大盘情绪/个股真实盘面事实（仅用 4 句以内直击：立场做/观望/回避、关键承接价位、止损失效线、反方诱多风险）：\n"
        f"{json.dumps(facts, ensure_ascii=False)}"
    )
    return system_prompt, user_prompt


def build_unified_daily_review_prompt(
    db: DuckDBClient,
    user_id: str,
    trade_date: str | None,
    *,
    base_system_prompt: str,
) -> tuple[str, str]:
    """Build raw structured post-market facts JSON for LLM direct synthesis (no template-polish)."""
    panoramic = get_hotmoney_panoramic_review(db, trade_date=trade_date)
    gate = _safe_gate_snapshot(db)
    td_iso = str(panoramic.get("trade_date") or trade_date or "")[:10]
    pulse = panoramic.get("market_pulse") or {}
    themes = (panoramic.get("top_themes") or [])[:5]
    auc_settled = db.fetchall_dicts(
        """
        SELECT symbol, entry_strategy, t0_o2c_pct, t1_close_pct, is_big_meat
        FROM auction_ai_outcomes
        ORDER BY trade_date DESC LIMIT 6
        """
    )
    memories = _load_top_memories(db, str(gate.get("emotion_stage") or ""), user_id)
    sec_summary = _load_sector_resonance_summary(db, trade_date=td_iso or None)
    playbook_block = format_playbooks_prompt_block(str(gate.get("emotion_stage") or ""), "auction")

    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    facts = {
        "trade_date": td_iso,
        "emotion": {
            "stage": gate.get("emotion_stage"),
            "index_regime": gate.get("index_regime"),
            "position_cap_pct": gate.get("position_cap_pct"),
            "hard_vetoes": gate.get("hard_vetoes") or [],
            "zt_cnt": pulse.get("limit_up_cnt"),
            "dt_cnt": pulse.get("limit_down_cnt"),
            "seal_rate": pulse.get("seal_rate"),
            "max_board": pulse.get("max_board"),
        },
        "dual_engine_sector_focus": {
            "潜伏起势与主线发酵Top5": sec_summary["focus_top5"],
            "拥挤过热警示": sec_summary["crowded_warnings"],
        },
        "top_themes": [
            {
                "name": t.get("name") or t.get("theme_name"),
                "pct_chg": t.get("pct_chg"),
                "zt_cnt": t.get("zt_cnt"),
                "leader": t.get("leader_name") or "",
            }
            for t in themes
            if isinstance(t, dict)
        ],
        "recent_auction_outcomes": auc_settled,
        "memories": memories,
    }
    user_prompt = (
        "请直接根据以下当日全市场真实结构化事实数据，撰写实盘《盘后复盘与明日交易计划》"
        "（禁止空话，必须保留具体指数情绪数值与核心主线，输出：1.当日立场与明日仓位上限 2.主线聚焦与竞价/低吸触发价位条件 "
        "3.失效与退潮止损线 4.反方高位一致与兑现警示）：\n"
        f"{json.dumps(facts, ensure_ascii=False)}"
    )
    return system_prompt, user_prompt
