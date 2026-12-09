"""Optional AI Deep-Dive for Mainline Diffusion & Low-Position Sub-Segment Ambush Logic."""

from __future__ import annotations

import json
import time
from typing import Any

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.copilot.llm_gateway import pop_last_llm_usage, reset_last_llm_usage
from app.domains.market.emotion_service import get_latest_market_emotion
from app.services.agent_service import (
    SYSTEM_TRADER_PROMPT,
    _call_openai_compat_llm,
    _record_agent_usage,
)
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient


def _build_quant_deepdive_fallback(
    parent: dict[str, Any],
    branches: list[dict[str, Any]],
    stocks_by_branch: dict[str, list[dict[str, Any]]],
) -> str:
    lines: list[str] = [
        f"### 「{parent['label']}」发酵扩散与埋伏路线（{parent['tier_tag']} · 5日 {parent['cum_5d_pct']:+.1f}%）",
    ]
    if parent.get("catalyst_reason"):
        lines.append(f"- **核心催化**：{parent['catalyst_reason']}")

    igniting = [b for b in branches if b["stage_key"] == "IGNITING"]
    lurking = [b for b in branches if b["stage_key"] == "LURKING"]
    climax = [b for b in branches if b["stage_key"] == "CLIMAX"]

    if igniting:
        lines.append("### 一、今日刚初动细分（资金外溢第一落点）")
        for b in igniting[:2]:
            stks = stocks_by_branch.get(b["id"], [])
            anchors = [s["name"] for s in stks if s["role_type"] == "ANCHOR"]
            lurks = [f"{s['name']}(今{s['pct_chg']:+.1f}%/5日{s.get('cum_5d_pct', s['pct_chg']):+.1f}%)" for s in stks if s["role_type"] in ("LURK", "CATCHUP")]
            lines.append(
                f"- **{b['label']}**（今日 {b['pct_chg']:+.2f}% / 5日 {b['cum_5d_pct']:+.1f}% / 较主线滞涨 {b.get('lag_vs_parent_5d', 0):+.1f}% / 净流 {b['main_net_yi']:+.1f}亿）："
                f"锚标看 {', '.join(anchors) or '前排核心'} 承接；"
                + (f"低位补涨/潜伏重点跟踪 {'、'.join(lurks)}。" if lurks else "等待早盘首板或放量突破确认。")
            )

    if lurking:
        lines.append("### 二、低位待轮动细分（高赔率埋伏窗）")
        for b in lurking[:2]:
            stks = stocks_by_branch.get(b["id"], [])
            lurks = [f"{s['name']}(5日{s.get('cum_5d_pct', s['pct_chg']):+.1f}%)" for s in stks if s["role_type"] in ("LURK", "CATCHUP")]
            lines.append(
                f"- **{b['label']}**（5日 {b['cum_5d_pct']:+.1f}%，较主线滞涨 {b.get('lag_vs_parent_5d', 0):+.1f}%，纯度 {b.get('purity_pct', 0)}%）："
                + (f"可提前纳入自选低吸观察 {'、'.join(lurks)}，严守 5 日线不追高。" if lurks else "跟踪细分内率先放量异动的核心标的。")
            )

    if climax:
        names = "、".join(b["label"] for b in climax[:2])
        lines.append("### 三、已高潮前排风控提醒")
        lines.append(f"- **{names}** 近 5 日已明显加速，次日只盯细分锚标分歧回踩低吸，严禁追买无辨识度的午后跟风杂毛。")

    return "\n".join(lines)


