"""UnifiedSelectionEngine entrypoint converging all stock selection & grading flows."""

from __future__ import annotations

import json
from typing import Any

from app.config import Settings
from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.domains.market.emotion_service import get_latest_market_emotion
from app.domains.market.sessions import prior_session
from app.domains.review.seat_analytics_service import get_cached_trader_winrate_map
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.domains.sector.super_sectors import normalize_theme_key, resolve_super_sector_for_industry
from app.engines.unified_selection.gate import evaluate_layer1_gate
from app.engines.unified_selection.models import UnifiedSelectionVerdict
from app.engines.unified_selection.scorer import build_layer3_overlay, compute_layer2_objective
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import clamp


def _safe_fetchall(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    try:
        return db.fetchall_dicts(sql, params)
    except Exception:
        return []


def _grade_from_score(objective_score: float, *, gate_passed: bool, allow_new_buy: bool) -> str:
    if not gate_passed:
        return "AVOID"
    if objective_score >= 82.0 and allow_new_buy:
        return "S"
    if objective_score >= 68.0:
        return "A"
    if objective_score >= 52.0:
        return "B"
    return "AVOID"


def evaluate_unified_stock(
    db: DuckDBClient,
    symbol: str,
    *,
    base_score: float,
    trade_date: str | None = None,
    user_id: str = "",
    catalyst_stance: str = "",
    strategy_track: str = "SHORT_TERM",
    preloaded_ctx: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> UnifiedSelectionVerdict:
    """Evaluate a single stock through Layer-1 Gate -> Layer-2 Objective -> Layer-3 Live Overlay."""
    sym = str(symbol or "").upper()
    track = "TREND_ROTATION" if str(strategy_track or "").upper() == "TREND_ROTATION" else "SHORT_TERM"
    ctx = preloaded_ctx or {}
    emo = ctx.get("emotion") or get_latest_market_emotion(db, trade_date=trade_date)
    td = str(trade_date or emo.get("trade_date") or "")[:10]

    anom_map = ctx.get("anomaly_map")
    lhb_summary_map = ctx.get("lhb_summary_map")
    lhb_seats_map = ctx.get("lhb_seats_map")
    fund_risk_map = ctx.get("fundamental_risk_map")
    cap_flow_map = ctx.get("capital_flow_map")
    sector_by_sym = ctx.get("sector_by_sym")
    sector_row = sector_by_sym.get(sym) if isinstance(sector_by_sym, dict) else ctx.get("sector_ctx")

    gate = evaluate_layer1_gate(
        db,
        sym,
        base_score=float(base_score),
        trade_date=td or None,
        catalyst_stance=catalyst_stance,
        strategy_track=track,
        emotion_ctx=emo,
        anomaly_ctx=anom_map.get(sym) if isinstance(anom_map, dict) else None,
        lhb_ctx=lhb_summary_map.get(sym) if isinstance(lhb_summary_map, dict) else None,
        fundamental_risk_ctx=fund_risk_map.get(sym) if isinstance(fund_risk_map, dict) else None,
        benchmark_ctx=ctx.get("benchmark_ctx"),
        sector_ctx=sector_row,
    )

    sw_map = ctx.get("seat_winrate_map")
    if sw_map is None:
        try:
            sw_map = get_cached_trader_winrate_map(db, days=30, settings=settings)
        except Exception:
            sw_map = {}

    etf_net_5d = sector_row.get("etf_net_5d_yi") if (sector_row or {}).get("has_etf_5d") else None
    layer2 = compute_layer2_objective(
        db,
        sym,
        trade_date=td,
        strategy_track=track,
        sym_themes_map=ctx.get("sym_themes_map"),
        theme_flow_map=ctx.get("theme_flow_map"),
        lhb_seats_rows=lhb_seats_map.get(sym) if isinstance(lhb_seats_map, dict) else None,
        lhb_summary_row=lhb_summary_map.get(sym) if isinstance(lhb_summary_map, dict) else None,
        seat_winrate_map=sw_map,
        capital_flow_row=cap_flow_map.get(sym, {}) if isinstance(cap_flow_map, dict) else None,
        etf_net_5d_yi=etf_net_5d,
        sector_row=sector_row,
    )

    total_l2 = (
        layer2.theme_flow_bonus
        + layer2.lhb_winrate_bonus
        + layer2.inst_northbound_bonus
        + layer2.capital_etf_bonus
        + layer2.sector_resonance_bonus
    )
    obj_score = round(clamp(float(base_score) + total_l2, 0.0, 100.0), 1)
    if not gate.gate_passed:
        obj_score = min(obj_score, 45.0)
    final_grade = _grade_from_score(obj_score, gate_passed=gate.gate_passed, allow_new_buy=gate.allow_new_buy)

    layer3 = build_layer3_overlay(
        db,
        sym,
        trade_date=td,
        user_id=user_id,
        news_rows=ctx.get("news_rows"),
    )

    warnings = list(gate.veto_reasons)
    if track == "SHORT_TERM" and gate.fundamental_warnings:
        warnings.extend(f"基本面提示：{w}" for w in gate.fundamental_warnings)
    if layer3.personal_memory_alerts:
        warnings.extend(layer3.personal_memory_alerts)

    return UnifiedSelectionVerdict(
        symbol=sym,
        trade_date=td,
        base_score=round(float(base_score), 1),
        objective_score=obj_score,
        final_grade=final_grade,
        gate_passed=gate.gate_passed,
        allow_new_buy=gate.allow_new_buy,
        position_cap_pct=gate.position_cap_pct,
        veto_reasons=list(gate.veto_reasons),
        layer1=gate,
        layer2=layer2,
        layer3=layer3,
        warnings=warnings,
        strategy_track=track,
        fundamental_warnings=list(gate.fundamental_warnings),
    )


def evaluate_unified_batch(
    db: DuckDBClient,
    items: list[dict[str, Any]],
    *,
    trade_date: str | None = None,
    user_id: str = "",
    strategy_track: str = "SHORT_TERM",
    settings: Settings | None = None,
    point_in_time: bool = False,
    decision_phase: str = "close",
) -> dict[str, UnifiedSelectionVerdict]:
    """Batch-evaluate candidates with shared preloaded OLAP/Redis context (zero N+1 queries)."""
    if not items:
        return {}
    # Bound the shared tables and all per-symbol fallbacks by the same published session.
    if decision_phase in {"auction", "intraday"}:
        trade_date = prior_session(trade_date) if trade_date else None
        if not trade_date:
            return {}
        point_in_time = True
    emo = get_latest_market_emotion(db, trade_date=trade_date)
    td = str(trade_date or emo.get("trade_date") or "")[:10]

    # Preload latest LHB summary & seats up to td
    lhb_summary_map: dict[str, dict[str, Any]] = {}
    lhb_seats_map: dict[str, list[dict[str, Any]]] = {}
    anomaly_map: dict[str, dict[str, Any]] = {}
    theme_flow_map: dict[str, dict[str, Any]] = {}
    sym_themes_map: dict[str, list[tuple[str, str]]] = {}
    news_rows: list[dict[str, Any]] = []

    if td:
        for lr in db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol, seat_profile, net_yi
            FROM (
                SELECT symbol, seat_profile, net_yi,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
                FROM intel_lhb_summary
                WHERE trade_date <= ?
            ) t
            WHERE rn = 1
            """,
            [td],
        ):
            lhb_summary_map[str(lr["symbol"])] = lr

        for sr in db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol, side, seat_category, hot_money_tag
            FROM intel_lhb_seats
            WHERE trade_date = (SELECT MAX(trade_date) FROM intel_lhb_seats WHERE trade_date <= ?)
            ORDER BY seat_idx ASC
            """,
            [td],
        ):
            lhb_seats_map.setdefault(str(sr["symbol"]), []).append(sr)

        for ar in db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol, risk_level, dev_10d_pct, room_to_trigger_pct
            FROM (
                SELECT symbol, risk_level, dev_10d_pct, room_to_trigger_pct,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
                FROM intel_anomaly_watch
                WHERE trade_date <= ?
            ) t
            WHERE rn = 1
            """,
            [td],
        ):
            anomaly_map[str(ar["symbol"])] = ar

        for tf in db.fetchall_dicts(
            "SELECT theme_code, theme_name, above_ma10, mf_net_yi FROM theme_daily_flow WHERE trade_date = ?",
            [td],
        ):
            theme_flow_map[str(tf["theme_code"])] = tf
            nk = normalize_theme_key(str(tf.get("theme_name") or ""))
            if nk:
                theme_flow_map.setdefault(f"NAME:{nk}", tf)

        seen_sym_themes: dict[str, set[tuple[str, str]]] = {}
        for smr in db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol, sector_code, sector_name
            FROM sector_member_map
            WHERE trade_date = ? AND level IN ('CONCEPT', 'INDUSTRY')
            """,
            [td],
        ):
            s_key = str(smr["symbol"])
            pair = (str(smr["sector_code"]), str(smr.get("sector_name") or smr["sector_code"]))
            if pair not in seen_sym_themes.setdefault(s_key, set()):
                seen_sym_themes[s_key].add(pair)
                sym_themes_map.setdefault(s_key, []).append(pair)

        kpl_rows = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, theme_code, theme_name FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date = ?",
            [td],
        )
        if kpl_rows:
            for kr in kpl_rows:
                s_key = str(kr["symbol"])
                pair = (str(kr["theme_code"]), str(kr.get("theme_name") or kr["theme_code"]))
                if pair not in seen_sym_themes.setdefault(s_key, set()):
                    seen_sym_themes[s_key].add(pair)
                    sym_themes_map.setdefault(s_key, []).append(pair)
        elif not sym_themes_map:
            mem_rows = db.fetchall_dicts(
                "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
                [td],
            )
            short_to_fulls: dict[str, list[str]] = {}
            for it in items:
                full_s = str(it.get("symbol") or "").upper()
                if full_s:
                    short_to_fulls.setdefault(full_s.split(".")[0], []).append(full_s)
            for mr in mem_rows:
                try:
                    syms = json.loads(str(mr.get("symbols_json") or "[]"))
                except Exception:
                    syms = []
                tcode = str(mr["theme_symbol"])
                for s in syms:
                    s_short = str(s).upper().split(".")[0]
                    for full_s in short_to_fulls.get(s_short, []):
                        sym_themes_map.setdefault(full_s, []).append((tcode, tcode))

        news_rows = db.fetchall_dicts(
            """
            SELECT title, symbols_json, sentiment_tag
            FROM intel_catalyst_news
            WHERE trade_date <= ?
            ORDER BY trade_date DESC, pub_time DESC
            LIMIT 80
            """,
            [td],
        )

    # Preload ADR-007 wide tables (fundamental risk, capital flow, benchmarks, super-sector resonance)
    fundamental_risk_map: dict[str, dict[str, Any]] = {}
    capital_flow_map: dict[str, dict[str, Any]] = {}
    benchmark_ctx: dict[str, dict[str, Any]] = {}
    sector_by_sym: dict[str, dict[str, Any]] = {}
    if td:
        for fr in _safe_fetchall(
            db,
            """
            SELECT UPPER(symbol) AS symbol, forecast_type, forecast_profit_min_pct,
                   is_st_official, is_suspended, major_risk_flag, risk_tags_json
            FROM (
                SELECT symbol, forecast_type, forecast_profit_min_pct,
                       is_st_official, is_suspended, major_risk_flag, risk_tags_json,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY as_of_date DESC) AS rn
                FROM stock_fundamental_risk
                WHERE as_of_date <= ?
            ) t
            WHERE rn = 1
            """,
            [td],
        ):
            fundamental_risk_map[str(fr["symbol"])] = fr

        for cf in _safe_fetchall(
            db,
            f"""
            SELECT UPPER(symbol) AS symbol, {CLEAN_MAIN_NET_SQL} AS main_net_yi, amount_yi, northbound_net_yi, margin_net_buy_yi
            FROM stock_capital_flow_daily f LEFT JOIN screener_daily_snapshot s USING(trade_date,symbol)
            WHERE trade_date = ?
            """,
            [td],
        ):
            capital_flow_map[str(cf["symbol"])] = cf

        for bm in _safe_fetchall(
            db,
            """
            SELECT UPPER(symbol) AS symbol, close, ma20, pct_chg
            FROM index_benchmark_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM index_benchmark_daily WHERE trade_date <= ?)
              AND UPPER(symbol) IN ('000300.SH', '000905.SH')
            """,
            [td],
        ):
            benchmark_ctx[str(bm["symbol"])] = bm

        sec_rows = _safe_fetchall(
            db,
            f"""
            SELECT level, sector_code, sector_name, rs_1d_pct, rs_5d_pct, etf_net_5d_yi,
                   etf_net_5d_yi IS NOT NULL AS has_etf_5d,
                   resonance_score, lifecycle_stage
            FROM sector_universe_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM sector_universe_daily WHERE trade_date <= ?)
              AND level = 'SUPER' AND {CAUSAL_SECTOR_SQL}
            """,
            [td],
        )
        super_by_code = {str(r["sector_code"]): r for r in sec_rows}
        if super_by_code:
            for sm in _safe_fetchall(
                db,
                """
                SELECT UPPER(symbol) AS symbol, sector_code
                FROM sector_member_map
                WHERE trade_date = (SELECT MAX(trade_date) FROM sector_member_map WHERE trade_date <= ?)
                  AND level = 'SUPER'
                """,
                [td],
            ):
                sc = str(sm["sector_code"])
                if sc in super_by_code:
                    sector_by_sym[str(sm["symbol"])] = super_by_code[sc]
            # Fallback via stock_directory.industry for symbols not yet materialized in sector_member_map
            missing_syms = [
                str(it.get("symbol") or "").upper()
                for it in items
                if str(it.get("symbol") or "").upper() and str(it.get("symbol") or "").upper() not in sector_by_sym
            ]
            if missing_syms and not point_in_time:
                for dr in _safe_fetchall(
                    db,
                    "SELECT UPPER(symbol) AS symbol, COALESCE(industry, '') AS industry FROM stock_directory",
                ):
                    s = str(dr["symbol"])
                    if s not in sector_by_sym:
                        sup = resolve_super_sector_for_industry(str(dr.get("industry") or ""))
                        sup_id = sup[0] if sup else ""
                        if sup_id and sup_id in super_by_code:
                            sector_by_sym[s] = super_by_code[sup_id]

    try:
        sw_map = {} if point_in_time else get_cached_trader_winrate_map(db, days=30, settings=settings)
    except Exception:
        sw_map = {}

    ctx = {
        "emotion": emo,
        "anomaly_map": anomaly_map,
        "lhb_summary_map": lhb_summary_map,
        "lhb_seats_map": lhb_seats_map,
        "theme_flow_map": theme_flow_map,
        "sym_themes_map": sym_themes_map,
        "seat_winrate_map": sw_map,
        "news_rows": news_rows,
        "fundamental_risk_map": fundamental_risk_map,
        "capital_flow_map": capital_flow_map,
        "benchmark_ctx": benchmark_ctx,
        "sector_by_sym": sector_by_sym,
    }

    verdicts: dict[str, UnifiedSelectionVerdict] = {}
    for it in items:
        sym = str(it.get("symbol") or "").upper()
        if not sym or sym in verdicts:
            continue
        raw_score = float(it.get("base_score") or it.get("score") or 65.0)
        it_track = str(it.get("strategy_track") or strategy_track or "SHORT_TERM")
        verdicts[sym] = evaluate_unified_stock(
            db,
            sym,
            base_score=raw_score,
            trade_date=td or None,
            user_id=user_id,
            catalyst_stance=str(it.get("catalyst_stance") or ""),
            strategy_track=it_track,
            preloaded_ctx=ctx,
            settings=settings,
        )
    return verdicts
