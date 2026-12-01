"""PGC-AI v7.0 Strategy Arena Persistence, Multi-Horizon Verification, Self-Evolving Agent & 15:25 Scheduler Service."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.engines.strategy_arena_engine import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    MarketHistoryBundle,
    build_attribution_and_proposal,
    compute_pick_outcome,
    derive_emotion_stage_from_pulse,
    evaluate_strategy_on_date,
    simulate_dual_track_metrics,
)
from app.services.market_data_service import ensure_starter_directory
from app.services.screener_service import ensure_offline_screener_baseline, ensure_screener_window
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.strategy_evolution")

_evo_lock = threading.Lock()
_last_bundle_cache: tuple[float, int, MarketHistoryBundle] | None = None


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def ensure_default_strategy_versions(db: DuckDBClient) -> list[dict[str, Any]]:
    """Idempotently seed v1.0 ACTIVE versions for all 6 strategies."""
    now = datetime.now(UTC).replace(tzinfo=None)
    existing = {
        str(r["strategy_id"])
        for r in db.fetchall_dicts("SELECT DISTINCT strategy_id FROM strategy_versions")
    }
    rows = []
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        if sid in existing:
            continue
        vid = f"{sid}@v1.0"
        rows.append(
            (
                vid,
                sid,
                spec["name"],
                "v1.0",
                "",
                "ACTIVE",
                json.dumps(spec["default_params"], ensure_ascii=False),
                json.dumps({}, ensure_ascii=False),
                "初始标准实盘规则版本",
                now,
                now,
            )
        )
    if rows:
        db.executemany(
            """
            INSERT OR IGNORE INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return list_strategy_versions(db)


def list_strategy_versions(db: DuckDBClient, status_filter: str | None = None) -> list[dict[str, Any]]:
    where = "WHERE status = ?" if status_filter else ""
    params = [status_filter] if status_filter else None
    rows = db.fetchall_dicts(
        f"""
        SELECT version_id, strategy_id, strategy_name, version_tag, parent_version_id,
               status, params_json, summary_json, change_note, created_at, promoted_at
        FROM strategy_versions
        {where}
        ORDER BY strategy_id ASC, created_at DESC
        """,
        params,
    )
    out = []
    for r in rows:
        out.append(
            {
                "version_id": str(r["version_id"]),
                "strategy_id": str(r["strategy_id"]),
                "strategy_name": str(r["strategy_name"]),
                "version_tag": str(r["version_tag"]),
                "parent_version_id": str(r.get("parent_version_id") or ""),
                "status": str(r["status"]),
                "params": _parse_json(r.get("params_json"), {}),
                "summary": _parse_json(r.get("summary_json"), {}),
                "change_note": str(r.get("change_note") or ""),
                "created_at": str(r.get("created_at") or ""),
                "promoted_at": str(r.get("promoted_at") or ""),
            }
        )
    return out


