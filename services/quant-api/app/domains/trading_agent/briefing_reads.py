"""Dated intelligence reads for a single member or the public desk."""

from __future__ import annotations

import json
from typing import Any

from app.domains.cross_market.subtheme_catalog import BY_CODE, display_text, match_codes
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.archive_reads import query_intel_raw_feed
from app.domains.trading_agent.funnel_engine import get_current_market_gate
from app.domains.trading_agent.pick_ranking import LATENT, best_picks, setup_fields
from app.domains.trading_agent.profile_service import get_trading_profile
from app.services.market_data_service import normalize_symbol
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


def _format_catalyst(r: dict[str, Any]) -> dict[str, Any]:
    themes = [display_text(v) for v in _decode(r.get("themes_json"), []) if isinstance(v, str)]
    codes = [code for code, theme in BY_CODE.items() if theme.name in themes]
    return {
        "subtheme_codes": codes or match_codes(f"{r['title']} {r.get('summary') or ''}"),
        "catalyst_id": str(r["catalyst_id"]),
        "run_id": str(r["run_id"]),
        "trade_date": str(r["trade_date"]),
        "title": display_text(str(r["title"])),
        "event_type": str(r.get("event_type") or "主线题材"),
        "strength": str(r.get("strength") or "MEDIUM"),
        "direction": str(r.get("direction") or "BULL"),
        "summary": display_text(str(r.get("summary") or "")),
        "themes": themes,
        "atlas_track_key": str(r.get("atlas_track_key") or ""),
        "atlas_part_id": str(r.get("atlas_part_id") or ""),
        "evidence_item_ids": _decode(r.get("evidence_item_ids_json"), []),
    }


