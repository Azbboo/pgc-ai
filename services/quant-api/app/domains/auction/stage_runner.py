"""Persist the 09:25 quant batch first. Only enrich that exact batch inside the call window."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, time

from app.config import get_settings
from app.engines.call_auction.dual_scorer import observation_only, score_candidates_dual_async
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL

from . import pipeline_service as pipeline
from .archive import frozen_rows, read_archive
from .auction_writes import write_candidates, write_scores
from .calibration_service import get_latest_calibration_map
from .hot_cache import (
    AI_MODES,
    QUANT,
    load_hot_auction_matrix,
    matrix_engine,
    save_hot_auction_matrix,
    visible_at,
)
from .time_rules import frozen_at_call, require_run_day, session_day

QUANT_SLOT = "FREEZE_0925_QUANT"
AI_SLOT = "FREEZE_0925_AI"
_AI_CUTOFF = time(9, 29, 50)


def _can_score(td: str, at: datetime) -> bool:
    return td == at.date().isoformat() and session_day(at.date()) and time(9, 25) <= at.time() < _AI_CUTOFF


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
    batch["emotion"] = pipeline.opening_context(db, td)
    status = "pending" if expect_ai and _can_score(td, at) else "quant_only"
    if batch["engine_mode"] in AI_MODES:
        status = "ready"
        batch["ai_updated_at_utc"] = batch["recorded_at_utc"]
    batch["ai_status"] = status
    save_hot_auction_matrix(cfg, td, batch)
    return batch


def _summary(td, data, recorded):
    cores = [
        c["symbol"]
        for c in data["candidates"]
        if c.get("verdict_tier") == "CORE_MEAT" and not observation_only(c)
    ]
    any_data = bool(data["candidates"] or data["bellwethers"] or data["themes"])
    message = "竞价已定格" if recorded else "已按历史资料复算，保留与原始记录的区别"
    return {
        "ok": True,
        "trade_date": td,
        "is_frozen": recorded and any_data,
        "message": message if any_data else "暂无符合条件的竞价记录",
        "candidate_count": len(data["candidates"]),
        "theme_count": len(data["themes"]),
        "bellwether_count": len(data["bellwethers"]),
        "core_count": len(cores),
        "engine_mode": data["engine_mode"],
        "ai_status": data["ai_status"],
    }, cores


def run_0925_quant_freeze(db, settings=None, *, trade_date=None, expect_ai=True):
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = pipeline._resolve_target_trade_date(db, cfg, trade_date)
    at = pipeline._cst_now()
    require_run_day(td, True, at)
    existing = frozen_rows(db, td, at)
    if existing:
        if td == at.date().isoformat() and not load_hot_auction_matrix(cfg, td):
            _recover(db, cfg, td, at, existing, expect_ai)
        return {
            "ok": True,
            "trade_date": td,
            "is_frozen": True,
            "unchanged": True,
            "message": "已保留竞价时确认的原始记录",
        }

    hot = load_hot_auction_matrix(cfg, td) if td == at.date().isoformat() else None
    if hot and not hot["candidates"] and hot["themes"] and visible_at(hot, at):
        return {**_summary(td, hot, True)[0], "unchanged": True}

    data = pipeline.run_matrix_computation(db, cfg, td, is_frozen=True, run_dual_ai=False, samples=1)
    with db.oltp_transaction() as tx:
        now = pipeline._cst_now().astimezone(UTC)
        recorded = frozen_at_call(td, now, now) and bool(data["candidates"] or data["themes"])
        write_candidates(tx, td, data, now.replace(tzinfo=None), recorded)
    status = "pending" if expect_ai and recorded else "quant_only"
    data.update(is_frozen=recorded, recorded_at_utc=now.isoformat(), ai_status=status)
    result, cores = _summary(td, data, recorded)
    if recorded and (data["candidates"] or data["themes"]):
        save_hot_auction_matrix(cfg, td, data)
        _notify(cfg, td, status, type="auction_matrix_ready", core_count=len(cores), top_symbols=cores[:5])
    return result


def _finish(cfg, td, batch, status, at):
    mode = matrix_engine(batch["candidates"]) if status == "ready" else QUANT
    batch.update(engine_mode=mode, ai_status=status, ai_updated_at_utc=at.astimezone(UTC).isoformat())
    save_hot_auction_matrix(cfg, td, batch)
    _notify(cfg, td, status, type="auction_ai_ready", engine_mode=mode)
    return {"ok": True, "trade_date": td, "ai_status": status, "engine_mode": mode}


def expire_pending_auction(cfg, td, at):
    batch = load_hot_auction_matrix(cfg, td)
    if batch and visible_at(batch, at) and batch["ai_status"] == "pending":
        return _finish(cfg, td, batch, "degraded", at)
    return {"ok": True, "trade_date": td, "skipped": "outside_window"}


def run_0925_ai_enrichment(db, settings=None, *, trade_date=None, samples=3):
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = pipeline._resolve_target_trade_date(db, cfg, trade_date)
    at = pipeline._cst_now()
    if td != at.date().isoformat() or not session_day(at.date()) or at.time() < time(9, 25):
        return {"ok": False, "skipped": "outside_window"}
    if not _can_score(td, at):
        return expire_pending_auction(cfg, td, at)

    batch = load_hot_auction_matrix(cfg, td)
    if batch and not visible_at(batch, at):
        return {"ok": False, "skipped": "not_visible"}
    if not batch:
        rows = frozen_rows(db, td, at)
        if not rows:
            return {"ok": False, "skipped": "not_frozen"}
        batch = _recover(db, cfg, td, at, rows, True)
    if batch["ai_status"] in ("ready", "degraded"):
        return {
            "ok": True,
            "trade_date": td,
            "ai_status": batch["ai_status"],
            "engine_mode": batch["engine_mode"],
        }
    head = batch["candidates"][:15]
    if not head or not all(c.get("brief") for c in head):
        return _finish(cfg, td, batch, "degraded", at)
    context = (head[0].get("trace_payload") or {}).get("market_ctx_json") or batch["emotion"]
    calibration = get_latest_calibration_map(db, opening_day=td)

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
        return expire_pending_auction(cfg, td, pipeline._cst_now())
    at = pipeline._cst_now()
    if not _can_score(td, at):
        return expire_pending_auction(cfg, td, at)
    if not any(c.get("engine_mode") in AI_MODES for c in scored):
        if any(c.get("ai_degraded_reason") == "temporary" for c in scored):
            return {"ok": False, "reason": "temporary"}
        return _finish(cfg, td, batch, "degraded", at)
    if [c["symbol"] for c in head] != [c["symbol"] for c in scored]:
        return {"ok": False, "reason": "batch_changed"}

    try:
        with db.oltp_transaction() as tx:
            at = pipeline._cst_now()
            if not _can_score(td, at):
                raise TimeoutError
            write_scores(tx, td, scored, at.astimezone(UTC).replace(tzinfo=None))
            end = pipeline._cst_now()
            if end.date() != at.date() or end.time() >= time(9, 29, 55):
                raise TimeoutError
    except TimeoutError:
        return expire_pending_auction(cfg, td, pipeline._cst_now())
    batch["candidates"][: len(scored)] = scored
    return _finish(cfg, td, batch, "ready", at)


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
    quant_key = f"pgc:auction:lock:{QUANT_SLOT}:{td}"
    if not rt.acquire_single_flight(quant_key, ttl_seconds=120.0):
        if frozen_rows(db, td, pipeline._cst_now()):
            return {
                "ok": True,
                "trade_date": td,
                "is_frozen": True,
                "unchanged": True,
                "message": "已保留竞价时确认的原始记录",
            }
        return {"ok": False, "trade_date": td, "skipped": "locked", "message": "竞价定格正在进行中"}
    try:
        result = run_0925_quant_freeze(db, cfg, trade_date=td, expect_ai=run_dual_ai)
    finally:
        rt.release_single_flight(quant_key)
    if result.get("unchanged") or result.get("ai_status") != "pending":
        return result
    ai_key = f"pgc:auction:lock:{AI_SLOT}:{td}"
    if not rt.acquire_single_flight(ai_key, ttl_seconds=310.0):
        return result
    try:
        enriched = run_0925_ai_enrichment(db, cfg, trade_date=td, samples=samples)
        if enriched.get("ai_status"):
            result.update(enriched)
            hot = load_hot_auction_matrix(cfg, td)
            if hot:
                result["core_count"] = _summary(td, hot, True)[0]["core_count"]
    finally:
        rt.release_single_flight(ai_key)
    return result
