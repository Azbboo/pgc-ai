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
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.trading_agent.collector_service import collect_multilayer_intel, query_intel_raw_feed
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.sync_service import (
    DEFAULT_AI_WATCHLIST_GROUP,
    get_or_create_trading_profile,
    lazy_sync_user_if_stale,
)
from app.domains.watchlist.service import upsert_watchlist_symbol
from app.services.market_data_service import normalize_symbol
from app.services.research_pool_service import add_and_analyze_pool
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _decode(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except Exception:
            return default
    return default


def _sse(event: str, payload: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _format_catalyst(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "catalyst_id": str(r["catalyst_id"]),
        "run_id": str(r["run_id"]),
        "trade_date": str(r["trade_date"]),
        "title": str(r["title"]),
        "event_type": str(r.get("event_type") or "主线题材"),
        "strength": str(r.get("strength") or "MEDIUM"),
        "direction": str(r.get("direction") or "BULL"),
        "summary": str(r.get("summary") or ""),
        "themes": _decode(r.get("themes_json"), []),
        "atlas_track_key": str(r.get("atlas_track_key") or ""),
        "atlas_part_id": str(r.get("atlas_part_id") or ""),
        "evidence_item_ids": _decode(r.get("evidence_item_ids_json"), []),
    }


def _format_pick(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "pick_id": str(r["pick_id"]),
        "run_id": str(r["run_id"]),
        "catalyst_id": str(r.get("catalyst_id") or ""),
        "trade_date": str(r["trade_date"]),
        "symbol": str(r["symbol"]),
        "name": str(r.get("name") or ""),
        "industry": str(r.get("industry") or ""),
        "style_mode": str(r.get("style_mode") or "short_mainline"),
        "grade": str(r.get("grade") or "B"),
        "composite_score": safe_float(r.get("composite_score"), 0.0),
        "quant_score": safe_float(r.get("quant_score"), 0.0),
        "catalyst_score": safe_float(r.get("catalyst_score"), 0.0),
        "conviction_summary": str(r.get("conviction_summary") or ""),
        "bull_points": _decode(r.get("bull_points_json"), []),
        "risk_counterpoints": _decode(r.get("risk_counterpoints_json"), []),
        "quant_facts": _decode(r.get("quant_facts_json"), {}),
        "strike_low": safe_float(r.get("strike_low"), 0.0),
        "strike_high": safe_float(r.get("strike_high"), 0.0),
        "stop_price": safe_float(r.get("stop_price"), 0.0),
        "target_price": safe_float(r.get("target_price"), 0.0),
        "rr_ratio": safe_float(r.get("rr_ratio"), 0.0),
        "atlas_track_key": str(r.get("atlas_track_key") or ""),
        "atlas_part_id": str(r.get("atlas_part_id") or ""),
        "arbitration_rule_id": str(r.get("arbitration_rule_id") or ""),
        "auto_sync_eligible": bool(r.get("auto_sync_eligible")),
    }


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
    profile = get_or_create_trading_profile(db, user_id)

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


def get_latest_briefings_bundle(
    db: DuckDBClient,
    *,
    user_id: str = "",
    market: str = "CN_A",
) -> dict[str, Any]:
    """Return Layer-1 market gate, 4-node daily briefs, latest shared catalysts & picks, and user sync status."""
    ensure_intel_baseline_if_empty(db)
    sync_info = lazy_sync_user_if_stale(db, user_id) if user_id else {"skipped": True}
    profile = get_or_create_trading_profile(db, user_id)
    gate = get_current_market_gate(
        db,
        capital_tier=str(profile.get("capital_tier") or "MID"),
        max_single_pos_pct=safe_float(profile.get("max_single_pos_pct"), 25.0),
    )

    brief_rows = db.fetchall_dicts(
        """
        SELECT * FROM agent_daily_briefs
        WHERE market = ? AND (owner_user_id = '' OR owner_user_id = ?)
        ORDER BY trade_date DESC, created_at DESC
        LIMIT 12
        """,
        [market, user_id.strip()],
    )
    briefs = [
        {
            "brief_id": str(b["brief_id"]),
            "trade_date": str(b["trade_date"]),
            "slot_kind": str(b["slot_kind"]),
            "run_id": str(b.get("run_id") or ""),
            "emotion_stage": str(b.get("emotion_stage") or ""),
            "index_regime": str(b.get("index_regime") or ""),
            "arbitration_rule_id": str(b.get("arbitration_rule_id") or ""),
            "position_cap_pct": int(b.get("position_cap_pct") or 30),
            "engine_mode": str(b.get("engine_mode") or ""),
            "title": str(b.get("title") or ""),
            "summary_md": str(b.get("summary_md") or ""),
            "structured": _decode(b.get("structured_json"), {}),
            "created_at": str(b.get("created_at") or ""),
        }
        for b in brief_rows
    ]

    latest_run = db.fetchone_dict(
        """
        SELECT * FROM agent_runs
        WHERE market = ? AND status = 'COMPLETED'
          AND (owner_user_id = '' OR owner_user_id = ?)
          AND run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
        ORDER BY finished_at DESC
        LIMIT 1
        """,
        [market, user_id.strip()],
    )

    catalysts: list[dict[str, Any]] = []
    picks: list[dict[str, Any]] = []
    latest_run_summary: dict[str, Any] | None = None
    if latest_run:
        rid = str(latest_run["run_id"])
        latest_run_summary = {
            "run_id": rid,
            "trade_date": str(latest_run["trade_date"]),
            "run_kind": str(latest_run["run_kind"]),
            "style_mode": str(latest_run.get("style_mode") or "short_mainline"),
            "engine_mode": str(latest_run.get("engine_mode") or ""),
            "brief_title": str(latest_run.get("brief_title") or ""),
            "brief_summary": str(latest_run.get("brief_summary") or ""),
            "finished_at": str(latest_run.get("finished_at") or ""),
        }
        cat_rows = db.fetchall_dicts("SELECT * FROM intel_agent_catalysts WHERE run_id = ? ORDER BY created_at ASC", [rid])
        pick_rows = db.fetchall_dicts(
            "SELECT * FROM intel_agent_picks WHERE run_id = ? ORDER BY CASE grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END, composite_score DESC",
            [rid],
        )
        catalysts = [_format_catalyst(c) for c in cat_rows]
        picks = [_format_pick(p) for p in pick_rows]

    return {
        "market_gate": gate,
        "profile": profile,
        "sync_status": sync_info,
        "latest_run": latest_run_summary,
        "briefs": briefs,
        "catalysts": catalysts,
        "picks": picks,
        "feed_preview": query_intel_raw_feed(db, limit=20),
    }


def get_stock_agent_verdict(db: DuckDBClient, symbol: str, *, user_id: str = "") -> dict[str, Any]:
    """Return latest Agent pick/verdict + evidence chain + K-line price overlays for one symbol."""
    sym = normalize_symbol(symbol)
    if not sym:
        return {"symbol": "", "has_verdict": False}

    row = db.fetchone_dict(
        """
        SELECT p.*, r.owner_user_id, r.engine_mode, r.run_kind
        FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE UPPER(p.symbol) = ?
          AND (r.owner_user_id = '' OR r.owner_user_id = ?)
        ORDER BY p.trade_date DESC, p.created_at DESC
        LIMIT 1
        """,
        [sym.upper(), user_id.strip()],
    )
    if not row:
        return {"symbol": sym, "has_verdict": False, "pick": None, "catalyst": None, "evidence_items": []}

    pick = _format_pick(row)
    cat_row = (
        db.fetchone_dict("SELECT * FROM intel_agent_catalysts WHERE catalyst_id = ?", [pick["catalyst_id"]])
        if pick["catalyst_id"]
        else None
    )
    cat = _format_catalyst(cat_row) if cat_row else None

    ev_ids: list[str] = list(cat["evidence_item_ids"]) if cat else []
    ev_items: list[dict[str, Any]] = []
    if ev_ids:
        placeholders = ",".join("?" for _ in ev_ids[:5])
        ev_rows = db.fetchall_dicts(
            f"SELECT item_id, source_name, category, title, summary, url, published_at FROM intel_raw_items WHERE item_id IN ({placeholders})",
            ev_ids[:5],
        )
        ev_items = [
            {
                "item_id": str(e["item_id"]),
                "source_name": str(e.get("source_name") or ""),
                "category": str(e.get("category") or ""),
                "title": str(e.get("title") or ""),
                "summary": str(e.get("summary") or ""),
                "url": str(e.get("url") or ""),
                "published_at": str(e.get("published_at") or ""),
            }
            for e in ev_rows
        ]

    return {
        "symbol": sym,
        "has_verdict": True,
        "engine_mode": str(row.get("engine_mode") or ""),
        "pick": pick,
        "catalyst": cat,
        "evidence_items": ev_items,
    }


def get_atlas_catalyst_overlays(db: DuckDBClient, *, trade_date: str | None = None) -> dict[str, Any]:
    """Aggregate active catalysts & top picks per Atlas track_key/part_id for `/atlas` pulse badges."""
    latest_td = trade_date or db.fetch_scalar("SELECT MAX(trade_date) FROM intel_agent_catalysts")
    if not latest_td:
        return {"trade_date": "", "tracks": {}}

    cats = db.fetchall_dicts(
        """
        SELECT c.* FROM intel_agent_catalysts c
        JOIN agent_runs r ON r.run_id = c.run_id
        WHERE r.owner_user_id = '' AND c.trade_date = ? AND COALESCE(c.atlas_track_key, '') <> ''
        ORDER BY c.created_at DESC
        """,
        [str(latest_td)[:10]],
    )
    picks = db.fetchall_dicts(
        """
        SELECT p.* FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE r.owner_user_id = '' AND p.trade_date = ? AND COALESCE(p.atlas_track_key, '') <> ''
        ORDER BY p.composite_score DESC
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

    for p in picks:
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
    if user_id:
        lazy_sync_user_if_stale(db, user_id)

    td = trade_date or db.fetch_scalar(
        "SELECT MAX(trade_date) FROM intel_agent_picks WHERE grade IN ('S', 'A')"
    )
    if not td:
        return {"trade_date": "", "items": []}

    rows = db.fetchall_dicts(
        """
        SELECT p.* FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE r.owner_user_id = '' AND p.trade_date = ? AND p.grade IN ('S', 'A')
        ORDER BY CASE p.grade WHEN 'S' THEN 0 ELSE 1 END, p.composite_score DESC
        LIMIT 8
        """,
        [str(td)[:10]],
    )

    dismissed_syms: set[str] = set()
    if user_id:
        d_rows = db.fetchall_dicts(
            """
            SELECT symbol FROM user_agent_sync_log
            WHERE user_id = ? AND trade_date = ? AND target_module = 'REVIEW_PLAN' AND status = 'DISMISSED'
            """,
            [user_id, str(td)[:10]],
        )
        dismissed_syms = {str(r["symbol"]).upper() for r in d_rows}

    items = [_format_pick(r) for r in rows if str(r["symbol"]).upper() not in dismissed_syms]
    return {"trade_date": str(td)[:10], "items": items}


def handle_pick_user_action(
    db: DuckDBClient,
    *,
    user_id: str,
    pick_id: str,
    action: str,
    group_name: str = DEFAULT_AI_WATCHLIST_GROUP,
    planned_pct: int | None = None,
    role: str = "trader",
) -> dict[str, Any]:
    """Execute user manual action on any Agent pick (add pool/watchlist, confirm AI_PENDING, or dismiss)."""
    row = db.fetchone_dict("SELECT * FROM intel_agent_picks WHERE pick_id = ?", [pick_id])
    if not row:
        raise HTTPException(status_code=404, detail="未找到该研判标的记录")

    sym = str(row["symbol"]).upper()
    td = row["trade_date"]
    now = datetime.now(UTC).replace(tzinfo=None)
    act = action.strip().upper()

    if act == "ADD_WATCHLIST":
        upsert_watchlist_symbol(db, user_id, sym, group_name or DEFAULT_AI_WATCHLIST_GROUP, role=role)
        return {"ok": True, "action": act, "symbol": sym, "group_name": group_name or DEFAULT_AI_WATCHLIST_GROUP}

    if act == "ADD_RESEARCH_POOL":
        add_and_analyze_pool(
            db,
            user_id=user_id,
            symbols=[sym],
            source_tag="情报研判加入",
            source_strategy=f"agent_{row.get('style_mode', 'short_mainline')}",
            planned_pct=planned_pct or 15,
            role=role,
        )
        return {"ok": True, "action": act, "symbol": sym}

    if act == "CONFIRM_PENDING":
        db.execute(
            """
            UPDATE user_battle_plan_meta
            SET plan_status = 'READY', origin_type = 'MANUAL', updated_at = ?
            WHERE user_id = ? AND UPPER(symbol) = ?
            """,
            [now, user_id, sym],
        )
        db.execute(
            """
            UPDATE user_agent_sync_log SET status = 'CONFIRMED', updated_at = ?
            WHERE user_id = ? AND UPPER(symbol) = ? AND status = 'ACTIVE'
            """,
            [now, user_id, sym],
        )
        return {"ok": True, "action": act, "symbol": sym, "plan_status": "READY"}

    if act == "DISMISS":
        for mod in ("WATCHLIST", "RESEARCH_POOL", "REVIEW_PLAN"):
            existing = db.fetchone_dict(
                "SELECT sync_id FROM user_agent_sync_log WHERE user_id = ? AND trade_date = ? AND UPPER(symbol) = ? AND target_module = ?",
                [user_id, td, sym, mod],
            )
            if existing:
                db.execute("UPDATE user_agent_sync_log SET status = 'DISMISSED', updated_at = ? WHERE sync_id = ?", [now, existing["sync_id"]])
            else:
                db.execute(
                    """
                    INSERT INTO user_agent_sync_log (
                        sync_id, user_id, trade_date, run_id, pick_id, symbol, target_module, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'DISMISSED', ?, ?)
                    """,
                    [f"syn_{uuid.uuid4().hex[:12]}", user_id, td, str(row["run_id"]), pick_id, sym, mod, now, now],
                )
        # Only remove auto-added items; NEVER remove user's manual watchlist or confirmed plans
        db.execute(
            "DELETE FROM user_watchlists WHERE user_id = ? AND UPPER(symbol) = ? AND origin_type = 'AGENT_AUTO'",
            [user_id, sym],
        )
        db.execute(
            "UPDATE user_battle_plan_meta SET plan_status = 'AI_ARCHIVED', updated_at = ? WHERE user_id = ? AND UPPER(symbol) = ? AND origin_type = 'AGENT_AUTO' AND plan_status = 'AI_PENDING'",
            [now, user_id, sym],
        )
        return {"ok": True, "action": act, "symbol": sym, "dismissed": True}

    raise HTTPException(status_code=400, detail=f"不支持的操作类型: {action}")


def list_agent_runs(db: DuckDBClient, *, user_id: str = "", limit: int = 20) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT run_id, owner_user_id, trade_date, run_kind, style_mode, symbol, query_text,
               status, engine_mode, model_tier, brief_title, brief_summary, latency_ms, finished_at
        FROM agent_runs
        WHERE (owner_user_id = '' OR owner_user_id = ?)
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [user_id.strip(), limit],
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
    row = db.fetchone_dict("SELECT * FROM agent_runs WHERE run_id = ?", [run_id])
    if not row:
        raise HTTPException(status_code=404, detail="未找到该研判任务记录")
    owner = str(row.get("owner_user_id") or "").strip()
    if owner and owner != user_id.strip():
        raise HTTPException(status_code=403, detail="无权查看他人的定向研判记录")

    cats = db.fetchall_dicts("SELECT * FROM intel_agent_catalysts WHERE run_id = ?", [run_id])
    picks = db.fetchall_dicts(
        "SELECT * FROM intel_agent_picks WHERE run_id = ? ORDER BY CASE grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END, composite_score DESC",
        [run_id],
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
        "picks": [_format_pick(p) for p in picks],
    }
