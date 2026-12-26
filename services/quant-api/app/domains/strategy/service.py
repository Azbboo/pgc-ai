"""Strategy evolution attribution review & LLM overfitting audit helpers."""

from __future__ import annotations

import json
import time

from app.domains.copilot.llm_gateway import pop_last_llm_usage, reset_last_llm_usage
from app.domains.copilot.metering import (
    record_background_llm_usage,
    should_degrade_llm_for_budget,
)
from app.domains.strategy.activation import without_post_close
from app.engines.strategy_arena import RETIRED_STRATEGY_IDS
from app.services.agent_service import SYSTEM_TRADER_PROMPT, _call_openai_compat_llm, _resolve_llm_effective
from app.storage.duckdb_client import DuckDBClient


async def polish_top_pending_proposal_with_llm(
    db: DuckDBClient,
    *,
    actor_user_id: str | None = None,
    max_proposals: int = 3,
) -> int:
    """Perform structured attribution & IS/OOS overfitting review on up to `max_proposals` pending proposals.

    Returns the count of reviewed proposals (truthy int when >= 1, backward compatible with bool callers).
    """
    limit_n = max(1, min(5, int(max_proposals)))
    pending_rows = db.fetchall_dicts(
        f"""
        SELECT proposal_id, strategy_id, strategy_name, title, created_at,
               diff_items_json, proposed_params_json, baseline_metrics_json,
               proposed_metrics_json, attribution_json, engine_mode
        FROM strategy_evolution_proposals
        WHERE status = 'PROPOSED' AND COALESCE(engine_mode, '量化归因引擎') != '大模型归因审查'
          AND strategy_id NOT IN ({','.join('?' for _ in RETIRED_STRATEGY_IDS)})
        ORDER BY created_at DESC
        LIMIT ?
        """,
        [*sorted(RETIRED_STRATEGY_IDS), limit_n],
    )
    if not pending_rows:
        return 0

    reviewed_cnt = 0
    for prop in pending_rows:
        t0 = time.perf_counter()
        degraded, _ = should_degrade_llm_for_budget(db, plan_code="vip", is_background=True)
        if degraded:
            record_background_llm_usage(
                db,
                agent_role="strategy_evolution",
                symbol=str(prop.get("strategy_id") or ""),
                engine_mode="量化规则视图",
                status_str="OK",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            break

        structured_facts = {
            "strategy_name": prop.get("strategy_name"),
            "title": prop.get("title"),
            "diffs": json.loads(str(prop.get("diff_items_json") or "[]")),
            "proposed_params": json.loads(str(prop.get("proposed_params_json") or "{}")),
            "baseline_metrics": json.loads(str(prop.get("baseline_metrics_json") or "{}")),
            "proposed_metrics": json.loads(str(prop.get("proposed_metrics_json") or "{}")),
            "attribution": json.loads(str(prop.get("attribution_json") or "{}")),
        }
        prompt = (
            "请你作为A股量化与游资实战风控审查官，直接基于以下真实样本内寻优与样本外盲测双验证参数变动及归因数据，"
            "用纯中文短线交易术语（严禁夹杂英文缩写或技术词）完成《策略进化归因与过拟合审查》（4 句话以内，必须包含：参数改善物理机制、样本外稳健性或退潮期潜在失效场景、建议先入影子观察池跟测 5 日的理由）：\n"
            f"{json.dumps(without_post_close(structured_facts), ensure_ascii=False)}"
        )
        reset_last_llm_usage()
        usage = {}
        reviewed = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, prompt, db=db, usage_out=usage)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if not reviewed:
            record_background_llm_usage(
                db,
                agent_role="strategy_evolution",
                symbol=str(prop.get("strategy_id") or ""),
                engine_mode="量化规则视图",
                status_str="OK",
                latency_ms=latency_ms,
            )
            break
        p_tok, c_tok = pop_last_llm_usage(
            prompt_chars=len(SYSTEM_TRADER_PROMPT) + len(prompt),
            completion_chars=len(reviewed),
        )
        db.execute(
            "UPDATE strategy_evolution_proposals SET diagnosis_text = ?, engine_mode = '大模型归因审查' "
            "WHERE proposal_id = ? AND status='PROPOSED' AND created_at=?",
            [reviewed, prop["proposal_id"], prop["created_at"]],
        )
        record_background_llm_usage(
            db,
            agent_role="strategy_evolution",
            symbol=str(prop.get("strategy_id") or ""),
            engine_mode="大模型",
            model_name=usage.get("model") or _resolve_llm_effective(db=db)[1],
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            status_str="OK",
            latency_ms=latency_ms,
        )
        reviewed_cnt += 1
    return reviewed_cnt