def load_market_history_bundle(db: DuckDBClient, max_days: int = 60, use_cache: bool = True) -> MarketHistoryBundle:
    """Load up to `max_days` trading days of quotes, limit-pools, market pulse, LHB & hot ranks into RAM."""
    global _last_bundle_cache
    ensure_starter_directory(db)
    ensure_offline_screener_baseline(db)

    snap_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot") or 0)
    now = time.time()
    if use_cache and _last_bundle_cache is not None:
        ts, cached_cnt, cached_bundle = _last_bundle_cache
        if cached_cnt == snap_cnt and (now - ts) < 90.0:
            return cached_bundle

    date_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [max_days],
    )
    dates = sorted([str(r["td"])[:10] for r in date_rows if r.get("td")])
    if not dates:
        return MarketHistoryBundle([], {}, {}, {}, {}, {}, {}, {}, {})

    min_td = dates[0]
    date_to_idx = {d: i for i, d in enumerate(dates)}

    # 1. Directory industry map
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, COALESCE(industry, 'A股') AS industry FROM stock_directory")
    industry_map = {str(r["symbol"]): str(r["industry"] or "A股") for r in dir_rows}

    # 2. Daily bars
    bar_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               open, high, low, close, prev_close, pct_chg, vol, amount_yi
        FROM screener_daily_snapshot
        WHERE trade_date >= ?
        ORDER BY trade_date ASC
        """,
        [min_td],
    )
    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    for r in bar_rows:
        td = str(r["td"])[:10]
        if td not in date_to_idx:
            continue
        sym = str(r["symbol"]).upper()
        item = {
            "trade_date": td,
            "symbol": sym,
            "name": str(r["name"]),
            "open": safe_float(r["open"]),
            "high": safe_float(r["high"]),
            "low": safe_float(r["low"]),
            "close": safe_float(r["close"]),
            "prev_close": safe_float(r["prev_close"]),
            "pct_chg": safe_float(r["pct_chg"]),
            "vol": safe_float(r["vol"]),
            "amount_yi": safe_float(r["amount_yi"]),
        }
        bars_by_date[td].append(item)
        bars_by_sym.setdefault(sym, {})[td] = item

    # 3. Limit pool history
    lim_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi
        FROM limit_pool_history
        WHERE trade_date >= ?
        """,
        [min_td],
    )
    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in lim_rows:
        td = str(r["td"])[:10]
        sym = str(r["symbol"]).upper()
        limits_by_date.setdefault(td, {})[sym] = {
            "symbol": sym,
            "name": str(r["name"]),
            "limit_type": str(r.get("limit_type") or "u"),
            "is_break": bool(r.get("is_break")),
            "limit_times": int(r.get("limit_times") or 1),
            "fd_amount_yi": safe_float(r.get("fd_amount_yi")),
            "first_time": str(r.get("first_time") or "15:00"),
            "open_times": int(r.get("open_times") or 0),
            "close": safe_float(r.get("close")),
            "pct_chg": safe_float(r.get("pct_chg")),
            "amount_yi": safe_float(r.get("amount_yi")),
        }

    # 4. Market pulse daily
    pulse_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, sh_close, sh_pct, cy_pct, kc50_pct,
               turnover_yi, limit_up_cnt, limit_down_cnt, seal_rate, max_board,
               consec_board_total, promotion_rate, sentiment_temp, regime_label
        FROM market_pulse_daily
        WHERE trade_date >= ?
        """,
        [min_td],
    )
    pulse_by_date = {str(r["td"])[:10]: r for r in pulse_rows}

    # 5. LHB summary & hot ranks
    lhb_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               buy_yi, sell_yi, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        WHERE trade_date >= ?
        """,
        [min_td],
    )
    lhb_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in lhb_rows:
        td = str(r["td"])[:10]
        lhb_by_date.setdefault(td, {})[str(r["symbol"]).upper()] = r

    hot_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               MIN(rank_num) AS rank_num, MAX(rank_change) AS rank_change, MAX(heat_score) AS heat_score
        FROM intel_hot_ranks
        WHERE trade_date >= ?
        GROUP BY trade_date, UPPER(symbol)
        """,
        [min_td],
    )
    hot_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in hot_rows:
        td = str(r["td"])[:10]
        hot_by_date.setdefault(td, {})[str(r["symbol"]).upper()] = r

    bundle = MarketHistoryBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map=industry_map,
        pulse_by_date=pulse_by_date,
        lhb_by_date=lhb_by_date,
        hot_by_date=hot_by_date,
    )
    _last_bundle_cache = (now, snap_cnt, bundle)
    return bundle


def _persist_version_picks_and_outcomes(
    db: DuckDBClient,
    bundle: MarketHistoryBundle,
    version: dict[str, Any],
    *,
    force_rescan: bool = False,
    per_day_limit: int = 12,
) -> dict[str, Any]:
    """Backfill missing daily picks and refresh forward T+1/T+3/T+5 outcomes for a single strategy version."""
    vid = version["version_id"]
    sid = version["strategy_id"]
    params = version["params"]

    if force_rescan:
        db.execute("DELETE FROM strategy_daily_picks WHERE version_id = ?", [vid])
        db.execute("DELETE FROM strategy_pick_outcomes WHERE version_id = ?", [vid])
        existing_dates: set[str] = set()
    else:
        existing_dates = {
            str(r["td"])[:10]
            for r in db.fetchall_dicts(
                "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM strategy_daily_picks WHERE version_id = ?",
                [vid],
            )
        }

    # Always rescan the latest date + any missing dates
    latest_td = bundle.dates[-1] if bundle.dates else ""
    target_dates = [d for d in bundle.dates if d not in existing_dates or d == latest_td]

    pick_batch = []
    for td in target_dates:
        picks = evaluate_strategy_on_date(bundle, sid, params, td, limit=per_day_limit)
        if td == latest_td:
            db.execute("DELETE FROM strategy_daily_picks WHERE version_id = ? AND trade_date = ?", [vid, td])
        d_obj = date.fromisoformat(td)
        for p in picks:
            pick_batch.append(
                (
                    d_obj,
                    vid,
                    sid,
                    p["symbol"],
                    p["name"],
                    p["industry"],
                    int(p.get("rank_idx") or 1),
                    safe_float(p["score"]),
                    p["grade"],
                    safe_float(p["price"]),
                    safe_float(p["pct_chg"]),
                    safe_float(p["amount_yi"]),
                    p["emotion_stage"],
                    int(p["emotion_temp"]),
                    int(p["sector_zt_count"]),
                    json.dumps(p["factors"], ensure_ascii=False),
                    p["reason_brief"],
                )
            )
    if pick_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_daily_picks
            (trade_date, version_id, strategy_id, symbol, name, industry, rank_idx,
             score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
             sector_zt_count, factors_json, reason_brief)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pick_batch,
        )

    # Refresh forward outcomes for all picks of this version
    saved_picks = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS trade_date, symbol, name, industry, rank_idx,
               score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
               sector_zt_count, factors_json, reason_brief
        FROM strategy_daily_picks
        WHERE version_id = ?
        ORDER BY trade_date ASC, rank_idx ASC
        """,
        [vid],
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    outcome_batch = []
    combined_for_sim: list[dict[str, Any]] = []
    for sp in saved_picks:
        td = str(sp["trade_date"])[:10]
        sym = str(sp["symbol"])
        entry_c = safe_float(sp["entry_close"])
        out = compute_pick_outcome(bundle, sym, td, entry_c)
        nxt_d = date.fromisoformat(out["next_trade_date"]) if out.get("next_trade_date") else None
        outcome_batch.append(
            (
                date.fromisoformat(td),
                vid,
                sid,
                sym,
                nxt_d,
                out.get("next_open_pct"),
                out.get("next_high_pct"),
                out.get("next_close_pct"),
                out.get("t3_max_pct"),
                out.get("t3_close_pct"),
                out.get("t5_max_pct"),
                out.get("t5_close_pct"),
                bool(out.get("is_big_noodle", False)),
                str(out.get("outcome_status") or "PENDING"),
                now,
            )
        )
        combined_for_sim.append({**sp, "trade_date": td, **out})

    if outcome_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_pick_outcomes
            (trade_date, version_id, strategy_id, symbol, next_trade_date,
             next_open_pct, next_high_pct, next_close_pct, t3_max_pct, t3_close_pct,
             t5_max_pct, t5_close_pct, is_big_noodle, outcome_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            outcome_batch,
        )

    metrics = simulate_dual_track_metrics(
        bundle,
        combined_for_sim,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
    )
    compact_summary = {k: v for k, v in metrics.items() if k != "equity_curve"}
    db.execute(
        "UPDATE strategy_versions SET summary_json = ? WHERE version_id = ?",
        [json.dumps(compact_summary, ensure_ascii=False), vid],
    )
    return {"picks": combined_for_sim, "metrics": metrics}


