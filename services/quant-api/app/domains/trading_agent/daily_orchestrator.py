"""Unified Full-Day 4-Node + Intraday Hard-Event Orchestrator (ADR-004 + ADR-005).

Coordinates:
- PREMARKET_0845: L1/L2 overnight overseas + announcements -> Atlas map + fast_model catalyst brief
- AUCTION_0926: 09:25 auction strength verification (R08 +1%~+4.5% confirm vs >=+6% over-consensus abort)
- INTRADAY_ALERT: Materiality-gated incremental check (zero LLM cost on noise) + hard-event sentinel w/ debounce
- POSTMARKET_1525: Zero-LLM deterministic T+1/T+3 ledger settlement & emotion snapshot
- POSTMARKET_1730: Full LHB + crowding + hybrid funnel (reasoning_model) + ledger + memories + S-grade silent auto-sync
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings
from app.domains.admin.settings_store import KEY_AGENT_POLICY, get_setting, set_setting
from app.domains.copilot.metering import record_background_llm_usage
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.market.radar_service import get_market_auction_map
from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.domains.trading_agent.collector_service import collect_multilayer_intel
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.ledger_memory_service import (
    enrich_postmarket_memories_with_llm,
    extract_episodic_memories_from_settled,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
from app.domains.trading_agent.sync_service import sync_active_users_after_postmarket
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL, agent_job_lock_key, agent_sentinel_debounce_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

DEFAULT_AGENT_POLICY: dict[str, Any] = {
    "max_daily_auto_picks": 5,
    "intraday_poll_minutes": 20,
    "enable_premarket": True,
    "enable_auction": True,
    "enable_intraday": True,
    "enable_postmarket": True,
}


def get_agent_policy(db: DuckDBClient) -> dict[str, Any]:
    raw = get_setting(db, KEY_AGENT_POLICY, None)
    merged = dict(DEFAULT_AGENT_POLICY)
    if isinstance(raw, dict):
        for k in DEFAULT_AGENT_POLICY:
            if k in raw and raw[k] is not None:
                merged[k] = raw[k]
    return merged


def set_agent_policy(
    db: DuckDBClient,
    updates: dict[str, Any],
    *,
    updated_by: str | None = None,
) -> dict[str, Any]:
    cur = get_agent_policy(db)
    for k in DEFAULT_AGENT_POLICY:
        if k in updates and updates[k] is not None:
            cur[k] = updates[k]
    cur["max_daily_auto_picks"] = max(1, min(10, int(cur["max_daily_auto_picks"])))
    cur["intraday_poll_minutes"] = max(5, min(60, int(cur["intraday_poll_minutes"])))
    set_setting(db, KEY_AGENT_POLICY, cur, updated_by=updated_by)
    return cur


def _build_dual_engine_sector_spotlight(db: DuckDBClient, td_iso: str) -> dict[str, Any]:
    """Compute Top 3~5 dual-engine resonance sectors & crowded warnings for morning/evening briefs."""
    try:
        super_board = get_dual_engine_sector_board(db, level="SUPER", trade_date=td_iso, limit=12)
        ind_board = get_dual_engine_sector_board(db, level="INDUSTRY", trade_date=td_iso, limit=8)
        focus_top5 = [
            {
                "sector_code": s.get("sector_code", ""),
                "sector_name": s.get("sector_name", ""),
                "lifecycle_stage": s.get("lifecycle_stage", "NEUTRAL"),
                "lifecycle_label": s.get("lifecycle_label", "轮动观察"),
                "resonance_score": s.get("resonance_score", 0.0),
                "red_ratio_pct": s.get("red_ratio_pct", 0.0),
                "rs_5d_pct": s.get("rs_5d_pct", 0.0),
                "vol_ratio_5d": s.get("vol_ratio_5d", 1.0),
                "zt_cnt": s.get("zt_cnt", 0),
                "core_leaders": [c.get("name") for c in (s.get("core_leaders") or [])[:3]],
            }
            for s in (super_board.get("focus_top5") or [])[:5]
        ]
        crowded = [
            str(s.get("sector_name") or "")
            for s in (super_board.get("sectors") or [])
            if str(s.get("lifecycle_stage") or "").upper() == "CROWDED"
        ][:3]
        top_industries = [
            f"{s.get('sector_name')}({s.get('lifecycle_label')}·{safe_float(s.get('resonance_score')):.0f}分)"
            for s in (ind_board.get("focus_top5") or [])[:4]
        ]
        return {"focus_top5": focus_top5, "crowded": crowded, "top_industries": top_industries}
    except Exception:
        return {"focus_top5": [], "crowded": [], "top_industries": []}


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
    try:
        td_obj = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        td_obj = now.date()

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
            int(market_gate.get("position_cap_pct") or 30),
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
    try:
        td_obj = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        td_obj = now.date()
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


def evaluate_auction_verdicts(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    market_gate: dict[str, Any],
) -> dict[str, Any]:
    """09:26 Auction Verification consuming frozen 09:25 call-auction matrix first, with fallback heuristics."""
    confirmed: list[dict[str, Any]] = []
    aborted: list[dict[str, Any]] = []

    td_clean = str(trade_date)[:10]
    frozen_rows = db.fetchall_dicts(
        """
        SELECT symbol, name, hunter_score, sector_name, sector_score,
               dual_ai_prob, dual_veto, verdict_tier
        FROM auction_candidates_daily
        WHERE trade_date = ? AND is_frozen = TRUE
        ORDER BY dual_ai_prob DESC, hunter_score DESC
        LIMIT 24
        """,
        [td_clean],
    )
    if frozen_rows:
        # Strict OLTP/OLAP separation: fetch real 09:25 m_price & auc_pct_chg from OLAP daily_auction
        auc_olap_map = {
            str(r["symbol"]).upper(): r
            for r in db.fetchall_dicts(
                "SELECT UPPER(symbol) AS symbol, m_price, auc_pct_chg FROM daily_auction WHERE trade_date = ?",
                [td_clean],
            )
        }
        for fr in frozen_rows:
            tier = str(fr.get("verdict_tier") or "WATCH").upper()
            if tier == "LOCKED_LIMIT":
                continue
            sym = str(fr["symbol"]).upper()
            nm = str(fr.get("name") or sym)
            olap = auc_olap_map.get(sym) or {}
            auc_pct = round(safe_float(olap.get("auc_pct_chg"), 0.0), 2)
            ref_px = safe_float(olap.get("m_price"), 0.0)
            prob = round(safe_float(fr.get("dual_ai_prob"), 0.0), 1)
            sec_nm = str(fr.get("sector_name") or "主线")
            is_veto = bool(fr.get("dual_veto")) or tier == "HIGH_RISK" or auc_pct >= 6.0

            if is_veto:
                item = {
                    "symbol": sym,
                    "name": nm,
                    "auc_pct": auc_pct,
                    "verdict": "AUCTION_ABORT",
                    "note": f"09:25定格高危否决（{sec_nm}，综合胜率 {prob:.0f}%，防高开一致兑现）",
                }
                aborted.append(item)
                record_decision_ledger_entry(
                    db,
                    run_id=run_id,
                    trade_date=trade_date,
                    symbol=sym,
                    name=nm,
                    action_verdict="AUCTION_ABORT",
                    primary_persona="emotion_cycle",
                    arbitration_rule_id="ARB_02_CLIMAX_SELL_CONSENSUS",
                    emotion_stage=str(market_gate.get("emotion_stage") or ""),
                    ref_price=ref_px,
                )
            elif tier == "CORE_MEAT" and market_gate.get("allow_new_buy", True):
                item = {
                    "symbol": sym,
                    "name": nm,
                    "auc_pct": auc_pct,
                    "verdict": "AUCTION_CONFIRM",
                    "note": f"09:25定格核心优选（{sec_nm}，综合胜率 {prob:.0f}%，温和承接确认）",
                }
                confirmed.append(item)
                record_decision_ledger_entry(
                    db,
                    run_id=run_id,
                    trade_date=trade_date,
                    symbol=sym,
                    name=nm,
                    action_verdict="AUCTION_CONFIRM",
                    primary_persona="emotion_cycle",
                    arbitration_rule_id=str(market_gate.get("arbitration_rule_id") or ""),
                    emotion_stage=str(market_gate.get("emotion_stage") or ""),
                    ref_price=ref_px,
                )
        return {"confirmed": confirmed[:5], "aborted": aborted[:5], "source": "frozen_0925_matrix"}

    try:
        auc_map = get_market_auction_map(db)
    except Exception:
        auc_map = {}

    # Fallback when 09:25 frozen matrix is unavailable (e.g., cold offline run)
    rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, COALESCE(d.name, lp.symbol) AS name, lp.close, lp.is_break, lp.limit_times
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = (SELECT MAX(trade_date) FROM limit_pool_history)
          AND lp.limit_type = 'u'
        ORDER BY lp.fd_amount_yi DESC
        LIMIT 12
        """
    )

    for r in rows:
        sym = str(r["symbol"]).upper()
        nm = str(r["name"])
        auc = auc_map.get(sym) or {}
        auc_pct = safe_float(auc.get("aucPct"), None) if auc.get("aucPct") is not None else None
        if auc_pct is None:
            continue
        ref_px = safe_float(r.get("close"), 10.0)
        if auc_pct >= 6.0:
            item = {"symbol": sym, "name": nm, "auc_pct": round(auc_pct, 2), "verdict": "AUCTION_ABORT", "note": "竞价高开>=6%过度一致陷阱，防开盘兑现"}
            aborted.append(item)
            record_decision_ledger_entry(
                db,
                run_id=run_id,
                trade_date=trade_date,
                symbol=sym,
                name=nm,
                action_verdict="AUCTION_ABORT",
                primary_persona="emotion_cycle",
                arbitration_rule_id="ARB_02_CLIMAX_SELL_CONSENSUS",
                emotion_stage=str(market_gate.get("emotion_stage") or ""),
                ref_price=ref_px,
            )
        elif 1.0 <= auc_pct <= 4.5 and market_gate.get("allow_new_buy", True):
            item = {"symbol": sym, "name": nm, "auc_pct": round(auc_pct, 2), "verdict": "AUCTION_CONFIRM", "note": "温和超预期竞价(+1%~+4.5%)，符合弱转强承接窗口"}
            confirmed.append(item)
            record_decision_ledger_entry(
                db,
                run_id=run_id,
                trade_date=trade_date,
                symbol=sym,
                name=nm,
                action_verdict="AUCTION_CONFIRM",
                primary_persona="emotion_cycle",
                arbitration_rule_id=str(market_gate.get("arbitration_rule_id") or ""),
                emotion_stage=str(market_gate.get("emotion_stage") or ""),
                ref_price=ref_px,
            )

    return {"confirmed": confirmed[:5], "aborted": aborted[:5]}


