"""Strategy arena, dual-track performance & historical outcome query service."""

from __future__ import annotations

import copy
import json
import threading
import time
from typing import Any

from app.config import Settings
from app.domains.strategy.bundle_loader import load_performance_bundle
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data
from app.domains.strategy.repository import (
    list_strategy_versions,
)
from app.domains.strategy.verification_service import _ensure_arena_bootstrapped, _ensure_arena_ready
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    STRATEGY_CATEGORIES,
    derive_emotion_stage_from_pulse,
    evaluate_strategy_on_date,
    get_exit_profile,
    get_strategy_category,
    get_strategy_guide,
    get_strategy_track,
    simulate_dual_track_metrics,
)
from app.engines.unified_selection import evaluate_unified_batch
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

_ARENA_SCAN_CACHE_TTL = 20.0
_ARENA_SCAN_LOCK = threading.Lock()
_ARENA_SCAN_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, list[dict[str, Any]]]]] = {}


def _scan_all_strategies_cached(
    eff_bundle: Any,
    *,
    latest_td: str,
    active_versions: dict[str, dict[str, Any]],
    live_status: dict[str, Any],
    force_refresh: bool,
) -> dict[str, list[dict[str, Any]]]:
    """Evaluate all registered strategies for `latest_td` with a short-TTL cache."""
    if not latest_td:
        return {spec["strategy_id"]: [] for spec in STRATEGY_CATALOG}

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
        for spec in STRATEGY_CATALOG
    )
    cache_key = (
        latest_td,
        str(live_status.get("updated_at") or ""),
        len(eff_bundle.dates),
        len(eff_bundle.bars_by_date.get(latest_td, [])),
        versions_sig,
    )
    now = time.monotonic()
    if not force_refresh:
        with _ARENA_SCAN_LOCK:
            hit = _ARENA_SCAN_CACHE.get(cache_key)
            if hit is not None and (now - hit[0]) < _ARENA_SCAN_CACHE_TTL:
                return copy.deepcopy(hit[1])

    picks_by_sid: dict[str, list[dict[str, Any]]] = {}
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        ver = active_versions.get(sid)
        eff_params = dict((ver or {}).get("params") or spec["default_params"])
        scan_params = dict(eff_params)
        scan_params["blocked_stages"] = []
        scan_params["max_market_break_rate"] = 100.0
        picks_by_sid[sid] = evaluate_strategy_on_date(
            eff_bundle,
            sid,
            scan_params,
            latest_td,
            limit=48,
        )

    with _ARENA_SCAN_LOCK:
        if len(_ARENA_SCAN_CACHE) >= 16:
            _ARENA_SCAN_CACHE.clear()
        _ARENA_SCAN_CACHE[cache_key] = (now, copy.deepcopy(picks_by_sid))
    return picks_by_sid