def audit_user_battle_plan(
    db: DuckDBClient,
    bundle: MarketHistoryBundle | None = None,
    user_id: str | None = None,
) -> int:
    """Auto-audit user's battle plan picks whose `added_trade_date` has subsequent trading bars."""
    b = bundle or load_market_history_bundle(db)
    if not b.dates:
        return 0
    if user_id:
        rows = db.fetchall_dicts(
            """
            SELECT user_id, symbol, CAST(added_trade_date AS VARCHAR) AS added_td, plan_status
            FROM user_battle_plan_meta
            WHERE user_id = ? AND added_trade_date IS NOT NULL
            """,
            [user_id],
        )
    else:
        rows = db.fetchall_dicts(
            """
            SELECT user_id, symbol, CAST(added_trade_date AS VARCHAR) AS added_td, plan_status
            FROM user_battle_plan_meta
            WHERE added_trade_date IS NOT NULL
            """
        )
    updated = 0
    now = datetime.now(UTC).replace(tzinfo=None)
    for r in rows:
        td = str(r["added_td"])[:10]
        sym = str(r["symbol"]).upper()
        entry_bar = b.bars_by_sym.get(sym, {}).get(td)
        if not entry_bar:
            continue
        entry_c = safe_float(entry_bar.get("close"))
        out = compute_pick_outcome(b, sym, td, entry_c)
        if out.get("next_close_pct") is None:
            continue
        nc = safe_float(out["next_close_pct"])
        nh = safe_float(out["next_high_pct"])
        note = (
            f"次日大肉兑现（盘中冲高 {nh:+.1f}%，收盘 {nc:+.2f}%）"
            if nc >= 3.0
            else (
                f"次日冲高给卖点（最高 {nh:+.1f}%，收盘 {nc:+.2f}%）"
                if nh >= 2.0
                else (
                    f"次日吃面警示（收盘 {nc:+.2f}%），复盘检查买点纪律"
                    if nc <= -4.5
                    else f"次日温和震荡（收盘 {nc:+.2f}%）"
                )
            )
        )
        db.execute(
            """
            UPDATE user_battle_plan_meta
            SET audit_t1_open_pct = ?, audit_t1_high_pct = ?, audit_t1_close_pct = ?,
                audit_t3_close_pct = ?, audit_note = ?, plan_status = 'AUDITED', updated_at = ?
            WHERE user_id = ? AND symbol = ?
            """,
            [
                out.get("next_open_pct"),
                out.get("next_high_pct"),
                out.get("next_close_pct"),
                out.get("t3_close_pct"),
                note,
                now,
                r["user_id"],
                sym,
            ],
        )
        updated += 1
    return updated


