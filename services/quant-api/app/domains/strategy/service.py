"""Strategy evolution orchestration helpers (LLM narrative polishing & repository updates)."""

from __future__ import annotations

import time

from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.services.agent_service import SYSTEM_TRADER_PROMPT, _call_openai_compat_llm, _resolve_llm_effective
from app.storage.duckdb_client import DuckDBClient


async def polish_top_pending_proposal_with_llm(db: DuckDBClient, *, actor_user_id: str | None = None) -> bool:
    """Optionally polish the latest PROPOSED evolution diagnosis via platform-managed LLM."""
    t0 = time.perf_counter()
    top_prop = db.fetchone_dict(
        "SELECT proposal_id, strategy_id, strategy_name, title, diagnosis_text "
        "FROM strategy_evolution_proposals WHERE status = 'PROPOSED' ORDER BY created_at DESC LIMIT 1"
    )
    if not top_prop:
        return False
    prompt = (
        "请用资深A股游资实战口吻（犀利、克制、不讲空话、严禁英文技术缩写），"
        "基于以下已通过历史实测的选股复盘数据，润色为 4 句直击要害的《选股进化复盘结论》，务必保留所有真实数字：\n"
        f"{top_prop['diagnosis_text']}"
    )
    polished = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, prompt)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    if not polished:
        record_ai_usage_event(db, user_id=actor_user_id, agent_role="strategy_evolution", symbol=str(top_prop.get("strategy_id") or ""), engine_mode="内置量化策略引擎", status="OK", latency_ms=latency_ms)
        return False
    db.execute(
        "UPDATE strategy_evolution_proposals SET diagnosis_text = ?, engine_mode = '大模型+量化双引擎' WHERE proposal_id = ?",
        [polished, top_prop["proposal_id"]],
    )
    record_ai_usage_event(db, user_id=actor_user_id, agent_role="strategy_evolution", symbol=str(top_prop.get("strategy_id") or ""), engine_mode="大模型", model_name=_resolve_llm_effective(db=db)[1], status="OK", latency_ms=latency_ms)
    return True