def _build_resonance_picks(
    picks_by_sid: dict[str, list[dict[str, Any]]],
    *,
    active_versions: dict[str, dict[str, Any]],
    stage_key: str,
) -> tuple[list[dict[str, Any]], int, int]:
    """Aggregate stocks hit by >= 2 eligible main-battle strategies (excluding observation & blocked)."""
    eligible_sids: list[str] = []
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        if spec.get("is_observation_demoted"):
            continue
        ver = active_versions.get(sid)
        eff_params = (ver or {}).get("params") or spec["default_params"]
        blocked = set(eff_params.get("blocked_stages") or [])
        if stage_key in blocked:
            continue
        eligible_sids.append(sid)

    grouped: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for sid in eligible_sids:
        spec = STRATEGY_BY_ID[sid]
        for pick in picks_by_sid.get(sid, []):
            sym = str(pick.get("symbol") or "").upper()
            if not sym:
                continue
            grouped.setdefault(sym, []).append((spec, pick))

    items: list[dict[str, Any]] = []
    for _sym, matches in grouped.items():
        if len(matches) < 2:
            continue
        matches_sorted = sorted(
            matches,
            key=lambda pair: (-safe_float(pair[1].get("score"), 0.0), pair[0]["strategy_id"]),
        )
        top_spec, top_pick = matches_sorted[0]
        matched_badges = [
            {
                "strategy_id": sp["strategy_id"],
                "short_name": sp["short_name"],
                "name": sp["name"],
                "score": round(safe_float(pk.get("score"), 0.0), 1),
                "grade": str(pk.get("grade") or "A"),
                "signal_tag": str(pk.get("signal_tag") or sp["short_name"]),
            }
            for sp, pk in matches_sorted
        ]
        hit_cnt = len(matched_badges)
        avg_score = round(sum(m["score"] for m in matched_badges) / hit_cnt, 1)
        composite_score = round(min(99.0, avg_score + min(12.0, (hit_cnt - 1) * 4.0)), 1)
        grade = "S" if composite_score >= 82.0 else ("A" if composite_score >= 68.0 else "B")
        pct_chg = safe_float(top_pick.get("pct_chg"), 0.0)
        amount_yi = safe_float(top_pick.get("amount_yi"), 0.0)
        matched_names = " + ".join(m["short_name"] for m in matched_badges[:4])
        if hit_cnt > 4:
            matched_names += f" 等{hit_cnt}招"

        merged_pick = copy.deepcopy(top_pick)
        merged_pick["score"] = composite_score
        merged_pick["grade"] = grade
        merged_pick["signal_tag"] = f"{hit_cnt}策略共振"
        merged_pick["hit_strategy_count"] = hit_cnt
        merged_pick["matched_strategies"] = matched_badges
        merged_pick["reason_brief"] = f"命中：{matched_names} · {top_pick.get('reason_brief') or top_spec['short_name']}"
        merged_pick["quadrant"] = {
            "x": composite_score,
            "y": round(pct_chg, 2),
            "size": round(max(6.0, min(28.0, amount_yi * 1.4)), 1),
            "sweet": bool(composite_score >= 76.0 and -2.0 <= pct_chg <= 9.5),
        }
        factors = dict(merged_pick.get("factors") or {})
        factors["hit_strategy_count"] = hit_cnt
        factors["avg_score"] = avg_score
        factors["matched_strategies"] = matched_badges
        merged_pick["factors"] = factors
        items.append(merged_pick)

    items.sort(
        key=lambda x: (
            -int(x.get("hit_strategy_count") or 0),
            -safe_float(x.get("score"), 0.0),
            -safe_float(x.get("amount_yi"), 0.0),
        )
    )
    limited = items[:48]
    for idx, it in enumerate(limited, start=1):
        it["rank_idx"] = idx
    return limited, len(eligible_sids), len(STRATEGY_CATALOG) - len(eligible_sids)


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
    bundle = _ensure_arena_ready(db)
    is_resonance = strategy_id == "resonance"
    if not is_resonance and strategy_id not in STRATEGY_BY_ID:
        strategy_id = "r08_weak_to_strong"

    eff_bundle, live_status, broken_alerts = overlay_live_intraday_data(
        bundle,
        settings=settings,
        force_refresh=refresh,
        target_trade_date=trade_date,
    )

    active_versions = {v["strategy_id"]: v for v in list_strategy_versions(db, status_filter="ACTIVE")}
    latest_td = (
        trade_date
        if (trade_date and trade_date in eff_bundle.date_to_idx)
        else (eff_bundle.dates[-1] if eff_bundle.dates else "")
    )
    d_idx = eff_bundle.date_to_idx.get(latest_td, 0) if latest_td else 0
    pulse = eff_bundle.pulse_by_date.get(latest_td) if latest_td else None
    prev_pulse = eff_bundle.pulse_by_date.get(eff_bundle.dates[d_idx - 1]) if (latest_td and d_idx > 0) else None
    stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)
    stage_label = EMOTION_LABEL_MAP.get(stage_key, "启动")
    pos_cap = EMOTION_CAP_MAP.get(stage_key, 50)

    picks_by_sid = _scan_all_strategies_cached(
        eff_bundle,
        latest_td=latest_td,
        active_versions=active_versions,
        live_status=live_status,
        force_refresh=refresh,
    )

    strategies_summary: list[dict[str, Any]] = []
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        track = get_strategy_track(sid)
        ver = active_versions.get(sid)
        summary = (ver or {}).get("summary") or {}
        stage_mat = summary.get("stage_matrix") or []
        stage_row = next((s for s in stage_mat if s.get("stage_key") == stage_key), None)
        blocked = set(((ver or {}).get("params") or spec["default_params"]).get("blocked_stages") or [])
        cat_meta = get_strategy_category(spec)

        # Trend-rotation track exempts short-term `ebb` blanket veto (high-to-low switches survive)
        is_blocked_stage = (stage_key in (blocked - {"ebb", "ice"})) if track == "TREND_ROTATION" else (stage_key == "ebb" or stage_key in blocked)
        if is_blocked_stage:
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
                "strategy_track": track,
                "eval_horizon": "T10_T20" if track == "TREND_ROTATION" else "T1_T3",
                "name": spec["name"],
                "short_name": spec["short_name"],
                "tagline": spec["tagline"],
                "category": cat_meta["category"],
                "category_label": cat_meta["category_label"],
                "category_order": cat_meta["category_order"],
                "today_hit_count": len(picks_by_sid.get(sid, [])),
                "stage_blocked": bool(is_blocked_stage),
                "version_id": (ver or {}).get("version_id", f"{sid}@v1.0"),
                "version_tag": (ver or {}).get("version_tag", "v1.0"),
                "suitability": suitability,
                "suit_tone": suit_tone,
                "win_rate": safe_float(summary.get("win_rate"), 0.0),
                "meat_rate": safe_float(summary.get("meat_rate"), 0.0),
                "avg_close_pct": safe_float(summary.get("avg_close_pct"), 0.0),
                "avg_t10_pct": safe_float(summary.get("avg_t10_pct"), 0.0),
                "avg_t20_pct": safe_float(summary.get("avg_t20_pct"), 0.0),
                "big_noodle_rate": safe_float(summary.get("big_noodle_rate"), 0.0),
                "portfolio_return_pct": safe_float(summary.get("portfolio_return_pct"), 0.0),
                "is_observation_demoted": bool(spec.get("is_observation_demoted", False)),
                "observation_warning": str(spec.get("observation_warning") or ""),
                "verified_picks": int(summary.get("verified_picks") or 0),
                "stage_win_rate": safe_float((stage_row or {}).get("win_rate"), safe_float(summary.get("win_rate"), 0.0)),
                "stage_avg_pct": safe_float((stage_row or {}).get("avg_close_pct"), safe_float(summary.get("avg_close_pct"), 0.0)),
            }
        )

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

    resonance_items, eligible_cnt, excluded_cnt = _build_resonance_picks(
        picks_by_sid,
        active_versions=active_versions,
        stage_key=stage_key,
    )
    resonance_summary = {
        "count": len(resonance_items),
        "eligible_strategy_count": eligible_cnt,
        "excluded_strategy_count": excluded_cnt,
    }

    if is_resonance:
        eff_params: dict[str, Any] = {
            "min_hit_strategies": 2,
            "eligible_strategies": eligible_cnt,
            "excluded_strategies": excluded_cnt,
        }
        stage_blocked = eligible_cnt == 0
        blocked_stage_labels: list[str] = []
        picks = resonance_items
        selected_strategy_payload = {
            "strategy_id": "resonance",
            "name": "多策略共振精选",
            "short_name": "多策略共振",
            "tagline": "汇聚全市场主战策略双重以上信号共振，自动过滤观察位与空仓保护策略",
            "best_stages": ["start", "ferment", "diverge", "climax"],
            "quadrant": {
                "x_label": "综合共振分",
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
        stage_blocked = (
            stage_key in (set(raw_blocked) - {"ebb", "ice"})
            if sel_track == "TREND_ROTATION"
            else (stage_key in set(raw_blocked))
        )
        blocked_stage_labels = [EMOTION_LABEL_MAP.get(x, x) for x in raw_blocked]
        if override_params:
            eff_params.update({k: v for k, v in override_params.items() if v is not None})
            scan_params = dict(eff_params)
            scan_params["blocked_stages"] = []
            scan_params["max_market_break_rate"] = 100.0
            picks = evaluate_strategy_on_date(eff_bundle, strategy_id, scan_params, latest_td, limit=48) if latest_td else []
        else:
            picks = picks_by_sid.get(strategy_id, [])
        base_spec = dict(STRATEGY_BY_ID[strategy_id])
        base_spec["strategy_track"] = sel_track
        base_spec["eval_horizon"] = "T10_T20" if sel_track == "TREND_ROTATION" else "T1_T3"
        base_spec["guide"] = get_strategy_guide(strategy_id, eff_params)
        selected_strategy_payload = base_spec

    # Wire arena picks through UnifiedSelectionEngine (Layer-1 dual-track gate + Layer-2 inst/NB/resonance)
    if picks and latest_td:
        sel_track_for_unified = "SHORT_TERM" if is_resonance else get_strategy_track(strategy_id)
        try:
            verdicts = evaluate_unified_batch(
                db,
                picks,
                trade_date=latest_td,
                strategy_track=sel_track_for_unified,
                settings=settings,
            )
            enriched_picks: list[dict[str, Any]] = []
            for p in picks:
                sym = str(p.get("symbol") or "").upper()
                v = verdicts.get(sym)
                if not v:
                    enriched_picks.append(p)
                    continue
                # Hard-filter fundamental/gate vetoes on TREND_ROTATION track
                if sel_track_for_unified == "TREND_ROTATION" and not v.gate_passed:
                    continue
                item = copy.deepcopy(p)
                item["unified_grade"] = v.final_grade
                item["strategy_track"] = v.strategy_track
                item["fundamental_warnings"] = list(v.fundamental_warnings)
                if v.layer2.lhb_auth_badge:
                    item["lhb_auth_badge"] = v.layer2.lhb_auth_badge
                if v.layer1 and v.layer1.sector_countertrend_exempt:
                    item["sector_countertrend_exempt"] = True
                enriched_picks.append(item)
            picks = enriched_picks
        except Exception:
            pass

    # Optional sector-scoped full-constituent scoring (replaces sparse client-side intersection)
    sector_scope_meta: dict[str, Any] | None = None
    if sector_code and sector_code.strip():
        try:
            from app.domains.sector.radar_service import get_sector_constituents

            sec_res = get_sector_constituents(
                db,
                sector_code.strip(),
                level=sector_level or "CONCEPT",
                trade_date=latest_td or None,
                limit=100,
            )
            sec_items = sec_res.get("items") or []
            sec_syms = {str(it["symbol"]).upper() for it in sec_items}
            matched_picks = [p for p in picks if str(p.get("symbol") or "").upper() in sec_syms]
            seen_syms = {str(p.get("symbol") or "").upper() for p in matched_picks}
            supplemented: list[dict[str, Any]] = []
            for idx_s, it in enumerate(sec_items[:40], start=1):
                sym = str(it["symbol"]).upper()
                if sym in seen_syms:
                    continue
                px = safe_float(it.get("price"), 0.0)
                pct = safe_float(it.get("pct_chg"), 0.0)
                amt = safe_float(it.get("amount_yi"), 0.0)
                vr = safe_float(it.get("vol_ratio_5d"), 1.0)
                ret5 = safe_float(it.get("ret_5d_pct"), 0.0)
                boards = int(it.get("boards") or 0)
                sc = round(max(45.0, min(92.0, 58.0 + boards * 8.0 + pct * 1.4 + min(8.0, amt * 0.4) + (4.0 if it.get("is_lhb") else 0.0))), 1)
                supplemented.append(
                    {
                        "symbol": sym,
                        "code": str(it.get("code") or sym.split(".")[0]),
                        "name": str(it.get("name") or sym),
                        "industry": str(it.get("industry") or sec_res.get("sector_name") or "A股"),
                        "price": px,
                        "pct_chg": pct,
                        "amount_yi": amt,
                        "score": sc,
                        "grade": "S" if sc >= 82 else ("A" if sc >= 68 else "B"),
                        "rank_idx": len(matched_picks) + idx_s,
                        "emotion_stage": stage_key,
                        "emotion_temp": temp,
                        "sector_zt_count": sum(1 for x in sec_items if int(x.get("boards") or 0) > 0),
                        "signal_tag": str(it.get("role_tag") or "板块成员"),
                        "reason_brief": str(it.get("note") or f"{sec_res.get('sector_name')} 板块成分"),
                        "quadrant": {
                            "x": round(vr, 2),
                            "y": round(pct, 2),
                            "size": round(max(6.0, min(26.0, amt * 1.2)), 1),
                            "sweet": bool(pct >= 2.0 and vr >= 1.3),
                        },
                        "factors": {
                            "vol_mult": vr,
                            "ret_5d_pct": ret5,
                            "mf_net_yi": safe_float(it.get("mf_net_yi"), 0.0),
                            "is_sector_member": True,
                            "tier_tags": list(it.get("tier_tags") or []),
                        },
                        "levels": {
                            "buy_low": round(px * 0.985, 2),
                            "buy_high": round(px * 1.01, 2),
                            "stop_loss": round(px * 0.94, 2),
                            "target_1": round(px * 1.08, 2),
                            "target_2": round(px * 1.15, 2),
                        },
                    }
                )
            picks = matched_picks + supplemented
            for r_idx, p in enumerate(picks, start=1):
                p["rank_idx"] = r_idx
            sector_scope_meta = {
                "sector_code": str(sec_res.get("sector_code") or sector_code),
                "sector_name": str(sec_res.get("sector_name") or sector_code),
                "level": str(sec_res.get("level") or sector_level),
                "member_count": int(sec_res.get("member_count") or len(sec_items)),
                "strategy_matched_count": len(matched_picks),
                "total_returned": len(picks),
            }
        except Exception:
            sector_scope_meta = None

    pending_proposals = int(
        db.fetch_scalar("SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status = 'PROPOSED'") or 0
    )

    return {
        "trade_date": latest_td,
        "history_days": len(eff_bundle.dates),
        "total_scanned": len(eff_bundle.bars_by_date.get(latest_td, [])) if latest_td else 0,
        "sector_scope": sector_scope_meta,
        "emotion": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "temp": temp,
            "position_cap_pct": pos_cap,
            "today_banner": today_banner,
            "stage_blocked": stage_blocked,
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
        "items": picks,
    }


def get_strategy_performance_payload(
    db: DuckDBClient,
    *,
    window_days: int = 45,
    strategy_id: str | None = None,
) -> dict[str, Any]:
    """Dual-track equity race (100万 disciplined portfolio vs unconstrained vs SH/CY) + 6x6 Emotion-Strategy heatmap."""
    dates = _ensure_arena_bootstrapped(db, max_days=max(60, window_days))
    if not dates:
        return {"window_days": 0, "dates": [], "leaderboard": [], "equity_series": [], "heatmap": []}

    win_dates = dates[-min(len(dates), max(10, window_days)) :]
    min_td = win_dates[0]

    versions = [v for v in list_strategy_versions(db) if v["status"] in ("ACTIVE", "SHADOW")]
    eligible_versions: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    needed_symbols: set[str] = set()
    for v in versions:
        vid = v["version_id"]
        sid = v["strategy_id"]
        if strategy_id and sid != strategy_id and v["status"] != "ACTIVE":
            continue
        rows = db.fetchall_dicts(
            """
            SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.symbol, p.name, p.industry, p.rank_idx,
                   p.score, p.grade, p.entry_close, p.emotion_stage, p.emotion_temp, p.amount_yi, p.sector_zt_count,
                   p.factors_json,
                   o.next_open_pct, o.next_high_pct, o.next_close_pct,
                   o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
                   o.t10_max_pct, o.t10_close_pct, o.t20_max_pct, o.t20_close_pct,
                   o.max_dd_20d_pct, o.split_trail_ret_pct, o.is_big_noodle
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
            if sid in AUCTION_STRATEGY_IDS:
                try:
                    fj = json.loads(str(r.get("factors_json") or "{}"))
                    ep = safe_float(fj.get("entry_price") or r.get("entry_close"), 0.0)
                    cp = safe_float(fj.get("close_price"), 0.0)
                    if ep > 0 and cp > 0:
                        r["t0_o2c_pct"] = round(safe_pct_change(cp, ep, 0.0), 2)
                except Exception:
                    pass
        if get_exit_profile(sid).mode == "split_trail":
            for r in rows:
                sym = str(r.get("symbol") or "").upper()
                if sym:
                    needed_symbols.add(sym)
        eligible_versions.append((v, rows))

    bundle = load_performance_bundle(db, dates=dates, symbols=needed_symbols)
    leaderboard: list[dict[str, Any]] = []
    equity_series: list[dict[str, Any]] = []
    heatmap_rows: list[dict[str, Any]] = []
    benchmark_curve: list[dict[str, Any]] = []

    for v, rows in eligible_versions:
        vid = v["version_id"]
        sid = v["strategy_id"]
        metrics = simulate_dual_track_metrics(
            bundle,
            rows,
            max_daily_picks=int((v.get("params") or {}).get("max_daily_picks", 3)),
            strategy_id=sid,
        )
        spec = STRATEGY_BY_ID.get(sid, {"name": v["strategy_name"], "short_name": v["strategy_name"]})
        is_shadow = v["status"] == "SHADOW"

        leaderboard.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "strategy_track": get_strategy_track(sid),
                "eval_horizon": metrics.get("eval_horizon", "T1_T3"),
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
                "avg_t1_close_pct": metrics.get("avg_t1_close_pct", metrics["avg_close_pct"]),
                "avg_t0_o2c_pct": metrics.get("avg_t0_o2c_pct", 0.0),
                "is_auction_strategy": bool(metrics.get("is_auction_strategy", sid in AUCTION_STRATEGY_IDS)),
                "primary_metric_label": str(metrics.get("primary_metric_label") or "次日收盘均益"),
                "primary_win_label": str(metrics.get("primary_win_label") or "次日收盘胜率"),
                "avg_t3_pct": metrics["avg_t3_pct"],
                "avg_t5_pct": metrics["avg_t5_pct"],
                "avg_t10_pct": metrics.get("avg_t10_pct", 0.0),
                "avg_t20_pct": metrics.get("avg_t20_pct", 0.0),
                "avg_max_dd_20d_pct": metrics.get("avg_max_dd_20d_pct", 0.0),
                "sharpe_proxy": metrics.get("sharpe_proxy", 0.0),
                "profit_loss_ratio": metrics["profit_loss_ratio"],
                "big_noodle_rate": metrics["big_noodle_rate"],
                "portfolio_return_pct": metrics["portfolio_return_pct"],
                "exit_mode": metrics.get("exit_mode", "t1_close"),
                "exit_mode_label": metrics.get("exit_mode_label", "次日收盘兑现"),
                "avg_hold_days": metrics.get("avg_hold_days", 1.0),
                "tp1_hit_rate": metrics.get("tp1_hit_rate", 0.0),
                "escape_3d_rate": metrics.get("escape_3d_rate", metrics["meat_rate"]),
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
                    "exit_mode": metrics.get("exit_mode", "t1_close"),
                    "primary_metric_label": str(metrics.get("primary_metric_label") or "次日收盘均益"),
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
    dates = _ensure_arena_bootstrapped(db, max_days=max(60, days))
    if not dates:
        return {"total": 0, "items": []}

    min_td = dates[-min(len(dates), max(5, days))]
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

    where_sql = " AND ".join(conds)
    is_focused_split = bool(strategy_id and strategy_id != "ALL" and get_exit_profile(strategy_id).mode == "split_trail")
    is_focused_auction = bool(strategy_id and strategy_id != "ALL" and strategy_id in AUCTION_STRATEGY_IDS)
    primary_ret_expr = "COALESCE(o.split_trail_ret_pct, o.next_close_pct)" if is_focused_split else "o.next_close_pct"
    agg_row = db.fetchall_dicts(
        f"""
        SELECT COUNT(*) AS total_cnt,
               COUNT(o.next_close_pct) AS verified_cnt,
               SUM(CASE WHEN {primary_ret_expr} > 0 THEN 1 ELSE 0 END) AS win_cnt,
               AVG(o.next_close_pct) AS avg_t1_pct,
               AVG({primary_ret_expr}) AS avg_primary_pct,
               SUM(CASE WHEN o.is_big_noodle = TRUE THEN 1 ELSE 0 END) AS noodle_cnt
        FROM strategy_daily_picks p
        LEFT JOIN strategy_pick_outcomes o
          ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
        WHERE {where_sql}
        """,
        params,
    )
    agg = agg_row[0] if agg_row else {}
    total_all = int(agg.get("total_cnt") or 0)
    verified_all = int(agg.get("verified_cnt") or 0)
    win_all = int(agg.get("win_cnt") or 0)
    summary = {
        "total": total_all,
        "verified": verified_all,
        "win_rate": round(safe_div(win_all, verified_all, 0.0) * 100.0, 1) if verified_all > 0 else 0.0,
        "avg_close_pct": round(safe_float(agg.get("avg_t1_pct"), 0.0), 2) if verified_all > 0 else 0.0,
        "avg_primary_pct": round(safe_float(agg.get("avg_primary_pct"), 0.0), 2) if verified_all > 0 else 0.0,
        "noodles": int(agg.get("noodle_cnt") or 0),
        "is_split_trail": is_focused_split,
        "is_auction": is_focused_auction,
    }

    rows = db.fetchall_dicts(
        f"""
        SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.version_id, p.strategy_id,
               p.symbol, p.name, p.industry, p.rank_idx, p.score, p.grade,
               p.entry_close, p.pct_chg, p.amount_yi, p.emotion_stage, p.emotion_temp,
               p.sector_zt_count, p.factors_json, p.reason_brief,
               CAST(o.next_trade_date AS VARCHAR) AS next_trade_date,
               o.next_open_pct, o.next_high_pct, o.next_close_pct,
               o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
               o.split_trail_ret_pct, o.exit_reason,
               o.is_big_noodle, COALESCE(o.outcome_status, 'PENDING') AS outcome_status
        FROM strategy_daily_picks p
        LEFT JOIN strategy_pick_outcomes o
          ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
        WHERE {where_sql}
        ORDER BY p.trade_date DESC, p.rank_idx ASC, p.score DESC
        LIMIT ?
        """,
        [*params, limit],
    )

    items = []
    for r in rows:
        sid = str(r["strategy_id"])
        spec = STRATEGY_BY_ID.get(sid, {"short_name": sid})
        sk = str(r.get("emotion_stage") or "start")
        is_auc = sid in AUCTION_STRATEGY_IDS
        entry_mode = "AUCTION_OPEN" if is_auc else "CLOSE"
        t0_o2c_pct: float | None = None
        try:
            fj = json.loads(str(r.get("factors_json") or "{}"))
            if fj.get("entry_mode"):
                entry_mode = str(fj["entry_mode"])
            ep = safe_float(fj.get("entry_price") or r.get("entry_close"), 0.0)
            cp = safe_float(fj.get("close_price"), 0.0)
            if is_auc and ep > 0 and cp > 0:
                t0_o2c_pct = round(safe_pct_change(cp, ep, 0.0), 2)
        except Exception:
            pass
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
                "entry_mode": entry_mode,
                "is_auction": is_auc,
                "t0_o2c_pct": t0_o2c_pct,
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
                "split_trail_ret_pct": r.get("split_trail_ret_pct"),
                "exit_reason": str(r.get("exit_reason") or ""),
                "is_big_noodle": bool(r.get("is_big_noodle")),
                "outcome_status": str(r.get("outcome_status") or "PENDING"),
            }
        )
    return {"total": total_all, "summary": summary, "items": items}