def sync_and_verify_strategy_arena(
    db: DuckDBClient,
    *,
    days: int = 45,
    run_evolution: bool = True,
    force_rescan: bool = False,
    hydrate_remote: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Full pipeline: ensure versions -> (optional remote 45d sync) -> verify all ACTIVE & SHADOW strategies -> audit battle plan -> run self-evolving Agent."""
    global _last_bundle_cache
    cfg = settings or get_settings()
    with _evo_lock:
        ensure_default_strategy_versions(db)
        sync_info: dict[str, Any] = {"synced": False, "reason": "local_cache"}
        if hydrate_remote and cfg.has_meoz_api_key():
            sync_info = ensure_screener_window(db, days=days, force=False, settings=cfg)
            _last_bundle_cache = None

        bundle = load_market_history_bundle(db, max_days=max(45, days), use_cache=not force_rescan)
        if not bundle.dates:
            return {"ok": False, "reason": "no_market_data", "sync_info": sync_info}

        latest_td = bundle.dates[-1]
        versions = list_strategy_versions(db)
        active_and_shadow = [v for v in versions if v["status"] in ("ACTIVE", "SHADOW")]

        active_results: dict[str, dict[str, Any]] = {}
        for v in active_and_shadow:
            res = _persist_version_picks_and_outcomes(db, bundle, v, force_rescan=force_rescan)
            if v["status"] == "ACTIVE":
                active_results[v["strategy_id"]] = {"version": v, **res}

        audited_plan_cnt = audit_user_battle_plan(db, bundle)

        proposals_created = 0
        if run_evolution:
            now = datetime.now(UTC).replace(tzinfo=None)
            existing_open = {
                str(r["strategy_id"]): str(r["proposal_id"])
                for r in db.fetchall_dicts(
                    "SELECT strategy_id, proposal_id FROM strategy_evolution_proposals WHERE status = 'PROPOSED'"
                )
            }
            for sid, pack in active_results.items():
                v = pack["version"]
                prop = build_attribution_and_proposal(
                    bundle=bundle,
                    strategy_id=sid,
                    base_version_id=v["version_id"],
                    base_version_tag=v["version_tag"],
                    base_params=v["params"],
                    base_picks=pack["picks"],
                    base_metrics=pack["metrics"],
                )
                if not prop:
                    continue
                pid = existing_open.get(sid) or f"prop-{sid[:6]}-{uuid.uuid4().hex[:8]}"
                db.execute(
                    """
                    INSERT OR REPLACE INTO strategy_evolution_proposals
                    (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
                     proposed_version_tag, title, diagnosis_text, diff_items_json,
                     proposed_params_json, baseline_metrics_json, proposed_metrics_json,
                     attribution_json, status, shadow_version_id, engine_mode, created_at, resolved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PROPOSED', '', '量化归因引擎', ?, NULL)
                    """,
                    [
                        pid,
                        date.fromisoformat(latest_td),
                        prop["strategy_id"],
                        prop["strategy_name"],
                        prop["base_version_id"],
                        prop["proposed_version_tag"],
                        prop["title"],
                        prop["diagnosis_text"],
                        json.dumps(prop["diff_items"], ensure_ascii=False),
                        json.dumps(prop["proposed_params"], ensure_ascii=False),
                        json.dumps(prop["baseline_metrics"], ensure_ascii=False),
                        json.dumps(prop["proposed_metrics"], ensure_ascii=False),
                        json.dumps(prop["attribution"], ensure_ascii=False),
                        now,
                    ],
                )
                proposals_created += 1

        return {
            "ok": True,
            "latest_trade_date": latest_td,
            "history_days": len(bundle.dates),
            "strategies_verified": len(active_and_shadow),
            "battle_plan_audited": audited_plan_cnt,
            "proposals_generated": proposals_created,
            "sync_info": sync_info,
        }


def _ensure_arena_ready(db: DuckDBClient) -> MarketHistoryBundle:
    ensure_default_strategy_versions(db)
    bundle = load_market_history_bundle(db)
    if not bundle.dates:
        return bundle
    pick_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM strategy_daily_picks") or 0)
    prop_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM strategy_evolution_proposals") or 0)
    if pick_cnt == 0 or prop_cnt == 0:
        sync_and_verify_strategy_arena(db, days=45, run_evolution=True, force_rescan=False, hydrate_remote=False)
    return bundle


def get_strategy_arena_payload(
    db: DuckDBClient,
    strategy_id: str = "first_board_pullback",
    trade_date: str | None = None,
    override_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return today's 6-strategy selector metadata, live quadrant picks, emotion recommendation & quick stats."""
    bundle = _ensure_arena_ready(db)
    if strategy_id not in STRATEGY_BY_ID:
        strategy_id = "first_board_pullback"

    active_versions = {v["strategy_id"]: v for v in list_strategy_versions(db, status_filter="ACTIVE")}
    latest_td = trade_date if (trade_date and trade_date in bundle.date_to_idx) else (bundle.dates[-1] if bundle.dates else "")
    d_idx = bundle.date_to_idx.get(latest_td, 0) if latest_td else 0
    pulse = bundle.pulse_by_date.get(latest_td) if latest_td else None
    prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if (latest_td and d_idx > 0) else None
    stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)
    stage_label = EMOTION_LABEL_MAP.get(stage_key, "启动")
    pos_cap = EMOTION_CAP_MAP.get(stage_key, 50)

    # Build overview cards for all 6 strategies with stage suitability & quick metrics
    strategies_summary: list[dict[str, Any]] = []
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        ver = active_versions.get(sid)
        summary = (ver or {}).get("summary") or {}
        stage_mat = summary.get("stage_matrix") or []
        stage_row = next((s for s in stage_mat if s.get("stage_key") == stage_key), None)
        blocked = set(((ver or {}).get("params") or {}).get("blocked_stages") or [])

        if stage_key == "ebb" or stage_key in blocked:
            suitability = "建议空仓"
            suit_tone = "down"
        elif stage_row and stage_row.get("count", 0) >= 2:
            if stage_row["avg_close_pct"] >= 1.0 and stage_row["win_rate"] >= 52:
                suitability = "今日主推"
                suit_tone = "up"
            elif stage_row["noodle_rate"] >= 28 or stage_row["avg_close_pct"] <= -1.0:
                suitability = "慎出手"
                suit_tone = "down"
            else:
                suitability = "适度参与"
                suit_tone = "gold"
        elif stage_key in spec["best_stages"]:
            suitability = "今日主推"
            suit_tone = "up"
        else:
            suitability = "轻仓观察"
            suit_tone = "optic"

        strategies_summary.append(
            {
                "strategy_id": sid,
                "name": spec["name"],
                "short_name": spec["short_name"],
                "tagline": spec["tagline"],
                "version_id": (ver or {}).get("version_id", f"{sid}@v1.0"),
                "version_tag": (ver or {}).get("version_tag", "v1.0"),
                "suitability": suitability,
                "suit_tone": suit_tone,
                "win_rate": safe_float(summary.get("win_rate"), 0.0),
                "meat_rate": safe_float(summary.get("meat_rate"), 0.0),
                "avg_close_pct": safe_float(summary.get("avg_close_pct"), 0.0),
                "big_noodle_rate": safe_float(summary.get("big_noodle_rate"), 0.0),
                "portfolio_return_pct": safe_float(summary.get("portfolio_return_pct"), 0.0),
                "verified_picks": int(summary.get("verified_picks") or 0),
                "stage_win_rate": safe_float((stage_row or {}).get("win_rate"), safe_float(summary.get("win_rate"), 0.0)),
                "stage_avg_pct": safe_float((stage_row or {}).get("avg_close_pct"), safe_float(summary.get("avg_close_pct"), 0.0)),
            }
        )

    # Pick today's recommended top strategy (or cash-out advice in ebb/ice)
    ranked_for_today = sorted(
        strategies_summary,
        key=lambda x: (
            1 if x["suitability"] == "今日主推" else (0 if x["suitability"] == "适度参与" else -1),
            x["stage_avg_pct"],
            x["win_rate"],
        ),
        reverse=True,
    )
    if stage_key == "ebb":
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」防守期，建议总仓位 ≤ {pos_cap}%（空仓避险，防补跌吃面），仅做盘后复盘观察。"
    elif stage_key == "ice":
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」冰点区，建议总仓位 ≤ {pos_cap}%，优先留意「{ranked_for_today[0]['name']}」轻仓试错活口。"
    else:
        top_names = " / ".join(x["name"] for x in ranked_for_today[:2] if x["suitability"] != "建议空仓")
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」周期，建议仓位上限 ≤ {pos_cap}%，今日优先聚焦：{top_names or ranked_for_today[0]['name']}。"

    # Evaluate selected strategy on latest_td (allowing optional interactive parameter tweaks)
    sel_ver = active_versions.get(strategy_id)
    eff_params = dict((sel_ver or {}).get("params") or STRATEGY_BY_ID[strategy_id]["default_params"])
    if override_params:
        eff_params.update({k: v for k, v in override_params.items() if v is not None})

    # If emotion stage is blocked in active params, still show candidates with warning flag so user can inspect them
    scan_params = dict(eff_params)
    stage_blocked = stage_key in set(eff_params.get("blocked_stages") or [])
    scan_params["blocked_stages"] = []
    picks = evaluate_strategy_on_date(bundle, strategy_id, scan_params, latest_td, limit=48) if latest_td else []

    pending_proposals = int(
        db.fetch_scalar("SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status = 'PROPOSED'") or 0
    )

    return {
        "trade_date": latest_td,
        "history_days": len(bundle.dates),
        "total_scanned": len(bundle.bars_by_date.get(latest_td, [])) if latest_td else 0,
        "emotion": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "temp": temp,
            "position_cap_pct": pos_cap,
            "today_banner": today_banner,
            "stage_blocked": stage_blocked,
        },
        "pending_proposals": pending_proposals,
        "selected_strategy": STRATEGY_BY_ID[strategy_id],
        "active_params": eff_params,
        "strategies": strategies_summary,
        "items": picks,
    }


