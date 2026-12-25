"""Strategy arena, dual-track performance & historical outcome query service."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.cross_market.service import arena_clusters
from app.domains.market import sessions
from app.domains.market.emotion_service import get_market_regime
from app.domains.strategy import opportunities, tracking
from app.domains.strategy.intraday_timeline_query import arena_timeline
from app.domains.strategy.live_intraday_service import (
    is_ashare_intraday_session,
    observation_cutoff,
    overlay_live_intraday_data,
)
from app.domains.strategy.performance import (
    get_strategy_history_payload as get_strategy_history_payload,
)
from app.domains.strategy.performance import (
    get_strategy_performance_payload as get_strategy_performance_payload,
)
from app.domains.strategy.repository import list_strategy_versions
from app.domains.strategy.score_inputs import with_history
from app.domains.strategy.verification_service import _ensure_arena_ready
from app.engines.strategy_arena import (
    BUILTIN_UPGRADES,
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    LIVE_STRATEGY_CATALOG,
    LIVE_STRATEGY_IDS,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    STRATEGY_CATEGORIES,
    MarketHistoryBundle,
    evaluate_strategy_on_date,
    get_strategy_category,
    get_strategy_guide,
    get_strategy_track,
    is_retired_strategy,
)
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import clock
from app.infra.snapshot_cache import snapshot_cache
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_ARENA_SCAN_CACHE_TTL = 60.0


def _scan_all_strategies_cached(
    db: DuckDBClient,
    eff_bundle: Any,
    *,
    latest_td: str,
    active_versions: dict[str, dict[str, Any]],
    live_status: dict[str, Any],
    force_refresh: bool,
) -> dict[str, list[dict[str, Any]]]:
    """Evaluate all live strategies for `latest_td` with a short-TTL cache."""
    if not latest_td:
        return {spec["strategy_id"]: [] for spec in LIVE_STRATEGY_CATALOG}

    active_versions = {sid: v for sid, v in active_versions.items() if sid in LIVE_STRATEGY_IDS}
    versions_sig = tuple(
        (
            spec["strategy_id"],
            str((active_versions.get(spec["strategy_id"]) or {}).get("version_id") or ""),
            json.dumps(
                (active_versions.get(spec["strategy_id"]) or {}).get("params")
                or spec["default_params"],
                sort_keys=True,
                ensure_ascii=False,
            ),
        )
        for spec in LIVE_STRATEGY_CATALOG
    )
    cache_key = (
        latest_td, eff_bundle.intraday_day,
        str(live_status.get("updated_at") or ""),
        live_status.get("bars_fingerprint"), live_status.get("volume_pace_fraction"),
        len(eff_bundle.dates),
        len(eff_bundle.bars_by_date.get(latest_td, [])),
        json.dumps(eff_bundle.pulse_by_date.get(latest_td), sort_keys=True, default=str),
        json.dumps(eff_bundle.emotion_by_date.get(latest_td), sort_keys=True, default=str),
        versions_sig,
    )
    return snapshot_cache(
        db, "arena_scan", cache_key,
        lambda: _scan_strategies(with_history(db, eff_bundle, latest_td, active_versions), active_versions, latest_td),
        trade_date=latest_td, intraday_ttl_s=_ARENA_SCAN_CACHE_TTL, swr=True, force_refresh=force_refresh,
        max_entries=4,
    )


def _scan_strategies(
    eff_bundle: MarketHistoryBundle, active_versions: dict[str, dict[str, Any]], latest_td: str,
    *, strategy_ids: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    live_ids = (spec["strategy_id"] for spec in LIVE_STRATEGY_CATALOG)
    versions = {sid: active_versions.get(sid, {}) for sid in live_ids
                if strategy_ids is None or sid in strategy_ids}
    return ranked_scan(eff_bundle, latest_td, versions, dict(eff_bundle.score_history),
                       evaluate=evaluate_strategy_on_date, display=True)


def get_strategy_arena_payload(
    db: DuckDBClient,
    strategy_id: str = "r08_weak_to_strong",
    trade_date: str | None = None,
    override_params: dict[str, Any] | None = None,
    *,
    sector_code: str | None = None,
    sector_level: str = "CONCEPT",
    refresh: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return today's multi-strategy selector metadata, live quadrant picks, resonance & playbooks."""
    cfg = settings or get_settings()
    now = sessions.now_cn()
    hot = not override_params and trade_date in (None, now.date().isoformat()) and is_ashare_intraday_session(now)

    # The outer key and its cache fill must refer to exactly the same observation.
    prepared = None
    if hot and cfg.has_meoz_api_key():
        prepared = overlay_live_intraday_data(
            _ensure_arena_ready(db), settings=cfg, force_refresh=refresh, now_cn=now, realtime=True,
        )
    cutoff = observation_cutoff(now, prepared is not None)
    observation = prepared[1] if prepared else {}

    before_close = (not trade_date or trade_date == now.date().isoformat()) and now.hour < 15

    def compute() -> dict[str, Any]:
        return _build_arena(
            db, strategy_id, trade_date, override_params, sector_code=sector_code,
            sector_level=sector_level, refresh=refresh, settings=cfg, defer_timeline=hot, prepared=prepared, request_time=cutoff,
        )

    if override_params:
        return compute()
    versions = () if trade_date else tuple(db.fetchall_tuples(
        """SELECT strategy_id, version_id, params_json FROM strategy_versions
           WHERE status='ACTIVE' ORDER BY strategy_id, version_id"""
    ))
    key = (strategy_id, trade_date, sector_code, sector_level, cfg.has_meoz_api_key(), hot, before_close,
           observation.get("bars_fingerprint"), observation.get("volume_pace_fraction"),
           observation.get("updated_at"), tuple((sid, vid, str(params)) for sid, vid, params in versions))
    result = snapshot_cache(
        db, "arena", key, compute, trade_date=trade_date, swr=True, force_refresh=refresh,
        intraday_ttl_s=_ARENA_SCAN_CACHE_TTL,
    )
    # The expensive scan keeps its 60s TTL. Annotate only the per-request copy with live prices.
    if hot and "items" in result:
        sid = result["selected_strategy"]["strategy_id"]
        result.update(arena_timeline(db, result["items"], result["trade_date"], sid, sector_code,
                                     sector_level, cfg, cutoff, live_only=not trade_date))
    if day := result.get("trade_date"):
        result["strategy_clusters"] = arena_clusters(db, day, cutoff_cn=now, live_only=not trade_date)
    return result


