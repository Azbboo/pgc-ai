"""09:20 / 09:25 Call-Auction Pipeline Execution & Persistence Service."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.auction.active_params import (
    filter_auction_candidates_by_params,
    load_active_auction_params,
)
from app.domains.auction.calibration_service import get_latest_calibration_map
from app.domains.auction.sector_members_helper import (
    load_prev_context_map,
    load_theme_members_for_date,
    parse_fd_seal_amounts,
)
from app.domains.market.directory_service import get_latest_real_trade_date, normalize_symbol
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.call_auction import (
    build_8dim_stock_brief,
    compute_sector_strength_v3,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    evaluate_seal_state,
    retrieve_similar_cases,
    score_auction_hunter_candidates,
    score_candidates_dual_async,
)
from app.engines.unified_selection import evaluate_unified_batch
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _cst_now() -> datetime:
    return datetime.now(UTC) + timedelta(hours=8)


def _resolve_target_trade_date(db: DuckDBClient, cfg: Settings, trade_date: str | None = None) -> str:
    if trade_date:
        return trade_date[:10]
    if cfg.has_meoz_api_key():
        try:
            return get_latest_real_trade_date(cfg)[:10]
        except Exception:
            pass
    for tbl in ("daily_auction", "screener_daily_snapshot", "market_emotion_daily"):
        val = db.fetch_scalar(f"SELECT MAX(trade_date) FROM {tbl}")
        if val:
            return str(val)[:10]
    return _cst_now().date().isoformat()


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
        sym = normalize_symbol(str(r.get("symbol") or ""))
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


def _fetch_live_auction_inputs(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    *,
    persist_olap: bool,
    fetch_remote: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])
    fd_rows = db.fetchall_dicts("SELECT * FROM daily_auction_fd_frames WHERE trade_date = ?", [td])
    fd_map: dict[str, dict[str, Any]] = {str(r["symbol"]).upper(): dict(r) for r in fd_rows}
    kpl_members = load_theme_members_for_date(db, td)
    live_fallback_members: list[dict[str, Any]] = []
    burst_themes: list[dict[str, Any]] = []

    if fetch_remote and cfg.has_meoz_api_key():
        ad = get_meoz_adapter(cfg)
        try:
            remote_auc = ad.fetch_daily_auc(td, task_id=f"mtx-auc-{td}")
            if remote_auc:
                kp_map: dict[str, dict[str, Any]] = {}
                try:
                    for kr in ad.fetch_auc_kp(td, force_history=False, task_id=f"mtx-kp-{td}"):
                        s = normalize_symbol(str(kr.get("symbol") or ""))
                        if s:
                            kp_map[s] = kr
                            kp_s20, kp_s25 = parse_fd_seal_amounts(kr)
                            if kp_s20 > 0 or kp_s25 > 0:
                                entry = fd_map.setdefault(s, {"symbol": s, "ztwme_0920": 0.0, "ztwme_0925": 0.0})
                                if kp_s20 > 0 and safe_float(entry.get("ztwme_0920"), 0.0) <= 0:
                                    entry["ztwme_0920"] = kp_s20
                                if kp_s25 > 0:
                                    entry["ztwme_0925"] = kp_s25
                            raw_tnames = str(kr.get("theme_names_kpl") or "").strip()
                            if raw_tnames:
                                for tn in raw_tnames.split(","):
                                    tn_c = tn.strip()
                                    if tn_c:
                                        live_fallback_members.append({"theme_code": f"KPL_{tn_c}", "theme_name": tn_c, "symbol": s})
                except MeoZError:
                    pass
                nuke_syms: set[str] = set()
                try:
                    for dr in ad.fetch_auc_kp_down(td, task_id=f"mtx-dn-{td}"):
                        s = normalize_symbol(str(dr.get("symbol") or ""))
                        if s:
                            nuke_syms.add(s)
                except MeoZError:
                    pass

                merged_auc: list[dict[str, Any]] = []
                for r in remote_auc:
                    sym = normalize_symbol(str(r.get("symbol") or ""))
                    if not sym:
                        continue
                    kr = kp_map.get(sym, {})
                    buy = safe_float(kr.get("auc_buy") or kr.get("buy_amt") or kr.get("main_buy"), 0.0)
                    sell = safe_float(kr.get("auc_sell") or kr.get("sell_amt") or kr.get("main_sell"), 0.0)
                    net = safe_float(
                        kr.get("auc_net_amount") or kr.get("auc_net") or kr.get("net_amt") or kr.get("main_net"),
                        buy - sell,
                    )
                    merged_auc.append(
                        {
                            "symbol": sym,
                            "name": str(r.get("name") or kr.get("name") or sym)[:32],
                            "m_price": safe_float(r.get("m_price"), 0.0),
                            "auc_pct_chg": safe_float(r.get("auc_pct_chg"), 0.0),
                            "auc_amt": safe_float(r.get("auc_amt"), 0.0),
                            "auc_vol": safe_float(r.get("auc_vol"), 0.0),
                            "auc_vol_ratio": safe_float(r.get("auc_vol_ratio"), 0.0),
                            "auc_to_pre_vol_pct": safe_float(r.get("auc_to_pre_vol_pct"), 0.0),
                            "auc_to_pre_auc_vol_ratio": safe_float(r.get("auc_to_pre_auc_vol_ratio"), 0.0),
                            "auc_turnover_rate": safe_float(r.get("auc_turnover_rate"), 0.0),
                            "open_bid_pct": safe_float(r.get("open_bid_pct"), 0.0),
                            "auc_net": net,
                            "auc_buy": buy,
                            "auc_sell": sell,
                            "kp_nuke_flag": sym in nuke_syms,
                        }
                    )
                if merged_auc:
                    auc_rows = merged_auc

            try:
                for fr in ad.fetch_daily_auc_fd(td, task_id=f"mtx-fd-{td}"):
                    sym = normalize_symbol(str(fr.get("symbol") or ""))
                    if sym:
                        s20, s25 = parse_fd_seal_amounts(fr)
                        entry = fd_map.setdefault(sym, {"symbol": sym, "ztwme_0920": 0.0, "ztwme_0925": 0.0})
                        if s20 > 0 and safe_float(entry.get("ztwme_0920"), 0.0) <= 0:
                            entry["ztwme_0920"] = s20
                        if s25 > 0:
                            entry["ztwme_0925"] = s25
            except MeoZError:
                pass

            try:
                for tr in ad.fetch_theme_auc_kp(td, task_id=f"mtx-th-{td}"):
                    burst_themes.append(tr)
                    tcode = str(tr.get("theme_symbol") or tr.get("theme_code") or tr.get("code") or tr.get("theme_name") or "").strip()
                    tname = str(tr.get("theme_name") or tr.get("name") or tcode).strip()
                    for m in tr.get("symbols") or tr.get("stocks") or []:
                        sym = normalize_symbol(str(m.get("symbol") if isinstance(m, dict) else m))
                        if tcode and sym:
                            live_fallback_members.append({"theme_code": tcode, "theme_name": tname, "symbol": sym})
            except MeoZError:
                pass
        except MeoZError:
            pass
        finally:
            ad.close()

    if persist_olap and not getattr(db, "read_only", False) and auc_rows:
        d_obj = date.fromisoformat(td)
        db.executemany(
            """
            INSERT OR REPLACE INTO daily_auction
            (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol,
             auc_vol_ratio, auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio,
             auc_turnover_rate, open_bid_pct, auc_net, auc_buy, auc_sell, kp_nuke_flag)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    d_obj,
                    r["symbol"],
                    str(r.get("name") or r["symbol"])[:32],
                    safe_float(r.get("m_price"), 0.0),
                    round(safe_float(r.get("auc_pct_chg"), 0.0), 3),
                    safe_float(r.get("auc_amt"), 0.0),
                    safe_float(r.get("auc_vol"), 0.0),
                    round(safe_float(r.get("auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_vol_pct"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_turnover_rate"), 0.0), 3),
                    round(safe_float(r.get("open_bid_pct"), 0.0), 3),
                    safe_float(r.get("auc_net"), 0.0),
                    safe_float(r.get("auc_buy"), 0.0),
                    safe_float(r.get("auc_sell"), 0.0),
                    bool(r.get("kp_nuke_flag")),
                )
                for r in auc_rows
            ],
        )
    return auc_rows, fd_map, kpl_members, live_fallback_members, burst_themes


