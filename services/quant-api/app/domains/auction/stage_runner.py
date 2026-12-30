"""Persist the 09:25 quant batch first. Only enrich that exact batch inside the call window."""

from __future__ import annotations

import asyncio
import time as _time
from datetime import UTC, datetime, time

from app.config import get_settings
from app.engines.call_auction.dual_scorer import score_candidates_dual_async
from app.engines.call_auction.v6_scorer import qualify_v6_verdict
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL

from . import pipeline_service as pipeline
from .archive import any_frozen_rows, committed_revision, read_archive
from .auction_writes import BatchChanged, write_candidates, write_degradation, write_scores
from .calibration_service import get_latest_calibration_map
from .case_evidence import decode_routing
from .hot_cache import (
    AI_MODES,
    QUANT,
    load_hot_auction_matrix,
    matrix_engine,
    save_hot_auction_matrix,
    visible_at,
)
from .input_rows import freeze_start, get_last_input_meta, reset_last_input_meta
from .lease import AI_SLOT, QUANT_SLOT, lock_target_day, renew_active, run_leased
from .scorer_version import RULES_VERSION, scorer_version
from .time_rules import AI_CUTOFF as _AI_CUTOFF
from .time_rules import (
    created_at_call,
    frozen_row_at_call,
    in_commit_window,
    in_freeze_window,
    require_run_day,
    session_day,
)
from .time_rules import in_ai_window as _can_score
from .v6_evidence import freeze_inputs, guard_orphan, rows_of
from .v6_recovery import _summary, is_v6, restore, valid_hot


class _WindowCrossed(RuntimeError):
    pass


