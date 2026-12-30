"""09:20 / 09:25 Call-Auction Pipeline Execution & Persistence Service."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time
from typing import Any

from duckdb import CatalogException

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.connectors.meoz_flagship import fetch_auction_tick_evolution_batch
from app.domains.auction.active_params import (
    load_active_auction_params,
)
from app.domains.auction.calibration_service import get_latest_calibration_map
from app.domains.auction.sector_members_helper import (
    load_prev_context_map,
    parse_fd_seal_amounts,
)
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.call_auction import (
    build_8dim_stock_brief,
    compute_sector_strength_v3,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    evaluate_seal_state,
    extract_auction_tick_features,
    format_tail_feature_row,
    retrieve_similar_cases,
    score_auction_hunter_candidates,
    score_candidates_dual_async,
)
from app.engines.call_auction.dual_scorer import observation_only
from app.engines.call_auction.strategies import rank_auction_candidates
from app.engines.call_auction.v6_scorer import qualify_v6_verdict
from app.engines.strategy_arena.selection import finalize_hunter_candidates
from app.engines.unified_selection import evaluate_unified_batch
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_symbol
from app.utils.math_safe import safe_float

from .auction_writes import write_slice
from .frozen_quotes import LOCKED_DISPLAY
from .hot_cache import auction_context, matrix_engine
from .input_rows import _fetch_live_auction_inputs, get_last_input_meta, reset_last_input_meta
from .scorer_version import RULES, scorer_version
from .time_rules import (
    before,
    now_cn,
    opening_limit,
    prior_session,
    request_day,
    session_day,
)
from .v6_calibration import calibration_snapshot
from .v6_pipeline import select_v6


def _cst_now() -> datetime:
    return now_cn()


def _resolve_target_trade_date(db: DuckDBClient, cfg: Settings, trade_date: str | None = None) -> str:
    now = _cst_now()
    if trade_date:
        return request_day(trade_date,now).isoformat()
    # Follow the session on trading mornings even when yesterday has the last stored rows.
    if session_day(now.date()):
        return now.date().isoformat()
    for tbl in ("daily_auction", "screener_daily_snapshot", "market_emotion_daily"):
        val = db.fetch_scalar(f"SELECT MAX(trade_date) FROM {tbl} WHERE trade_date <= ?", [opening_limit(now)])
        if val:
            return str(val)[:10]
    return (prior_session(now.date().isoformat()) or now.date().isoformat())


def opening_context(db:DuckDBClient,td:str)->dict[str,Any]:
    prior=prior_session(td)
    if not prior:
        return {}
    emo=get_latest_market_emotion(db,trade_date=prior)
    return emo if emo.get("source_mode") not in {"default", "unavailable"} and emo.get("trade_date")==prior else {}


def capture_0920_fd_frame(
    db: DuckDBClient,
    settings: Settings | None = None,
    *,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Capture 09:20:05 first-frame limit-up seal order book (`ztwme_0920`) into DuckDB."""
    if getattr(db, "read_only", False):
        return {"captured": 0, "reason": "read_only"}
    cfg = settings or get_settings()
    td = _resolve_target_trade_date(db, cfg, trade_date)
    now_cn_at=_cst_now()
    if td!=now_cn_at.date().isoformat() or not session_day(now_cn_at.date()) or not time(9,20)<=now_cn_at.time()<time(9,25):
        return {"captured":0,"trade_date":td,"reason":"outside_window"}
    if not cfg.has_meoz_api_key():
        return {"captured": 0, "trade_date": td, "reason": "offline"}

    ad = get_meoz_adapter(cfg)
    try:
        rows = ad.fetch_daily_auc_fd(td, task_id=f"auc-fd-0920-{td}")
    except MeoZError:
        rows = []
    finally:
        ad.close()

    if not rows:
        return {"captured": 0, "trade_date": td}

    d_obj = date.fromisoformat(td)
    now = datetime.now(UTC).replace(tzinfo=None)
    batch = []
    for r in rows:
        sym = session_symbol(r,td)
        if not sym:
            continue
        s20, _s25 = parse_fd_seal_amounts(r)
        batch.append((d_obj, sym, s20, 0.0, "none", 0.0, now))
    if batch:
        write_slice(
            db,
            """
            INSERT OR REPLACE INTO daily_auction_fd_frames
            (trade_date, symbol, ztwme_0920, ztwme_0925, seal_state, fd_ratio, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
    return {"captured": len(batch), "trade_date": td}


def _load_prev_context_map(db: DuckDBClient, td: str) -> tuple[str, dict[str, dict[str, Any]]]:
    return load_prev_context_map(db, td)


def _load_or_fetch_tick_features(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    symbols: list[str],
    *,
    persist_olap: bool,
    fetch_live_ticks: bool,
    is_live_today: bool,
) -> dict[str, dict[str, Any]]:
    """Prefer the day's archived observations. Old snapshots may lack this table."""
    table_available = True
    try:
        rows = db.fetchall_dicts("SELECT * FROM daily_auction_tick_features WHERE trade_date = ?", [td])
    except CatalogException:
        rows = []
        table_available = False
    now = _cst_now()
    preview = is_live_today and td == now.date().isoformat() and now.time() < time(9, 25)
    features = (
        {}
        if preview
        else {
            str(r["symbol"]).upper(): format_tail_feature_row(r)
            for r in rows
            if safe_float(r.get("tick_count")) > 0
        }
    )
    if not (fetch_live_ticks and is_live_today and cfg.has_meoz_api_key()):
        return features
    missing = list(dict.fromkeys(s.upper() for s in symbols if s and s.upper() not in features))[:60]
    if not missing:
        return features
    ticks = fetch_auction_tick_evolution_batch(missing, td, settings=cfg)
    cutoff = now.strftime("%H:%M:%S")
    batch = []
    for sym in missing:
        observed = ticks.get(sym) or []
        if preview:
            observed = [t for t in observed if str(t.get("time") or "") <= cutoff]
        meta = get_last_input_meta()
        if meta and meta.get("td") == td and not preview:
            meta["ticks"][sym] = observed
        feat = extract_auction_tick_features(sym, observed)
        if not feat:
            continue
        features[sym] = feat
        batch.append(
            (
                td,
                sym,
                feat["tail_60s_chg"],
                feat["drop_from_0920_peak"],
                feat["peak_pct_0920_0925"],
                feat["pct_0920"],
                feat["pct_0924"],
                feat["pct_0925"],
                feat["um_side_0925"],
                feat["um_vol_ratio"],
                feat["late_smash_zt"],
                feat["tail_pattern"],
                feat["tick_count"],
            )
        )
    if batch and table_available and persist_olap and not preview and not getattr(db, "read_only", False):
        write_slice(
            db,
            """
            INSERT OR REPLACE INTO daily_auction_tick_features
            (trade_date, symbol, tail_60s_chg, drop_from_0920_peak, peak_pct_0920_0925,
             pct_0920, pct_0924, pct_0925, um_side_0925, um_vol_ratio, late_smash_zt, tail_pattern, tick_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
    return features


def _matrix_order(cand: dict[str, Any]) -> tuple[bool, bool, float, float]:
    return (
        bool(cand.get("tail_hard_block")),
        "r08_weak_to_strong" not in cand["strategy_tags"],
        -safe_float(cand["hunter_score"]),
        -safe_float(cand["sector_score"]),
    )


def _tick_shortlist(r08, r03, hunter, r09) -> list[str]:
    # Protect every strategy's leading names before using spare capacity on reserves.
    # An unusually long first strategy alone must not consume all 60 observations.
    primary = r08[:25] + r03[:20] + hunter + r09[:20]
    reserves = r08[25:] + r03[20:] + r09[20:]
    if len(primary) + len(reserves) <= 60:
        return list(dict.fromkeys(row["symbol"] for row in r08 + r03 + hunter + r09))

    def order(row):
        return (row["strategy_id"] != "r08_weak_to_strong",
                -safe_float(row["hunter_score"]), -safe_float(row["sector_score"]))

    ranked = sorted(primary, key=order) + sorted(reserves, key=order)
    return list(dict.fromkeys(row["symbol"] for row in ranked))[:60]


def run_matrix_computation(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    *,
    is_frozen: bool,
    run_dual_ai: bool,
    samples: int,
    fetch_remote: bool = True,
    fetch_live_ticks: bool | None = None,
) -> dict[str, Any]:
    version = scorer_version()
    extra = dict(scorer_version=version, rules_version=RULES[version])
    reset_last_input_meta()
    effective_fetch_ticks = fetch_remote if fetch_live_ticks is None else fetch_live_ticks
    emo = opening_context(db,td)
    stage = str(emo.get("emotion_stage") or "unknown")
    idx_regime = str(emo.get("index_regime") or "UNKNOWN")
    prev_td, prev_ctx = _load_prev_context_map(db, td)
    is_live_today = td == _cst_now().date().isoformat()

    auc_rows, fd_map, kpl_members, live_fb_members, burst_themes = _fetch_live_auction_inputs(
        db, cfg, td, persist_olap=is_frozen, fetch_remote=fetch_remote
    )
    if not auc_rows:
        return {**extra, "trade_date": td, "is_frozen": is_frozen, "emotion": emo, "themes": [], "candidates": [], "bellwethers": [], "engine_mode": "量化规则视图"}

    if is_frozen and not getattr(db, "read_only", False) and fd_map:
        d_obj = date.fromisoformat(td)
        now = datetime.now(UTC).replace(tzinfo=None)
        fd_batch = []
        for sym, fr in fd_map.items():
            s20, s25 = safe_float(fr.get("ztwme_0920"), 0.0), safe_float(fr.get("ztwme_0925"), 0.0)
            st, _sc, fdr = evaluate_seal_state(s20, s25, prev_amount_yi=safe_float((prev_ctx.get(sym) or {}).get("prev_amount_yi"), 0.0))
            fd_batch.append((d_obj, sym, s20, s25, st, fdr, now))
        write_slice(
            db,
            "INSERT OR REPLACE INTO daily_auction_fd_frames (trade_date, symbol, ztwme_0920, ztwme_0925, seal_state, fd_ratio, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            fd_batch,
        )

    sec_res = compute_sector_strength_v3(
        auc_rows,
        kpl_members,
        is_live_today=is_live_today,
        live_fallback_members=live_fb_members,
        burst_themes=burst_themes,
    )
    if is_frozen and not getattr(db, "read_only", False) and sec_res["themes"]:
        d_obj = date.fromisoformat(td)
        write_slice(
            db,
            """
            INSERT OR REPLACE INTO theme_auction_daily
            (trade_date, theme_code, theme_name, stock_count, strong_cnt, strong_ratio,
             auc_net, auc_buy, auc_sell, bs_ratio, out_ratio, avg_vr, avg_chg,
             sector_score, is_emerging_small, is_fake_strong)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    d_obj, t["theme_code"], t["theme_name"][:120], t["stock_count"], t["strong_cnt"], t["strong_ratio"],
                    t["auc_net"], t["auc_buy"], t["auc_sell"], t["bs_ratio"], t["out_ratio"], t["avg_vr"], t["avg_chg"],
                    t["sector_score"], t["is_emerging_small"], t["is_fake_strong"],
                )
                for t in sec_res["themes"]
            ],
            replace_day="theme_auction_daily",
        )

    val_map = {str(v["symbol"]): v for v in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, circ_mv_yi FROM daily_valuation WHERE trade_date = ?", [prev_td or before(td)])}
    active_auc_params = load_active_auction_params(db,archived=not is_live_today)
    hunter_raw, bellwethers = score_auction_hunter_candidates(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map)
    for candidate in hunter_raw:
        previous = prev_ctx.get(candidate["symbol"], {})
        candidate["dna"] = previous.get("dna", {})
        candidate["prev_sector_zt"] = previous.get("prev_sector_zt", 0)
    auction_args = dict(
        sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage=stage,
    )
    auction_args["limit"] = None
    r08 = eval_r08_weak_to_strong_auction(
        auc_rows, **auction_args, params=active_auc_params.get("r08_weak_to_strong", {}),
    )
    r03 = eval_r03_leader_relay_auction(
        auc_rows, **auction_args, params=active_auc_params.get("r03_leader_relay", {}),
    )
    if idx_regime.upper() in ("", "UNKNOWN"):
        idx_regime = next(iter(prev_ctx.values()), {}).get("prev_index_regime", "NEUTRAL")
    r09 = eval_r09_anti_nuke_auction(
        auc_rows, **auction_args, index_regime=idx_regime, params=active_auc_params.get("r09_anti_nuke", {}),
    )

    symbols = _tick_shortlist(r08, r03, hunter_raw, r09)
    tick_features = _load_or_fetch_tick_features(
        db, cfg, td, symbols, persist_olap=is_frozen,
        fetch_live_ticks=effective_fetch_ticks, is_live_today=is_live_today,
    ) if symbols else {}
    r08 = rank_auction_candidates(r08, tick_features, 25)
    r03 = rank_auction_candidates(r03, tick_features, 20)
    # Retain the legacy selection/order but start the V6 display from its unadjusted scores.
    before_tail = {c["symbol"]: dict(c) for c in r09}
    r09 = rank_auction_candidates(r09, tick_features, 20)
    if version == "v5":
        hunter_buyable = finalize_hunter_candidates(
            hunter_raw, tick_features, active_auc_params.get("auction_hunter", {}),
            emotion_stage=stage, has_theme_map=bool(sec_res.get("sym_themes")),
        )
        merged: dict[str, dict[str, Any]] = {}
        for row in r08 + r03 + hunter_buyable + r09:
            sym, sid = row["symbol"], row["strategy_id"]
            if sym not in merged:
                merged[sym] = {**row, "strategy_tags": [sid]}
            else:
                if sid not in merged[sym]["strategy_tags"]:
                    merged[sym]["strategy_tags"].append(sid)
                if safe_float(row["hunter_score"]) > safe_float(merged[sym]["hunter_score"]):
                    merged[sym]["hunter_score"] = row["hunter_score"]
                    merged[sym]["hunter_grade"] = row["hunter_grade"]
                    merged[sym]["score"] = row["hunter_score"]

        merged_list = sorted(merged.values(), key=_matrix_order)[:30]
    if version == "v6":
        merged_list, bellwethers, aux, sec_res = select_v6(
            db, td, prev_td, prev_ctx, val_map, stage, active_auc_params.get("r08_weak_to_strong", {}),
            get_last_input_meta() or {}, symbols, tick_features, [before_tail[c["symbol"]] for c in r09])
        extra.update(aux)
        extra["_calibration"], sample_rows = calibration_snapshot(db, td)
    gate_verdicts = evaluate_unified_batch(db, [{"symbol": x["symbol"], "base_score": x["hunter_score"]} for x in (merged_list + bellwethers[:10])], trade_date=prev_td or before(td), settings=cfg, point_in_time=True)
    lhb_latest = {
        str(r["symbol"]).upper(): r
        for r in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, seat_profile, net_yi FROM intel_lhb_summary WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 200", [prev_td or before(td)])
    }

    top_30: list[dict[str, Any]] = []
    for cand in merged_list:
        gv = gate_verdicts.get(cand["symbol"])
        safety_ctx = {"risk_level": gv.layer1.anomaly_risk, "dev_10d_pct": gv.layer1.dev_10d_pct, "room_to_trigger_pct": gv.layer1.room_to_trigger_pct} if gv and gv.layer1 else {}
        brief = build_8dim_stock_brief(db, cand, trade_date=td, prev_ctx=prev_ctx.get(cand["symbol"], {}), lhb_ctx=lhb_latest.get(cand["symbol"]), safety_ctx=safety_ctx, emotion_stage=stage)
        if version == "v6":
            cases = retrieve_similar_cases(db, brief, prev_trade_date=prev_td, opening_day=td,
                                          v6_rows=sample_rows[:300])
        else:
            cases = retrieve_similar_cases(db, brief, prev_trade_date=prev_td, limit=3, opening_day=td)
        top_30.append({**cand, "gate_passed": gv.gate_passed if gv and (version == "v5" or gv.layer1) else version == "v5", "veto_reasons": gv.veto_reasons if gv else [], "brief": brief, "similar_cases": cases})

    cal_map = extra["_calibration"]["adjustments"] if version == "v6" else get_latest_calibration_map(db,opening_day=td)
    market_ctx = {"trade_date": td, "emotion_stage": stage, "emotion_score": emo.get("emotion_score"), "index_regime": idx_regime, "zt_cnt": emo.get("zt_cnt"), "dt_cnt": emo.get("dt_cnt"), "seal_rate": emo.get("seal_rate")}
    # Run dual LLM only on top 15 to bound latency/tokens; candidates 16..30 get deterministic quant scoring
    run_dual_ai = run_dual_ai and is_live_today and is_frozen and _cst_now().time()<time(9,30)
    scored_head = asyncio.run(
        score_candidates_dual_async(
            db, top_30[:15], trade_date=td, market_ctx=market_ctx, calibration_map=cal_map,
            samples=samples if run_dual_ai else 1, is_live_today=is_live_today if run_dual_ai else False,
            settings=cfg,
        )
    )
    scored_tail = (
        asyncio.run(
            score_candidates_dual_async(
                db, top_30[15:], trade_date=td, market_ctx=market_ctx, calibration_map=cal_map,
                samples=1, is_live_today=False, settings=cfg,
            )
        )
        if len(top_30) > 15
        else []
    )
    scored_top = scored_head + scored_tail
    for cand in scored_top:
        if version == "v6":
            cand["verdict_tier"] = qualify_v6_verdict(cand)
        elif cand.get("verdict_tier") == "CORE_MEAT" and observation_only(cand):
            cand["verdict_tier"] = "WATCH"
    scored_bellwethers = [
        {**b, **({"strategy_id": "locked_limit", "strategy_tags": ["locked_limit"]}
                if version == "v6" else {"strategy_tags": ["auction_hunter"]}), "gate_passed": True, "veto_reasons": [], "dual_ai_prob": 0.0, "dual_ai_raw": 0.0, "pro_score": 0.0, "k3_risk": 0.0, "dual_veto": False, "verdict_tier": "LOCKED_LIMIT", **LOCKED_DISPLAY}
        for b in bellwethers[:10]
    ]
    matched_symbols = {r["symbol"] for r in auc_rows}
    return {
        "trade_date": td, "is_frozen": is_frozen, "emotion": emo, "themes": sec_res["themes"],
        "candidates": scored_top, "bellwethers": scored_bellwethers, "engine_mode": matrix_engine(scored_top),
        "theme_members": [
            {"symbol": sym, "theme_code": code, "theme_name": name}
            for sym, pairs in sec_res["sym_themes"].items()
            if sym in matched_symbols
            for code, name in pairs if code in sec_res["theme_scores"]
        ],
        **auction_context(auc_rows), **extra,
    }


def run_0925_auction_pipeline(
    db: DuckDBClient,
    settings: Settings | None = None,
    *,
    trade_date: str | None = None,
    is_frozen: bool = True,
    run_dual_ai: bool = True,
    samples: int = 3,
) -> dict[str, Any]:
    from .stage_runner import run_manual_pipeline

    return run_manual_pipeline(db, settings, trade_date, is_frozen, run_dual_ai, samples)