def get_strategy_performance_payload(
    db: DuckDBClient,
    *,
    window_days: int = 45,
    strategy_id: str | None = None,
) -> dict[str, Any]:
    """Dual-track equity race (100万 disciplined portfolio vs unconstrained vs SH/CY) + 6x6 Emotion-Strategy heatmap."""
    bundle = _ensure_arena_ready(db)
    if not bundle.dates:
        return {"window_days": 0, "dates": [], "leaderboard": [], "equity_series": [], "heatmap": []}

    win_dates = bundle.dates[-min(len(bundle.dates), max(10, window_days)) :]
    min_td = win_dates[0]

    versions = [v for v in list_strategy_versions(db) if v["status"] in ("ACTIVE", "SHADOW")]
    leaderboard: list[dict[str, Any]] = []
    equity_series: list[dict[str, Any]] = []
    heatmap_rows: list[dict[str, Any]] = []
    benchmark_curve: list[dict[str, Any]] = []

    for v in versions:
        vid = v["version_id"]
        sid = v["strategy_id"]
        if strategy_id and sid != strategy_id and v["status"] != "ACTIVE":
            continue
        rows = db.fetchall_dicts(
            """
            SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.symbol, p.name, p.rank_idx,
                   p.score, p.grade, p.emotion_stage, p.emotion_temp, p.amount_yi, p.sector_zt_count,
                   o.next_open_pct, o.next_high_pct, o.next_close_pct,
                   o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct, o.is_big_noodle
            FROM strategy_daily_picks p
            LEFT JOIN strategy_pick_outcomes o
              ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
            WHERE p.version_id = ? AND p.trade_date >= ?
            ORDER BY p.trade_date ASC, p.rank_idx ASC
            """,
            [vid, min_td],
        )
        for r in rows:
            r["trade_date"] = str(r["trade_date"])[:10]

        metrics = simulate_dual_track_metrics(
            bundle,
            rows,
            max_daily_picks=int((v.get("params") or {}).get("max_daily_picks", 3)),
        )
        spec = STRATEGY_BY_ID.get(sid, {"name": v["strategy_name"], "short_name": v["strategy_name"]})
        is_shadow = v["status"] == "SHADOW"

        leaderboard.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "strategy_name": f"{spec['name']}（影子{v['version_tag']}）" if is_shadow else spec["name"],
                "short_name": f"{spec['short_name']}·影" if is_shadow else spec["short_name"],
                "version_tag": v["version_tag"],
                "status": v["status"],
                "verified_picks": metrics["verified_picks"],
                "win_rate": metrics["win_rate"],
                "meat_rate": metrics["meat_rate"],
                "avg_open_pct": metrics["avg_open_pct"],
                "avg_high_pct": metrics["avg_high_pct"],
                "avg_close_pct": metrics["avg_close_pct"],
                "avg_t3_pct": metrics["avg_t3_pct"],
                "avg_t5_pct": metrics["avg_t5_pct"],
                "profit_loss_ratio": metrics["profit_loss_ratio"],
                "big_noodle_rate": metrics["big_noodle_rate"],
                "portfolio_return_pct": metrics["portfolio_return_pct"],
                "portfolio_final_wan": metrics["portfolio_final_wan"],
                "portfolio_max_dd_pct": metrics["portfolio_max_dd_pct"],
                "unconstrained_return_pct": metrics["unconstrained_return_pct"],
                "saved_dd_pct": metrics["saved_dd_pct"],
            }
        )
        equity_series.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "label": f"{spec['short_name']}({v['version_tag']}{'·影' if is_shadow else ''})",
                "status": v["status"],
                "points": metrics["equity_curve"],
            }
        )
        if not is_shadow:
            heatmap_rows.append(
                {
                    "strategy_id": sid,
                    "strategy_name": spec["short_name"],
                    "version_tag": v["version_tag"],
                    "cells": metrics["stage_matrix"],
                }
            )
        if len(metrics["equity_curve"]) > len(benchmark_curve):
            benchmark_curve = metrics["equity_curve"]

    leaderboard.sort(key=lambda x: (0 if x["status"] == "ACTIVE" else 1, -x["portfolio_return_pct"], -x["avg_close_pct"]))

    return {
        "window_days": len(win_dates),
        "start_date": win_dates[0],
        "end_date": win_dates[-1],
        "emotion_stages": EMOTION_STAGES,
        "leaderboard": leaderboard,
        "equity_series": equity_series,
        "benchmark_curve": benchmark_curve,
        "heatmap": heatmap_rows,
    }


