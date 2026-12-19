"""Call-Auction Strategy Arena Evaluators (Weak-to-Strong, Auction Hunter, Leader Relay, Anti-Nuke)."""

from __future__ import annotations

from typing import Any

from app.engines.call_auction import (
    compute_sector_strength_v3,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    score_auction_hunter_candidates,
)
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _industry_zt_counts_on_date,
    _make_trade_levels,
)
from app.utils.math_safe import safe_float, safe_pct_change

from .auction_context import benchmark_regime, is_two_day_zt_reclaim, prior_board
from .selection import passes_dna, passes_hunter_sector
from .stock_dna import scan_dna


def _prepare_auction_inputs(ctx: EvalContext, *, hunter: bool = False) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    str,
]:
    bundle = ctx.bundle
    td = ctx.trade_date
    auc_map = bundle.auction_by_date.get(td) or {}
    if not auc_map or ctx.date_idx < 1:
        return [], {}, {}, {}, {}, {}, "NEUTRAL"

    prev_td = bundle.dates[ctx.date_idx - 1]
    prev_bars = bundle.bars_by_date.get(prev_td, [])
    prev_lims = bundle.limits_by_date.get(prev_td, {})
    prev_sec_zt = _industry_zt_counts_on_date(bundle, prev_td)

    derived, above = benchmark_regime(bundle, ctx.date_idx)
    prev_ctx: dict[str, dict[str, Any]] = {}
    for b in prev_bars:
        sym = str(b.get("symbol") or "").upper()
        if not sym or (not hunter and sym not in auc_map):
            continue
        lr = prev_lims.get(sym, {})
        ind = bundle.industry_map.get(sym, "A股")
        if hunter:
            # Keep the hunter inputs limited to the fields its original scorer uses.
            prev_ctx[sym] = {"industry": ind, "name": str(b.get("name") or sym),
                             "prev_amount_yi": safe_float(b.get("amount_yi")),
                             "prev_sector_zt": prev_sec_zt.get(ind, 0)}
            continue
        # The sector ranking still uses every auction row. Skip expensive history
        # construction only when even the configured cash floor is impossible.
        if safe_float(auc_map[sym].get("auc_amt")) < safe_float(ctx.params.get("min_auc_amt_yi")) * 1e8:
            continue
        state = prior_board(bundle, sym, ctx.date_idx)
        history = bundle.bars_by_sym.get(sym, {})
        closes = [
            safe_float(history[d].get("close"))
            for d in bundle.dates[max(0, ctx.date_idx - 11):ctx.date_idx] if d in history
        ]
        c_prev = safe_float(b.get("close"))
        ret_10d = safe_pct_change(c_prev, closes[0]) if closes else 0.0
        prev_ctx[sym] = {
            "name": str(b.get("name") or sym),
            "industry": ind,
            "prev_amount_yi": safe_float(b.get("amount_yi"), 0.0),
            **state,
            "dna": scan_dna(ctx, sym),
            "prev_hs300_above_ma10": above,
            "prev_first_time": str(lr.get("first_time") or ""),
            "prev_open_times": int(lr.get("open_times") or 0),
            "prev_two_day_zt_reclaim": is_two_day_zt_reclaim(bundle, sym, ctx.date_idx),
            "prev_sector_zt": prev_sec_zt.get(ind, 0),
            "ret_10d": round(ret_10d, 2),
        }

    # Membership is published after the close. Use one complete, dated snapshot.
    snapshots = bundle.symbol_themes_by_date
    kpl_members: list[dict[str, Any]] = []
    for day in sorted((d for d in snapshots if d <= prev_td), reverse=True):
        kpl_members = [
            {"symbol": sym, "theme_code": tc, "theme_name": tn}
            for sym, pairs in snapshots[day].items() for tc, tn in pairs
        ]
        if kpl_members:
            break

    auc_rows = list(auc_map.values())
    sector_result = compute_sector_strength_v3(auc_rows, kpl_members, is_live_today=False)
    fd_map = bundle.fd_frames_by_date.get(td) or {}
    valuation_map = bundle.valuation_by_date.get(prev_td) or {}
    day_bar_map = {str(b.get("symbol") or "").upper(): b for b in ctx.day_bars}
    index_regime = str((bundle.emotion_by_date.get(prev_td) or {}).get("index_regime") or "").upper()
    if index_regime in ("", "UNKNOWN"):
        index_regime = derived
    return auc_rows, sector_result, fd_map, prev_ctx, valuation_map, day_bar_map, index_regime


