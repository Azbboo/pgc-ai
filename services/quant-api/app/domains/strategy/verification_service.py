"""Strategy arena synchronization, multi-horizon verification, battle-plan audit & scheduler."""

from __future__ import annotations

import asyncio
import gc
import json
import threading
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.domains.strategy.activation import store_metrics
from app.domains.strategy.bundle_loader import load_recent_trade_dates
from app.domains.strategy.repository import (
    _evo_lock,
    _persist_version_picks_and_outcomes,
    clear_bundle_cache,
    ensure_default_strategy_versions,
    list_strategy_versions,
    load_market_history_bundle,
    logger,
)
from app.engines.strategy_arena import (
    MarketHistoryBundle,
    build_attribution_and_proposal,
    compute_pick_outcome,
    load_evolution_feedback_context,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.evolution import (
    RESCAN_DAYS,
    TREND_WINDOW_DAYS,
    verification_history_days,
    verification_window,
)
from app.services.screener_service import ensure_screener_window
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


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
        if r.get("plan_status") in {"AI_PENDING", "AI_ARCHIVED"}:
            continue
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


SHADOW_GRADUATION_MIN_DAYS = 5
SHADOW_GRADUATION_MIN_PICKS = 3


def compute_shadow_forward_eval(
    bundle: MarketHistoryBundle,
    shadow_version: dict[str, Any],
    shadow_picks: list[dict[str, Any]],
    active_picks: list[dict[str, Any]],
    *, active_version_tag: str | None = None,
) -> dict[str, Any]:
    """Evaluate strictly forward out-of-sample live performance of a SHADOW version since its creation date."""
    created_raw = str(shadow_version.get("created_at") or "").strip()
    start_date = created_raw[:10] if len(created_raw) >= 10 else (bundle.dates[-1] if bundle.dates else "")
    fwd_dates = [d for d in bundle.dates if start_date and d >= start_date]
    # Only dates that already have a next trading day can settle T+1 forward outcomes
    settled_fwd_days = max(0, len(fwd_dates) - 1) if len(fwd_dates) > 0 else 0

    # Pending multi-day positions still occupy slots. The simulator selects closed samples.
    sh_fwd = [p for p in shadow_picks if str(p.get("trade_date") or "")[:10] >= start_date]
    act_fwd = [p for p in active_picks if str(p.get("trade_date") or "")[:10] >= start_date]
    sid = str(shadow_version.get("strategy_id") or "")
    max_dp = int((shadow_version.get("params") or {}).get("max_daily_picks", 3))
    sh_m = simulate_dual_track_metrics(bundle, sh_fwd, max_daily_picks=max_dp, strategy_id=sid, version_tag=shadow_version.get("version_tag"))
    act_m = simulate_dual_track_metrics(bundle, act_fwd, max_daily_picks=max_dp, strategy_id=sid, version_tag=active_version_tag)

    sh_picks_cnt = int(sh_m.get("verified_picks") or 0)
    excess_avg = round(safe_float(sh_m.get("avg_close_pct")) - safe_float(act_m.get("avg_close_pct")), 2)
    excess_ret = round(safe_float(sh_m.get("portfolio_return_pct")) - safe_float(act_m.get("portfolio_return_pct")), 2)
    sh_nd = safe_float(sh_m.get("big_noodle_rate"))
    act_nd = safe_float(act_m.get("big_noodle_rate"))

    if settled_fwd_days < SHADOW_GRADUATION_MIN_DAYS or sh_picks_cnt < SHADOW_GRADUATION_MIN_PICKS:
        verdict = "COLLECTING"
        verdict_label = f"前瞻观察中（{settled_fwd_days}/{SHADOW_GRADUATION_MIN_DAYS}日 · {sh_picks_cnt}笔）"
    elif excess_avg >= 0.2 and sh_nd <= act_nd + 3.0:
        verdict = "READY_TO_PROMOTE"
        verdict_label = f"前瞻 {settled_fwd_days} 日跑赢现役（均益 {excess_avg:+.2f}%）· 建议转正"
    elif excess_avg <= -0.3 or sh_nd >= act_nd + 8.0:
        verdict = "RECOMMEND_RETIRE"
        verdict_label = f"前瞻 {settled_fwd_days} 日跑输现役（均益 {excess_avg:+.2f}%）· 建议淘汰"
    else:
        verdict = "HOLD_OBSERVE"
        verdict_label = f"前瞻 {settled_fwd_days} 日与现役持平 · 继续观察"

    return {
        "started_at": start_date,
        "forward_days": settled_fwd_days,
        "target_days": SHADOW_GRADUATION_MIN_DAYS,
        "forward_picks": sh_picks_cnt,
        "shadow_win_rate": round(safe_float(sh_m.get("win_rate")), 1),
        "shadow_avg_close_pct": round(safe_float(sh_m.get("avg_close_pct")), 2),
        "shadow_noodle_rate": round(sh_nd, 1),
        "shadow_return_pct": round(safe_float(sh_m.get("portfolio_return_pct")), 2),
        "active_win_rate": round(safe_float(act_m.get("win_rate")), 1),
        "active_avg_close_pct": round(safe_float(act_m.get("avg_close_pct")), 2),
        "active_return_pct": round(safe_float(act_m.get("portfolio_return_pct")), 2),
        "excess_avg_close_pct": excess_avg,
        "excess_return_pct": excess_ret,
        "verdict": verdict,
        "verdict_label": verdict_label,
    }


def rescan_single_strategy_version(
    db: DuckDBClient,
    version_id: str,
    *,
    force_rescan: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Recompute DuckDB picks/outcomes & summary_json for one strategy version (used by worker queue)."""
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only_olap", "version_id": version_id}
    with _evo_lock:
        versions = list_strategy_versions(db)
        target = next((v for v in versions if v["version_id"] == version_id), None)
        if not target:
            return {"ok": False, "reason": "version_not_found", "version_id": version_id}
        bundle = verification_window(
            load_market_history_bundle(db, max_days=verification_history_days(), use_cache=False, eval_days=TREND_WINDOW_DAYS),
            target["strategy_id"], RESCAN_DAYS,
        )
        if not bundle.dates:
            return {"ok": False, "reason": "no_market_data", "version_id": version_id}
        res = _persist_version_picks_and_outcomes(db, bundle, target, force_rescan=force_rescan)
        if target["status"] == "SHADOW":
            active_ver = next(
                (v for v in versions if v["strategy_id"] == target["strategy_id"] and v["status"] == "ACTIVE"),
                None,
            )
            active_picks: list[dict[str, Any]] = []
            if active_ver:
                act_res = _persist_version_picks_and_outcomes(db, bundle, active_ver, force_rescan=False)
                active_picks = act_res["picks"]
            fwd = compute_shadow_forward_eval(
                bundle, target, res["picks"], active_picks, active_version_tag=(active_ver or {}).get("version_tag"),
            )
            compact = {k: v for k, v in res["metrics"].items() if k != "equity_curve"}
            compact["shadow_forward"] = fwd
            store_metrics(db, version_id, compact)
        return {"ok": True, "version_id": version_id, "picks_count": len(res["picks"])}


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
    if getattr(db, "read_only", False):
        return {
            "ok": False,
            "reason": "read_only_olap",
            "sync_info": {"synced": False, "reason": "read_only_olap"},
        }
    cfg = settings or get_settings()
    with _evo_lock:
        ensure_default_strategy_versions(db)
        sync_info: dict[str, Any] = {"synced": False, "reason": "local_cache"}
        if hydrate_remote and cfg.has_meoz_api_key():
            sync_info = ensure_screener_window(db, days=days, force=False, settings=cfg)
            clear_bundle_cache()

        # Share raw bars with the cache without narrowing the cached bundle's own window.
        bundle = replace(
            load_market_history_bundle(
                db, max_days=verification_history_days(days), use_cache=not force_rescan,
                eval_days=max(days, TREND_WINDOW_DAYS),
            ),
            evaluation_days=days,
        )
        if not bundle.dates:
            return {"ok": False, "reason": "no_market_data", "sync_info": sync_info}

        latest_td = bundle.dates[-1]
        versions = list_strategy_versions(db)
        active_and_shadow = [v for v in versions if v["status"] in ("ACTIVE", "SHADOW")]

        active_results: dict[str, dict[str, Any]] = {}
        shadow_results: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for v in active_and_shadow:
            window = verification_window(bundle, v["strategy_id"], days)
            res = _persist_version_picks_and_outcomes(db, window, v, force_rescan=force_rescan)
            if v["status"] == "ACTIVE":
                active_results[v["strategy_id"]] = {"version": v, **res}
            elif v["status"] == "SHADOW":
                shadow_results.append((v, res))

        # Attach real forward out-of-sample graduation verdict to every SHADOW version
        for sv, sres in shadow_results:
            act_pack = active_results.get(sv["strategy_id"])
            fwd = compute_shadow_forward_eval(
                verification_window(bundle, sv["strategy_id"], days),
                sv,
                sres["picks"],
                act_pack["picks"] if act_pack else [],
                active_version_tag=act_pack["version"].get("version_tag") if act_pack else None,
            )
            compact = {k: v for k, v in sres["metrics"].items() if k != "equity_curve"}
            compact["shadow_forward"] = fwd
            store_metrics(db, sv["version_id"], compact)

        audited_plan_cnt = audit_user_battle_plan(db, bundle)

        proposals_created = 0
        proposals_dismissed = 0
        if run_evolution:
            now = datetime.now(UTC).replace(tzinfo=None)
            existing_open_rows = db.fetchall_dicts(
                "SELECT strategy_id, proposal_id FROM strategy_evolution_proposals WHERE status = 'PROPOSED'"
            )
            existing_open: dict[str, list[str]] = {}
            for r in existing_open_rows:
                existing_open.setdefault(str(r["strategy_id"]), []).append(str(r["proposal_id"]))
            feedback_ctx = load_evolution_feedback_context(db)
            for sid, pack in active_results.items():
                v = pack["version"]
                prop = build_attribution_and_proposal(
                    bundle=verification_window(bundle, sid, days),
                    strategy_id=sid,
                    base_version_id=v["version_id"],
                    base_version_tag=v["version_tag"],
                    base_params=v["params"],
                    base_picks=pack["picks"],
                    base_metrics=pack["metrics"],
                    feedback_ctx=feedback_ctx,
                )
                if not prop:
                    # Cleanly auto-dismiss stale PROPOSED rows that no longer pass strict IS+OOS gate
                    for stale_pid in existing_open.get(sid, []):
                        db.execute(
                            "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ? AND status = 'PROPOSED'",
                            [now, stale_pid],
                        )
                        proposals_dismissed += 1
                    continue
                open_ids = existing_open.get(sid, [])
                pid = open_ids[0] if open_ids else f"prop-{sid[:6]}-{uuid.uuid4().hex[:8]}"
                # Dismiss duplicate extra pending rows for the same strategy if any
                for dup_pid in open_ids[1:]:
                    db.execute(
                        "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ? AND status = 'PROPOSED'",
                        [now, dup_pid],
                    )
                    proposals_dismissed += 1
                saved = db.execute_returning_one(
                    """
                    INSERT INTO strategy_evolution_proposals
                    (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
                     proposed_version_tag, title, diagnosis_text, diff_items_json,
                     proposed_params_json, baseline_metrics_json, proposed_metrics_json,
                     attribution_json, status, shadow_version_id, engine_mode, created_at, resolved_at,
                     strategy_track, eval_horizon)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PROPOSED', '', '量化归因引擎', ?, NULL, ?, ?)
                    ON CONFLICT (proposal_id) DO UPDATE SET
                       trade_date=excluded.trade_date, strategy_name=excluded.strategy_name,
                       base_version_id=excluded.base_version_id, proposed_version_tag=excluded.proposed_version_tag,
                       title=excluded.title, diagnosis_text=excluded.diagnosis_text, diff_items_json=excluded.diff_items_json,
                       proposed_params_json=excluded.proposed_params_json, baseline_metrics_json=excluded.baseline_metrics_json,
                       proposed_metrics_json=excluded.proposed_metrics_json, attribution_json=excluded.attribution_json,
                       engine_mode=excluded.engine_mode, created_at=excluded.created_at,
                       strategy_track=excluded.strategy_track, eval_horizon=excluded.eval_horizon
                    WHERE strategy_evolution_proposals.status='PROPOSED'
                    RETURNING proposal_id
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
                        str(prop.get("strategy_track") or "SHORT_TERM"),
                        str(prop.get("eval_horizon") or "T1_T3"),
                    ],
                )
                proposals_created += int(bool(saved))

        return {
            "ok": True,
            "latest_trade_date": latest_td,
            "history_days": len(bundle.evaluation_dates),
            "start_date": bundle.evaluation_dates[0],
            "strategies_verified": len(active_and_shadow),
            "battle_plan_audited": audited_plan_cnt,
            "proposals_generated": proposals_created,
            "proposals_dismissed": proposals_dismissed,
            "sync_info": sync_info,
        }


