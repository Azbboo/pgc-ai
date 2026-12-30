"""Read-only Call-Auction Matrix, Outcomes Summary & Trace Detail Query Service."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from typing import Any

from app.config import Settings, get_settings
from app.domains.auction.calibration_service import get_latest_calibration_map
from app.domains.auction.live_overlay_service import enrich_live_intraday_overlay
from app.domains.auction.pipeline_service import (
    _cst_now,
    _resolve_target_trade_date,
    run_matrix_computation,
)
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.sessions import CONFIRMED
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

from .archive import any_frozen_rows, committed_revision, read_archive
from .auction_projection import HISTORICAL, filter_pool, strategy_fields
from .hot_cache import AI_MODES, QUANT, format_ai_status_label, load_hot_auction_matrix, visible_at
from .input_rows import local_generation
from .outcomes import get_auction_outcomes_summary as get_auction_outcomes_summary
from .pipeline_service import opening_context
from .scorer_version import RULES, scorer_version, short_key
from .time_rules import FREEZE_CUTOFF, frozen_row_at_call, opening_limit, request_day, session_day
from .v6_evidence import BatchChanged, guard_orphan
from .v6_recovery import is_v6, valid_hot


def _current_auction_phase() -> tuple[str, str]:
    cn = _cst_now()
    if not session_day(cn.date()):
        return "AFTER_MARKET", "今日开市状态待核"
    if cn.time() < time(9, 15):
        return "PRE_0915", "盘前准备 · 等待 09:15"
    if cn.time() < time(9, 20):
        return "CANCELABLE_0915_0920", "09:15–09:20 · 试盘中"
    if cn.time() < time(9, 25):
        return "PREVIEW_0920_0925", "09:20–09:25 · 试盘未定格"
    if cn.time() < time(15):
        return "FROZEN_0925", "09:25 后 · 等待记录"
    return "AFTER_MARKET", "盘后核对"


def _public(value):
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if not k.startswith("_") and k not in {
            "trace_payload", "similar_cases", "ai_degraded_reason", "shadow_ambush_adj",
            "model_routing_json", "v6_original", "v6_batch", "batch_id", "main_pool_eligible",
            "frozen_match", "case_inputs", "case_inputs_sha256", "channels", "api_key"}}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return value


def _warnings(matrix):
    return any(
        isinstance(w, dict) and w.get("symbol") and w.get("name")
        for key in ("overheat_warnings", "nuclear_warnings")
        for w in matrix.get(key, [])
    )


def _format_matrix_response(
    *,
    td: str,
    phase: str,
    phase_label: str,
    is_frozen: bool,
    is_historical_replay: bool,
    active_sector_filter: str | None,
    emo: dict[str, Any],
    themes: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    bellwethers: list[dict[str, Any]],
    strategy: str,
    db: DuckDBClient,
    matrix: dict | None = None,
    ai_status: str | None = None,
    ai_status_label: str | None = None,
    display_state: str | None = None,
) -> dict[str, Any]:
    matrix = matrix or {}
    version = matrix.get("scorer_version") or scorer_version()
    observations = list(matrix.get("observation_items", []))
    if not display_state:
        if is_frozen:
            display_state = "frozen"
        elif matrix.get("candidates", candidates) or matrix.get("bellwethers", bellwethers):
            display_state = "recomputed"
        elif observations or matrix.get("themes", themes):
            display_state = "observation_only"
        elif _warnings(matrix):
            display_state = "warnings_only"
        else:
            display_state = "empty"
    if version == "v6":
        if active_sector_filter:
            sector = active_sector_filter.strip()
            members = {m["symbol"] for m in matrix.get("theme_members", [])
                       if sector in (m.get("theme_code"), m.get("theme_name"))}
            observations = [r for r in observations if r["symbol"] in members or r.get("sector_name") == sector]
            bellwethers = [r for r in bellwethers if r["symbol"] in members or r.get("sector_name") == sector]
        existing = {r["symbol"] for r in observations + bellwethers}
        observations.extend(c for c in candidates if c.get("is_sector_supplement") and c["symbol"] not in existing)
        candidates = [c for c in candidates if not c.get("is_sector_supplement") and not c.get("is_observation")]
    filtered, counts = filter_pool(candidates, version, strategy)
    archived = version == "v5" and scorer_version() == "v6"
    cal_map = (matrix.get("_calibration", {}).get("adjustments", {}) if version == "v6"
               else get_latest_calibration_map(db, opening_day=td))
    engine_mode = matrix.get("engine_mode", QUANT)
    if archived:
        ai_status, ai_status_label = "historical", HISTORICAL
    elif not (filtered or themes or bellwethers):
        ai_status = None
    elif is_historical_replay:
        ai_status = "historical"
    elif not ai_status and is_frozen:
        ai_status = "ready" if engine_mode in AI_MODES else "quant_only"
    elif not ai_status and phase in ("FROZEN_0925", "AFTER_MARKET"):
        ai_status = "recomputed"
    return _public({
        "display_state": display_state,
        "is_observation_only_day": display_state == "observation_only",
        "scorer_version": version, "recoverable_original": bool(is_frozen and matrix.get("recoverable_original", True)),
        "observation_items": [strategy_fields(dict(c, is_observation=True, main_pool_rank=None, verdict_tier="WATCH"), version)
                              for c in {r["symbol"]: r for r in observations}.values()],
        **(
            {
                "ai_status": ai_status,
                "ai_status_label": ai_status_label or format_ai_status_label(ai_status, engine_mode),
            }
            if ai_status
            else {}
        ),
        "trade_date": td,
        "phase": phase,
        "phase_label": phase_label,
        "is_frozen": is_frozen,
        "is_historical_replay": is_historical_replay or archived,
        "active_sector_filter": active_sector_filter or "",
        "engine_mode": engine_mode,
        "emotion": emo,
        "sector_board": themes[:30],
        "nuclear_warnings": matrix.get("nuclear_warnings", []),
        "overheat_warnings": matrix.get("overheat_warnings", []),
        "locked_limit_bellwethers": [strategy_fields(c, version, bell=True) for c in bellwethers],
        "strategy_counts": counts,
        "candidates": [
            {
                k: v
                for k, v in c.items()
                if not k.startswith("_") and k not in ("trace_payload", "similar_cases", "ai_degraded_reason")
            }
            for c in filtered
        ],
        "calibration_summary": cal_map,
    })


def get_auction_matrix_payload(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    strategy: str = "all",
    sector: str | None = None,
    include_preview: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Serve unified 09:25 call-auction matrix with live post-auction gain overlay & fast Redis cache."""
    cfg = settings or get_settings()
    td = _resolve_target_trade_date(db, cfg, trade_date)
    at = _cst_now()
    is_live_today = td == at.date().isoformat() and session_day(at.date())
    phase, phase_label = _current_auction_phase() if is_live_today else ("AFTER_MARKET", "历史回看")
    waiting = date.fromisoformat(td) > opening_limit(at) or (
        td == at.date().isoformat() and not is_live_today
    )
    closed = date.fromisoformat(td).year in CONFIRMED and not session_day(date.fromisoformat(td))
    if closed:
        phase_label = "当日休市"
        waiting = True
    rt = get_redis_runtime(cfg)

    def render(matrix: dict, label: str, status=None, status_label=None, *, state=None):
        candidates, themes, bells = (
            matrix.get("candidates", []),
            matrix.get("themes", []),
            matrix.get("bellwethers", []),
        )
        if candidates or themes or bells:
            candidates, themes, bells = enrich_live_intraday_overlay(
                db,
                cfg,
                td,
                candidates=candidates,
                sectors=themes,
                bellwethers=bells,
                is_live_today=is_live_today,
                phase=phase,
                sector_filter=sector,
                matched_auctions_override=matrix.get("matched_auctions"),
                theme_members_override=matrix.get("theme_members") if is_live_today or matrix.get("scorer_version") == "v6" else None,
                frozen_members=matrix.get("scorer_version") == "v6",
            )
        return _format_matrix_response(
            td=td,
            phase=phase,
            phase_label=label,
            is_frozen=bool(matrix.get("is_frozen")),
            is_historical_replay=not is_live_today,
            active_sector_filter=sector,
            emo=matrix["emotion"] if "emotion" in matrix else opening_context(db, td),
            themes=themes,
            candidates=candidates,
            bellwethers=bells,
            strategy=strategy,
            db=db,
            matrix=matrix,
            ai_status=status,
            ai_status_label=status_label,
            display_state=state,
        )

    def nonempty(value):
        return bool(isinstance(value, dict) and (value.get("candidates") or value.get("themes") or value.get("observation_items") or value.get("bellwethers") or _warnings(value)))

    def realtime(key, ttl, *, remote=True, projection=None):
        # A freshly published file supersedes any cached local recomputation.
        generation = None
        if not remote and scorer_version() == "v6":
            generation = [getattr(db, "snapshot_version", None), local_generation(rt, td, at, projection)]

        def observed(value):
            if (isinstance(value, dict) and value.get("trade_date") == td and value.get("_generation") == generation and
                    value.get("scorer_version") == scorer_version() and value.get("rules_version") == RULES[scorer_version()]):
                try:
                    stamp = datetime.fromisoformat(value["observed_at_utc"])
                    if stamp.tzinfo:
                        return stamp.astimezone(UTC)
                except (KeyError, TypeError, ValueError):
                    pass
            return None

        fresh = None

        def load():
            nonlocal fresh
            fresh = run_matrix_computation(
                db,
                cfg,
                td,
                is_frozen=False,
                run_dual_ai=False,
                samples=1,
                fetch_remote=remote,
                fetch_live_ticks=remote or is_live_today,
            )
            fresh.update(trade_date=td, _generation=generation, observed_at_utc=_cst_now().astimezone(UTC).isoformat())
            return fresh

        def visible(value):
            stamp = observed(value)
            if generation is not None and generation[1] is None:
                return value is fresh
            return nonempty(value) and stamp is not None and (value is fresh or stamp <= at.astimezone(UTC))

        def store(value):
            rt.set_json_if(key, value, ttl, lambda old: not observed(old) or observed(old) <= observed(value))

        return rt.single_flight(key, load, ttl_seconds=ttl, cache_predicate=visible, cache_writer=store)

    if is_live_today and phase in ("FROZEN_0925", "AFTER_MARKET"):
        hot = valid_hot(db, td, at, load_hot_auction_matrix(cfg, td))
        if hot and visible_at(hot, at):
            if hot.get("scorer_version") != "v6":
                try:
                    guard_orphan(db, td, at)
                except BatchChanged:
                    return render({"scorer_version": "v6", "emotion": {}}, "原始竞价记录不完整，暂不可用", state="corrupted_archive")
            # valid_hot has already checked the committed revision at this request's clock.
            if hot["ai_status"] == "pending" and at.time() >= time(9, 30):
                hot = {**hot, "ai_status": "degraded"}
            return render(hot, "09:25 已定格", hot["ai_status"])

    if waiting:
        if is_live_today and include_preview and phase == "PREVIEW_0920_0925" and cfg.has_meoz_api_key():
            preview = realtime(short_key("preview", td), 15.0)
            if nonempty(preview):
                return render({**preview, "nuclear_warnings": [], "overheat_warnings": []}, phase_label, state="pre_open")
        return render({}, phase_label, state="market_closed" if closed else "pre_open")

    try:
        data = read_archive(db, cfg, td, at, is_live_today=is_live_today)
        if not data["is_frozen"] and data.get("scorer_version") == "v6":
            # An invisible legacy revision must not turn into a fresh local or remote computation.
            if originals := any_frozen_rows(db, td):
                if is_v6(originals):
                    raise BatchChanged("Original changed during archive read")
                # A past, post-open recalculation is not an opening original even if flagged frozen.
                until = at.astimezone(UTC).replace(tzinfo=None)
                if any(not r["updated_at"] or r["updated_at"] > until
                       or frozen_row_at_call(td, r["created_at"], r["updated_at"], at) for r in originals):
                    return render({"scorer_version": "v5"}, HISTORICAL + " · 资料不足", state="empty")
        if data["is_frozen"] and is_live_today:
            if data.get("scorer_version") != "v6":
                data = committed_revision(db, td, at, data) or data
            elif data.get("ai_status") == "pending" and at.time() >= time(9, 30):
                data["ai_status"] = "degraded"
    except BatchChanged:
        return render({"scorer_version": "v6", "emotion": {}}, "原始竞价记录不完整，暂不可用", state="corrupted_archive")
    if data["is_frozen"]:
        phase_label = ("历史回看 · " if not is_live_today else "") + "09:25 已定格"
    elif data["matched_auctions"]:
        phase_label = "当日资料复算 · 无开盘前定格" if is_live_today else "历史资料复算 · 无开盘前定格"
    else:
        phase_label = "缺少当日竞价量价记录"

    if data.get("scorer_version") == "v5" and scorer_version() == "v6":
        if not data["is_frozen"]:
            # Without verified prices even the sector supplement could reintroduce excluded quotes.
            return render({"scorer_version": "v5"}, HISTORICAL + " · 资料不足", state="empty")
        return render(data, phase_label)

    if not (data["candidates"] or data["bellwethers"]) and data["matched_auctions"]:
        computed = realtime(short_key("localmtx", td), 60.0 if is_live_today else 600.0, remote=False, projection=data.get("_projection"))
        if isinstance(computed, dict):
            data = {**data, **computed, "themes": computed.get("themes", []) if computed.get("scorer_version") == "v6" else computed.get("themes") or data["themes"]}

    if (
        not nonempty(data)
        and not data["bellwethers"]
        and is_live_today
        and phase == "FROZEN_0925"
        and cfg.has_meoz_api_key()
    ):
        live = realtime(short_key("live_fallback", td), 20.0)
        if nonempty(live):
            if at.time() >= FREEZE_CUTOFF:
                return render({**live, "is_frozen": False}, "当日实时复算 · 无开盘前定格", "recomputed")
            return render(
                {**live, "is_frozen": False}, "09:25 实时量化 · 等待定格", "pending", "量化秒出 · 等待定格"
            )
    return render(data, phase_label, data.get("ai_status"))


