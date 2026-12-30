"""Prepare before the close cutoff. Drain the durable queue on every scheduler tick."""

import json
import logging
from datetime import UTC, datetime, time

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.market import sessions  # noqa:E402
from app.domains.review.panoramic import focus_ai_store as store  # noqa:E402
from app.domains.review.panoramic.focus_ai_freeze import MissingInputs, freeze, read_snapshot  # noqa:E402
from app.domains.review.panoramic.focus_ai_judge import judge  # noqa:E402
from app.domains.trading_agent import daily_orchestrator, slot_effects  # noqa:E402
from app.domains.trading_agent.brief_records import publish_scheduled  # noqa:E402
from app.domains.trading_agent.funnel_engine import finish_frozen  # noqa:E402
from app.domains.trading_agent.sync_service import sync_active_users_after_postmarket  # noqa:E402

from worker import latent_pool_store  # noqa:E402

log = logging.getLogger(__name__)
SLOT = "POSTMARKET_1730"


def latent_snapshot(db, at):
    day = at.date()
    try:
        row = db.fetchone_dict(
            """SELECT level,published_at,ruleset,payload FROM sector_close_archive
            WHERE trade_date=? AND level LIKE 'LP:%'
            ORDER BY try_cast(substr(level,4) AS INTEGER) DESC NULLS FIRST LIMIT 1""",
            [day],
        )
        if not row or row["published_at"] > at.astimezone(UTC).replace(tzinfo=None):
            return [], None
        directions = latent_pool_store.archived(db, day)
        payload = json.loads(row["payload"])
        if (
            row["ruleset"] != latent_pool_store.RULESET
            or payload["trade_date"] != str(day)
            or not row["level"].startswith("LP:")
            or len(row["level"]) != 9
            or int(row["level"][3:]) < 1
            or payload["published_at"] != row["published_at"].replace(tzinfo=UTC).isoformat()
            or not datetime.combine(day, time(15, 5), sessions.CN) <= datetime.fromisoformat(payload["cutoff_cn"]) <= at
            or not payload["receipt_id"]
            or payload["receipt_count"] < 1
            or directions != [d for d in payload["directions"] if d["picks"]]
            or payload["pool_status"] != ("ok" if directions else "valid_empty")
        ):
            return [], None
        return directions, dict(level=row["level"], published_at=row["published_at"], digest=store.digest(payload))
    except Exception:
        return [], None


async def prepare(db, settings, now):
    run = store.enqueue(db, str(now.date()), "AUTO")
    if run["status"] != "QUEUED" or now.time() > time(17, 30):
        return run
    try:
        with read_snapshot(db) as tx:
            manifest = await freeze(tx, run, now, latent_snapshot, settings)
        if sessions.now_cn().astimezone(UTC).replace(tzinfo=None) <= run["cutoff_at"]:
            store.sample(db, run["run_id"], manifest)
    except MissingInputs as exc:
        log.info("focus WAIT_INPUTS %s", exc.args[0])
    return run


def effects(db, run_id):
    run = store.find(db, run_id)
    if not run or run["kind"] != "AUTO" or not run["published_at"] or run["post_commit_effects_status"] != "PENDING":
        return
    day = str(run["trade_date"])
    status = "SKIPPED"
    if day == str(sessions.now_cn().date()) and slot_effects.current_close(db, day):
        daily_orchestrator.extract_episodic_memories_from_settled(db)
        result = sync_active_users_after_postmarket(db, run_id=run["agent_run_id"], trade_date=day)
        if result.get("users_failed"):
            return
        status = "DONE"
    db.execute(
        """UPDATE daily_focus_ai_runs SET post_commit_effects_status=? WHERE run_id=?
           AND kind='AUTO' AND post_commit_effects_status='PENDING' AND published_at IS NOT NULL""",
        [status, run_id],
    )


