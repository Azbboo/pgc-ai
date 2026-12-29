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


def publish_scheduled(tx, run, funnel, *, demo):
    from app.utils.math_safe import safe_float

    from .brief_synthesizer import render_brief
    from .funnel_engine import persist_selections
    from .ledger_memory_service import record_decision_ledger_entry

    run_id = run["agent_run_id"]
    day = str(run["trade_date"])
    gate, picks = funnel["market_gate"], funnel["picks"]
    persist_selections(tx, run_id, day, picks, funnel["catalysts"])
    body, structured = render_brief(funnel["context"], funnel)
    _persist_scheduled_run(
        tx,
        run_id=run_id,
        trade_date=day,
        run_kind="SCHEDULED_POSTMARKET",
        style_mode="short_mainline",
        engine_mode=funnel["engine_mode"],
        model_tier=funnel["model_tier"],
        brief_title=funnel["brief_title"],
        brief_summary=funnel["brief_summary"],
        market_gate=gate,
        steps=[{"step": "收盘联合核验", "ok": True}],
        source_stats={"focus_run_id": run["run_id"], "picks": len(picks)},
        latency_ms=0,
    )
    _persist_daily_brief(
        tx,
        trade_date=day,
        slot_kind="POSTMARKET_1730",
        run_id=run_id,
        market_gate=gate,
        engine_mode=funnel["engine_mode"],
        title=funnel["brief_title"],
        summary_md=body,
        structured=structured,
    )
    for p in picks:
        facts = p["quant_facts"]
        price = round(safe_float(facts.get("price")), 2)
        if demo or price <= 0 or p["grade"] not in ("S", "A", "AVOID"):
            continue
        if str(facts.get("price_source") or facts.get("source") or "").lower() in {"seed", "demo", "offline_seed"}:
            continue
        record_decision_ledger_entry(
            tx,
            run_id=run_id,
            pick_id=p["pick_id"],
            trade_date=day,
            symbol=p["symbol"],
            name=p["name"],
            action_verdict="HARD_VETO" if p["grade"] == "AVOID" else "BUY_PLAN",
            primary_persona="emotion_cycle",
            arbitration_rule_id=p["arbitration_rule_id"],
            emotion_stage=gate["emotion_stage"],
            ref_price=price,
            stop_price=safe_float(p.get("stop_price")),
        )