def run_matrix_computation(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    *,
    is_frozen: bool,
    run_dual_ai: bool,
    samples: int,
    fetch_remote: bool = True,
) -> dict[str, Any]:
    emo = get_latest_market_emotion(db, trade_date=td)
    stage = str(emo.get("emotion_stage") or "ferment")
    idx_regime = str(emo.get("index_regime") or "NEUTRAL")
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

    val_map = {str(v["symbol"]): v for v in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, circ_mv_yi FROM daily_valuation WHERE trade_date = ?", [prev_td or td])}
    active_auc_params = load_active_auction_params(db)
    hunter_raw, bellwethers = score_auction_hunter_candidates(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map)
    hunter_buyable = filter_auction_candidates_by_params("auction_hunter", hunter_raw, active_auc_params.get("auction_hunter", {}), emotion_stage=stage)
    r08 = filter_auction_candidates_by_params("r08_weak_to_strong", eval_r08_weak_to_strong_auction(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage=stage), active_auc_params.get("r08_weak_to_strong", {}), emotion_stage=stage)
    r03 = filter_auction_candidates_by_params("r03_leader_relay", eval_r03_leader_relay_auction(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage=stage), active_auc_params.get("r03_leader_relay", {}), emotion_stage=stage)
    r09 = filter_auction_candidates_by_params("r09_anti_nuke", eval_r09_anti_nuke_auction(auc_rows, sector_result=sec_res, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage=stage, index_regime=idx_regime), active_auc_params.get("r09_anti_nuke", {}), emotion_stage=stage)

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

    merged_list = sorted(merged.values(), key=lambda x: (0 if "r08_weak_to_strong" in x["strategy_tags"] else 1, -safe_float(x["hunter_score"]), -safe_float(x["sector_score"])))
    gate_verdicts = evaluate_unified_batch(db, [{"symbol": x["symbol"], "base_score": x["hunter_score"]} for x in (merged_list[:30] + bellwethers[:10])], trade_date=td, settings=cfg)
    lhb_latest = {
        str(r["symbol"]).upper(): r
        for r in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, seat_profile, net_yi FROM intel_lhb_summary WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 200", [prev_td or td])
    }

    top_30: list[dict[str, Any]] = []
    for cand in merged_list[:30]:
        gv = gate_verdicts.get(cand["symbol"])
        safety_ctx = {"risk_level": gv.layer1.anomaly_risk, "dev_10d_pct": gv.layer1.dev_10d_pct, "room_to_trigger_pct": gv.layer1.room_to_trigger_pct} if gv and gv.layer1 else {}
        brief = build_8dim_stock_brief(db, cand, trade_date=td, prev_ctx=prev_ctx.get(cand["symbol"], {}), lhb_ctx=lhb_latest.get(cand["symbol"]), safety_ctx=safety_ctx, emotion_stage=stage)
        cases = retrieve_similar_cases(db, brief, prev_trade_date=prev_td or td, limit=3)
        top_30.append({**cand, "gate_passed": gv.gate_passed if gv else True, "veto_reasons": gv.veto_reasons if gv else [], "brief": brief, "similar_cases": cases})

    cal_map = get_latest_calibration_map(db)
    market_ctx = {"trade_date": td, "emotion_stage": stage, "emotion_score": emo.get("emotion_score", 50), "index_regime": idx_regime, "zt_cnt": emo.get("zt_cnt", 0), "dt_cnt": emo.get("dt_cnt", 0), "seal_rate": emo.get("seal_rate", 70.0)}
    # Run dual LLM only on top 15 to bound latency/tokens; candidates 16..30 get deterministic quant scoring
    scored_head = asyncio.run(
        score_candidates_dual_async(
            db, top_30[:15], trade_date=td, market_ctx=market_ctx, calibration_map=cal_map,
            samples=samples if run_dual_ai else 1, is_live_today=is_live_today if run_dual_ai else False,
            settings=cfg if run_dual_ai else Settings(llm_api_key=None),
        )
    )
    scored_tail = (
        asyncio.run(
            score_candidates_dual_async(
                db, top_30[15:], trade_date=td, market_ctx=market_ctx, calibration_map=cal_map,
                samples=1, is_live_today=False, settings=Settings(llm_api_key=None),
            )
        )
        if len(top_30) > 15
        else []
    )
    scored_top = scored_head + scored_tail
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
    res = run_matrix_computation(db, cfg, td, is_frozen=is_frozen, run_dual_ai=run_dual_ai, samples=samples)
    now = datetime.now(UTC).replace(tzinfo=None)
    d_obj = date.fromisoformat(td)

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
                safe_float(c.get("k3_risk"), 0.0), bool(c.get("dual_veto")), str(c.get("verdict_tier") or "WATCH"), bool(is_frozen), now, now,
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

    core_syms = [c["symbol"] for c in res["candidates"] if c.get("verdict_tier") == "CORE_MEAT"]
    if is_frozen:
        get_redis_runtime(cfg).publish_event(
            {"type": "auction_matrix_ready", "trade_date": td, "core_count": len(core_syms), "top_symbols": core_syms[:5], "ts": _cst_now().strftime("%H:%M:%S")},
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    return {"ok": True, "trade_date": td, "is_frozen": is_frozen, "candidate_count": len(res["candidates"]), "bellwether_count": len(res["bellwethers"]), "core_count": len(core_syms), "theme_count": len(res["themes"]), "engine_mode": res["engine_mode"]}
