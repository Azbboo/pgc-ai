"""Read-only Call-Auction Matrix, Outcomes Summary & Trace Detail Query Service."""

from __future__ import annotations

import json
from typing import Any

from app.config import Settings, get_settings
from app.domains.auction.calibration_service import get_latest_calibration_map
from app.domains.auction.live_overlay_service import enrich_live_intraday_overlay
from app.domains.auction.pipeline_service import (
    _cst_now,
    _resolve_target_trade_date,
    run_matrix_computation,
)
from app.domains.auction.sector_members_helper import load_theme_members_for_date
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.call_auction import compute_sector_strength_v3
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_STRATEGY_META = {
    "r08_weak_to_strong": "主线分歧弱转强",
    "auction_hunter": "竞价猎手抢筹",
    "r03_leader_relay": "主线龙头温和接力",
    "r09_anti_nuke": "断板低开防核反抽",
}


def _current_auction_phase() -> tuple[str, str]:
    cn = _cst_now()
    if cn.weekday() >= 5:
        return "AFTER_MARKET", "非交易时段·显示最近竞价定格"
    hhmm = cn.hour * 60 + cn.minute
    if hhmm < 9 * 60 + 15:
        return "PRE_0915", "盘前准备·等待09:15开盘竞价"
    if hhmm < 9 * 60 + 20:
        return "CANCELABLE_0915_0920", "09:15-09:20 可撤单试盘（谨防虚假诱多骗炮）"
    if hhmm < 9 * 60 + 25:
        return "PREVIEW_0920_0925", "09:20-09:25 试盘未定格（每15秒实时预览）"
    if hhmm <= 15 * 60:
        return "FROZEN_0925", "09:25 竞价已定格落盘"
    return "AFTER_MARKET", "盘后复盘·今日竞价定格档案"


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
) -> dict[str, Any]:
    counts: dict[str, int] = {"all": len(candidates)}
    for sid in _STRATEGY_META:
        counts[sid] = sum(1 for c in candidates if sid in (c.get("strategy_tags") or []))

    if strategy and strategy != "all":
        filtered = [
            c
            for c in candidates
            if strategy in (c.get("strategy_tags") or []) or bool(c.get("is_sector_supplement"))
        ]
    else:
        filtered = candidates

    nuke_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, name, auc_pct_chg, auc_amt FROM daily_auction WHERE trade_date = ? AND kp_nuke_flag = TRUE ORDER BY auc_pct_chg ASC LIMIT 8",
        [td],
    )
    overheat_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, name, auc_pct_chg, auc_amt FROM daily_auction WHERE trade_date = ? AND auc_pct_chg >= 6.0 ORDER BY auc_amt DESC LIMIT 8",
        [td],
    )
    cal_map = get_latest_calibration_map(db)
    engine_mode = str(candidates[0].get("engine_mode") or "量化规则视图") if candidates else "量化规则视图"
    return {
        "trade_date": td,
        "phase": phase,
        "phase_label": phase_label,
        "is_frozen": is_frozen,
        "is_historical_replay": is_historical_replay,
        "active_sector_filter": active_sector_filter or "",
        "engine_mode": engine_mode,
        "emotion": emo,
        "sector_board": themes[:15],
        "nuclear_warnings": [
            {
                "symbol": str(r["symbol"]),
                "name": str(r["name"]),
                "auc_pct_chg": round(safe_float(r.get("auc_pct_chg"), 0.0), 2),
                "auc_amt_yi": round(safe_float(r.get("auc_amt"), 0.0) / 1e8, 2),
            }
            for r in nuke_rows
        ],
        "overheat_warnings": [
            {
                "symbol": str(r["symbol"]),
                "name": str(r["name"]),
                "auc_pct_chg": round(safe_float(r.get("auc_pct_chg"), 0.0), 2),
                "auc_amt_yi": round(safe_float(r.get("auc_amt"), 0.0) / 1e8, 2),
            }
            for r in overheat_rows
        ],
        "locked_limit_bellwethers": bellwethers,
        "strategy_counts": counts,
        "candidates": [
            {
                **c,
                "strategy_labels": c.get("strategy_labels") or [_STRATEGY_META.get(t, t) for t in (c.get("strategy_tags") or [])],
            }
            for c in filtered
        ],
        "calibration_summary": cal_map,
    }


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
    today_iso = _cst_now().date().isoformat()
    is_live_today = td == today_iso
    phase, phase_label = _current_auction_phase() if is_live_today else ("AFTER_MARKET", f"历史复盘 · {td} 竞价与当日兑现")
    emo = get_latest_market_emotion(db, trade_date=td)
    rt = get_redis_runtime(cfg)

    cand_rows = db.fetchall_dicts(
        "SELECT * FROM auction_candidates_daily WHERE trade_date = ? ORDER BY dual_ai_prob DESC, hunter_score DESC",
        [td],
    )
    is_frozen = any(bool(r.get("is_frozen")) for r in cand_rows)

    if is_live_today and not is_frozen and include_preview and phase == "PREVIEW_0920_0925" and cfg.has_meoz_api_key():
        preview = rt.single_flight(
            f"pgc:auction:preview:{td}",
            lambda: run_matrix_computation(db, cfg, td, is_frozen=False, run_dual_ai=False, samples=1, fetch_remote=True),
            ttl_seconds=15.0,
            cache_predicate=lambda v: bool(isinstance(v, dict) and (v.get("candidates") or v.get("themes"))),
        )
        if isinstance(preview, dict) and (preview.get("candidates") or preview.get("themes")):
            c_out, s_out, b_out = enrich_live_intraday_overlay(
                db,
                cfg,
                td,
                candidates=preview.get("candidates") or [],
                sectors=preview.get("themes") or [],
                bellwethers=preview.get("bellwethers") or [],
                is_live_today=True,
                phase=phase,
                sector_filter=sector,
            )
            return _format_matrix_response(
                td=td,
                phase=phase,
                phase_label=phase_label,
                is_frozen=False,
                is_historical_replay=False,
                active_sector_filter=sector,
                emo=emo,
                themes=s_out,
                candidates=c_out,
                bellwethers=b_out,
                strategy=strategy,
                db=db,
            )

    themes = db.fetchall_dicts(
        "SELECT * FROM theme_auction_daily WHERE trade_date = ? ORDER BY sector_score DESC, auc_net DESC, strong_cnt DESC",
        [td],
    )
    auc_map = {str(r["symbol"]).upper(): r for r in db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])}
    trace_map = {str(r["symbol"]).upper(): r for r in db.fetchall_dicts("SELECT * FROM auction_ai_score_traces WHERE trade_date = ?", [td])}

    if not cand_rows and auc_map:
        # Pure local DuckDB fast computation (zero remote network roundtrips) cached in Redis
        computed = rt.single_flight(
            f"pgc:auction:localmtx:v2:{td}",
            lambda: run_matrix_computation(db, cfg, td, is_frozen=False, run_dual_ai=False, samples=1, fetch_remote=False),
            ttl_seconds=60.0 if is_live_today else 600.0,
            cache_predicate=lambda v: bool(isinstance(v, dict) and (v.get("candidates") or v.get("themes"))),
        )
        comp_dict = computed if isinstance(computed, dict) else {}
        c_out, s_out, b_out = enrich_live_intraday_overlay(
            db,
            cfg,
            td,
            candidates=comp_dict.get("candidates") or [],
            sectors=(comp_dict.get("themes") or themes),
            bellwethers=comp_dict.get("bellwethers") or [],
            is_live_today=is_live_today,
            phase=phase,
            sector_filter=sector,
        )
        return _format_matrix_response(
            td=td,
            phase=phase,
            phase_label=phase_label,
            is_frozen=False,
            is_historical_replay=not is_live_today,
            active_sector_filter=sector,
            emo=emo,
            themes=s_out,
            candidates=c_out,
            bellwethers=b_out,
            strategy=strategy,
            db=db,
        )

    if not themes and auc_map:
        members = load_theme_members_for_date(db, td)
        if members:
            themes = compute_sector_strength_v3(list(auc_map.values()), members, is_live_today=False).get("themes") or []

    candidates: list[dict[str, Any]] = []
    bellwethers: list[dict[str, Any]] = []
    for r in cand_rows:
        sym = str(r["symbol"]).upper()
        auc = auc_map.get(sym, {})
        trc = trace_map.get(sym, {})
        try:
            tags = json.loads(str(r.get("strategy_tags_json") or "[]"))
        except Exception:
            tags = []
        try:
            vetos = json.loads(str(r.get("veto_reasons_json") or "[]"))
        except Exception:
            vetos = []
        try:
            brief = json.loads(str(trc.get("briefs_json") or "{}"))
        except Exception:
            brief = {}
        try:
            routing = json.loads(str(trc.get("model_routing_json") or "{}"))
        except Exception:
            routing = {}
        engine_mode = "大模型双通道" if routing.get("pro_model") else "量化规则视图"
        row_out = {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(r.get("name") or sym),
            "strategy_tags": tags,
            "strategy_labels": [_STRATEGY_META.get(t, t) for t in tags],
            "hunter_score": round(safe_float(r.get("hunter_score"), 0.0), 1),
            "hunter_grade": str(r.get("hunter_grade") or "B"),
            "sector_name": str(r.get("sector_name") or ""),
            "sector_score": int(r.get("sector_score") or 10),
            "peer_rank": int(r.get("peer_rank") or 99),
            "seal_state": str(r.get("seal_state") or "none"),
            "chg_risk_flag": bool(r.get("chg_risk_flag")),
            "gate_passed": bool(r.get("gate_passed", True)),
            "veto_reasons": vetos,
            "dual_ai_prob": round(safe_float(r.get("dual_ai_prob"), 0.0), 1),
            "dual_ai_raw": round(safe_float(r.get("dual_ai_raw"), 0.0), 1),
            "pro_score": round(safe_float(r.get("pro_score"), 0.0), 1),
            "k3_risk": round(safe_float(r.get("k3_risk"), 0.0), 1),
            "dual_veto": bool(r.get("dual_veto")),
            "verdict_tier": str(r.get("verdict_tier") or "WATCH"),
            "engine_mode": engine_mode,
            "m_price": round(safe_float(auc.get("m_price"), 0.0), 2),
            "auc_pct_chg": round(safe_float(auc.get("auc_pct_chg"), 0.0), 2),
            "auc_amt_yi": round(safe_float(auc.get("auc_amt"), 0.0) / 1e8, 3),
            "auc_vol_ratio": round(safe_float(auc.get("auc_vol_ratio"), 0.0), 2),
            "auc_to_pre_vol_pct": round(safe_float(auc.get("auc_to_pre_vol_pct"), 0.0), 2),
            "auc_net_wan": round(safe_float(auc.get("auc_net"), 0.0) / 1e4, 1),
            "brief": brief,
        }
        if row_out["verdict_tier"] == "LOCKED_LIMIT":
            bellwethers.append(row_out)
        else:
            candidates.append(row_out)

    c_out, s_out, b_out = enrich_live_intraday_overlay(
        db,
        cfg,
        td,
        candidates=candidates,
        sectors=themes,
        bellwethers=bellwethers,
        is_live_today=is_live_today,
        phase=phase,
        sector_filter=sector,
    )
    return _format_matrix_response(
        td=td,
        phase=phase,
        phase_label=phase_label,
        is_frozen=is_frozen,
        is_historical_replay=not is_live_today,
        active_sector_filter=sector,
        emo=emo,
        themes=s_out,
        candidates=c_out,
        bellwethers=b_out,
        strategy=strategy,
        db=db,
    )


