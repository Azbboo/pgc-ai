"""09:20 / 09:25 Call-Auction Pipeline Execution & Persistence Service."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, time
from typing import Any

from duckdb import CatalogException

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.connectors.meoz_flagship import fetch_auction_tick_evolution_batch
from app.domains.auction.active_params import (
    filter_auction_candidates_by_params,
    load_active_auction_params,
)
from app.domains.auction.calibration_service import get_latest_calibration_map
from app.domains.auction.sector_members_helper import (
    load_prev_context_map,
    parse_fd_seal_amounts,
)
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.call_auction import (
    apply_tail_guard_to_candidate,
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
from app.engines.unified_selection import evaluate_unified_batch
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_symbol
from app.utils.math_safe import safe_float

from .input_rows import _fetch_live_auction_inputs
from .time_rules import (
    before,
    frozen_at_call,
    now_cn,
    opening_limit,
    prior_session,
    request_day,
    require_run_day,
    session_day,
)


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
        db.executemany(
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
        db.executemany(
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
        return {"trade_date": td, "is_frozen": is_frozen, "emotion": emo, "themes": [], "candidates": [], "bellwethers": [], "engine_mode": "量化规则视图"}

    if is_frozen and not getattr(db, "read_only", False) and fd_map:
        d_obj = date.fromisoformat(td)
        now = datetime.now(UTC).replace(tzinfo=None)
        fd_batch = []
        for sym, fr in fd_map.items():
            s20, s25 = safe_float(fr.get("ztwme_0920"), 0.0), safe_float(fr.get("ztwme_0925"), 0.0)
            st, _sc, fdr = evaluate_seal_state(s20, s25, prev_amount_yi=safe_float((prev_ctx.get(sym) or {}).get("prev_amount_yi"), 0.0))
            fd_batch.append((d_obj, sym, s20, s25, st, fdr, now))
        db.executemany(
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
        db.executemany(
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
        )

    val_map = {str(v["symbol"]): v for v in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, circ_mv_yi FROM daily_valuation WHERE trade_date = ?", [prev_td or before(td)])}
    active_auc_params = load_active_auction_params(db,archived=not is_live_today)
    hunter_raw, bellwethers = score_auction_hunter_candidates(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map)
    hunter_buyable = filter_auction_candidates_by_params("auction_hunter", hunter_raw, active_auc_params.get("auction_hunter", {}), emotion_stage=stage)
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

    symbols = list(dict.fromkeys(r["symbol"] for r in r08 + r03 + hunter_buyable + r09))
    tick_features = {}
    for start in range(0, len(symbols), 60):
        tick_features.update(_load_or_fetch_tick_features(
            db, cfg, td, symbols[start:start + 60], persist_olap=is_frozen,
            fetch_live_ticks=effective_fetch_ticks, is_live_today=is_live_today,
        ))
    r08 = rank_auction_candidates(r08, tick_features, 25)
    r03 = rank_auction_candidates(r03, tick_features, 20)
    r09 = rank_auction_candidates(r09, tick_features, 20)
    hunter_buyable = [apply_tail_guard_to_candidate(r, tick_features.get(r["symbol"])) for r in hunter_buyable]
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
        cases = retrieve_similar_cases(db, brief, prev_trade_date=prev_td, limit=3, opening_day=td)
        top_30.append({**cand, "gate_passed": gv.gate_passed if gv else True, "veto_reasons": gv.veto_reasons if gv else [], "brief": brief, "similar_cases": cases})

    cal_map = get_latest_calibration_map(db,opening_day=td)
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
        if cand.get("verdict_tier") == "CORE_MEAT" and observation_only(cand):
            cand["verdict_tier"] = "WATCH"
    scored_bellwethers = [
        {**b, "strategy_tags": ["auction_hunter"], "gate_passed": True, "veto_reasons": [], "dual_ai_prob": 0.0, "dual_ai_raw": 0.0, "pro_score": 0.0, "k3_risk": 0.0, "dual_veto": False, "verdict_tier": "LOCKED_LIMIT", "engine_mode": "一字封单风向标", "pro_thesis": "竞价已封死一字板，仅作板块高度风向标。", "risk_reason": "一字封死买不进，不占可买候选名额"}
        for b in bellwethers[:10]
    ]
    return {"trade_date": td, "is_frozen": is_frozen, "emotion": emo, "themes": sec_res["themes"], "candidates": scored_top, "bellwethers": scored_bellwethers, "engine_mode": scored_top[0]["engine_mode"] if scored_top else "量化规则视图"}


def run_0925_auction_pipeline(
    db: DuckDBClient,
    settings: Settings | None = None,
    *,
    trade_date: str | None = None,
    is_frozen: bool = True,
    run_dual_ai: bool = True,
    samples: int = 3,
) -> dict[str, Any]:
    """Run full 09:25 call-auction pipeline, persist OLTP tables, and publish WS alert."""
    if getattr(db, "read_only", False):
        return {"ok": False, "reason": "read_only"}
    cfg = settings or get_settings()
    td = _resolve_target_trade_date(db, cfg, trade_date)
    at=_cst_now()
    require_run_day(td, is_frozen, at)
    existing = db.fetchall_dicts("SELECT updated_at FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE",[td])
    if existing and any(frozen_at_call(td,r["updated_at"],at) for r in existing):
        return {"ok":True,"trade_date":td,"is_frozen":True,"message":"已保留竞价时确认的原始记录","unchanged":True}
    res = run_matrix_computation(db, cfg, td, is_frozen=is_frozen, run_dual_ai=run_dual_ai, samples=samples)
    now = datetime.now(UTC).replace(tzinfo=None)
    d_obj = date.fromisoformat(td)

    if not is_frozen:
        return {"ok": True, "trade_date":td,"is_frozen":False,"candidate_count":len(res["candidates"]),"message":"试盘仅供查看，未写入定格记录"}
    recorded=frozen_at_call(td,now,datetime.now(UTC))
    for c in list(res["candidates"]) + list(res["bellwethers"]):
        cid = f"auc_{td}_{c['symbol']}"
        db.execute(
            "DELETE FROM auction_candidates_daily WHERE candidate_id = ? OR (trade_date = ? AND symbol = ?)",
            [cid, d_obj, c["symbol"]],
        )
        db.execute(
            """
            INSERT INTO auction_candidates_daily
            (candidate_id, trade_date, symbol, name, strategy_tags_json, hunter_score, hunter_grade,
             sector_name, sector_score, peer_rank, seal_state, chg_risk_flag, gate_passed,
             veto_reasons_json, dual_ai_prob, dual_ai_raw, pro_score, k3_risk, dual_veto,
             verdict_tier, is_frozen, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                cid, d_obj, c["symbol"], c["name"][:64], json.dumps(c.get("strategy_tags") or [], ensure_ascii=False),
                safe_float(c.get("hunter_score"), 0.0), str(c.get("hunter_grade") or "B"), str(c.get("sector_name") or "")[:120],
                int(c.get("sector_score") or 10), int(c.get("peer_rank") or 99), str(c.get("seal_state") or "none"),
                bool(c.get("chg_risk_flag")), bool(c.get("gate_passed", True)), json.dumps(c.get("veto_reasons") or [], ensure_ascii=False),
                safe_float(c.get("dual_ai_prob"), 0.0), safe_float(c.get("dual_ai_raw"), 0.0), safe_float(c.get("pro_score"), 0.0),
                safe_float(c.get("k3_risk"), 0.0), bool(c.get("dual_veto")), str(c.get("verdict_tier") or "WATCH"), recorded, now, now,
            ],
        )
        tp = c.get("trace_payload")
        if isinstance(tp, dict):
            tid = f"trc_{td}_{c['symbol']}"
            db.execute(
                "DELETE FROM auction_ai_score_traces WHERE trace_id = ? OR (trade_date = ? AND symbol = ?)",
                [tid, d_obj, c["symbol"]],
            )
            db.execute(
                """
                INSERT INTO auction_ai_score_traces
                (trace_id, trade_date, symbol, briefs_json, market_ctx_json, fewshot_ids_json,
                 pro_samples_json, k3_samples_json, pro_median, k3_median, band_adjust,
                 ai_raw, ai_prob, model_routing_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    tid, d_obj, c["symbol"],
                    json.dumps(tp.get("briefs_json") or {}, ensure_ascii=False), json.dumps(tp.get("market_ctx_json") or {}, ensure_ascii=False),
                    json.dumps(tp.get("fewshot_ids_json") or [], ensure_ascii=False), json.dumps(tp.get("pro_samples_json") or [], ensure_ascii=False),
                    json.dumps(tp.get("k3_samples_json") or [], ensure_ascii=False), safe_float(tp.get("pro_median"), 0.0),
                    safe_float(tp.get("k3_median"), 0.0), safe_float(tp.get("band_adjust"), 0.0), safe_float(tp.get("ai_raw"), 0.0),
                    safe_float(tp.get("ai_prob"), 0.0), json.dumps(tp.get("model_routing_json") or {}, ensure_ascii=False), now,
                ],
            )

    core_syms = [c["symbol"] for c in res["candidates"] if c.get("verdict_tier") == "CORE_MEAT" and not observation_only(c)]
    if recorded and (res["candidates"] or res["bellwethers"]):
        get_redis_runtime(cfg).publish_event(
            {"type": "auction_matrix_ready", "trade_date": td, "core_count": len(core_syms), "top_symbols": core_syms[:5], "ts": _cst_now().strftime("%H:%M:%S")},
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    return {"ok": True, "trade_date": td, "is_frozen": recorded and bool(res["candidates"] or res["bellwethers"]), "message": "暂无符合条件的竞价记录" if not (res["candidates"] or res["bellwethers"]) else ("竞价已定格" if recorded else "已按历史资料复算，保留与原始记录的区别"), "candidate_count": len(res["candidates"]), "bellwether_count": len(res["bellwethers"]), "core_count": len(core_syms), "theme_count": len(res["themes"]), "engine_mode": res["engine_mode"]}
