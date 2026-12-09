"""Strategy evolution attribution review & repository helpers."""

from __future__ import annotations

import json
import time

from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.services.agent_service import SYSTEM_TRADER_PROMPT, _call_openai_compat_llm, _resolve_llm_effective
from app.storage.duckdb_client import DuckDBClient


async def polish_top_pending_proposal_with_llm(db: DuckDBClient, *, actor_user_id: str | None = None) -> bool:
    """Perform structured attribution & overfitting review on latest PROPOSED evolution proposal."""
    t0 = time.perf_counter()
    top_prop = db.fetchone_dict(
        """
        SELECT proposal_id, strategy_id, strategy_name, title,
               diff_items_json, proposed_params_json, baseline_metrics_json,
               proposed_metrics_json, attribution_json
        FROM strategy_evolution_proposals
        WHERE status = 'PROPOSED'
        ORDER BY created_at DESC
        LIMIT 1
        """
    )
    if not top_prop:
        return False

    structured_facts = {
        "strategy_name": top_prop.get("strategy_name"),
        "title": top_prop.get("title"),
        "diffs": json.loads(str(top_prop.get("diff_items_json") or "[]")),
        "proposed_params": json.loads(str(top_prop.get("proposed_params_json") or "{}")),
        "baseline_metrics": json.loads(str(top_prop.get("baseline_metrics_json") or "{}")),
        "proposed_metrics": json.loads(str(top_prop.get("proposed_metrics_json") or "{}")),
        "attribution": json.loads(str(top_prop.get("attribution_json") or "{}")),
    }
    prompt = (
        "请你作为A股量化与游资实战风控审查官，直接基于以下真实回测参数变动与归因数据，完成《策略进化归因与过拟合审查》"
        "（4 句话以内，必须包含：参数改善物理机制、样本外或退潮期潜在过拟合/失效场景、是否建议先入影子观察池）：\n"
        f"{json.dumps(structured_facts, ensure_ascii=False)}"
    )
    reviewed = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, prompt, db=db)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    if not reviewed:
        record_ai_usage_event(
            db,
            user_id=actor_user_id,
            agent_role="strategy_evolution",
            symbol=str(top_prop.get("strategy_id") or ""),
            engine_mode="量化规则视图",
            status="OK",
            latency_ms=latency_ms,
        )
        return False
    db.execute(
        "UPDATE strategy_evolution_proposals SET diagnosis_text = ?, engine_mode = '大模型归因审查' WHERE proposal_id = ?",
        [reviewed, top_prop["proposal_id"]],
    )
    record_ai_usage_event(
        db,
        user_id=actor_user_id,
        agent_role="strategy_evolution",
        symbol=str(top_prop.get("strategy_id") or ""),
        engine_mode="大模型",
        model_name=_resolve_llm_effective(db=db)[1],
        status="OK",
        latency_ms=latency_ms,
    )
    return True
