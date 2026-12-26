"""Strategy arena synchronization, multi-horizon verification, battle-plan audit & scheduler."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.domains.market import sessions
from app.domains.strategy import evolution_startup
from app.domains.strategy.activation import at_close, store_metrics
from app.domains.strategy.bundle_loader import load_recent_trade_dates
from app.domains.strategy.compact_rows import release_os_memory
from app.domains.strategy.proposal_store import upsert_track_proposals
from app.domains.strategy.repository import (
    _evo_lock,
    _persist_version_picks_and_outcomes,
    clear_bundle_cache,
    ensure_default_strategy_versions,
    list_strategy_versions,
    load_market_history_bundle,
    logger,
    prepare_scans,
)
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena import (
    MarketHistoryBundle,
    build_attribution_and_proposal,
    compute_pick_outcome,
    get_strategy_track,
    is_retired_strategy,
    load_evolution_feedback_context,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.evolution import (
    RESCAN_DAYS,
    TREND_SKIP_TABLES,
    track_eval_days,
    track_history_days,
    track_skip_tables,
    verification_window,
)
from app.engines.strategy_arena.scoring import risk_track
from app.services.screener_service import ensure_screener_window
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def audit_user_battle_plan(
    db: DuckDBClient,
    bundle: MarketHistoryBundle | None = None,
    user_id: str | None = None,
) -> int:
    """Auto-audit user's battle plan picks whose `added_trade_date` has subsequent trading bars."""
    b = bundle or load_market_history_bundle(db, eval_days=1, skip_tables=TREND_SKIP_TABLES)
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
    sh_m = simulate_dual_track_metrics(bundle, sh_fwd, max_daily_picks=max_dp, strategy_id=sid, version_tag=version_exit(shadow_version))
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
        if target["status"] == "RETIRED" or is_retired_strategy(target["strategy_id"]):
            return {"ok": False, "reason": "strategy_retired", "version_id": version_id}
        track = get_strategy_track(target["strategy_id"])
        try:
            bundle = verification_window(
                load_market_history_bundle(
                    db,
                    max_days=track_history_days(track, RESCAN_DAYS),
                    use_cache=False,
                    eval_days=track_eval_days(track, RESCAN_DAYS),
                    skip_tables=track_skip_tables(track),
                ),
                target["strategy_id"],
                RESCAN_DAYS,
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
                    bundle, target, res["picks"], active_picks, active_version_tag=version_exit(active_ver or {}),
                )
                compact = {k: v for k, v in res["metrics"].items() if k != "equity_curve"}
                compact["shadow_forward"] = fwd
                store_metrics(db, version_id, compact)
            return {"ok": True, "version_id": version_id, "picks_count": len(res["picks"])}
        finally:
            clear_bundle_cache()
            release_os_memory()