def get_strategy_history_payload(
    db: DuckDBClient,
    *,
    strategy_id: str | None = None,
    stage_key: str | None = None,
    outcome_filter: str = "ALL",
    days: int = 25,
    limit: int = 120,
) -> dict[str, Any]:
    """Return daily pick records joined with T+1 / T+3 / T+5 real outcomes."""
    bundle = _ensure_arena_ready(db)
    if not bundle.dates:
        return {"total": 0, "items": []}

    min_td = bundle.dates[-min(len(bundle.dates), max(5, days))]
    active_ids = [v["version_id"] for v in list_strategy_versions(db, status_filter="ACTIVE")]
    if not active_ids:
        return {"total": 0, "items": []}

    placeholders = ",".join(["?"] * len(active_ids))
    conds = [f"p.version_id IN ({placeholders})", "p.trade_date >= ?"]
    params: list[Any] = [*active_ids, min_td]

    if strategy_id and strategy_id != "ALL":
        conds.append("p.strategy_id = ?")
        params.append(strategy_id)
    if stage_key and stage_key != "ALL":
        conds.append("p.emotion_stage = ?")
        params.append(stage_key)
    if outcome_filter == "WIN":
        conds.append("o.next_close_pct > 0")
    elif outcome_filter == "BIG_MEAT":
        conds.append("o.next_close_pct >= 3.0")
    elif outcome_filter == "NOODLE":
        conds.append("(o.is_big_noodle = TRUE OR o.next_close_pct <= -4.0)")

    params.append(limit)
    rows = db.fetchall_dicts(
        f"""
        SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.version_id, p.strategy_id,
               p.symbol, p.name, p.industry, p.rank_idx, p.score, p.grade,
               p.entry_close, p.pct_chg, p.amount_yi, p.emotion_stage, p.emotion_temp,
               p.sector_zt_count, p.reason_brief,
               CAST(o.next_trade_date AS VARCHAR) AS next_trade_date,
               o.next_open_pct, o.next_high_pct, o.next_close_pct,
               o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
               o.is_big_noodle, COALESCE(o.outcome_status, 'PENDING') AS outcome_status
        FROM strategy_daily_picks p
        LEFT JOIN strategy_pick_outcomes o
          ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
        WHERE {' AND '.join(conds)}
        ORDER BY p.trade_date DESC, p.rank_idx ASC, p.score DESC
        LIMIT ?
        """,
        params,
    )

    items = []
    for r in rows:
        sid = str(r["strategy_id"])
        spec = STRATEGY_BY_ID.get(sid, {"short_name": sid})
        sk = str(r.get("emotion_stage") or "start")
        items.append(
            {
                "trade_date": str(r["trade_date"])[:10],
                "strategy_id": sid,
                "strategy_name": spec["short_name"],
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": str(r.get("industry") or "A股"),
                "rank_idx": int(r.get("rank_idx") or 1),
                "score": round(safe_float(r.get("score")), 1),
                "grade": str(r.get("grade") or "A"),
                "entry_close": round(safe_float(r.get("entry_close")), 2),
                "pct_chg": round(safe_float(r.get("pct_chg")), 2),
                "amount_yi": round(safe_float(r.get("amount_yi")), 2),
                "emotion_stage": sk,
                "emotion_label": EMOTION_LABEL_MAP.get(sk, "启动"),
                "emotion_temp": int(r.get("emotion_temp") or 55),
                "sector_zt_count": int(r.get("sector_zt_count") or 0),
                "reason_brief": str(r.get("reason_brief") or ""),
                "next_trade_date": str(r["next_trade_date"])[:10] if r.get("next_trade_date") else None,
                "next_open_pct": r.get("next_open_pct"),
                "next_high_pct": r.get("next_high_pct"),
                "next_close_pct": r.get("next_close_pct"),
                "t3_max_pct": r.get("t3_max_pct"),
                "t3_close_pct": r.get("t3_close_pct"),
                "t5_max_pct": r.get("t5_max_pct"),
                "t5_close_pct": r.get("t5_close_pct"),
                "is_big_noodle": bool(r.get("is_big_noodle")),
                "outcome_status": str(r.get("outcome_status") or "PENDING"),
            }
        )
    return {"total": len(items), "items": items}