def emit_intraday_sentinel_alert(
    symbol: str,
    event_kind: str,
    headline: str,
    detail: str,
    *,
    debounce_seconds: int = 900,
) -> bool:
    """Publish debounced intraday hard-event alert via Redis Pub/Sub (never spams)."""
    rt = get_redis_runtime()
    dkey = agent_sentinel_debounce_key(symbol, event_kind)
    if not rt.acquire_single_flight(dkey, ttl_seconds=float(debounce_seconds)):
        return False
    rt.publish_event(
        {
            "type": "agent_sentinel_alert",
            "symbol": symbol.upper(),
            "event_kind": event_kind,
            "headline": headline[:120],
            "detail": detail[:320],
            "ts": datetime.now(UTC).isoformat(),
        },
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return True


async def run_scheduled_slot(
    db: DuckDBClient,
    *,
    slot_kind: str,
    trade_date: str | None = None,
    style_mode: str = "short_mainline",
    offline_only: bool = False,
    settings: Settings | None = None,
    bypass_lock: bool = False,
) -> dict[str, Any]:
    """Execute one unified daily schedule slot with Redis Single-Flight protection."""
    ensure_intel_baseline_if_empty(db)
    td_iso = trade_date or _latest_db_trade_date(db, settings)
    rt = get_redis_runtime()
    lock_key = agent_job_lock_key(slot_kind, td_iso)

    if not bypass_lock and not rt.acquire_single_flight(lock_key, ttl_seconds=120.0):
        return {"skipped": True, "reason": "single_flight_locked", "slot_kind": slot_kind, "trade_date": td_iso}

    t0 = time.perf_counter()
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    market_gate = get_current_market_gate(db, trade_date=td_iso)

    try:
        if slot_kind == "POSTMARKET_1525":
            # Pure deterministic zero-LLM settlement wave
            settle_stats = settle_pending_ledger_entries(db)
            title = f"{td_iso} 收盘结算与情绪初评（{market_gate['emotion_stage']}）"
            summary_md = (
                f"### 【收盘确定性结算】\n"
                f"- 当日市场情绪初评：**{market_gate['emotion_stage']}**（{market_gate['index_regime']}，涨停 {market_gate.get('zt_cnt', 0)} / 跌停 {market_gate.get('dt_cnt', 0)}，仓位硬顶 {market_gate['position_cap_pct']}%）。\n"
                f"- 决策账本自动结算：核验 {settle_stats['checked']} 条，完成 T+1 结算 {settle_stats['settled_t1']} 条、T+3 结算 {settle_stats['settled_t3']} 条。\n"
                f"- 等待 17:15 龙虎榜与席位归档后生成终版复盘剧本与 S 级精选同步。"
            )
            brief_id = _persist_daily_brief(
                db,
                trade_date=td_iso,
                slot_kind=slot_kind,
                run_id=run_id,
                market_gate=market_gate,
                engine_mode="零大模型确定性结算",
                title=title,
                summary_md=summary_md,
                structured={"settlement": settle_stats, "gate": market_gate},
            )
            _persist_scheduled_run(
                db,
                run_id=run_id,
                trade_date=td_iso,
                run_kind="SCHEDULED_SETTLEMENT",
                style_mode=style_mode,
                engine_mode="零大模型确定性结算",
                model_tier="ENGINE_B",
                brief_title=title,
                brief_summary=summary_md[:600],
                market_gate=market_gate,
                steps=[{"step": "收盘账本与情绪结算", "ok": True, "detail": f"结算 {settle_stats['settled_t1'] + settle_stats['settled_t3']} 条"}],
                source_stats=settle_stats,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {"slot_kind": slot_kind, "run_id": run_id, "brief_id": brief_id, "settlement": settle_stats}

        if slot_kind == "AUCTION_0926":
            auc_res = evaluate_auction_verdicts(db, run_id=run_id, trade_date=td_iso, market_gate=market_gate)
            title = f"{td_iso} 09:26 集合竞价核验 · 确认 {len(auc_res['confirmed'])} / 预警 {len(auc_res['aborted'])}"
            summary_md = (
                f"### 【09:26 集合竞价定调】{market_gate['emotion_stage']}（仓位上限 {market_gate['position_cap_pct']}%）\n"
                f"- 温和超预期确认（+1%~+4.5%）：**{len(auc_res['confirmed'])} 只**\n"
                f"- 过度一致预警（>=+6% 陷阱）：**{len(auc_res['aborted'])} 只**\n"
                f"- 仲裁要点：{market_gate['arbitration_decision']}"
            )
            brief_id = _persist_daily_brief(
                db,
                trade_date=td_iso,
                slot_kind=slot_kind,
                run_id=run_id,
                market_gate=market_gate,
                engine_mode="量化规则视图",
                title=title,
                summary_md=summary_md,
                structured={"auction": auc_res, "gate": market_gate},
            )
            _persist_scheduled_run(
                db,
                run_id=run_id,
                trade_date=td_iso,
                run_kind="SCHEDULED_AUCTION",
                style_mode=style_mode,
                engine_mode="量化规则视图",
                model_tier="ENGINE_B",
                brief_title=title,
                brief_summary=summary_md[:600],
                market_gate=market_gate,
                steps=[{"step": "09:26竞价强度与一致陷阱核验", "ok": True}],
                source_stats={"confirmed": len(auc_res["confirmed"]), "aborted": len(auc_res["aborted"])},
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {"slot_kind": slot_kind, "run_id": run_id, "brief_id": brief_id, "auction": auc_res}

        # PREMARKET_0845 | INTRADAY_ALERT | POSTMARKET_1730 -> Multi-layer collect + Hybrid Funnel
        use_web_search = False
        if not offline_only and slot_kind in ("PREMARKET_0845", "POSTMARKET_1730"):
            try:
                from app.connectors.research_sources.web_search import resolve_search_credentials

                creds = resolve_search_credentials(db, settings=settings)
                use_web_search = bool(
                    creds.get("enabled") and (creds.get("bocha_api_key") or creds.get("tavily_api_key"))
                )
            except Exception:
                use_web_search = False

        raw_items, source_stats = await collect_multilayer_intel(
            db,
            settings=settings,
            trade_date=td_iso,
            include_public_feeds=True,
            include_web_search=use_web_search,
            include_personal_clips=False,  # Strict shared-run isolation: NEVER read private user clips
            offline_only=offline_only,
        )

        # Intraday Materiality Gate: zero LLM calls if no high-signal catalyst passed gate!
        if slot_kind == "INTRADAY_ALERT" and int(source_stats.get("materiality_passed") or 0) == 0:
            return {
                "skipped": True,
                "reason": "intraday_materiality_gate_zero_llm",
                "slot_kind": slot_kind,
                "trade_date": td_iso,
                "source_stats": source_stats,
            }

        model_tier = "reasoning" if slot_kind == "POSTMARKET_1730" else "fast"
        funnel = await run_hybrid_funnel(
            db,
            run_id=run_id,
            trade_date=td_iso,
            raw_items=raw_items,
            style_mode=style_mode,
            max_picks=8 if slot_kind == "POSTMARKET_1730" else 5,
            model_tier=model_tier,
            settings=settings,
        )

        picks = funnel["picks"]
        catalysts = funnel["catalysts"]
        gate = funnel["market_gate"]
        if funnel.get("model_tier") != "ENGINE_B":
            record_background_llm_usage(
                db,
                agent_role="daily_briefing",
                engine_mode=str(funnel.get("engine_mode") or "大模型"),
                model_name=str(funnel.get("model_name") or ""),
                prompt_tokens=int(funnel.get("prompt_tokens") or 0),
                completion_tokens=int(funnel.get("completion_tokens") or 0),
                status_str="OK",
                settings=settings,
            )

        # Record S/A/AVOID decisions into immutable decision ledger for T+1/T+3 verification
        for p in picks:
            if p["grade"] in ("S", "A"):
                record_decision_ledger_entry(
                    db,
                    run_id=run_id,
                    pick_id=p["pick_id"],
                    trade_date=td_iso,
                    symbol=p["symbol"],
                    name=p["name"],
                    action_verdict="BUY_PLAN",
                    primary_persona="catalyst_logic" if style_mode == "event_lurk" else "emotion_cycle",
                    arbitration_rule_id=p["arbitration_rule_id"],
                    emotion_stage=gate["emotion_stage"],
                    ref_price=safe_float((p.get("quant_facts") or {}).get("price"), 0.0),
                    stop_price=safe_float(p.get("stop_price"), 0.0),
                )
            elif p["grade"] == "AVOID":
                record_decision_ledger_entry(
                    db,
                    run_id=run_id,
                    pick_id=p["pick_id"],
                    trade_date=td_iso,
                    symbol=p["symbol"],
                    name=p["name"],
                    action_verdict="HARD_VETO",
                    primary_persona="emotion_cycle",
                    arbitration_rule_id=p["arbitration_rule_id"],
                    emotion_stage=gate["emotion_stage"],
                    ref_price=safe_float((p.get("quant_facts") or {}).get("price"), 0.0),
                    stop_price=safe_float(p.get("stop_price"), 0.0),
                )

        run_kind_map = {
            "PREMARKET_0845": "SCHEDULED_PREMARKET",
            "INTRADAY_ALERT": "SCHEDULED_INTRADAY",
            "POSTMARKET_1730": "SCHEDULED_POSTMARKET",
        }
        latency_ms = int((time.perf_counter() - t0) * 1000)
        steps = [
            {"step": "多源情报采集与去重", "ok": True, "count": len(raw_items)},
            {"step": "主线催化提炼与产业全景映射", "ok": True, "count": len(catalysts)},
            {"step": "站内量价/龙虎榜/拥挤度硬核核验", "ok": True, "count": len(picks)},
            {"step": "证据链证伪与分级定级", "ok": True, "engine": funnel["engine_mode"]},
        ]

        _persist_scheduled_run(
            db,
            run_id=run_id,
            trade_date=td_iso,
            run_kind=run_kind_map.get(slot_kind, "SCHEDULED_POSTMARKET"),
            style_mode=style_mode,
            engine_mode=funnel["engine_mode"],
            model_tier=funnel["model_tier"],
            brief_title=funnel["brief_title"],
            brief_summary=funnel["brief_summary"],
            market_gate=gate,
            steps=steps,
            source_stats=source_stats,
            latency_ms=latency_ms,
        )

        sector_spotlight = _build_dual_engine_sector_spotlight(db, td_iso)
        brief_lines = [
            f"### 【天时定调】{gate['emotion_stage']} · {gate['index_regime']}（仓位硬顶 {gate['position_cap_pct']}%）",
            f"- {gate['arbitration_decision']}",
            "",
        ]
        if sector_spotlight["focus_top5"]:
            brief_lines.append("### 【双引擎板块共振 · 今日重点主线 Top 5】")
            for s in sector_spotlight["focus_top5"]:
                leaders_txt = "、".join(s["core_leaders"]) if s["core_leaders"] else "板块普涨"
                brief_lines.append(
                    f"- **[{s['lifecycle_label']}] {s['sector_name']}**（共振 {safe_float(s['resonance_score']):.0f} 分 / 红盘 {safe_float(s['red_ratio_pct']):.0f}% / 5日超额 {safe_float(s['rs_5d_pct']):+.1f}% / 核心：{leaders_txt}）"
                )
            if sector_spotlight["top_industries"]:
                brief_lines.append(f"- 细分先手分支：{' · '.join(sector_spotlight['top_industries'])}")
            if sector_spotlight["crowded"]:
                brief_lines.append(f"- 拥挤过热防追高：{'、'.join(sector_spotlight['crowded'])}")
            brief_lines.append("")
        brief_lines.append("### 【主线催化与产业映射】")
        for c in catalysts[:4]:
            brief_lines.append(f"- **[{c['event_type']}·{c['strength']}]** {c['title']}")
        brief_lines.append("")
        brief_lines.append("### 【精选与排雷结论】")
        for p in picks[:6]:
            brief_lines.append(f"- **[{p['grade']}级] {p['name']}（{p['symbol']}）**：{p['conviction_summary']}")
        brief_md = "\n".join(brief_lines)

        brief_id = _persist_daily_brief(
            db,
            trade_date=td_iso,
            slot_kind=slot_kind,
            run_id=run_id,
            market_gate=gate,
            engine_mode=funnel["engine_mode"],
            title=funnel["brief_title"],
            summary_md=brief_md,
            structured={
                "catalysts_count": len(catalysts),
                "picks_count": len(picks),
                "s_count": sum(1 for p in picks if p["grade"] == "S"),
                "avoid_count": sum(1 for p in picks if p["grade"] == "AVOID"),
                "dual_engine_sectors": sector_spotlight,
                "gate": gate,
            },
        )

        sync_summary: dict[str, Any] = {}
        memory_summary: dict[str, Any] = {}
        if slot_kind == "POSTMARKET_1730":
            # Extract anti-drift episodic memories + execute S-grade silent auto-sync to active users
            memory_summary = extract_episodic_memories_from_settled(db)
            if not offline_only:
                enrich_res = await enrich_postmarket_memories_with_llm(db, settings=settings)
                memory_summary = {**memory_summary, **enrich_res}
            sync_summary = sync_active_users_after_postmarket(db, run_id=run_id, trade_date=td_iso)
        elif slot_kind == "INTRADAY_ALERT" and picks:
            top_p = picks[0]
            emit_intraday_sentinel_alert(
                top_p["symbol"],
                "CATALYST_ALERT",
                f"盘中突发催化 · {top_p['name']} ({top_p['grade']}级)",
                top_p["conviction_summary"],
            )

        return {
            "slot_kind": slot_kind,
            "run_id": run_id,
            "brief_id": brief_id,
            "trade_date": td_iso,
            "engine_mode": funnel["engine_mode"],
            "catalysts_count": len(catalysts),
            "picks_count": len(picks),
            "sync_summary": sync_summary,
            "memory_summary": memory_summary,
        }
    finally:
        if not bypass_lock:
            rt.release_single_flight(lock_key)