def _build_arena(
    db: DuckDBClient,
    strategy_id: str = "r08_weak_to_strong",
    trade_date: str | None = None,
    override_params: dict[str, Any] | None = None,
    *,
    sector_code: str | None = None,
    sector_level: str = "CONCEPT",
    refresh: bool = False,
    settings: Settings | None = None,
    defer_timeline: bool = False,
    request_time: datetime | None = None,
    prepared: tuple[MarketHistoryBundle, dict[str, Any], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    if trade_date:
        from datetime import date
        try:
            if date.fromisoformat(trade_date).isoformat() != trade_date:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="请选择有效交易日") from exc
    bundle = prepared[0] if prepared else _ensure_arena_ready(db, trade_date)
    if trade_date and trade_date not in bundle.date_to_idx:
        raise HTTPException(status_code=404, detail="指定交易日暂无选股快照，请选择已有行情的日期")
    is_resonance = strategy_id == "resonance"
    all_scenes = strategy_id == "opportunities"
    if not is_resonance and not all_scenes and strategy_id not in STRATEGY_BY_ID:
        strategy_id = "r08_weak_to_strong"

    now = request_time or sessions.now_cn()
    eff_bundle, live_status, broken_alerts = prepared or overlay_live_intraday_data(
        bundle,
        settings=settings,
        force_refresh=refresh,
        target_trade_date=trade_date, now_cn=now, realtime=True,
    )

    latest_td = (
        trade_date
        if (trade_date and trade_date in eff_bundle.date_to_idx)
        else (eff_bundle.dates[-1] if eff_bundle.dates else "")
    )
    history = tracking.observations(db, latest_td)
    archive = history[-1] if trade_date and history and history[-1]["day"] == latest_td else None
    intraday = bool(latest_td and eff_bundle.intraday_day == latest_td)
    if intraday:
        archive = None
    if trade_date and not intraday:
        active_versions = archive["versions"] if archive else {}
        live_status.update(is_trading_session=False, updated_at=latest_td)
    else:
        active_versions = {v["strategy_id"]: v for v in list_strategy_versions(db, status_filter="ACTIVE")
                           if v["strategy_id"] in LIVE_STRATEGY_IDS}
    if is_retired_strategy(strategy_id):
        if not archive or strategy_id not in active_versions:
            strategy_id = "r08_weak_to_strong"
        override_params = None
    mode = (override_params or {}).get("entry_mode") or (active_versions.get(strategy_id, {}).get("params") or {}).get("entry_mode")
    phase = "auction" if clock(strategy_id, mode) == "AUCTION_OPEN" else "intraday" if intraday else "close"
    if phase != "close":
        idx = eff_bundle.date_to_idx.get(latest_td, 0)
        stage_key, temp = tracking.effective_stage(eff_bundle, eff_bundle.dates[idx - 1]) if idx else ("unknown", None)
    elif archive:
        stage_key, temp = archive["stage"], archive["temp"]
        rate = archive.get("market_break_rate")
        live_status.update(market_break_rate=rate, break_tide_warning=rate is not None and rate >= 35)
    else:
        stage_key, temp = tracking.effective_stage(eff_bundle, latest_td)
    known = stage_key in EMOTION_LABEL_MAP and temp is not None
    if not known:
        stage_key = "unknown"
    stage_label = EMOTION_LABEL_MAP.get(stage_key, "阶段待核")
    pos_cap = EMOTION_CAP_MAP.get(stage_key, 0)

    picks_by_sid = archive["picks"] if archive else _scan_all_strategies_cached(
        db, eff_bundle, latest_td=latest_td, active_versions=active_versions,
        live_status=live_status, force_refresh=refresh,
    )

    strategies_summary: list[dict[str, Any]] = []
    catalog = STRATEGY_CATALOG if archive else LIVE_STRATEGY_CATALOG
    for spec in catalog:
        sid = spec["strategy_id"]
        if spec["is_retired"] and sid not in active_versions:
            continue
        track = get_strategy_track(sid)
        ver = active_versions.get(sid)
        spec = tracking.published_spec(spec, ver if archive else None)
        builtin_tag = BUILTIN_UPGRADES.get(sid, {}).get("version_tag", "v1.0")
        summary = (ver or {}).get("summary") or {}
        stage_mat = summary.get("stage_matrix") or []
        params = (ver or {}).get("params") or spec["default_params"]
        decision = tracking.decision_stage(eff_bundle, latest_td, sid, stage_key, params)
        stage_row = next((s for s in stage_mat if s.get("stage_key") == decision), None)
        cat_meta = get_strategy_category(spec)
        reason = tracking.protection(sid, decision, params, live_status.get("market_break_rate"))
        if archive and ver:
            reason = ver.get("protection", reason or ("发布时策略暂停" if ver.get("stage_blocked") else ""))
        is_blocked_stage = bool(reason)
        scorecard = tracking.report(
            history, sid, (ver or {}).get("version_id", ""),
            as_of=min(latest_td, sessions.closed_through(sessions.now_cn()).isoformat()) or None,
        )
        if archive and ver:
            scorecard["guard"] = ver["guard"]
        status = scorecard["guard"]["level"]
        if decision not in EMOTION_LABEL_MAP:
            suitability = "阶段待核"
            suit_tone = "optic"
        elif is_blocked_stage:
            suitability = "首板保护" if "炸板率" in reason else "本阶段暂停"
            suit_tone = "down"
        elif status in ("pause", "reduce"):
            suitability = "暂停核心" if status == "pause" else "跟踪降权"
            suit_tone = "down" if status == "pause" else "gold"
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
        elif not summary.get("verified_picks"):
            suitability = "历史待验"
            suit_tone = "optic"
        elif decision in spec["best_stages"]:
            suitability = "今日主推"
            suit_tone = "up"
        else:
            suitability = "轻仓观察"
            suit_tone = "optic"

        if spec.get("is_observation_demoted"):
            suitability, suit_tone = "仅供观察", "optic"
        strategies_summary.append(
            {
                "strategy_id": sid,
                "strategy_track": track,
                "eval_horizon": "T10_T20" if track == "TREND_ROTATION" else "T1_T3",
                "name": spec["name"],
                "short_name": spec["short_name"],
                "tagline": spec["tagline"],
                "category": cat_meta["category"],
                "category_label": cat_meta["category_label"],
                "category_order": cat_meta["category_order"],
                "today_hit_count": len(picks_by_sid.get(sid, [])),
                "stage_blocked": is_blocked_stage,
                "protection": reason,
                "tracking": scorecard,
                "version_id": (ver or {}).get("version_id", f"{sid}@{builtin_tag}"),
                "version_tag": (ver or {}).get("version_tag", "内置规则"),
                "suitability": suitability,
                "suit_tone": suit_tone,
                "win_rate": safe_float(summary.get("win_rate"), 0.0),
                "meat_rate": safe_float(summary.get("meat_rate"), 0.0),
                "avg_close_pct": safe_float(summary.get("avg_close_pct"), 0.0),
                "avg_t10_pct": safe_float(summary.get("avg_t10_pct"), 0.0),
                "avg_t20_pct": safe_float(summary.get("avg_t20_pct"), 0.0),
                "big_noodle_rate": safe_float(summary.get("big_noodle_rate"), 0.0),
                "portfolio_return_pct": safe_float(summary.get("portfolio_return_pct"), 0.0),
                "is_retired": spec["is_retired"],
                "is_observation_demoted": spec["is_observation_demoted"],
                "observation_warning": str(spec.get("observation_warning") or ""),
                "verified_picks": int(summary.get("verified_picks") or 0),
                "stage_win_rate": safe_float((stage_row or {}).get("win_rate"), safe_float(summary.get("win_rate"), 0.0)),
                "stage_avg_pct": safe_float((stage_row or {}).get("avg_close_pct"), safe_float(summary.get("avg_close_pct"), 0.0)),
            }
        )

    has_history = any(s["verified_picks"] > 0 for s in strategies_summary)
    ranked_for_today = sorted(
        (s for s in strategies_summary if not s["is_observation_demoted"]),
        key=lambda x: (
            1 if x["suitability"] == "今日主推" else (0 if x["suitability"] == "适度参与" else -1),
            x["stage_avg_pct"],
            x["win_rate"],
        ),
        reverse=True,
    )
    if not latest_td:
        today_banner = "暂无可用行情，等待同步后再查看选股场景。"
    elif not known:
        today_banner = "同日记录不足，暂不判断情绪与策略适用性。"
    elif not has_history:
        today_banner = f"当前市场阶段为{stage_label}，尚无历史验真记录，本页仅展示当日筛选结果。"
    elif stage_key == "ebb":
        today_banner = f"{stage_label} {temp}°，短线情绪参考上限 {pos_cap}%，仅做复盘观察。"
    elif stage_key == "ice":
        today_banner = f"{stage_label} {temp}°，短线情绪参考上限 {pos_cap}%，留意「{ranked_for_today[0]['name']}」的历史表现。"
    else:
        top_names = " / ".join(x["name"] for x in ranked_for_today[:2] if not x["stage_blocked"])
        today_banner = f"{stage_label} {temp}°，短线情绪参考上限 {pos_cap}%，本期关注 {top_names or ranked_for_today[0]['name']}。"

    resonance_items, eligible_cnt, excluded_cnt = opportunities.resonance(
        picks_by_sid, strategies_summary, stage_key,
    )
    resonance_summary = {
        "count": len(resonance_items),
        "eligible_strategy_count": eligible_cnt,
        "excluded_strategy_count": excluded_cnt,
    }

    reason = ""
    if all_scenes:
        eff_params: dict[str, Any] = {}
        stage_blocked = False
        blocked_stage_labels: list[str] = []
        picks = opportunities.opportunities(picks_by_sid, strategies_summary, stage_key)
        selected_strategy_payload = opportunities.guide()
    elif is_resonance:
        eff_params = {
            "min_hit_strategies": 2,
            "eligible_strategies": eligible_cnt,
            "excluded_strategies": excluded_cnt,
        }
        stage_blocked = eligible_cnt == 0
        blocked_stage_labels = []
        picks = resonance_items
        selected_strategy_payload = {
            "strategy_id": "resonance",
            "name": "多策略共振精选",
            "short_name": "多策略共振",
            "tagline": "汇聚全市场主战策略双重以上信号共振，自动过滤观察位与空仓保护策略",
            "best_stages": ["start", "ferment", "diverge", "climax"],
            "quadrant": {
                "x_label": "研究排序分",
                "y_label": "当日涨幅（%）",
                "sweet_x": [76.0, 99.0],
                "sweet_y": [-2.0, 9.5],
                "sweet_label": "高共振强势未过热甜区",
            },
            "guide": get_strategy_guide("resonance", eff_params),
        }
    else:
        sel_ver = active_versions.get(strategy_id)
        sel_track = get_strategy_track(strategy_id)
        eff_params = dict((sel_ver or {}).get("params") or STRATEGY_BY_ID[strategy_id]["default_params"])
        raw_blocked = [str(x) for x in (eff_params.get("blocked_stages") or []) if str(x) in EMOTION_LABEL_MAP]
        selection = next(s for s in strategies_summary if s["strategy_id"] == strategy_id)
        reason = selection["protection"]
        blocked_stage_labels = [EMOTION_LABEL_MAP.get(x, x) for x in raw_blocked]
        if override_params:
            eff_params.update({k: v for k, v in override_params.items() if v is not None})
            decision = tracking.decision_stage(eff_bundle, latest_td, strategy_id, stage_key, eff_params)
            reason = reason or tracking.protection(strategy_id, decision, eff_params, live_status.get("market_break_rate"))
            overrides = {**active_versions, strategy_id: {**(sel_ver or {}), "params": eff_params}}
            picks = _scan_strategies(with_history(db, eff_bundle, latest_td, overrides), overrides,
                                     latest_td)[strategy_id] if latest_td else []
        else:
            picks = picks_by_sid.get(strategy_id, [])
        base_spec = dict(tracking.published_spec(STRATEGY_BY_ID[strategy_id], sel_ver if archive else None))
        base_spec["strategy_track"] = sel_track
        base_spec["eval_horizon"] = "T10_T20" if sel_track == "TREND_ROTATION" else "T1_T3"
        base_spec["guide"] = get_strategy_guide(strategy_id, eff_params, version_tag=(sel_ver or {}).get("version_tag"))
        selected_strategy_payload = base_spec

        stage_blocked = bool(reason)
        control = selection["tracking"]["guard"]
        for pick in picks:
            pick["selection_guard"] = control
            pick["core_paused"] = (
                control["level"] == "pause" or selection["is_observation_demoted"]
                or bool((pick.get("factors") or {}).get("tail_hard_block"))
            )

    # Wire arena picks through UnifiedSelectionEngine (Layer-1 dual-track gate + Layer-2 inst/NB/resonance)
    if archive and not override_params:
        # Do not supplement legacy releases from the present-day risk engine.
        for row in picks:
            if not row.get("unified_grade"):
                row["risk_unverified"] = True
    elif picks and latest_td:
        picks = opportunities.verdicts_for(db, picks, latest_td, settings, dated=bool(trade_date), phase=phase)

    sector_scope_meta = None
    if sector_code and sector_code.strip():
        picks, sector_scope_meta = opportunities.scoped(
            db, picks, sector_code.strip(), sector_level, latest_td, stage_key, temp, phase=phase,
            live_bars=eff_bundle.bars_by_date.get(latest_td) if intraday else None,
        )

    selected_history = has_history if is_resonance or all_scenes else bool(
        (active_versions.get(strategy_id, {}).get("summary") or {}).get("verified_picks")
    )
    notice = "" if selected_history else "暂无历史验真，仅展示当日筛选"
    if not latest_td:
        notice = "暂无行情快照，等待数据同步"
    if notice:
        selected_strategy_payload["tagline"] = f"{notice} · {selected_strategy_payload['tagline']}"

    pending_proposals = 0 if trade_date else int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status='PROPOSED' "
            f"AND strategy_id IN ({','.join('?' for _ in LIVE_STRATEGY_IDS)})", sorted(LIVE_STRATEGY_IDS),
        ) or 0
    )

    return {
        "trade_date": latest_td,
        "history_notice": notice,
        "basis": "archived" if archive else "recomputed" if trade_date else "current",
        "published_at": archive["published_at"] if archive else None,
        "stage_verified": known,
        "market_regime": get_market_regime(db, latest_td, phase=phase),
        "history_days": len(eff_bundle.dates),
        "total_scanned": len(eff_bundle.bars_by_date.get(latest_td, [])) if latest_td else 0,
        "sector_scope": sector_scope_meta,
        "emotion": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "temp": temp if known else None,
            "position_cap_pct": pos_cap,
            "today_banner": today_banner,
            "stage_blocked": stage_blocked,
            "protection": reason,
            "blocked_stage_labels": blocked_stage_labels,
        },
        "live_status": live_status,
        "broken_alerts": broken_alerts,
        "pending_proposals": pending_proposals,
        "selected_strategy": selected_strategy_payload,
        "active_params": eff_params,
        "categories": STRATEGY_CATEGORIES,
        "resonance_summary": resonance_summary,
        "strategies": strategies_summary,
        **({"items": picks} if defer_timeline else
           arena_timeline(db, picks, latest_td, strategy_id, sector_code, sector_level, settings, now,
                          live_only=not trade_date)),
    }
