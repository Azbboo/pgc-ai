"""Unified AI Bridge uniting RightCopilotPane (`agent_service`) with Layer-1 Gate, Playbooks & Memory."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from app.domains.auction.outcomes import get_auction_outcomes_summary
from app.domains.market.pulse_fields import observed
from app.domains.market.sessions import now_cn
from app.domains.research.memory_facade import public_cases
from app.domains.review.panoramic.briefing import compact_camps
from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.domains.sector.super_sectors import resolve_super_sector_for_industry
from app.domains.trading_agent.funnel_engine import get_current_market_gate
from app.domains.trading_agent.personas_loader import with_stock_limits
from app.domains.trading_agent.playbook_loader import format_playbooks_prompt_block
from app.domains.trading_agent.tool_registry import humanize_arb_rule_id
from app.engines.unified_selection import evaluate_unified_stock
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import value_of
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
                "红盘率": f"{s['red_ratio_pct']:.0f}%"
                if observed(s.get("red_ratio_pct")) is not None
                else None,
                "5日超额": f"{s['rs_5d_pct']:+.2f}%" if observed(s.get("rs_5d_pct")) is not None else None,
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


def _safe_gate_snapshot(db: DuckDBClient, day: str | None = None) -> dict[str, Any]:
    try:
        return get_current_market_gate(db, trade_date=day)
    except Exception:
        return {
            "emotion_stage": "待核验",
            "market_known": False,
            "market_stage": "待补",
            "index_regime": "指数待确认",
            "position_cap_pct": 0,
            "single_pos_cap_pct": 0,
            "allow_new_buy": False,
            "hard_vetoes": ["缺少当日市场依据，暂停给出新开仓结论"],
            "arbitration_rule_id": "",
        }


def _load_auction_brief(db: DuckDBClient, symbol: str, day: str | None = None) -> dict[str, Any]:
    if not symbol:
        return {}
    row = db.fetchone_dict(
        """
        SELECT CAST(a.trade_date AS VARCHAR) AS trade_date, a.auc_pct_chg, a.auc_amt, a.auc_vol_ratio, a.auc_to_pre_vol_pct, a.auc_net, a.kp_nuke_flag,
               f.seal_state
        FROM daily_auction a
        LEFT JOIN daily_auction_fd_frames f ON f.trade_date = a.trade_date AND UPPER(f.symbol) = UPPER(a.symbol)
        WHERE UPPER(a.symbol) = ? AND a.trade_date = ?
        LIMIT 1
        """,
        [symbol.upper(), day or now_cn().date().isoformat()],
    )
    return dict(row) if row else {}


def _load_top_memories(db: DuckDBClient, stage: str, owner: str | None = None) -> list[dict[str, str]]:
    rows = public_cases(db, owner, stage, now_cn().date(), exact=False)
    return [
        {"title": str(r.get("title") or ""), "lesson": str(r.get("lesson_text") or "")[:240]} for r in rows
    ]


def format_intel_prompt_block(ctx: dict[str, Any]) -> str:
    intel = ctx.get("intel") or {}
    if not intel:
        return ""
    parts: list[str] = []
    if intel.get("hot_rank"):
        parts.append(f"当日人气排名第{intel['hot_rank']}名")
    score = observed(intel.get("crowd_score"))
    if score is not None:
        parts.append(f"拥挤度 {score:g} 分（{intel.get('crowd_label') or '未分类'}）")
    if intel.get("lhb_profile"):
        net = observed(intel.get("lhb_net_yi"))
        flow = f" · 净额 {net:+.2f} 亿" if net is not None else ""
        parts.append(f"龙虎榜 · {intel['lhb_profile']}{flow} · {intel.get('lhb_note') or ''}")
    if intel.get("anomaly_risk") in ("DANGER", "WATCH"):
        parts.append(f"监管异动：{intel.get('anomaly_note', '')}")
    if intel.get("top_catalyst"):
        parts.append(f"相关消息 · {intel['top_catalyst']}")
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
    as_of = str(ctx.get("as_of") or "")[:10] or None
    base_gate = _safe_gate_snapshot(db, as_of)
    intel = ctx.get("intel") or {}
    intel_block = format_intel_prompt_block(ctx)
    sym = str(ctx.get("symbol") or "")
    auc_brief = _load_auction_brief(db, sym, as_of) if as_of else {}
    stock_gate = with_stock_limits(
        base_gate,
        emotion_stage=str(base_gate.get("emotion_stage") or "混沌"),
        index_regime=str(base_gate.get("index_regime") or ""),
        stock_ret_10d=ctx.get("ret_10d"),
        anomaly_risk=str(intel.get("anomaly_risk") or ""),
        anomaly_room_pct=intel.get("anomaly_room_pct"),
        crowd_score=intel.get("crowd_score"),
        crowd_label=str(intel.get("crowd_label") or ""),
        lhb_profile=str(intel.get("lhb_profile") or ""),
        auction_open_pct=auc_brief.get("auc_pct_chg"),
    )
    memories = [] if as_of else _load_top_memories(db, str(stock_gate.get("emotion_stage") or ""), user_id)
    playbook_block = format_playbooks_prompt_block(str(stock_gate.get("emotion_stage") or ""), "stock")

    # ADR-007 Dual-Engine Sector Resonance + Trend-Track Gate & Fundamental Risk Grounding
    sec_summary = _load_sector_resonance_summary(db, trade_date=as_of)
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
                trade_date=as_of,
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
                    tv.layer2.inst_northbound_bonus
                    + tv.layer2.capital_etf_bonus
                    + tv.layer2.sector_resonance_bonus,
                    1,
                ),
            }
        except Exception:
            trend_verdict_fact = {}

    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    facts = {
        "market_gate": {
            "市场阶段": stock_gate.get("market_stage"),
            "短线规则": stock_gate.get("emotion_stage"),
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
            "数据范围": ctx.get("basis"),
            "行情": {
                "参考价格": ctx.get("price"),
                "涨跌幅": ctx.get("pctChg"),
                "量比": ctx.get("volMult"),
                "均线": ctx.get("ma_trend") if ctx.get("observations", 0) >= 20 else "样本不足",
                "筹码分布估算": ctx.get("peak_chip_price"),
                "计划参考区间": [ctx.get("strike_low"), ctx.get("strike_high")]
                if ctx.get("has_plan")
                else None,
            }
            if ctx.get("quote_available", bool(ctx.get("price")))
            else "行情缺失，不推测价格、波动或买卖点",
        },
        "intel_summary": intel_block or "暂无最新龙虎榜或异动事件",
        "auction_snapshot": auc_brief,
        "memories": memories,
    }
    user_prompt = f"结构化盘面与风控事实：{json.dumps(facts, ensure_ascii=False)}\n用户提问：{question}"
    system_prompt += (
        "严格标注每个来源的时间和数据缺口，不得将日线说成实时行情。"
        "分别列出可核验事实、条件判断、反证及下一项核验内容。"
        "缺报价或计划时不可从历史消息补造价格、收益或成交。"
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
    from .tool_readers_structure import capital_evidence, stock_structure, tail_snapshot

    gate = _safe_gate_snapshot(db)
    auc = _load_auction_brief(db, sym or "", (stock_ctx or {}).get("as_of")) if sym else {}
    playbook_block = format_playbooks_prompt_block(str(gate.get("emotion_stage") or ""), "stock")
    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    facts: dict[str, Any] = {
        "trade_date": gate.get("trade_date"),
        "event": event_text,
        "emotion_stage": gate.get("emotion_stage"),
        "position_cap_pct": gate.get("position_cap_pct"),
        "hard_vetoes": gate.get("hard_vetoes") or [],
        "auction_snapshot": auc,
    }
    if stock_ctx:
        intel = stock_ctx.get("intel") or {}
        day = stock_ctx.get("as_of")
        facts["stock"] = {
            "as_of": day,
            "quote_available": stock_ctx.get("quote_available"),
            "structure": stock_structure(db, sym, day, stock_ctx.get("price")) if day else {},
            "capital_camps": capital_evidence(db, sym, day) if day else {},
            "auction_tail": tail_snapshot(db, sym, day) if day else {},
            "symbol": stock_ctx.get("symbol"),
            "name": stock_ctx.get("name"),
            "price": stock_ctx.get("price"),
            "pct_chg": stock_ctx.get("pctChg"),
            "vol_mult": stock_ctx.get("volMult"),
            "ma_trend": stock_ctx.get("ma_trend"),
            "strike_zone": [stock_ctx.get("strike_low"), stock_ctx.get("strike_high")]
            if stock_ctx.get("has_plan")
            else None,
            "stop_price": stock_ctx.get("stop_price") if stock_ctx.get("has_plan") else None,
            "crowd_label": intel.get("crowd_label"),
            "anomaly_risk": intel.get("anomaly_risk"),
            "lhb_profile": intel.get("lhb_profile"),
        }
        if facts["stock"]["auction_tail"].get("hard_block"):
            facts["hard_vetoes"] = ["竞价尾段砸盘，暂停开仓", *facts["hard_vetoes"]]
    user_prompt = (
        "用四句以内核对异动是否有量价支持，给出一个推翻当前判断的条件：\n"
        f"{json.dumps(facts, ensure_ascii=False, default=str)}"
    )
    return system_prompt, user_prompt


def _recent_auction_results(db, day):
    if not day:
        return []
    summary = get_auction_outcomes_summary(db, days=10, until=day)
    current = summary.get("v6")
    records = current.get("items") if isinstance(current, dict) else None
    results = []
    for row in records if isinstance(records, list) else ():
        if not isinstance(row, dict) or type(row.get("is_big_meat")) is not bool:
            continue
        symbol, td = row.get("symbol"), row.get("trade_date")
        gain = value_of(row.get("t1_close_from_auc_pct"))
        if gain is None or not isinstance(symbol, str) or not symbol.strip():
            continue
        try:
            if date.fromisoformat(td) >= day:
                continue
        except (TypeError, ValueError):
            continue
        results.append(dict(trade_date=td, symbol=symbol, t1_close_from_auc_pct=gain,
                            is_big_meat=row["is_big_meat"]))
        if len(results) == 6:
            break
    return results


def build_unified_daily_review_prompt(
    db: DuckDBClient,
    user_id: str,
    trade_date: str | None,
    *,
    base_system_prompt: str,
) -> tuple[str, str]:
    """Build raw structured post-market facts JSON for LLM direct synthesis (no template-polish)."""
    panoramic = get_hotmoney_panoramic_review(db, trade_date=trade_date)
    td_iso = str(trade_date or panoramic.get("trade_date") or "")[:10]
    try:
        cutoff = date.fromisoformat(td_iso)
    except ValueError:
        cutoff, td_iso = None, ""
    if str(panoramic.get("trade_date") or "")[:10] != td_iso:
        panoramic = {}
    gate = _safe_gate_snapshot(db, td_iso or None)
    pulse = (panoramic.get("emotion_header") or {}).get("pulse_metrics") or {}
    main = panoramic.get("mainline_and_height") or {}
    themes = (main.get("mainlines") or panoramic.get("top_themes") or [])[:5]
    auc_settled = _recent_auction_results(db, cutoff)
    # Public lessons can be edited. Without a complete revision
    # history its current form has no place in a historical report.
    memories = [] if trade_date else _load_top_memories(db, str(gate.get("emotion_stage") or ""), user_id)
    sec_summary = _load_sector_resonance_summary(db, trade_date=td_iso or None)
    playbook_block = format_playbooks_prompt_block(str(gate.get("emotion_stage") or ""), "auction")

    system_prompt = f"{base_system_prompt}\n{playbook_block}"
    from .brief_synthesizer import market_signals

    facts = {
        "signals": market_signals(db, td_iso) if td_iso else {},
        "trade_date": td_iso,
        "emotion": {
            "stage": gate.get("market_stage"),
            "temperature": gate.get("market_temp"),
            "strategy_mode": gate.get("emotion_stage"),
            "index_regime": gate.get("index_regime"),
            "position_cap_pct": gate.get("position_cap_pct"),
            "hard_vetoes": gate.get("hard_vetoes") or [],
            "zt_cnt": pulse.get("zt_count"),
            "dt_cnt": pulse.get("dt_count"),
            "break_rate": pulse.get("break_rate_pct"),
            "max_board": pulse.get("max_board"),
        },
        "dual_engine_sector_focus": {
            "潜伏起势与主线发酵Top5": sec_summary["focus_top5"],
            "拥挤过热警示": sec_summary["crowded_warnings"],
        },
        "top_themes": [
            {
                "theme_name": t.get("theme_name") or t.get("name"),
                "tier_tag": t.get("tier_tag"),
                "pct_chg": t.get("pct_chg"),
                "main_net_yi": t.get("main_net_yi"),
                "zt_count": t.get("zt_count", t.get("zt_cnt")),
                "leader": (t.get("roles") or [{}])[0].get("name") or t.get("leader_name") or "",
            }
            for t in themes
            if isinstance(t, dict)
        ],
        "capital_camps": compact_camps(panoramic.get("capital_camps") or {}),
        "focus_watchlist": panoramic.get("focus_watchlist") or {},
        "space_dragons": (main.get("height_battle") or {}).get("space_dragons") or [],
        "noodle_warnings": panoramic.get("noodle_warnings") or {},
        "recent_auction_outcomes": auc_settled,
        "auction_basis": "以竞价成交价为基准的除权口径次日收盘表现" + ("" if auc_settled else "，样本待沉淀"),
        "memories": memories,
    }
    user_prompt = (
        "仅依据所选交易日及此前可用的记录撰写《盘后复盘与明日交易计划》。"
        "按日期列出已知事实、缺失信息和待验证假设。不得虚构价格、仓位、主线或缺失数值。"
        "说明哪些次日观察可以支持或推翻这些假设。\n"
        f"{json.dumps(facts, ensure_ascii=False, default=str)}"
    )
    return system_prompt, user_prompt