def _to_arena_pick(
    ctx: EvalContext,
    item: dict[str, Any],
    day_bar_map: dict[str, dict[str, Any]],
    *,
    quadrant_x: float,
    quadrant_y: float,
    sweet: bool,
    signal_tag: str,
    reason_brief: str,
) -> dict[str, Any]:
    sym = str(item["symbol"]).upper()
    bar = day_bar_map.get(sym, {})
    qfq_ratio = safe_float(bar.get("qfq_ratio"), 1.0)
    raw_mp = safe_float(item.get("m_price"), 0.0)
    open_p = round(raw_mp * qfq_ratio, 2) if raw_mp > 0 else round(safe_float(bar.get("open"), 0.0), 2)
    # Report the closing mark separately from the opening inputs used to rank picks.
    raw_close = safe_float(bar.get("close"))
    close_p = round(raw_close, 2) if raw_close > 0 else None
    dna = item.get("dna") or {}
    amt_yi, pct_chg = item["auc_amt_yi"], item["auc_pct_chg"]
    entry_price = open_p
    # Strictly causal: at 09:25 only t-1 closing MA5/MA10 are known (zero T+0 close lookahead)
    st = _compute_symbol_rolling_stats(ctx.bundle, sym, max(0, ctx.date_idx - 1))
    ma5 = safe_float(st.get("ma5"), entry_price)
    ma10 = safe_float(st.get("ma10"), entry_price)
    levels = _make_trade_levels(entry_price, ma5, ma10)
    ind = str(item.get("sector_name") or ctx.bundle.industry_map.get(sym, "A股"))
    score = round(safe_float(item.get("score") or item.get("hunter_score"), 65.0), 1)
    grade = str(item.get("hunter_grade") or ("S" if score >= 85 else ("A" if score >= 70 else "B")))

    note = "尾段砸盘，暂不列入核心候选。" if item.get("tail_hard_block") else reason_brief
    warning = str(item.get("tail_warning") or "").replace("60s", "60秒")
    return {
        "symbol": sym,
        "code": sym.split(".")[0],
        "name": str(item.get("name") or bar.get("name") or sym),
        "industry": ind,
        "price": entry_price,
        "pct_chg": pct_chg,
        "amount_yi": amt_yi,
        "score": score,
        "grade": grade,
        "emotion_stage": ctx.stage_key,
        "emotion_temp": ctx.temp,
        "sector_zt_count": int(ctx.ind_zt_map.get(ind, 0)),
        "signal_tag": warning or signal_tag,
        "reason_brief": note + (dna["dna_tag"] + "。" if dna else ""),
        "quadrant": {
            "x": round(quadrant_x, 2),
            "y": round(quadrant_y, 2),
            "size": round(max(0.2, safe_float(item.get("auc_amt_yi"), 0.2) * 10.0), 2),
            "sweet": sweet,
        },
        "factors": {
            **dna,
            **({key: item.get(key) for key in (
                "prev_boards", "prev_is_broken", "prev_was_duanban",
                "norm_auc", "circ_mv_yi", "auc_net_wan",
            )} if dna else {}),
            "tail_hard_block": bool(item.get("tail_hard_block")),
            "prev_sector_zt": item.get("prev_sector_zt"),
            "entry_mode": "AUCTION_OPEN",
            "entry_price": entry_price,
            "close_price": close_p,
            "auc_pct_chg": round(safe_float(item.get("auc_pct_chg"), 0.0), 2),
            "open_bid_pct": round(safe_float(item.get("open_bid_pct")), 2),
            "tail_pattern": str(item.get("tail_pattern") or ""),
            "auc_vol_ratio": round(safe_float(item.get("auc_vol_ratio"), 0.0), 2),
            "auc_to_pre_vol_pct": round(safe_float(item.get("auc_to_pre_vol_pct"), 0.0), 2),
            "sector_score": int(item.get("sector_score") or 10),
            "seal_state": str(item.get("seal_state") or "none"),
        },
        "levels": levels,
    }