def _run_track_verification(
    db: DuckDBClient,
    track: str,
    track_versions: list[dict[str, Any]],
    *,
    days: int,
    force_rescan: bool,
    run_evolution: bool,
    audit_battle_plan: bool,
    now: datetime,
    existing_open: dict[str, list[str]],
    feedback_ctx: dict[str, Any],
    scheduled_batch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    extra = evolution_startup.EVOLUTION_EXTRA_DAYS if run_evolution else 0
    bundle = load_market_history_bundle(
        db,
        as_of=scheduled_batch["trade_date"] if scheduled_batch else None,
        max_days=track_history_days(track, days) + extra,
        use_cache=False,
        eval_days=track_eval_days(track, days) + extra,
        skip_tables=track_skip_tables(track),
    )
    if not evolution_startup.track_ready(db, scheduled_batch, track, bundle.dates):
        return {"empty": True}
    latest_td = bundle.dates[-1]
    short_span = min(len(bundle.dates), days)
    start_date = bundle.dates[-short_span]
    active_results: dict[str, dict[str, Any]] = {}
    shadow_results: list[tuple[dict[str, Any], dict[str, Any]]] = []
    bundle = replace(bundle, evaluation_days=track_eval_days(track, days))
    scans = prepare_scans(db, bundle, track_versions, force_rescan)
    for v in track_versions:
        window = verification_window(bundle, v["strategy_id"], days)
        version = {**v, "_scans": scans.get(v["strategy_id"])} if v["status"] == "ACTIVE" else v
        res = _persist_version_picks_and_outcomes(db, window, version, force_rescan=force_rescan)
        if v["status"] == "ACTIVE":
            active_results[v["strategy_id"]] = {"version": v, **res}
        elif v["status"] == "SHADOW":
            shadow_results.append((v, res))
    for sv, sres in shadow_results:
        act_pack = active_results.get(sv["strategy_id"])
        fwd = compute_shadow_forward_eval(
            verification_window(bundle, sv["strategy_id"], days),
            sv,
            sres["picks"],
            act_pack["picks"] if act_pack else [],
            active_version_tag=version_exit(act_pack["version"]) if act_pack else None,
        )
        compact = {k: v for k, v in sres["metrics"].items() if k != "equity_curve"}
        compact["shadow_forward"] = fwd
        store_metrics(db, sv["version_id"], compact)

    if scheduled_batch and not evolution_startup.feed_matches(db, scheduled_batch):
        return {"empty": True}
    audited = audit_user_battle_plan(db, bundle) if audit_battle_plan else 0
    created = dismissed = 0
    if run_evolution and active_results:
        created, dismissed = upsert_track_proposals(
            db,
            bundle,
            active_results,
            days=days,
            latest_td=latest_td,
            now=now,
            existing_open=existing_open,
            feedback_ctx=feedback_ctx,
            builder=build_attribution_and_proposal,
        )
    return {
        "empty": False,
        "latest_td": latest_td,
        "history_days": short_span,
        "start_date": start_date,
        "audited": audited,
        "created": created,
        "dismissed": dismissed,
    }


def sync_and_verify_strategy_arena(
    db: DuckDBClient,
    *,
    days: int = evolution_startup.REQUIRED_DAYS,
    run_evolution: bool = True,
    force_rescan: bool = False,
    hydrate_remote: bool = False,
    settings: Settings | None = None,
    expected_day: str | None = None,
) -> dict[str, Any]:
    """Hydrate before scheduled readiness checks, then seed versions and verify both tracks."""
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only_olap", "sync_info": {"synced": False, "reason": "read_only_olap"}}
    requested = sessions.now_cn()
    cfg = settings or get_settings()
    with _evo_lock:
        sync_info: dict[str, Any] = {"synced": False, "reason": "local_cache"}
        remote = hydrate_remote and cfg.has_meoz_api_key()
        if remote:
            sync_info = ensure_screener_window(db, days=days, force=False, settings=cfg)
            clear_bundle_cache()

        batch = evolution_startup.begin_batch(db, requested, days, run_evolution, sync_info if remote else None)
        if expected_day and not evolution_startup.ready_for_close(batch, expected_day):
            return {"ok": False, "reason": "no_market_data", "sync_info": sync_info}
        # Seeding can archive an active version. Defer it until after the readiness check.
        ensure_default_strategy_versions(db)
        active_and_shadow = at_close(list_strategy_versions(db), None)
        # Group scoring peers together without changing legacy verification horizons.
        trend_versions = [v for v in active_and_shadow if risk_track(v["strategy_id"]) != "short_term"]
        short_versions = [v for v in active_and_shadow if risk_track(v["strategy_id"]) == "short_term"]

        now = datetime.now(UTC).replace(tzinfo=None)
        existing_open: dict[str, list[str]] = {}
        feedback_ctx: dict[str, Any] = {}
        if run_evolution:
            existing_open_rows = db.fetchall_dicts(
                "SELECT strategy_id, proposal_id FROM strategy_evolution_proposals WHERE status = 'PROPOSED'"
            )
            for r in existing_open_rows:
                existing_open.setdefault(str(r["strategy_id"]), []).append(str(r["proposal_id"]))
            feedback_ctx = load_evolution_feedback_context(db)

        tracks_plan: list[tuple[str, list[dict[str, Any]], bool]] = []
        if short_versions or not trend_versions:
            tracks_plan.append(("SHORT_TERM", short_versions, not trend_versions))
        if trend_versions:
            tracks_plan.append(("TREND_ROTATION", trend_versions, True))

        latest_td = start_date = ""
        history_days = audited_plan_cnt = proposals_created = proposals_dismissed = 0

        for track, track_versions, do_audit in tracks_plan:
            try:
                out = _run_track_verification(
                    db, track, track_versions,
                    days=days,
                    force_rescan=force_rescan,
                    run_evolution=run_evolution,
                    audit_battle_plan=do_audit,
                    now=now,
                    existing_open=existing_open,
                    feedback_ctx=feedback_ctx,
                    scheduled_batch=batch if expected_day else None,
                )
            finally:
                clear_bundle_cache()
                release_os_memory()
            if out["empty"] or (latest_td and latest_td != out["latest_td"]):
                return {"ok": False, "reason": "no_market_data", "sync_info": sync_info}
            latest_td = out["latest_td"]
            history_days = out["history_days"]
            start_date = out["start_date"]
            audited_plan_cnt += out["audited"]
            proposals_created += out["created"]
            proposals_dismissed += out["dismissed"]

        signed = evolution_startup.record_completion(db, active_and_shadow, latest_td, batch)
        if expected_day and not signed:
            return {"ok": False, "reason": "post_close_unverified", "sync_info": sync_info}
        return {
            "ok": True,
            **({"verified_day": expected_day} if expected_day else {}),
            "latest_trade_date": latest_td,
            "history_days": history_days,
            "start_date": start_date,
            "strategies_verified": len({v["strategy_id"] for v in active_and_shadow if v["status"] == "ACTIVE"}),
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
    return load_market_history_bundle(db, initialize=False, as_of=as_of, eval_days=1)


class StrategyEvolutionScheduler:
    """Controlled background scheduler: non-blocking 45-day cold-start hydration + daily 15:25 post-market verification & Agent evolution."""

    def __init__(self, db: DuckDBClient, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_run_date: str = ""

    def start(self, *, launched_at: datetime | None = None) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(launched_at,),
            daemon=True,
            name="pgc-strategy-evolution",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _verify(self, expected_day: str | None) -> dict[str, Any]:
        try:
            result = sync_and_verify_strategy_arena(
                self.db, days=evolution_startup.REQUIRED_DAYS, run_evolution=True, force_rescan=False,
                hydrate_remote=self.settings.has_meoz_api_key(), settings=self.settings, expected_day=expected_day,
            )
            if result.get("ok") and int(result.get("proposals_generated") or 0) > 0:
                from app.domains.strategy.service import polish_top_pending_proposal_with_llm

                try:
                    asyncio.run(polish_top_pending_proposal_with_llm(self.db, max_proposals=3))
                except Exception:
                    logger.warning("Proposal review failed after successful strategy verification")
            return result
        finally:
            clear_bundle_cache()
            release_os_memory()

    def _run_loop(self, launched_at: datetime | None = None) -> None:
        launched = launched_at or sessions.now_cn()
        self._stop_event.wait(3.0)
        startup = True
        while not self._stop_event.is_set():
            try:
                now = sessions.now_cn()
                today_iso = now.date().isoformat()
                window = now.replace(hour=15, minute=25, second=0, microsecond=0)
                due = now >= window and evolution_startup.trading_day(now)
                if startup or (due and self._last_run_date != today_iso):
                    scheduled = not startup or (due and launched < window)
                    covered = not scheduled and evolution_startup.skip_startup(self.db, now, launched_at=launched)
                    if not covered:
                        result = self._verify(evolution_startup.expected_close(now))
                        covered = result.get("ok") is True and result.get("verified_day") == today_iso
                    # Empty or stale data must leave the daily window open for the next tick.
                    if due and covered:
                        self._last_run_date = today_iso
            except Exception:
                logger.warning("Strategy evolution scheduler tick failed")
            startup = False
            self._stop_event.wait(60.0)