def get_strategy_evolution_payload(db: DuckDBClient) -> dict[str, Any]:
    """Return Agent daily summary brief, pending/resolved proposals with A/B metrics, shadow race & version tree."""
    bundle = _ensure_arena_ready(db)
    latest_td = bundle.dates[-1] if bundle.dates else ""

    prop_rows = db.fetchall_dicts(
        """
        SELECT proposal_id, CAST(trade_date AS VARCHAR) AS trade_date, strategy_id, strategy_name,
               base_version_id, proposed_version_tag, title, diagnosis_text,
               diff_items_json, proposed_params_json, baseline_metrics_json,
               proposed_metrics_json, attribution_json, status, shadow_version_id,
               engine_mode, created_at, resolved_at
        FROM strategy_evolution_proposals
        ORDER BY CASE status WHEN 'PROPOSED' THEN 1 WHEN 'SHADOW' THEN 2 WHEN 'ADOPTED' THEN 3 ELSE 4 END,
                 created_at DESC
        LIMIT 30
        """
    )
    proposals = []
    for r in prop_rows:
        proposals.append(
            {
                "proposal_id": str(r["proposal_id"]),
                "trade_date": str(r["trade_date"])[:10],
                "strategy_id": str(r["strategy_id"]),
                "strategy_name": str(r["strategy_name"]),
                "base_version_id": str(r["base_version_id"]),
                "proposed_version_tag": str(r["proposed_version_tag"]),
                "title": str(r["title"]),
                "diagnosis_text": str(r["diagnosis_text"]),
                "diff_items": _parse_json(r.get("diff_items_json"), []),
                "proposed_params": _parse_json(r.get("proposed_params_json"), {}),
                "baseline_metrics": _parse_json(r.get("baseline_metrics_json"), {}),
                "proposed_metrics": _parse_json(r.get("proposed_metrics_json"), {}),
                "attribution": _parse_json(r.get("attribution_json"), {}),
                "status": str(r["status"]),
                "shadow_version_id": str(r.get("shadow_version_id") or ""),
                "engine_mode": str(r.get("engine_mode") or "量化归因引擎"),
                "created_at": str(r.get("created_at") or ""),
            }
        )

    versions = list_strategy_versions(db)
    active_versions = [v for v in versions if v["status"] == "ACTIVE"]
    shadow_versions = [v for v in versions if v["status"] == "SHADOW"]

    # Build top-level Agent executive reflection summary
    ranked_active = sorted(
        active_versions,
        key=lambda v: safe_float((v.get("summary") or {}).get("portfolio_return_pct"), -999.0),
        reverse=True,
    )
    best_v = ranked_active[0] if ranked_active else None
    worst_v = ranked_active[-1] if len(ranked_active) >= 2 else None
    pending_cnt = sum(1 for p in proposals if p["status"] == "PROPOSED")

    if best_v:
        bs = best_v.get("summary") or {}
        ws = (worst_v or {}).get("summary") or {}
        overall_brief = (
            f"截至 {latest_td}（回溯 {len(bundle.dates)} 个交易日），6 套选股策略中「{best_v['strategy_name']}({best_v['version_tag']})」领跑，"
            f"100万纪律模拟仓收益 {safe_float(bs.get('portfolio_return_pct')):+.2f}%（次日胜率 {safe_float(bs.get('win_rate')):.1f}%，大面率 {safe_float(bs.get('big_noodle_rate')):.1f}%）。"
            + (
                f" 相对偏弱的是「{worst_v['strategy_name']}」（模拟收益 {safe_float(ws.get('portfolio_return_pct')):+.2f}%，大面率 {safe_float(ws.get('big_noodle_rate')):.1f}%），"
                if worst_v
                else ""
            )
            + f"选股进化助手已完成吃肉/吃面归因并生成 {pending_cnt} 项经历史 A/B 实测的升级提案，支持一键升级或先放进影子池跟测。"
        )
    else:
        overall_brief = "暂未积累足够历史行情，请先点击「立即同步验真与进化」生成 6 策略验真账本。"

    return {
        "latest_trade_date": latest_td,
        "history_days": len(bundle.dates),
        "overall_brief": overall_brief,
        "pending_count": pending_cnt,
        "proposals": proposals,
        "shadow_versions": shadow_versions,
        "version_tree": versions,
    }