def get_auction_trace_detail(
    db: DuckDBClient, symbol: str, *, trade_date: str | None = None
) -> dict[str, Any] | None:
    sym = normalize_symbol(symbol)
    at = _cst_now()
    bound = opening_limit(at)
    if trade_date:
        if request_day(trade_date, at) > bound:
            return None
        row = db.fetchone_dict(
            "SELECT * FROM auction_ai_score_traces WHERE UPPER(symbol) = ? AND trade_date = ? AND created_at<=? ORDER BY created_at DESC LIMIT 1",
            [sym, trade_date, at.astimezone(UTC).replace(tzinfo=None)],
        )
    else:
        row = db.fetchone_dict(
            "SELECT * FROM auction_ai_score_traces WHERE UPPER(symbol) = ? AND trade_date<=? AND created_at<=? ORDER BY trade_date DESC, created_at DESC LIMIT 1",
            [sym, bound, at.astimezone(UTC).replace(tzinfo=None)],
        )
    if not row:
        return None
    for jf in (
        "briefs_json",
        "market_ctx_json",
        "fewshot_ids_json",
        "pro_samples_json",
        "k3_samples_json",
        "model_routing_json",
    ):
        try:
            row[jf] = json.loads(str(row.get(jf) or "{}"))
        except Exception:
            pass
    routing = row.get("model_routing_json")
    if isinstance(routing, dict):
        if routing.get("quote_only"):
            return None
        for key in (
            "case_inputs",
            "case_inputs_sha256",
            "frozen_match",
            "case_inputs_invalid",
            "theme_members",
            "decision_at_utc",
            "channels",
            "ai_degraded_reason",
        ):
            routing.pop(key, None)
    row["trade_date"] = str(row["trade_date"])[:10]
    row.pop("model_routing_json", None)
    result = _public(row)
    result["model_routing_json"] = {k:v for k,v in (routing if isinstance(routing,dict) else {}).items()
                                    if k in ("mode","quant_rank","samples","failover","quant_channel")}
    return result