def _notify(cfg, td, status, **fields):
    try:
        get_redis_runtime(cfg).publish_event(
            {"trade_date": td, "ai_status": status, "ts": pipeline._cst_now().strftime("%H:%M:%S"), **fields},
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    except Exception:
        # A missed notification must not cause a second run of a committed batch.
        pass


def _recover(db, cfg, td, at, rows, expect_ai):
    batch = read_archive(db, cfg, td, at, is_live_today=True, originals=rows)
    if batch.get("scorer_version") == "v6":
        return batch
    batch["emotion"] = pipeline.opening_context(db, td)
    status = "pending" if expect_ai and _can_score(td, at) else "quant_only"
    if batch["engine_mode"] in AI_MODES:
        status = "ready"

    batch["ai_status"] = status
    return committed_revision(db, td, at, batch) or batch


def run_0925_quant_freeze(db, settings=None, *, trade_date=None, expect_ai=True):
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = pipeline._resolve_target_trade_date(db, cfg, trade_date)
    return run_leased(
        get_redis_runtime(cfg), QUANT_SLOT, td, lambda: _quant(db, cfg, td, expect_ai), reuse=True
    )


def _publish(cfg, td, batch, **event):
    renew_active()

    def store():
        # Recovery can see a committed quant batch before its first projection.
        # Serialize that projection with both enrichment and expiry, then recheck the revision.
        current = load_hot_auction_matrix(cfg, td)
        if current and current.get("batch_id") != batch.get("batch_id") and batch.get("scorer_version") == "v6":
            current = None
        if current and current["ai_status"] in ("ready", "degraded"):
            if batch["ai_status"] != "ready" and batch["ai_status"] != current["ai_status"]:
                return {"ok": False, "reason": "batch_changed"}
            if current.get("ai_updated_at_utc") and not visible_at(
                current, datetime.fromisoformat(batch["ai_updated_at_utc"])
            ):
                return {"ok": False, "reason": "batch_changed"}
        renew_active()
        if not save_hot_auction_matrix(cfg, td, batch):
            return {"ok": False, "reason": "hot_cache_publish_failed"}
        _notify(cfg, td, batch["ai_status"], **event)
        return None

    if event["type"] == "auction_matrix_ready":
        return run_leased(get_redis_runtime(cfg), AI_SLOT, td, store)
    return store()


def _originals(db, td, at, *, locked=False, replacing=False):
    """Never treat a visible subset or an orphan receipt as a preserved legacy batch."""
    rows = any_frozen_rows(db, td)
    if is_v6(rows):
        if locked:
            restore(db, td, at, rows)
        return rows, None
    sql = "SELECT trace_id,created_at,model_routing_json FROM auction_ai_score_traces WHERE trade_date=?"
    if replacing and not rows:
        # Replacement clears even undated and future receipts. Match guard_orphan without a time filter.
        for trace in db.fetchall_dicts(sql, [td]):
            route = decode_routing(trace["model_routing_json"]) or {}
            match = route.get("frozen_match")
            v6 = route.get("scorer_version") == "v6" or route.get("rules_version") == RULES_VERSION
            daily = isinstance(match, dict) and match.get("source") == "daily_auc"
            if trace["trace_id"].startswith("auc6_") or "v6_original" in route or "v6_batch" in route or (
                "frozen_match" in route and (v6 or daily)
            ):
                raise BatchChanged("Orphaned V6 receipt")
        return rows, None
    guard_orphan(db, td, at)
    if not rows or scorer_version() != "v6":
        return rows, None
    if not all(frozen_row_at_call(td, r["created_at"], r["updated_at"], at) for r in rows):
        raise BatchChanged("Invisible legacy revision")
    for trace in db.fetchall_dicts(sql, [td]):
        decision = (decode_routing(trace["model_routing_json"]) or {}).get("decision_at_utc")
        try:
            if trace["created_at"] > at.astimezone(UTC).replace(tzinfo=None) or (
                decision and datetime.fromisoformat(decision) > at
            ):
                raise BatchChanged("Invisible legacy trace")
        except (TypeError, ValueError) as exc:
            raise BatchChanged("Invalid legacy trace time") from exc
    count = sum(r["verdict_tier"] != "LOCKED_LIMIT" for r in rows)
    return rows, dict(
        ok=True, trade_date=td, is_frozen=True, unchanged=True, preserved_readonly=True,
        outcome_state="preserved_readonly", reason="already_archived", scorer_version="v5",
        settleable_candidate_count=sum(r["verdict_tier"] not in (None, "LOCKED_LIMIT") for r in rows),
        candidate_count=count, bellwether_count=len(rows) - count,
        core_count=sum(r["verdict_tier"] == "CORE_MEAT" for r in rows), message="历史旧口径只读归档",
    )


def _preserve(db, cfg, td, at, existing, expect_ai):
    live = td == at.date().isoformat()
    hot = valid_hot(db, td, at, load_hot_auction_matrix(cfg, td)) if live else None
    batch = hot if hot and visible_at(hot, at) else _recover(db, cfg, td, at, existing, expect_ai)
    summary, cores = _summary(td, batch, True)
    if live and not hot and (batch["candidates"] or batch["themes"] or batch["bellwethers"]):
        error = _publish(cfg, td, batch, type="auction_matrix_ready", core_count=len(cores), top_symbols=cores[:5])
        if error:
            return error
    return dict(summary, unchanged=True, message="已保留竞价时确认的原始记录")


def _quant(db, cfg, td, expect_ai):
    try:
        return _freeze(db, cfg, td, expect_ai)
    except BatchChanged:
        return {"ok": False, "reason": "version_or_batch_conflict"}


def _freeze(db, cfg, td, expect_ai):
    t_start = _time.monotonic()
    at = pipeline._cst_now()
    require_run_day(td, True, at)
    existing, archive_result = _originals(db, td, at, replacing=True)
    if existing:
        return archive_result or _preserve(db, cfg, td, at, existing, expect_ai)
    token = freeze_start.set(at)
    reset_last_input_meta()
    try:
        data = pipeline.run_matrix_computation(db, cfg, td, is_frozen=True, run_dual_ai=False, samples=1)
    finally:
        freeze_start.reset(token)
        input_meta = get_last_input_meta()
        reset_last_input_meta()
    t_compute = _time.monotonic()
    after_compute = pipeline._cst_now()
    v6 = data.get("scorer_version") == "v6"
    if data.get("scorer_version") != scorer_version() or (v6 and any(c.get("scorer_version") != "v6" for c in rows_of(data))):
        return {"ok": False, "reason": "missing_version"}
    fresh_ok = True if input_meta is None else (
        input_meta.get("td") == td and bool(input_meta.get("fresh_freeze_eligible"))
    )
    renew_active()
    if v6:
        fresh_ok = freeze_inputs(data, input_meta, td, expect_ai)
    missed_reason = ""
    tx_existing: list[dict] = []
    recorded = False
    now = after_compute.astimezone(UTC)
    try:
        with db.oltp_transaction() as tx:
            before_write = pipeline._cst_now()
            now = before_write.astimezone(UTC)
            lock_target_day(tx, td)
            tx_existing, archive_result = _originals(tx, td, now, replacing=True)
            if not tx_existing:
                want_freeze = (
                    in_freeze_window(td, at)
                    and in_commit_window(td, after_compute)
                    and in_commit_window(td, before_write)
                    and created_at_call(td, now, now)
                    and fresh_ok
                    and bool(data["candidates"] or (data["bellwethers"] if v6 else data["themes"]))
                )
                if not want_freeze:
                    if not in_freeze_window(td, at):
                        missed_reason = "outside_first_freeze_window"
                    elif not (in_commit_window(td, after_compute) and in_commit_window(td, before_write)):
                        missed_reason = "window_crossed"
                    elif not fresh_ok:
                        missed_reason = "stale_or_empty_input"
                    elif not (data["candidates"] or data["themes"]):
                        missed_reason = "bellwethers_only" if data["bellwethers"] else "empty_candidates"
                recorded = want_freeze
                renew_active()
                archive = data
                if recorded and input_meta:
                    archive = {**data, "observed_matches": input_meta.get("observed_matches", {})}
                write_candidates(tx, td, archive, now.replace(tzinfo=None), recorded)
                renew_active()
                after_write = pipeline._cst_now()
                if recorded and (
                    not in_commit_window(td, after_write)
                    or not created_at_call(td, after_write.astimezone(UTC), after_write)
                ):
                    raise _WindowCrossed
                while recorded and after_write > before_write:
                    # Visibility starts after the batch was written, not when scoring began.
                    previous = now.replace(tzinfo=None)
                    now = after_write.astimezone(UTC)
                    stamp = now.replace(tzinfo=None)
                    tx.execute(
                        """UPDATE auction_candidates_daily SET created_at=?, updated_at=?
                           WHERE trade_date=? AND is_frozen=TRUE AND created_at=?""",
                        [stamp, stamp, td, previous],
                    )
                    tx.execute(
                        "UPDATE auction_ai_score_traces SET created_at=? WHERE trade_date=? AND created_at=?",
                        [stamp, td, previous],
                    )
                    for candidate in data["candidates"]:
                        candidate["_original_updated_at"] = now.isoformat()
                    renew_active()
                    before_write, after_write = after_write, pipeline._cst_now()
                    if not in_commit_window(td, after_write):
                        raise _WindowCrossed
                    # Restamp once if the visibility update itself crossed the 09:26 brief.
                    if not in_freeze_window(td, before_write) or in_freeze_window(td, after_write):
                        break
    except _WindowCrossed:
        recorded = False
        missed_reason = "window_crossed"
    t_write = _time.monotonic()
    if tx_existing:
        return archive_result or _preserve(db, cfg, td, now.astimezone(at.tzinfo), tx_existing, expect_ai)
    status = "pending" if expect_ai and recorded and bool(data["candidates"]) else "quant_only"
    data.update(is_frozen=recorded, recorded_at_utc=now.isoformat(), ai_status=status)
    timings = {
        "compute_ms": round((t_compute - t_start) * 1000),
        "write_ms": round((t_write - t_compute) * 1000),
        "total_ms": round((t_write - t_start) * 1000),
    }
    result, cores = _summary(td, data, recorded, missed_reason=missed_reason, timings=timings)
    if v6 and not (data["candidates"] or data["bellwethers"]):
        result.update(recoverable_original=False)
        if data.get("observation_items") or data["themes"]:
            result.update(outcome_state="observation_only", message="仅有观察标的或题材，未生成定格记录")
        elif data.get("nuclear_warnings") or data.get("overheat_warnings"):
            result.update(outcome_state="warnings_only", message="仅有竞价预警，未生成定格记录")
    if recorded and (data["candidates"] or data["themes"] or data["bellwethers"]):
        return (
            _publish(cfg, td, data, type="auction_matrix_ready", core_count=len(cores), top_symbols=cores[:5])
            or result
        )
    return result


def _finish(cfg, td, batch):
    status, mode = batch["ai_status"], batch["engine_mode"]
    error = _publish(cfg, td, batch, type="auction_ai_ready", engine_mode=mode)
    return error or {"ok": True, "trade_date": td, "ai_status": status, "engine_mode": mode}


def _degrade(db, cfg, td, batch, at, reason, scored=()):
    candidates = batch["candidates"][:15]
    for index, c in enumerate(candidates):
        if index < len(scored):
            routing = (scored[index].get("trace_payload") or {}).get("model_routing_json", {})
            c["_diagnostics"] = {k: routing[k] for k in ("failover", "channels") if k in routing}
        c["ai_degraded_reason"] = reason
    batch.update(
        engine_mode=QUANT,
        ai_status="degraded",
        ai_degraded_reason=reason,
        failover=any(c.get("_diagnostics", {}).get("failover") for c in candidates),
        ai_updated_at_utc=at.astimezone(UTC).isoformat(),
    )
    if candidates:
        with db.oltp_transaction() as tx:
            renew_active()
            write_degradation(tx, td, candidates, reason, at)
            renew_active()
    return _finish(cfg, td, batch)


def _expire(db, cfg, td, at):
    rows, archive_result = _originals(db, td, at)
    if archive_result:
        return archive_result
    batch = valid_hot(db, td, at, load_hot_auction_matrix(cfg, td)) if rows else None
    if rows and not batch:
        batch = _recover(db, cfg, td, at, rows, True)
        if batch["ai_status"] in ("ready", "degraded"):
            return _finish(cfg, td, batch)
    if batch and visible_at(batch, at) and batch["ai_status"] == "pending":
        revision = committed_revision(db, td, at, batch)
        if revision:
            return _finish(cfg, td, revision)
        return _degrade(db, cfg, td, batch, at, batch.get("_retry_reason", "timeout"))
    return {"ok": True, "trade_date": td, "skipped": "outside_window"}


def expire_pending_auction(cfg, td, at, *, db):
    try:
        return run_leased(get_redis_runtime(cfg), AI_SLOT, td, lambda: _expire(db, cfg, td, at), reuse=True)
    except BatchChanged:
        return {"ok": False, "reason": "batch_changed"}


def run_0925_ai_enrichment(db, settings=None, *, trade_date=None, samples=3):
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = pipeline._resolve_target_trade_date(db, cfg, trade_date)
    try:
        return run_leased(get_redis_runtime(cfg), AI_SLOT, td, lambda: _ai(db, cfg, td, samples), reuse=True)
    except BatchChanged:
        return {"ok": False, "reason": "batch_changed"}


def _ai(db, cfg, td, samples):
    at = pipeline._cst_now()
    rows, archive_result = _originals(db, td, at)
    if archive_result:
        return archive_result
    if td != at.date().isoformat() or not session_day(at.date()) or at.time() < time(9, 25):
        return {"ok": False, "skipped": "outside_window"}
    if not _can_score(td, at):
        return _expire(db, cfg, td, at)
    if not rows:
        return {"ok": False, "skipped": "not_frozen"}
    batch = valid_hot(db, td, at, load_hot_auction_matrix(cfg, td))
    if batch and not visible_at(batch, at):
        return {"ok": False, "skipped": "not_visible"}
    if not batch:
        batch = _recover(db, cfg, td, at, rows, True)
        if batch["ai_status"] in ("ready", "degraded"):
            return _finish(cfg, td, batch)
    if batch["ai_status"] in ("ready", "degraded"):
        return {"ok": True, "trade_date": td, "ai_status": batch["ai_status"], "engine_mode": batch["engine_mode"]}
    if batch.get("scorer_version") == "v6" and batch["ai_status"] != "pending":
        return {"ok": False, "skipped": "not_pending"}
    revision = committed_revision(db, td, at, batch, verify_inputs=True)
    if revision:
        return _finish(cfg, td, revision)
    head = batch["candidates"][:15]
    if not head or not all(c.get("brief") for c in head):
        return _degrade(db, cfg, td, batch, at, "missing_brief")
    if any(c.get("similar_cases") is None for c in head):
        return _degrade(db, cfg, td, batch, at, "missing_evidence")
    context = (head[0].get("trace_payload") or {}).get("market_ctx_json") or batch["emotion"]
    calibration = batch["_calibration"]["adjustments"] if batch.get("scorer_version") == "v6" else get_latest_calibration_map(db, opening_day=td)

    async def score():
        start = pipeline._cst_now()
        if not _can_score(td, start):
            raise TimeoutError
        seconds = (datetime.combine(start.date(), _AI_CUTOFF, tzinfo=start.tzinfo) - start).total_seconds()
        async with asyncio.timeout(seconds):
            return await score_candidates_dual_async(
                db,
                head,
                trade_date=td,
                market_ctx=context,
                calibration_map=calibration,
                samples=samples,
                is_live_today=True,
                settings=cfg,
            )

    try:
        scored = asyncio.run(score())
    except TimeoutError:
        return _expire(db, cfg, td, pipeline._cst_now())
    at = pipeline._cst_now()
    if not _can_score(td, at):
        return _expire(db, cfg, td, at)
    if [c["symbol"] for c in head] != [c["symbol"] for c in scored]:
        return {"ok": False, "reason": "batch_changed"}
    if not any(c.get("engine_mode") in AI_MODES for c in scored):
        reasons = [c.get("ai_degraded_reason") for c in scored]
        temporary = any(reason in ("temporary", "timeout") for reason in reasons)
        if temporary and at.time() < time(9, 29, 45):
            # Retain the last attempt's sanitized diagnostics if the retry would cross the cutoff.
            batch["_retry_reason"] = "temporary"
            for original, item in zip(head, scored, strict=True):
                routing = (item.get("trace_payload") or {}).get("model_routing_json", {})
                original["_diagnostics"] = {k: routing[k] for k in ("failover", "channels") if k in routing}
            renew_active()
            if not save_hot_auction_matrix(cfg, td, batch):
                return {"ok": False, "reason": "hot_cache_publish_failed"}
            return {"ok": False, "reason": "temporary"}
        reason = "temporary" if temporary else next(filter(None, reasons), "no_route")
        return _degrade(db, cfg, td, batch, at, reason, scored)
    batch.pop("_retry_reason", None)
    for c in scored:
        if batch.get("scorer_version") == "v6":
            c["verdict_tier"] = qualify_v6_verdict(c)
        c.pop("_diagnostics", None)
    try:
        with db.oltp_transaction() as tx:
            at = pipeline._cst_now()
            if not _can_score(td, at):
                raise TimeoutError
            renew_active()
            write_scores(tx, td, scored, at.astimezone(UTC).replace(tzinfo=None), batch.get("theme_members"))
            renew_active()
            end = pipeline._cst_now()
            if end.date() != at.date() or end.time() >= time(9, 29, 55):
                raise TimeoutError
    except TimeoutError:
        return _expire(db, cfg, td, pipeline._cst_now())
    batch["candidates"][: len(scored)] = scored
    batch.update(
        engine_mode=matrix_engine(scored),
        ai_status="ready",
        ai_updated_at_utc=at.astimezone(UTC).isoformat(),
        failover=any(c["trace_payload"].get("model_routing_json", {}).get("failover") for c in scored),
    )
    return _finish(cfg, td, batch)


def run_manual_pipeline(db, settings, trade_date, is_frozen, run_dual_ai, samples):
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = pipeline._resolve_target_trade_date(db, cfg, trade_date)
    if not is_frozen:
        require_run_day(td, False, pipeline._cst_now())
        res = pipeline.run_matrix_computation(db, cfg, td, is_frozen=False, run_dual_ai=False, samples=1)
        return {
            "ok": True,
            "trade_date": td,
            "is_frozen": False,
            "candidate_count": len(res["candidates"]),
            "message": "试盘仅供查看，未写入定格记录",
        }
    # A manual command can arrive while the worker scheduler is running on another thread.
    # Share its per-stage locks, releasing the first one as soon as quotes are visible.
    require_run_day(td, True, pipeline._cst_now())
    rt = get_redis_runtime(cfg)
    result = run_leased(rt, QUANT_SLOT, td, lambda: _quant(db, cfg, td, run_dual_ai))
    if result.get("skipped") == "locked":
        try:
            rows, archive_result = _originals(db, td, pipeline._cst_now(), locked=True)
        except BatchChanged:
            return {"ok": False, "reason": "version_or_batch_conflict"}
        if archive_result:
            return archive_result
        if rows:
            count = sum(r["verdict_tier"] != "LOCKED_LIMIT" for r in rows)
            return dict(ok=True, trade_date=td, is_frozen=True, unchanged=True,
                        outcome_state="frozen_candidates" if count else "bellwethers_only_unsettleable",
                        settleable_candidate_count=count, message="已保留竞价时确认的原始记录")
        return {**result, "trade_date": td, "message": "竞价定格正在进行中"}
    if not result.get("ok") or result.get("ai_status") != "pending":
        return result
    enriched = run_0925_ai_enrichment(db, cfg, trade_date=td, samples=samples)
    if enriched.get("ai_status"):
        result.update(enriched)
        hot = valid_hot(db, td, pipeline._cst_now(), load_hot_auction_matrix(cfg, td))
        if hot:
            result["core_count"] = _summary(td, hot, True)[0]["core_count"]
    elif enriched.get("reason") == "hot_cache_publish_failed":
        return enriched
    return result
