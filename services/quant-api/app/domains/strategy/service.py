"""Strategy evolution orchestration helpers (LLM narrative polishing & repository updates)."""

from __future__ import annotations

from app.services.agent_service import SYSTEM_TRADER_PROMPT, _call_openai_compat_llm
from app.storage.duckdb_client import DuckDBClient


async def polish_top_pending_proposal_with_llm(db: DuckDBClient) -> bool:
    """Optionally polish the latest PROPOSED evolution diagnosis via platform-managed LLM."""
    top_prop = db.fetchone_dict(
        "SELECT proposal_id, strategy_name, title, diagnosis_text "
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
    if not polished:
        return False
    db.execute(
        "UPDATE strategy_evolution_proposals SET diagnosis_text = ?, engine_mode = '大模型+量化双引擎' WHERE proposal_id = ?",
        [polished, top_prop["proposal_id"]],
    )
    return True