def _ensure_arena_bootstrapped(db: DuckDBClient, max_days: int = 60) -> list[str]:
    """Read persisted dates only. Missing picks or proposals are valid after a quiet session."""
    return load_recent_trade_dates(db, max_days=max_days)


def _ensure_arena_ready(db: DuckDBClient, as_of: str | None = None) -> MarketHistoryBundle:
    """Only prepare input for the requested day's scan. The worker owns historical verification."""
    return load_market_history_bundle(db, initialize=False, as_of=as_of)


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
            res_init = sync_and_verify_strategy_arena(
                self.db,
                days=45,
                run_evolution=True,
                force_rescan=False,
                hydrate_remote=self.settings.has_meoz_api_key(),
                settings=self.settings,
            )
            if res_init.get("ok") and int(res_init.get("proposals_generated") or 0) > 0:
                from app.domains.strategy.service import polish_top_pending_proposal_with_llm

                asyncio.run(polish_top_pending_proposal_with_llm(self.db, max_proposals=3))
        except Exception as exc:
            logger.debug("Strategy startup hydration skipped: %s", exc)
        finally:
            clear_bundle_cache()
            gc.collect()

        # Step 2: Check every 60s for daily 15:25 CST (UTC+8) post-market run
        while not self._stop_event.is_set():
            try:
                cst_now = datetime.now(UTC) + timedelta(hours=8)
                today_iso = cst_now.strftime("%Y-%m-%d")
                is_weekday = cst_now.weekday() < 5
                after_1525 = (cst_now.hour > 15) or (cst_now.hour == 15 and cst_now.minute >= 25)
                if is_weekday and after_1525 and self._last_run_date != today_iso:
                    try:
                        res_daily = sync_and_verify_strategy_arena(
                            self.db,
                            days=45,
                            run_evolution=True,
                            force_rescan=False,
                            hydrate_remote=self.settings.has_meoz_api_key(),
                            settings=self.settings,
                        )
                        if res_daily.get("ok") and int(res_daily.get("proposals_generated") or 0) > 0:
                            from app.domains.strategy.service import polish_top_pending_proposal_with_llm

                            asyncio.run(polish_top_pending_proposal_with_llm(self.db, max_proposals=3))
                        self._last_run_date = today_iso
                    finally:
                        clear_bundle_cache()
                        gc.collect()
            except Exception as exc:
                logger.debug("Strategy daily scheduler tick error: %s", exc)
            self._stop_event.wait(60.0)