def act_on_proposal(db: DuckDBClient, proposal_id: str, action: str) -> dict[str, Any]:
    """Handle user decision on an Agent proposal: adopt (promote active) | shadow (spawn shadow test) | dismiss."""
    row = db.fetchone_dict(
        "SELECT * FROM strategy_evolution_proposals WHERE proposal_id = ?",
        [proposal_id],
    )
    if not row:
        raise ValueError("未找到该进化提案")

    sid = str(row["strategy_id"])
    sname = str(row["strategy_name"])
    base_vid = str(row["base_version_id"])
    new_tag = str(row["proposed_version_tag"])
    new_params = _parse_json(row.get("proposed_params_json"), {})
    title = str(row["title"])
    now = datetime.now(UTC).replace(tzinfo=None)
    bundle = load_market_history_bundle(db)

    if action == "adopt":
        # Archive current ACTIVE version for this strategy
        db.execute(
            "UPDATE strategy_versions SET status = 'ARCHIVED' WHERE strategy_id = ? AND status = 'ACTIVE'",
            [sid],
        )
        new_vid = f"{sid}@{new_tag}-{uuid.uuid4().hex[:4]}"
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at)
            VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?)
            """,
            [
                new_vid,
                sid,
                sname,
                new_tag,
                base_vid,
                json.dumps(new_params, ensure_ascii=False),
                json.dumps(_parse_json(row.get("proposed_metrics_json"), {}), ensure_ascii=False),
                f"采纳进化提案：{title}",
                now,
                now,
            ],
        )
        ver_obj = next((v for v in list_strategy_versions(db) if v["version_id"] == new_vid), None)
        if ver_obj and bundle.dates:
            _persist_version_picks_and_outcomes(db, bundle, ver_obj, force_rescan=True)
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'ADOPTED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        return {"ok": True, "action": "adopt", "version_id": new_vid, "message": f"「{sname}」已升级至 {new_tag} 并生效"}

    if action == "shadow":
        shadow_tag = f"{new_tag}-影"
        shadow_vid = f"{sid}@shadow-{uuid.uuid4().hex[:6]}"
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at)
            VALUES (?, ?, ?, ?, ?, 'SHADOW', ?, ?, ?, ?, NULL)
            """,
            [
                shadow_vid,
                sid,
                sname,
                shadow_tag,
                base_vid,
                json.dumps(new_params, ensure_ascii=False),
                json.dumps(_parse_json(row.get("proposed_metrics_json"), {}), ensure_ascii=False),
                f"影子赛马跟测：{title}",
                now,
            ],
        )
        ver_obj = next((v for v in list_strategy_versions(db) if v["version_id"] == shadow_vid), None)
        if ver_obj and bundle.dates:
            _persist_version_picks_and_outcomes(db, bundle, ver_obj, force_rescan=True)
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'SHADOW', shadow_version_id = ?, resolved_at = ? WHERE proposal_id = ?",
            [shadow_vid, now, proposal_id],
        )
        return {"ok": True, "action": "shadow", "version_id": shadow_vid, "message": f"「{sname}」已加入影子赛马池持续跟测"}

    if action == "dismiss":
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        return {"ok": True, "action": "dismiss", "message": "已忽略该优化建议"}

    raise ValueError("不支持的操作类型")


def rollback_strategy_version(db: DuckDBClient, version_id: str) -> dict[str, Any]:
    """Promote any archived or shadow version to become the active strategy version."""
    target = db.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id = ?", [version_id])
    if not target:
        raise ValueError("未找到目标策略版本")

    sid = str(target["strategy_id"])
    sname = str(target["strategy_name"])
    vtag = str(target["version_tag"])
    now = datetime.now(UTC).replace(tzinfo=None)

    db.execute(
        "UPDATE strategy_versions SET status = 'ARCHIVED' WHERE strategy_id = ? AND status = 'ACTIVE'",
        [sid],
    )
    db.execute(
        "UPDATE strategy_versions SET status = 'ACTIVE', promoted_at = ? WHERE version_id = ?",
        [now, version_id],
    )
    bundle = load_market_history_bundle(db)
    ver_obj = next((v for v in list_strategy_versions(db) if v["version_id"] == version_id), None)
    if ver_obj and bundle.dates:
        _persist_version_picks_and_outcomes(db, bundle, ver_obj, force_rescan=False)
    return {"ok": True, "version_id": version_id, "message": f"「{sname}」已切换/回滚至版本 {vtag}"}


class StrategyEvolutionScheduler:
    """Controlled background scheduler: non-blocking 45-day cold-start hydration + daily 15:25 post-market verification & Agent evolution."""

    def __init__(self, db: DuckDBClient, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_run_date: str = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="pgc-strategy-evolution",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        # Step 1: Non-blocking startup hydration to 45d + initial verification
        try:
            self._stop_event.wait(3.0)
            if self._stop_event.is_set():
                return
            sync_and_verify_strategy_arena(
                self.db,
                days=45,
                run_evolution=True,
                force_rescan=False,
                hydrate_remote=self.settings.has_meoz_api_key(),
                settings=self.settings,
            )
        except Exception as exc:
            logger.debug("Strategy startup hydration skipped: %s", exc)

        # Step 2: Check every 60s for daily 15:25 CST (UTC+8) post-market run
        while not self._stop_event.is_set():
            try:
                cst_now = datetime.now(UTC) + timedelta(hours=8)
                today_iso = cst_now.strftime("%Y-%m-%d")
                is_weekday = cst_now.weekday() < 5
                after_1525 = (cst_now.hour > 15) or (cst_now.hour == 15 and cst_now.minute >= 25)
                if is_weekday and after_1525 and self._last_run_date != today_iso:
                    sync_and_verify_strategy_arena(
                        self.db,
                        days=45,
                        run_evolution=True,
                        force_rescan=False,
                        hydrate_remote=self.settings.has_meoz_api_key(),
                        settings=self.settings,
                    )
                    self._last_run_date = today_iso
            except Exception as exc:
                logger.debug("Strategy daily scheduler tick error: %s", exc)
            self._stop_event.wait(60.0)