def _format_pick(r: dict[str, Any]) -> dict[str, Any]:
    decoded = _decode(r.get("quant_facts_json"), {})
    facts = decoded if isinstance(decoded, dict) else {}
    setup = setup_fields({**facts, **r})
    if setup["setup_type"] in LATENT:
        # Keep the Phase 1 wire enum stable. The stored decision retains the latent wave.
        legacy = {**facts, "symbol": r["symbol"], "name": r.get("name")}
        for key in ("setup_type", "latent_wave", "early_ignition_subtheme", "quant_facts", "quant_facts_json"):
            legacy.pop(key, None)
        setup = {
            **setup_fields(legacy),
            "early_setup_type": setup["setup_type"],
            "setup_reason": setup["setup_reason"],
            "early_setup_label": setup["setup_label"],
        }
    sources = facts.get("candidate_sources") or facts.get("market_sources") or []
    tags = [s for s in sources if isinstance(s, str)] if isinstance(sources, list) else []
    facts = {**facts, **setup, "candidate_sources": tags}
    for key in ("boards", "price", "pct_chg"):
        if key in facts:
            value = observed(facts[key], positive=key == "price")
            facts[key] = int(value) if key == "boards" and value is not None else value
    return {
        **setup,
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
        "quant_facts": facts,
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


def get_latest_briefings_bundle(
    db: DuckDBClient,
    *,
    user_id: str = "",
    market: str = "CN_A",
) -> dict[str, Any]:
    """Return Layer-1 market gate, 4-node daily briefs, latest shared catalysts & picks, and user sync status."""
    ensure_intel_baseline_if_empty(db)
    profile = get_trading_profile(db, user_id)
    sync_info = {"skipped": True, "last_synced_trade_date": profile["last_synced_trade_date"]}
    now = sessions.now_cn()
    end = now.date()
    gate = get_current_market_gate(
        db,
        trade_date=_latest_db_trade_date(db),
        capital_tier=str(profile.get("capital_tier") or "MID"),
        max_single_pos_pct=safe_float(profile.get("max_single_pos_pct"), 25.0),
    )

    brief_rows = db.fetchall_dicts(
        """
        SELECT b.* FROM agent_daily_briefs b
        WHERE b.market = ? AND b.trade_date <= ? AND (b.owner_user_id = '' OR b.owner_user_id = ?)
          AND (b.run_id='' OR EXISTS (SELECT 1 FROM agent_runs r WHERE r.run_id=b.run_id AND r.market=b.market
              AND r.trade_date=b.trade_date AND r.status='COMPLETED' AND r.owner_user_id=b.owner_user_id))
        ORDER BY trade_date DESC, created_at DESC
        LIMIT 12
        """,
        [market, end, user_id.strip()],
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
            "position_cap_pct": int(b.get("position_cap_pct") or 0),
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
        WHERE market = ? AND trade_date <= ? AND status = 'COMPLETED'
          AND (owner_user_id = '' OR owner_user_id = ?)
          AND run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
        ORDER BY trade_date DESC, finished_at DESC NULLS LAST, started_at DESC NULLS LAST, run_id DESC
        LIMIT 1
        """,
        [market, end, user_id.strip()],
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
        cat_rows = db.fetchall_dicts(
            "SELECT * FROM intel_agent_catalysts WHERE run_id = ? AND trade_date = ? AND market=? ORDER BY created_at ASC",
            [rid, latest_run["trade_date"], market],
        )
        pick_rows = db.fetchall_dicts(
            """SELECT p.* FROM intel_agent_picks p WHERE p.run_id = ? AND p.trade_date = ? AND p.market=?
               AND NOT EXISTS (SELECT 1 FROM user_agent_sync_log s WHERE s.user_id=? AND s.trade_date=p.trade_date
                               AND upper(s.symbol)=upper(p.symbol) AND s.status='DISMISSED')
               ORDER BY CASE grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END,
                        composite_score DESC, pick_id ASC""",
            [rid, latest_run["trade_date"], market, user_id.strip()],
        )
        catalysts = [_format_catalyst(c) for c in cat_rows]
        picks = [_format_pick(p) for p in best_picks(pick_rows)]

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


def get_stock_agent_verdict(
    db: DuckDBClient, symbol: str, *, user_id: str = "", pick_id: str = ""
) -> dict[str, Any]:
    """Return latest Agent pick/verdict + evidence chain + K-line price overlays for one symbol."""
    sym = normalize_symbol(symbol)
    if not sym:
        return {"symbol": "", "has_verdict": False}

    now = sessions.now_cn()
    row = db.fetchone_dict(
        """
        SELECT p.*, r.owner_user_id, r.engine_mode, r.run_kind, r.finished_at
        FROM intel_agent_picks p
        JOIN agent_runs r ON r.run_id = p.run_id
        WHERE UPPER(p.symbol) = ? AND p.trade_date <= ? AND r.trade_date = p.trade_date
          AND r.status = 'COMPLETED' AND r.market = 'CN_A' AND p.market = r.market
          AND r.run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET', 'SCHEDULED_INTRADAY', 'USER_MISSION')
          AND (r.owner_user_id = '' OR r.owner_user_id = ?)
          AND (? = '' OR p.pick_id = ?)
          AND NOT EXISTS (SELECT 1 FROM user_agent_sync_log s WHERE s.user_id=? AND s.trade_date=p.trade_date
                          AND upper(s.symbol)=upper(p.symbol) AND s.status='DISMISSED')
        ORDER BY p.trade_date DESC, r.finished_at DESC NULLS LAST, r.started_at DESC NULLS LAST, r.run_id DESC,
                 CASE p.grade WHEN 'S' THEN 0 WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END,
                 p.composite_score DESC, p.pick_id ASC
        LIMIT 1
        """,
        [sym.upper(), now.date(), user_id.strip(), pick_id, pick_id, user_id.strip()],
    )
    if not row:
        return {"symbol": sym, "has_verdict": False, "pick": None, "catalyst": None, "evidence_items": []}

    pick = _format_pick(row)
    cat_row = (
        db.fetchone_dict(
            "SELECT * FROM intel_agent_catalysts WHERE catalyst_id = ? AND run_id = ? AND trade_date = ? AND market='CN_A'",
            [pick["catalyst_id"], pick["run_id"], pick["trade_date"]],
        )
        if pick["catalyst_id"]
        else None
    )
    cat = _format_catalyst(cat_row) if cat_row else None

    refs = (cat or {}).get("evidence_item_ids")
    ev_ids = [key for key in refs if isinstance(key, str) and key] if isinstance(refs, list) else []
    rows = query_intel_raw_feed(
        db,
        evidence_ids=ev_ids[:5],
        through_day=pick["trade_date"],
        known_at=row.get("finished_at") or row.get("created_at"),
    )
    fields = ("item_id", "source_name", "category", "title", "summary", "url", "published_at")
    lookup = {row["item_id"]: row for row in rows}
    ev_items = [{key: lookup[item][key] for key in fields} for item in ev_ids[:5] if item in lookup]

    return {
        "symbol": sym,
        "has_verdict": True,
        "run_kind": str(row.get("run_kind") or ""),
        "engine_mode": str(row.get("engine_mode") or ""),
        "pick": pick,
        "catalyst": cat,
        "evidence_items": ev_items,
    }