async def run_diffusion_ai_deepdive(
    db: DuckDBClient,
    user_id: str,
    *,
    theme_name: str,
    trade_date: str | None = None,
    lens: str = "relative_lag",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Generate actionable sub-segment diffusion & ambush playbook grounded in real panoramic diffusion data."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    panoramic = get_hotmoney_panoramic_review(db, trade_date=trade_date, settings=cfg)
    diff = panoramic.get("diffusion_map") or {}
    lens_data = (diff.get("lenses") or {}).get(lens) or diff
    parents = lens_data.get("parent_nodes") or diff.get("parent_nodes") or []
    branches = lens_data.get("branch_nodes") or []
    stocks = lens_data.get("stock_nodes") or []
    links = lens_data.get("links") or []

    target_parent = next(
        (p for p in parents if p["label"] == theme_name or theme_name in p["label"]),
        parents[0] if parents else None,
    )
    if target_parent is None:
        return {
            "theme_name": theme_name,
            "trade_date": panoramic.get("trade_date", ""),
            "engine": "量化引擎",
            "content": "当前复盘日暂无可拆解的持续发酵主线扩散数据，请先同步当日行情后重试。",
        }

    p_branches = [b for b in branches if b["parent_id"] == target_parent["id"]]
    stk_by_id = {s["id"]: s for s in stocks}
    stocks_by_branch: dict[str, list[dict[str, Any]]] = {}
    for lnk in links:
        if lnk["parent_id"] != target_parent["id"]:
            continue
        stk = stk_by_id.get(lnk["stock_id"])
        if stk:
            stocks_by_branch.setdefault(lnk["branch_id"], []).append(stk)

    fallback = _build_quant_deepdive_fallback(target_parent, p_branches, stocks_by_branch)
    emo = get_latest_market_emotion(db, trade_date=panoramic.get("trade_date") or None)
    facts_payload = {
        "trade_date": panoramic.get("trade_date", ""),
        "emotion": {
            "stage": emo.get("stage_label") or emo.get("emotion_stage") or "",
            "temp": emo.get("emotion_score", 50),
            "regime": emo.get("index_regime", "NEUTRAL"),
        },
        "parent_theme": {
            "label": target_parent.get("label"),
            "tier": target_parent.get("tier_tag"),
            "cum_5d_pct": target_parent.get("cum_5d_pct"),
            "catalyst": target_parent.get("catalyst_reason") or "",
        },
        "branches": [
            {
                "label": b.get("label"),
                "stage_key": b.get("stage_key"),
                "cum_5d_pct": b.get("cum_5d_pct"),
                "stocks": [
                    {
                        "name": s.get("label"),
                        "symbol": s.get("symbol"),
                        "pct_chg": s.get("pct_chg"),
                        "cum_5d_pct": s.get("cum_5d_pct"),
                        "role": s.get("role_label"),
                    }
                    for s in (stocks_by_branch.get(b["id"]) or [])[:4]
                ],
            }
            for b in p_branches[:8]
        ],
    }
    user_prompt = (
        "请你以实战派游资产业链研究口吻，直接基于以下结构化客观盘面事实 JSON 推理输出《细分扩散与低位埋伏路线》（禁止套话，控制 380 字以内）。\n"
        "必须包含 4 个硬核要素：1) 明确立场（做 / 观望 / 回避）与扩散主因；2) 量化锚定观察锚标与 09:25 竞价/回踩触发价位条件；"
        "3) 失效证伪条件；4) 反方高潮/退潮风险理由。严禁编造数据外不存在的股票代码：\n"
        f"{json.dumps(facts_payload, ensure_ascii=False)}"
    )

    try:
        reset_last_llm_usage()
        llm_reply = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, user_prompt, cfg, db=db)
        p_tok, c_tok = (
            pop_last_llm_usage(
                prompt_chars=len(SYSTEM_TRADER_PROMPT) + len(user_prompt),
                completion_chars=len(llm_reply),
            )
            if llm_reply
            else (0, 0)
        )
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "量化规则视图"
        write_audit_log(
            db,
            category="user_action",
            action="ai_diffusion_deepdive",
            actor_user_id=user_id or None,
            resource_type="theme",
            resource_id=target_parent["label"],
            latency_ms=int((time.perf_counter() - t0) * 1000),
            detail={"engine": engine, "trade_date": panoramic.get("trade_date", "")},
        )
        _record_agent_usage(
            db, user_id, "reviewer", target_parent["label"], engine, "OK", t0, cfg,
            prompt_tokens=p_tok, completion_tokens=c_tok,
        )
        return {
            "theme_name": target_parent["label"],
            "trade_date": panoramic.get("trade_date", ""),
            "engine": engine,
            "content": content,
        }
    except Exception:
        _record_agent_usage(db, user_id, "reviewer", target_parent["label"], "量化规则视图", "ERROR", t0, cfg)
        raise
