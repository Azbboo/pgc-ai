"""Persist scheduled briefs and runs with the relevant date and risk gate."""

import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.storage.duckdb_client import DuckDBClient


def _persist_daily_brief(
    db: DuckDBClient,
    *,
    trade_date: str,
    slot_kind: str,
    run_id: str,
    market_gate: dict[str, Any],
    engine_mode: str,
    title: str,
    summary_md: str,
    structured: dict[str, Any],
    owner_user_id: str = "",
    market: str = "CN_A",
) -> str:
    now = datetime.now(UTC).replace(tzinfo=None)
    td_obj = date.fromisoformat(str(trade_date)[:10])

    existing = db.fetchone_dict(
        """
        SELECT brief_id FROM agent_daily_briefs
        WHERE market = ? AND trade_date = ? AND slot_kind = ? AND owner_user_id = ?
        LIMIT 1
        """,
        [market, td_obj, slot_kind, owner_user_id],
    )
    bid = str(existing["brief_id"]) if existing else f"brf_{uuid.uuid4().hex[:12]}"
    db.execute(
        """
        INSERT OR REPLACE INTO agent_daily_briefs (
            brief_id, market, trade_date, slot_kind, owner_user_id, run_id,
            emotion_stage, index_regime, arbitration_rule_id, position_cap_pct,
            engine_mode, title, summary_md, structured_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            bid,
            market,
            td_obj,
            slot_kind,
            owner_user_id,
            run_id,
            str(market_gate.get("emotion_stage") or ""),
            str(market_gate.get("index_regime") or ""),
            str(market_gate.get("arbitration_rule_id") or ""),
            int(market_gate.get("position_cap_pct") or 0),
            engine_mode[:32],
            title[:160],
            summary_md,
            json.dumps(structured, ensure_ascii=False),
            now,
        ],
    )
    return bid


def _persist_scheduled_run(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    run_kind: str,
    style_mode: str,
    engine_mode: str,
    model_tier: str,
    brief_title: str,
    brief_summary: str,
    market_gate: dict[str, Any],
    steps: list[dict[str, Any]],
    source_stats: dict[str, Any],
    latency_ms: int,
) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    td_obj = date.fromisoformat(str(trade_date)[:10])
    db.execute(
        """
        INSERT OR REPLACE INTO agent_runs (
            run_id, session_id, owner_user_id, market, trade_date, run_kind, style_mode,
            symbol, query_text, status, engine_mode, model_tier, brief_title, brief_summary,
            gate_snapshot_json, steps_json, tool_trace_json, personas_debate_json,
            source_stats_json, latency_ms, started_at, finished_at
        ) VALUES (?, '', '', 'CN_A', ?, ?, ?, '', '', 'COMPLETED', ?, ?, ?, ?, ?, ?, '[]', '[]', ?, ?, ?, ?)
        """,
        [
            run_id,
            td_obj,
            run_kind,
            style_mode,
            engine_mode[:32],
            model_tier[:16],
            brief_title[:160],
            brief_summary[:1950],
            json.dumps(market_gate, ensure_ascii=False),
            json.dumps(steps, ensure_ascii=False),
            json.dumps(source_stats, ensure_ascii=False),
            latency_ms,
            now,
            now,
        ],
    )