def eval_auction_hunter(ctx: EvalContext) -> list[dict[str, Any]]:
    auc_rows, sector_result, fd_map, prev_ctx, val_map, bar_map, _ = _prepare_auction_inputs(ctx, hunter=True)
    if not auc_rows:
        return []
    min_score = safe_float(ctx.params.get("min_hunter_score"), 64.0)
    min_amt_yi = safe_float(ctx.params.get("min_auc_amt_yi"), 0.15)
    buyable, _ = score_auction_hunter_candidates(
        auc_rows,
        sector_result=sector_result,
        fd_map=fd_map,
        prev_ctx=prev_ctx,
        valuation_map=val_map,
        tick_features_map=ctx.bundle.auction_tick_features_by_date.get(ctx.trade_date) or {},
    )
    picks: list[dict[str, Any]] = []
    has_themes = bool(sector_result.get("sym_themes"))
    check_dna = "max_noodle_20d" in ctx.params or "max_scumbag_rate" in ctx.params
    for item in buyable:
        if safe_float(item["hunter_score"]) < min_score or safe_float(item["auc_amt_yi"]) < min_amt_yi:
            continue
        if check_dna:
            item["dna"] = scan_dna(ctx, item["symbol"])
            if not passes_dna(item["dna"], ctx.params):
                continue
        item["prev_sector_zt"] = prev_ctx.get(item["symbol"], {}).get("prev_sector_zt")
        if not passes_hunter_sector(item, ctx.params, has_themes):
            continue
        chg = safe_float(item["auc_pct_chg"])
        if item["m_price"] <= 0 and safe_float(bar_map.get(item["symbol"], {}).get("open")) <= 0:
            continue
        vr = safe_float(item["auc_vol_ratio"])
        picks.append(
            _to_arena_pick(
                ctx,
                item,
                bar_map,
                quadrant_x=vr,
                quadrant_y=chg,
                sweet=(2.0 <= vr <= 6.0 and 2.0 <= chg <= 5.5),
                signal_tag=f"竞价抢筹 {int(item['hunter_score'])}分 · 量比{vr:.1f}倍",
                reason_brief=(
                    f"竞价高开 {chg:+.2f}%，量比 {vr:.1f} 倍。暂无题材记录，需留意接力风险。"
                    if check_dna and not has_themes else
                    f"早盘处于主线抢筹甜区，竞价高开 {chg:+.2f}% 且量比 {vr:.1f} 倍放量承接，所属{item['sector_name']}题材强度 {item['sector_score']} 分。"
                ),
            )
        )
    return picks


def _evaluate_opening(ctx: EvalContext, sid: str) -> list[dict[str, Any]]:
    rows, sector, fd, prev, val, bars, regime = _prepare_auction_inputs(ctx)
    if not rows:
        return []
    options = dict(
        sector_result=sector, fd_map=fd, prev_ctx=prev, valuation_map=val,
        tick_features_map=ctx.bundle.auction_tick_features_by_date.get(ctx.trade_date) or {},
        emotion_stage=ctx.stage_key, params=ctx.params,
    )
    if sid == "r08_weak_to_strong":
        raw = eval_r08_weak_to_strong_auction(rows, **options)
        label, setup = "分歧弱转强", "昨日分歧后，竞价高开"
    elif sid == "r03_leader_relay":
        raw = eval_r03_leader_relay_auction(rows, **options)
        label, setup = "连板龙头接力", "连板股换手后，竞价温和高开"
    else:
        raw = eval_r09_anti_nuke_auction(rows, **options, index_regime=regime)
        label, setup = "断板低开承接", "昨日断板或炸板，观察低开反抽"
    picks = []
    for item in raw:
        chg, pv = item["auc_pct_chg"], item["auc_to_pre_vol_pct"]
        if item["m_price"] <= 0 and safe_float(bars.get(item["symbol"], {}).get("open")) <= 0:
            continue
        picks.append(_to_arena_pick(
            ctx, item, bars, quadrant_x=pv, quadrant_y=chg,
            sweet=not item.get("tail_hard_block") and item["hunter_grade"] != "B",
            signal_tag=f"{label} · 竞价{chg:+.2f}%",
            reason_brief=f"{setup}，竞价涨跌 {chg:+.2f}%，成交占昨量 {pv:.1f}%。",
        ))
    return picks


def eval_r08_weak_to_strong(ctx: EvalContext) -> list[dict[str, Any]]:
    return _evaluate_opening(ctx, "r08_weak_to_strong")


def eval_r03_leader_relay(ctx: EvalContext) -> list[dict[str, Any]]:
    return _evaluate_opening(ctx, "r03_leader_relay")


def eval_r09_anti_nuke(ctx: EvalContext) -> list[dict[str, Any]]:
    return _evaluate_opening(ctx, "r09_anti_nuke")