def get_auction_outcomes_summary(db: DuckDBClient, *, days: int = 30) -> dict[str, Any]:
    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS trade_date, symbol, entry_strategy,
               ai_prob, hunter_score, sector_score, t0_o2c_pct, t1_open_pct,
               t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat
        FROM auction_ai_outcomes
        ORDER BY trade_date DESC
        LIMIT 300
        """
    )
    if not rows:
        return {"days": days, "total": 0, "big_meat_rate": 0.0, "avg_t0_o2c": 0.0, "avg_t1_close": 0.0, "items": [], "bands": []}

    settled = [r for r in rows if r.get("t1_close_pct") is not None]
    total = len(settled)
    meat_rate = round((sum(1 for r in settled if r.get("is_big_meat")) / float(total)) * 100.0, 1) if total else 0.0
    avg_o2c = round(sum(safe_float(r.get("t0_o2c_pct"), 0.0) for r in settled) / float(total), 2) if total else 0.0
    avg_t1 = round(sum(safe_float(r.get("t1_close_pct"), 0.0) for r in settled) / float(total), 2) if total else 0.0
    latest_cal = db.fetch_scalar("SELECT MAX(as_of_date) FROM auction_calibration_bands")
    bands = (
        db.fetchall_dicts(
            "SELECT band_key, sample_count, empirical_win_rate, band_adjust FROM auction_calibration_bands WHERE as_of_date = ?",
            [str(latest_cal)[:10]],
        )
        if latest_cal
        else []
    )
    return {
        "days": days,
        "total": total,
        "big_meat_rate": meat_rate,
        "avg_t0_o2c": avg_o2c,
        "avg_t1_close": avg_t1,
        "items": rows[:40],
        "bands": bands,
    }


def get_auction_trace_detail(db: DuckDBClient, symbol: str, *, trade_date: str | None = None) -> dict[str, Any] | None:
    sym = normalize_symbol(symbol)
    if trade_date:
        row = db.fetchone_dict(
            "SELECT * FROM auction_ai_score_traces WHERE UPPER(symbol) = ? AND trade_date = ? ORDER BY created_at DESC LIMIT 1",
            [sym, trade_date[:10]],
        )
    else:
        row = db.fetchone_dict(
            "SELECT * FROM auction_ai_score_traces WHERE UPPER(symbol) = ? ORDER BY trade_date DESC, created_at DESC LIMIT 1",
            [sym],
        )
    if not row:
        return None
    for jf in ("briefs_json", "market_ctx_json", "fewshot_ids_json", "pro_samples_json", "k3_samples_json", "model_routing_json"):
        try:
            row[jf] = json.loads(str(row.get(jf) or "{}"))
        except Exception:
            pass
    row["trade_date"] = str(row["trade_date"])[:10]
    return row
