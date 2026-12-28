"""High-Level Facade Service for Unified Trading & Intelligence Agent Routes."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings
from app.domains.copilot.metering import finalize_ai_usage
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.market import sessions
from app.domains.trading_agent.briefing_reads import (
    _decode,
    _format_catalyst,
    _format_pick,
)
from app.domains.trading_agent.briefing_reads import (
    get_latest_briefings_bundle as get_latest_briefings_bundle,
)
from app.domains.trading_agent.briefing_reads import (
    get_stock_agent_verdict as get_stock_agent_verdict,
)
from app.domains.trading_agent.collector_service import collect_multilayer_intel
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.member_actions import handle_pick_user_action as handle_pick_user_action
from app.domains.trading_agent.pick_ranking import best_picks, select_balanced_picks
from app.domains.trading_agent.profile_service import get_trading_profile
from app.storage.duckdb_client import DuckDBClient


def _sse(event: str, payload: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_user_research_mission(
    db: DuckDBClient,
    *,
    user_id: str,
    query: str,
    style_mode: str = "short_mainline",
    include_web_search: bool = True,
    include_personal_clips: bool = False,
    max_picks: int = 6,
    offline_only: bool = False,
    settings: Settings | None = None,
) -> AsyncIterator[str]:
    """SSE 4-step live mission pipeline for on-demand themed/catalyst stock picking."""
    t0 = time.perf_counter()
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    td_iso = _latest_db_trade_date(db, settings)
    profile = get_trading_profile(db, user_id)

    yield _sse("step", {"step": 1, "total": 4, "status": "running", "label": "正在采集多源情报并去重..."})
    raw_items, source_stats = await collect_multilayer_intel(
        db,
        settings=settings,
        trade_date=td_iso,
        query=query,
        owner_user_id=user_id,
        include_public_feeds=True,
        include_web_search=include_web_search,
        include_personal_clips=include_personal_clips,
        offline_only=offline_only,
    )
    yield _sse("step", {"step": 1, "total": 4, "status": "done", "label": f"已采集并去重 {len(raw_items)} 条情报", "stats": source_stats})

    yield _sse("step", {"step": 2, "total": 4, "status": "running", "label": "正在提炼核心催化并映射产业全景与候选股..."})
    yield _sse("step", {"step": 3, "total": 4, "status": "running", "label": "正在执行站内量价、龙虎榜、拥挤度与风控红线核验..."})

    funnel = await run_hybrid_funnel(
        db,
        run_id=run_id,
        trade_date=td_iso,
        live_only=True,
        raw_items=raw_items,
        style_mode=style_mode,
        query=query,
        capital_tier=str(profile.get("capital_tier") or "MID"),
        max_picks=max_picks,
        model_tier="reasoning",
        owner_user_id=user_id,
        settings=settings,
    )
    yield _sse("step", {"step": 2, "total": 4, "status": "done", "label": f"提炼 {len(funnel['catalysts'])} 条主线催化并完成产业链映射"})
    yield _sse("step", {"step": 3, "total": 4, "status": "done", "label": f"完成 {len(funnel['picks'])} 只标的量价与风控闸门核验"})
    yield _sse("step", {"step": 4, "total": 4, "status": "done", "label": f"已通过「{funnel['engine_mode']}」生成证据链研判与分级"})

    latency_ms = int((time.perf_counter() - t0) * 1000)
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        td_obj = date.fromisoformat(td_iso[:10])
    except ValueError:
        td_obj = now.date()

    steps_json = [
        {"step": "多源采集与去重", "ok": True, "count": len(raw_items)},
        {"step": "催化提炼与产业映射", "ok": True, "count": len(funnel["catalysts"])},
        {"step": "站内量化与风控核验", "ok": True, "count": len(funnel["picks"])},
        {"step": "证据链研判定级", "ok": True, "engine": funnel["engine_mode"]},
    ]
    db.execute(
        """
        INSERT OR REPLACE INTO agent_runs (
            run_id, session_id, owner_user_id, market, trade_date, run_kind, style_mode,
            symbol, query_text, status, engine_mode, model_tier, brief_title, brief_summary,
            gate_snapshot_json, steps_json, tool_trace_json, personas_debate_json,
            source_stats_json, latency_ms, started_at, finished_at
        ) VALUES (?, '', ?, 'CN_A', ?, 'USER_MISSION', ?, '', ?, 'COMPLETED', ?, ?, ?, ?, ?, ?, '[]', '[]', ?, ?, ?, ?)
        """,
        [
            run_id,
            user_id,
            td_obj,
            style_mode,
            query[:480],
            funnel["engine_mode"][:32],
            funnel["model_tier"][:16],
            funnel["brief_title"][:160],
            funnel["brief_summary"][:1950],
            json.dumps(funnel["market_gate"], ensure_ascii=False),
            json.dumps(steps_json, ensure_ascii=False),
            json.dumps(source_stats, ensure_ascii=False),
            latency_ms,
            now,
            now,
        ],
    )
    llm_used = funnel["model_tier"] != "ENGINE_B"
    finalize_ai_usage(
        db,
        agent_role="intel_mission",
        user_id=user_id or None,
        llm_used=llm_used,
        model_name=str(funnel.get("model_name") or "") if llm_used else "",
        engine_mode=funnel["engine_mode"],
        prompt_tokens=int(funnel.get("prompt_tokens") or 0) if llm_used else 0,
        completion_tokens=int(funnel.get("completion_tokens") or 0) if llm_used else 0,
        status_str="OK",
        latency_ms=latency_ms,
        settings=settings,
    )

    yield _sse(
        "result",
        {
            "run_id": run_id,
            "trade_date": td_iso,
            "query": query,
            "style_mode": style_mode,
            "engine_mode": funnel["engine_mode"],
            "market_gate": funnel["market_gate"],
            "brief_title": funnel["brief_title"],
            "brief_summary": funnel["brief_summary"],
            "catalysts": funnel["catalysts"],
            "picks": funnel["picks"],
            "source_stats": source_stats,
            "latency_ms": latency_ms,
        },
    )
    yield _sse("done", {"run_id": run_id, "latency_ms": latency_ms})


def get_atlas_catalyst_overlays(db: DuckDBClient, *, trade_date: str | None = None) -> dict[str, Any]:
    """Aggregate active catalysts & top picks per Atlas track_key/part_id for `/atlas` pulse badges."""
    today = sessions.now_cn().date()
    if trade_date and trade_date > today.isoformat():
        return {"trade_date": "", "tracks": {}}
    latest_td = trade_date or db.fetch_scalar(
        """SELECT MAX(c.trade_date) FROM intel_agent_catalysts c JOIN agent_runs r ON r.run_id=c.run_id
           WHERE r.owner_user_id='' AND r.market='CN_A' AND c.market=r.market AND r.status='COMPLETED'
             AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
             AND c.trade_date=r.trade_date AND c.trade_date<=?""", [today],
    )
    if not latest_td:
        return {"trade_date": "", "tracks": {}}

    cats = db.fetchall_dicts(
        """
        SELECT c.* FROM intel_agent_catalysts c
        JOIN agent_runs r ON r.run_id = c.run_id
        WHERE r.owner_user_id='' AND r.market='CN_A' AND c.market=r.market AND r.status='COMPLETED'
          AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
          AND c.trade_date=r.trade_date AND c.trade_date = ? AND COALESCE(c.atlas_track_key, '') <> ''
        ORDER BY c.created_at DESC
        """,
        [str(latest_td)[:10]],
    )
    # Select the latest public completed version per (trade_date, symbol) BEFORE filtering empty tracks,
    # so a later run clearing a stock's track assignment cannot resurrect an older track.
    picks = db.fetchall_dicts(
        """
        SELECT p.* FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE r.owner_user_id='' AND r.market='CN_A' AND p.market=r.market AND r.status='COMPLETED'
          AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
          AND p.trade_date=r.trade_date AND p.trade_date = ?
        ORDER BY r.finished_at DESC NULLS LAST, r.started_at DESC NULLS LAST, r.run_id DESC,
                 CASE p.grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END,
                 p.composite_score DESC, p.pick_id ASC
        """,
        [str(latest_td)[:10]],
    )

    tracks: dict[str, dict[str, Any]] = {}
    for c in cats:
        tk = str(c["atlas_track_key"])
        entry = tracks.setdefault(
            tk,
            {
                "track_key": tk,
                "catalyst_count": 0,
                "max_strength": "LOW",
                "headline": str(c["title"]),
                "part_ids": [],
                "top_picks": [],
            },
        )
        entry["catalyst_count"] += 1
        st = str(c.get("strength") or "MEDIUM")
        if st == "HIGH" or (st == "MEDIUM" and entry["max_strength"] == "LOW"):
            entry["max_strength"] = st
            entry["headline"] = str(c["title"])
        pid = str(c.get("atlas_part_id") or "")
        if pid and pid not in entry["part_ids"]:
            entry["part_ids"].append(pid)

    latest_by_sym: dict[str, dict[str, Any]] = {}
    for p in picks:
        sym = str(p.get("symbol") or "").strip().upper()
        if sym and sym not in latest_by_sym:
            latest_by_sym[sym] = {**p, "symbol": sym}
    tracked = [p for p in latest_by_sym.values() if str(p.get("atlas_track_key") or "").strip()]
    for p in best_picks(tracked):
        tk = str(p["atlas_track_key"])
        if tk not in tracks:
            continue
        if len(tracks[tk]["top_picks"]) < 3:
            tracks[tk]["top_picks"].append(
                {
                    "pick_id": str(p["pick_id"]),
                    "symbol": str(p["symbol"]),
                    "name": str(p.get("name") or ""),
                    "grade": str(p.get("grade") or "B"),
                    "part_id": str(p.get("atlas_part_id") or ""),
                }
            )

    return {"trade_date": str(latest_td)[:10], "tracks": tracks}


def get_review_ai_picks(db: DuckDBClient, *, user_id: str, trade_date: str | None = None) -> dict[str, Any]:
    """Return non-clobbering AI tomorrow review picks for `/review` (SOPWizard & AuctionJudgePanel)."""
    today = sessions.now_cn().date()
    if trade_date and trade_date > today.isoformat():
        return {"trade_date": "", "items": []}
    td = trade_date or db.fetch_scalar(
        """SELECT MAX(p.trade_date) FROM intel_agent_picks p JOIN agent_runs r ON r.run_id=p.run_id
           WHERE r.owner_user_id='' AND r.market='CN_A' AND p.market=r.market AND r.status='COMPLETED'
             AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
             AND p.trade_date=r.trade_date AND p.trade_date<=?""", [today],
    )
    if not td:
        return {"trade_date": "", "items": []}

    rows = db.fetchall_dicts(
        """
        SELECT p.* FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE r.owner_user_id='' AND r.market='CN_A' AND p.market=r.market AND r.status='COMPLETED'
          AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
          AND p.trade_date=r.trade_date AND p.trade_date = ? AND p.grade IN ('S', 'A')
          AND r.run_id = (
              SELECT latest.run_id FROM agent_runs latest
              WHERE latest.market='CN_A' AND latest.owner_user_id='' AND latest.status='COMPLETED'
                AND latest.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
                AND latest.trade_date=p.trade_date
                AND EXISTS (SELECT 1 FROM intel_agent_picks ip WHERE ip.run_id=latest.run_id
                            AND ip.market=latest.market AND ip.trade_date=latest.trade_date)
              ORDER BY latest.finished_at DESC NULLS LAST, latest.started_at DESC NULLS LAST, latest.run_id DESC LIMIT 1
          )
          AND NOT EXISTS (SELECT 1 FROM user_agent_sync_log s
              WHERE s.user_id=? AND s.trade_date=p.trade_date AND upper(s.symbol)=upper(p.symbol) AND s.status='DISMISSED')
        ORDER BY CASE p.grade WHEN 'S' THEN 0 ELSE 1 END, p.composite_score DESC, p.pick_id ASC
        """,
        [str(td)[:10], user_id.strip()],
    )
    synced = set()
    if user_id:
        synced = {r["pick_id"] for r in db.fetchall_dicts(
            """SELECT pick_id FROM user_agent_sync_log WHERE user_id=? AND trade_date=?
               AND target_module='REVIEW_PLAN' AND status='ACTIVE'""", [user_id, str(td)[:10]],
        )}
    stage = get_current_market_gate(db, trade_date=str(td)[:10])["emotion_stage"] if rows else "待核验"
    balanced = select_balanced_picks([_format_pick(row) for row in rows], max_picks=8, emotion_stage=stage)
    items = [{**r, "synced": r["pick_id"] in synced} for r in balanced]
    return {"trade_date": str(td)[:10], "items": items}


def list_agent_runs(db: DuckDBClient, *, user_id: str = "", limit: int = 20) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT run_id, owner_user_id, trade_date, run_kind, style_mode, symbol, query_text,
               status, engine_mode, model_tier, brief_title, brief_summary, latency_ms, finished_at
        FROM agent_runs
        WHERE (owner_user_id = '' OR owner_user_id = ?) AND market='CN_A' AND trade_date<=?
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [user_id.strip(), sessions.now_cn().date(), limit],
    )
    return [
        {
            "run_id": str(r["run_id"]),
            "is_private": bool(str(r.get("owner_user_id") or "").strip()),
            "trade_date": str(r["trade_date"]),
            "run_kind": str(r["run_kind"]),
            "style_mode": str(r.get("style_mode") or ""),
            "symbol": str(r.get("symbol") or ""),
            "query_text": str(r.get("query_text") or ""),
            "status": str(r.get("status") or ""),
            "engine_mode": str(r.get("engine_mode") or ""),
            "model_tier": str(r.get("model_tier") or ""),
            "brief_title": str(r.get("brief_title") or ""),
            "brief_summary": str(r.get("brief_summary") or ""),
            "latency_ms": int(r.get("latency_ms") or 0),
            "finished_at": str(r.get("finished_at") or ""),
        }
        for r in rows
    ]


def get_agent_run_detail(db: DuckDBClient, run_id: str, *, user_id: str = "") -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT * FROM agent_runs WHERE run_id=? AND market='CN_A' AND trade_date<=? AND status='COMPLETED'",
        [run_id, sessions.now_cn().date()],
    )
    if not row:
        raise HTTPException(status_code=404, detail="未找到该研判任务记录")
    owner = str(row.get("owner_user_id") or "").strip()
    if owner and owner != user_id.strip():
        raise HTTPException(status_code=403, detail="无权查看他人的定向研判记录")

    params = [run_id, row["trade_date"], row["market"]]
    cats = db.fetchall_dicts("SELECT * FROM intel_agent_catalysts WHERE run_id=? AND trade_date=? AND market=?", params)
    picks = db.fetchall_dicts(
        """SELECT * FROM intel_agent_picks WHERE run_id=? AND trade_date=? AND market=?
           ORDER BY CASE grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END,
                    composite_score DESC, pick_id ASC""",
        params,
    )
    return {
        "run_id": str(row["run_id"]),
        "trade_date": str(row["trade_date"]),
        "run_kind": str(row["run_kind"]),
        "style_mode": str(row.get("style_mode") or ""),
        "query_text": str(row.get("query_text") or ""),
        "engine_mode": str(row.get("engine_mode") or ""),
        "model_tier": str(row.get("model_tier") or ""),
        "brief_title": str(row.get("brief_title") or ""),
        "brief_summary": str(row.get("brief_summary") or ""),
        "market_gate": _decode(row.get("gate_snapshot_json"), {}),
        "steps": _decode(row.get("steps_json"), []),
        "tool_trace": _decode(row.get("tool_trace_json"), []),
        "personas_debate": _decode(row.get("personas_debate_json"), []),
        "source_stats": _decode(row.get("source_stats_json"), {}),
        "catalysts": [_format_catalyst(c) for c in cats],
        "picks": [_format_pick(p) for p in best_picks(picks)],
    }