async def process(db, settings, rid, now):
    row = store.claim(db, rid)
    if not row:
        return "LOCK_BUSY"
    day = str(row["trade_date"])
    replay = row["kind"] == "REPLAY"
    if not replay and day != str(now.date()) and not row["call_started_at"]:
        store.finish_missing(db, row, "DATE_EXPIRED", "交易日已结束，未重新调用研判")
        return "FAILED"
    source = row if row["kind"] == "AUTO" else store.auto(db, day)
    if not source or not source["input_digest"]:
        retry = row["kind"] == "AUTO" and day == str(now.date()) and now.time() < time(20)
        store.finish_missing(db, row, "WAIT_INPUTS" if retry else "NO_SNAPSHOT", "缺少截止前完整归档", retry=retry)
        return "WAIT_INPUTS" if retry else "FAILED"
    try:
        manifest = json.loads(source["input_manifest_json"])
        observed = datetime.fromisoformat(manifest["observed_at"])
        intact = observed.tzinfo is not None and store.digest(manifest) == source["input_digest"]
    except (KeyError, TypeError, ValueError):
        intact = False
    if (
        not intact
        or manifest.get("trade_date") != day
        or manifest.get("rules") != store.RULES
        or manifest.get("prompt") != store.PROMPT
        or observed.astimezone(UTC).replace(tzinfo=None) > row["cutoff_at"]
    ):
        store.finish_missing(db, row, "INVALID_ARCHIVE", "原始归档无法核验")
        return "FAILED"
    if row["input_digest"] is None:
        store.bind_input(db, row, manifest)
    result = await judge(db, row, manifest, settings)
    save = None
    if row["kind"] == "AUTO":

        def receipt(diag):
            daily_orchestrator._record_brief_llm_usage(db, diag, settings=settings)
            store.receipt(db, row, "daily_briefing", diag)

        offline = (
            store.status_view(row)["offline_only"]
            or bool(row["call_started_at"])
            or row["usage_summary_json"] != "{}"
            or day != str(now.date())
            or not manifest["pool"]
        )
        funnel = await finish_frozen(
            db,
            manifest["agent"],
            result["rows"],
            rid,
            settings=settings,
            frozen=manifest,
            offline=offline,
            before_call=lambda: store.mark_call(db, row, "daily_briefing"),
            on_receipt=receipt,
        )

        def save(tx):
            publish_scheduled(tx, row, funnel, demo=settings.allow_market_demo_seed())

    store.publish(db, row, manifest, result, save)
    if row["kind"] == "AUTO":
        effects(db, rid)
    if (
        row["kind"] == "AUTO"
        and not offline
        and result["status"] == "COMPLETED"
        and store.find(db, rid)["post_commit_effects_status"] == "DONE"
    ):
        # This optional post-processing is never reissued by the effects recovery scan.
        try:
            await daily_orchestrator.enrich_postmarket_memories_with_llm(db, settings=settings)
        except Exception:
            log.warning("postmarket memory enrichment unavailable")
    return result["status"]


async def drain(db, settings, now):
    completed = False
    for item in store.work(db):
        try:
            if item["post_commit_effects_status"] == "PENDING":
                effects(db, item["run_id"])
                continue
            status = await process(db, settings, item["run_id"], now)
            if item["kind"] == "AUTO" and str(item["trade_date"]) == str(now.date()) and status in store.DONE:
                completed = True
        except Exception as exc:
            log.warning("focus run=%s stopped (%s)", item["run_id"], type(exc).__name__)
    return completed


async def once(db, settings, day, offline):
    now = sessions.now_cn()
    if day and day != str(now.date()):
        from uuid import uuid4

        res = store.request_judge(db, day, uuid4().hex, whole=True, offline=True)
        if res["kind"] != "REPLAY":
            raise ValueError("Historical request must be offline")
        if res["status"] in store.ACTIVE:
            await process(db, settings, res["run_id"], now)
        return {"slot_kind": SLOT, **store.poll(db, res["run_id"])}
    elif now.time() < time(17, 15) or not sessions.session_day(now.date()):
        return {"slot_kind": SLOT, "reason": "WAIT_INPUTS"}
    else:
        res = store.enqueue(db, str(now.date()), "AUTO", offline=offline)
        if now.time() <= time(17, 30):
            await prepare(db, settings, now)
    await drain(db, settings, now)
    return {"slot_kind": SLOT, **store.poll(db, res["run_id"])}
