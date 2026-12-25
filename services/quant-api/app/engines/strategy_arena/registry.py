"""Pluggable strategy registry dispatching evaluate_strategy_on_date cleanly."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.domains.sector.super_sectors import normalize_theme_key
from app.domains.strategy.intraday_projection import passes_early_raw_amount_floor
from app.engines.strategy_arena.as_of import on_date
from app.engines.strategy_arena.evaluators_auction import (
    eval_auction_hunter,
    eval_r03_leader_relay,
    eval_r08_weak_to_strong,
    eval_r09_anti_nuke,
)
from app.engines.strategy_arena.evaluators_breakout import (
    eval_first_board,
    eval_first_board_pullback,
    eval_vol_breakout,
)
from app.engines.strategy_arena.evaluators_momentum import (
    eval_broken_board_rebound,
    eval_hotmoney_resonance,
    eval_mainline_leader_dip,
    eval_weak_to_strong,
)
from app.engines.strategy_arena.evaluators_structure import (
    eval_breakout_pullback_vcp,
    eval_chan_structure_buy,
)
from app.engines.strategy_arena.evaluators_trend import (
    eval_inst_vcp_breakout,
    eval_sector_resonance_trend,
)
from app.engines.strategy_arena.evaluators_trend_defensive import (
    eval_consumer_dividend_rotation,
    eval_trend_core_dip_v2,
)
from app.engines.strategy_arena.exit_risk import capped_support, effective_hard_stop_pct, signal_atr_fraction
from app.engines.strategy_arena.exit_simulator import get_exit_profile
from app.engines.strategy_arena.models import (
    AUCTION_STRATEGY_IDS,
    STRATEGY_BY_ID,
    EvalContext,
    MarketHistoryBundle,
    _industry_break_counts_on_date,
    _industry_zt_counts_on_date,
    derive_emotion_stage_from_pulse,
    get_strategy_track,
    is_excluded_new_or_st_stock,
)
from app.engines.strategy_arena.observed import main_flow, market_break_rate
from app.engines.strategy_arena.selection import legacy_rules
from app.engines.strategy_arena.signal_prices import decision_prices, original
from app.utils.math_safe import safe_float

STRATEGY_EVALUATORS: dict[str, Callable[[EvalContext], list[dict[str, Any]]]] = {
    "chan_structure_buy": eval_chan_structure_buy,
    "breakout_pullback_vcp": eval_breakout_pullback_vcp,
    "vol_breakout": eval_vol_breakout,
    "first_board": eval_first_board,
    "first_board_pullback": eval_first_board_pullback,
    "mainline_leader_dip": eval_mainline_leader_dip,
    "weak_to_strong": eval_weak_to_strong,
    "hotmoney_resonance": eval_hotmoney_resonance,
    "broken_board_rebound": eval_broken_board_rebound,
    "r08_weak_to_strong": eval_r08_weak_to_strong,
    "auction_hunter": eval_auction_hunter,
    "r03_leader_relay": eval_r03_leader_relay,
    "r09_anti_nuke": eval_r09_anti_nuke,
    "sector_resonance_trend": eval_sector_resonance_trend,
    "inst_vcp_breakout": eval_inst_vcp_breakout,
    "trend_core_dip_v2": eval_trend_core_dip_v2,
    "consumer_dividend_rotation": eval_consumer_dividend_rotation,
}


def evaluate_strategy_on_date(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    trade_date: str,
    *,
    limit: int = 45,
) -> list[dict[str, Any]]:
    """Run one registered strategy deterministically on `trade_date` using ONLY data `<= trade_date`."""
    date_idx = bundle.date_to_idx.get(trade_date)
    if date_idx is None:
        return []

    if not params and strategy_id in STRATEGY_BY_ID:
        params = STRATEGY_BY_ID[strategy_id]["default_params"]
    auction = strategy_id in AUCTION_STRATEGY_IDS or params.get("entry_mode") == "AUCTION_OPEN"
    if auction and date_idx == 0:
        return []
    if not bundle.bars_by_date.get(trade_date) and not (auction and bundle.auction_by_date.get(trade_date)):
        return []

    asof_idx = date_idx - int(auction)
    asof = bundle.dates[asof_idx]
    bundle = decision_prices(bundle, asof)
    day_bars = bundle.bars_by_date.get(trade_date, [])
    original_rules = strategy_id in {"auction_hunter", "first_board", "broken_board_rebound", "hotmoney_resonance"}
    if original_rules and trade_date in bundle.intraday_fallbacks:
        bundle = replace(bundle, **bundle.intraday_fallbacks[trade_date])
    if original_rules and not auction and day_bars and day_bars[0].get("is_volume_projected"):
        # Existing intraday strategies consume observed turnover only.
        day_bars = [{**b, "vol": b["raw_vol"], "amount_yi": b["raw_amount_yi"]} for b in day_bars]
        histories = dict(bundle.bars_by_sym)
        for b in day_bars:
            sym = b["symbol"]
            histories[sym] = {**histories.get(sym, {}), trade_date: b}
        bundle = replace(bundle, bars_by_sym=histories, bars_by_date={**bundle.bars_by_date, trade_date: day_bars})

    pulse = bundle.pulse_by_date.get(asof)
    prev_pulse = bundle.pulse_by_date.get(bundle.dates[asof_idx - 1]) if asof_idx > 0 else None
    emo_row = bundle.emotion_by_date.get(asof)
    if emo_row and emo_row.get("emotion_stage"):
        stage_key = str(emo_row["emotion_stage"])
        temp = int(emo_row["emotion_score"]) if emo_row.get("emotion_score") is not None else None
    else:
        stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

    track = get_strategy_track(strategy_id)
    blocked_stages = set(params.get("blocked_stages") or [])
    # Trend-rotation track exempts short-term `ebb` blanket veto so high-to-low switches survive
    if track != "TREND_ROTATION" and stage_key in blocked_stages:
        return []
    if track == "TREND_ROTATION" and stage_key in (blocked_stages - {"ebb", "ice"}):
        return []

    evaluator = STRATEGY_EVALUATORS.get(strategy_id)
    if evaluator is None:
        return []

    bundle = on_date(bundle, asof)
    lims_today = bundle.limits_by_date.get(asof, {})
    live_brk = market_break_rate(bundle, asof)

    ctx = EvalContext(
        bundle=bundle,
        params=params,
        trade_date=trade_date,
        date_idx=date_idx,
        day_bars=day_bars,
        stage_key=stage_key,
        temp=temp,
        lims_today=lims_today,
        ind_zt_map=_industry_zt_counts_on_date(bundle, asof),
        max_meta_pct=int(params.get("max_meta_pct", 70)),
        ind_break_map=_industry_break_counts_on_date(bundle, asof),
        market_break_rate=live_brk,
        dna_cache=bundle.scan_dna_cache if bundle.scan_dna_cache is not None else {},
    )
    picks = [p for p in evaluator(ctx) if not is_excluded_new_or_st_stock(str(p.get("name") or ""))]
    if params.get("_soft_score") and picks:
        from .evaluators_trend import is_trend_fundamental_mine

        # A turnover board can be observable even when a simulated close order cannot fill.
        picks = [p for p in picks if not is_trend_fundamental_mine(bundle, p["symbol"])]
    if not auction and picks:
        min_amt = safe_float(params.get("min_amount_yi"), 0.0)
        if min_amt > 0.0:
            picks = [
                p
                for p in picks
                if passes_early_raw_amount_floor(
                    bundle.bars_by_sym.get(str(p.get("symbol") or "").upper(), {}).get(trade_date),
                    min_amt,
                )
            ]

    # Layer-2 objective theme-flow, capital-flow & four-dim sector resonance feedback
    tflow_today = {} if auction else bundle.theme_flow_by_date.get(trade_date, {})
    sym_themes_today = {} if auction else bundle.symbol_themes_by_date.get(trade_date, {})
    su_today = {} if auction else bundle.sector_universe_by_date.get(trade_date, {})
    sym_secs_today = {} if auction else bundle.symbol_sectors_by_date.get(trade_date, {})
    cf_today = {} if auction else bundle.capital_flow_by_date.get(trade_date, {})
    profile = get_exit_profile(strategy_id)
    dynamic = profile.mode == "split_trail" and not legacy_rules(strategy_id, params)
    for p in picks:
        p.setdefault("strategy_track", track)
        if "insufficient_history" in p:
            p["factors"]["insufficient_history"] = bool(p["insufficient_history"])
        sym = str(p.get("symbol") or "").upper()
        if (bundle.industry_map.get(sym) or "").strip() in {"", "A股", "其他", "未知", "--", "未分类"}:
            p["sector_zt_count"] = None
            p["industry"] = "未分类"
        elif not lims_today:
            p["sector_zt_count"] = None
        if auction:
            # Closing fund flows and sector rankings cannot influence 09:25 ranking.
            p["sector_zt_count"] = p["factors"].get("prev_sector_zt")
            p["factors"]["main_net_yi"] = None
            continue
        bonus = 0.0
        if tflow_today and sym_themes_today:
            for tcode, tname in sym_themes_today.get(sym, []):
                raw_code = str(tcode).removeprefix("KPL:").removeprefix("IND:")
                nk = normalize_theme_key(tname)
                tf = (
                    tflow_today.get(tcode)
                    or tflow_today.get(raw_code)
                    or (tflow_today.get(f"NAME:{nk}") if nk else None)
                )
                if tf and bool(tf.get("above_ma10")) and safe_float(tf.get("mf_net_yi"), 0.0) > 0:
                    bonus = max(bonus, 4.0 if safe_float(tf.get("mf_net_yi"), 0.0) >= 5.0 else 2.5)
        if su_today and sym_secs_today:
            for sitem in sym_secs_today.get(sym, []):
                if str(sitem.get("level") or "").upper() == "SUPER":
                    srow = su_today.get(f"SUPER:{sitem.get('sector_code')}")
                    if srow:
                        st = str(srow.get("lifecycle_stage") or "").upper()
                        if st == "EMERGING":
                            bonus += 3.5 if track == "TREND_ROTATION" else 2.0
                        elif st == "FERMENTING":
                            bonus += 2.5 if track == "TREND_ROTATION" else 1.5
                        elif st == "CROWDED":
                            bonus -= 3.0
                    break
        factors = p.setdefault("factors", {})
        if dynamic:
            # Archive support in signal-date units, independent of the later settlement horizon.
            bar = bundle.bars_by_sym.get(sym, {}).get(trade_date) or {}
            if profile.use_close_struct_stop and "struct_low" in factors:
                factors["struct_low"] = capped_support(factors["struct_low"], safe_float(original(bar).get("close")))
            atr = signal_atr_fraction(bundle, sym, date_idx)
            factors["atr_14_pct"] = atr * 100 if atr > 0 else None
            stop = effective_hard_stop_pct(profile.hard_stop_pct, atr, sym)
            if stop > profile.hard_stop_pct and p.get("levels"):
                levels = p["levels"]
                mid = (levels["strike_low"] + levels["strike_high"]) / 2
                levels["stop_price"] = round(p["price"] * (1 - stop), 2)
                levels["rr_ratio"] = round(max(0, levels["target_price"] - mid) / max(.01, mid - levels["stop_price"]), 2)
        net = factors.get("main_net_yi") if "mf_ratio" in factors else main_flow(cf_today.get(sym), p.get("amount_yi"))
        # Freeze the actual cross-strategy evidence with the pick, before any archive is written.
        factors["main_net_yi"] = net
        if net is not None and net >= 0.4:
            bonus += 2.0
        if bonus != 0.0 and not params.get("_soft_score"):
            p["score"] = round(max(35.0, min(99.0, safe_float(p.get("score"), 60.0) + bonus)), 1)
            p["grade"] = "S" if p["score"] >= 82 else ("A" if p["score"] >= 68 else "B")

    # The hunter finalizer already ordered by tail, score, sector, unrounded yuan and symbol.
    # Its projection only has rounded amounts. Keep the original order through filtering and slicing.
    if strategy_id != "auction_hunter":
        picks.sort(key=lambda x: (bool(x.get("factors", {}).get("tail_hard_block")), -x["score"], -x["amount_yi"], x["symbol"]))
    if params.get("require_leadership"):
        limit = min(limit, int(params["max_daily_picks"]), 4)
    for idx, p in enumerate(picks[:limit], start=1):
        p["rank_idx"] = idx
    return picks[:limit]


def ranked_scan(
    bundle: MarketHistoryBundle, day: str, versions: dict[str, dict[str, Any]],
    history, *, evaluate=evaluate_strategy_on_date, display: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """Keep the native scorer for matrix consumers and archived rule sets."""
    from .scoring import score_day
    from .upgrades import LEGACY_V1_PARAMS

    cache = bundle.eval_cache
    # Caller-owned dictionaries have no market binding. Keep these scans local,
    # including when the caller supplies a populated cache from an earlier scan.
    valid = (bundle.scan_dna_cache is None and not bundle.decision_anchor
             and cache.accepts(bundle) and bundle.limits_by_date is cache.limits)
    dna = cache.dna_cache if valid else {}
    scan = replace(bundle, scan_dna_cache=dna)
    native, ranked = {}, {}
    contexts = {}
    for sid, version in versions.items():
        params = dict(version.get("params") or STRATEGY_BY_ID.get(sid, {}).get("default_params") or {})
        legacy = sid in LEGACY_V1_PARAMS and (
            version.get("version_tag") == "v1.0" or params.get("_exit_version_tag") == "v1.0"
            or (legacy_rules(sid, params) if sid != "first_board" else params == LEGACY_V1_PARAMS[sid])
        )
        if display:
            # Observation shows protected signals too. Backtests keep the strategy's own vetoes.
            params.update(blocked_stages=[], max_market_break_rate=100.)
        if not legacy:
            params["_soft_score"] = True
        idx = bundle.date_to_idx.get(day, -1) - int(sid in AUCTION_STRATEGY_IDS or params.get("entry_mode") == "AUCTION_OPEN")
        if idx not in contexts:
            context = decision_prices(scan, bundle.dates[idx]) if idx >= 0 else scan
            contexts[idx] = on_date(context, bundle.dates[idx]) if idx >= 0 and not scan.intraday_fallbacks else context
        picks = evaluate(contexts[idx], sid, params, day, limit=48)
        if params.get("entry_mode"):
            for pick in picks:
                pick.setdefault("factors", {}).setdefault("entry_mode", params["entry_mode"])
        if legacy:
            native[sid] = picks
        else:
            ranked[sid] = picks
    if ranked and day in scan.date_to_idx:
        score_day(scan, day, ranked, history)
    return {sid: native.get(sid, ranked.get(sid, [])) for sid in versions}
