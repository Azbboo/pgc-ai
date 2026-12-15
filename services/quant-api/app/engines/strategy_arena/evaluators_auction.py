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
    _compute_pre_10d_pct,
    _compute_symbol_rolling_stats,
    _industry_zt_counts_on_date,
    _make_trade_levels,
)
from app.utils.math_safe import safe_float


def _prepare_auction_inputs(ctx: EvalContext) -> tuple[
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

    prev_ctx: dict[str, dict[str, Any]] = {}
    for b in prev_bars:
        sym = str(b.get("symbol") or "").upper()
        if not sym:
            continue
        lr = prev_lims.get(sym, {})
        ind = bundle.industry_map.get(sym, "A股")
        st = _compute_symbol_rolling_stats(bundle, sym, ctx.date_idx - 1)
        prev_bars_seq = [
            bundle.bars_by_sym.get(sym, {}).get(d, {})
            for d in bundle.dates[max(0, ctx.date_idx - 11) : ctx.date_idx]
            if d in bundle.bars_by_sym.get(sym, {})
        ]
        ret_10d = _compute_pre_10d_pct(prev_bars_seq, safe_float(st.get("trend_5d_pct"), 0.0))
        is_u = lr.get("limit_type") == "u"
        prev_broken = bool(is_u and lr.get("is_break"))
        prev_boards = int(lr.get("limit_times") or 0) if (is_u and not prev_broken) else 0
        c_prev = safe_float(b.get("close"), 0.0)
        ma5 = safe_float(st.get("ma5"), c_prev)
        prev_ctx[sym] = {
            "name": str(b.get("name") or sym),
            "industry": ind,
            "prev_amount_yi": safe_float(b.get("amount_yi"), 0.0),
            "prev_boards": prev_boards,
            "prev_is_broken": prev_broken,
            "prev_first_time": str(lr.get("first_time") or ""),
            "prev_open_times": int(lr.get("open_times") or 0),
            "prev_two_day_zt_reclaim": bool(
                c_prev >= ma5 and safe_float(b.get("pct_chg"), 0.0) > 1.5 and prev_boards >= 1
            ),
            "prev_sector_zt": prev_sec_zt.get(ind, 0),
            "ret_10d": round(ret_10d, 2),
        }

    kpl_members: list[dict[str, Any]] = []
    for sym, pairs in (bundle.symbol_themes_by_date.get(td) or {}).items():
        for tc, tn in pairs:
            kpl_members.append({"symbol": sym, "theme_code": tc, "theme_name": tn})

    auc_rows = list(auc_map.values())
    sector_result = compute_sector_strength_v3(auc_rows, kpl_members, is_live_today=False)
    fd_map = bundle.fd_frames_by_date.get(td) or {}
    valuation_map = bundle.valuation_by_date.get(td) or {}
    day_bar_map = {str(b.get("symbol") or "").upper(): b for b in ctx.day_bars}
    index_regime = str((bundle.emotion_by_date.get(td) or {}).get("index_regime") or "NEUTRAL")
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
    close_p = round(safe_float(bar.get("close") or open_p, 0.0), 2)
    entry_price = open_p if open_p > 0 else close_p
    pct_chg = round(safe_float(bar.get("pct_chg"), item.get("auc_pct_chg", 0.0)), 2)
    amt_yi = round(safe_float(bar.get("amount_yi"), item.get("auc_amt_yi", 0.0)), 2)
    # Strictly causal: at 09:25 only t-1 closing MA5/MA10 are known (zero T+0 close lookahead)
    st = _compute_symbol_rolling_stats(ctx.bundle, sym, max(0, ctx.date_idx - 1))
    ma5 = safe_float(st.get("ma5"), entry_price)
    ma10 = safe_float(st.get("ma10"), entry_price)
    levels = _make_trade_levels(entry_price, ma5, ma10)
    ind = str(item.get("sector_name") or ctx.bundle.industry_map.get(sym, "A股"))
    score = round(safe_float(item.get("score") or item.get("hunter_score"), 65.0), 1)
    grade = str(item.get("hunter_grade") or ("S" if score >= 85 else ("A" if score >= 70 else "B")))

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
        "signal_tag": item.get("tail_warning") or signal_tag,
        "reason_brief": "尾段砸盘，暂不列入核心候选。" if item.get("tail_hard_block") else reason_brief,
        "quadrant": {
            "x": round(quadrant_x, 2),
            "y": round(quadrant_y, 2),
            "size": round(max(0.2, safe_float(item.get("auc_amt_yi"), 0.2) * 10.0), 2),
            "sweet": sweet,
        },
        "factors": {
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


def eval_r08_weak_to_strong(ctx: EvalContext) -> list[dict[str, Any]]:
    auc_rows, sector_result, fd_map, prev_ctx, val_map, bar_map, _ = _prepare_auction_inputs(ctx)
    if not auc_rows:
        return []
    min_sec = int(ctx.params.get("min_sector_score", 14))
    min_amt_yi = safe_float(ctx.params.get("min_auc_amt_yi"), 0.3)
    min_pv = safe_float(ctx.params.get("min_pv_pct"), 4.0)
    raw = eval_r08_weak_to_strong_auction(
        auc_rows,
        sector_result=sector_result,
        fd_map=fd_map,
        prev_ctx=prev_ctx,
        valuation_map=val_map,
        tick_features_map=ctx.bundle.auction_tick_features_by_date.get(ctx.trade_date) or {},
        emotion_stage=ctx.stage_key,
    )
    picks: list[dict[str, Any]] = []
    for item in raw:
        if int(item["sector_score"]) < min_sec or safe_float(item["auc_amt_yi"]) < min_amt_yi or safe_float(item["auc_to_pre_vol_pct"]) < min_pv:
            continue
        chg = safe_float(item["auc_pct_chg"])
        pv = safe_float(item["auc_to_pre_vol_pct"])
        picks.append(
            _to_arena_pick(
                ctx,
                item,
                bar_map,
                quadrant_x=pv,
                quadrant_y=chg,
                sweet=(4.0 <= pv <= 12.0 and 1.0 <= chg <= 4.5),
                signal_tag=f"分歧弱转强 · 竞价{chg:+.2f}% · 占昨量{pv:.1f}%",
                reason_brief=f"昨日分歧换手后今日早盘主动转强高开 {chg:+.2f}%，竞价成交达昨日 {pv:.1f}%，所属{item['sector_name']}主线承接有力。",
            )
        )
    return picks


def eval_auction_hunter(ctx: EvalContext) -> list[dict[str, Any]]:
    auc_rows, sector_result, fd_map, prev_ctx, val_map, bar_map, _ = _prepare_auction_inputs(ctx)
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
    for item in buyable:
        if safe_float(item["hunter_score"]) < min_score or safe_float(item["auc_amt_yi"]) < min_amt_yi:
            continue
        chg = safe_float(item["auc_pct_chg"])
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
                reason_brief=f"早盘处于主线抢筹甜区，竞价高开 {chg:+.2f}% 且量比 {vr:.1f} 倍放量承接，所属{item['sector_name']}题材强度 {item['sector_score']} 分。",
            )
        )
    return picks


def eval_r03_leader_relay(ctx: EvalContext) -> list[dict[str, Any]]:
    auc_rows, sector_result, fd_map, prev_ctx, val_map, bar_map, _ = _prepare_auction_inputs(ctx)
    if not auc_rows:
        return []
    min_pv = safe_float(ctx.params.get("min_pv_pct"), 3.0)
    raw = eval_r03_leader_relay_auction(
        auc_rows,
        sector_result=sector_result,
        fd_map=fd_map,
        prev_ctx=prev_ctx,
        valuation_map=val_map,
        tick_features_map=ctx.bundle.auction_tick_features_by_date.get(ctx.trade_date) or {},
        emotion_stage=ctx.stage_key,
    )
    picks: list[dict[str, Any]] = []
    for item in raw:
        pv = safe_float(item["auc_to_pre_vol_pct"])
        if pv < min_pv:
            continue
        chg = safe_float(item["auc_pct_chg"])
        picks.append(
            _to_arena_pick(
                ctx,
                item,
                bar_map,
                quadrant_x=pv,
                quadrant_y=chg,
                sweet=(3.0 <= pv <= 10.0 and 1.0 <= chg <= 4.5),
                signal_tag=f"连板龙头接力 · 竞价{chg:+.2f}%",
                reason_brief=f"昨日主线连板龙头今日温和红开 {chg:+.2f}%，早盘量能承接占昨量 {pv:.1f}%，未透支溢价具备换手接力空间。",
            )
        )
    return picks


def eval_r09_anti_nuke(ctx: EvalContext) -> list[dict[str, Any]]:
    auc_rows, sector_result, fd_map, prev_ctx, val_map, bar_map, index_regime = _prepare_auction_inputs(ctx)
    if not auc_rows:
        return []
    min_amt_yi = safe_float(ctx.params.get("min_auc_amt_yi"), 0.2)
    min_pv = safe_float(ctx.params.get("min_pv_pct"), 1.5)
    raw = eval_r09_anti_nuke_auction(
        auc_rows,
        sector_result=sector_result,
        fd_map=fd_map,
        prev_ctx=prev_ctx,
        valuation_map=val_map,
        tick_features_map=ctx.bundle.auction_tick_features_by_date.get(ctx.trade_date) or {},
        emotion_stage=ctx.stage_key,
        index_regime=index_regime,
    )
    picks: list[dict[str, Any]] = []
    for item in raw:
        pv = safe_float(item["auc_to_pre_vol_pct"])
        if safe_float(item["auc_amt_yi"]) < min_amt_yi or pv < min_pv:
            continue
        chg = safe_float(item["auc_pct_chg"])
        picks.append(
            _to_arena_pick(
                ctx,
                item,
                bar_map,
                quadrant_x=pv,
                quadrant_y=chg,
                sweet=(1.8 <= pv <= 8.0 and -6.5 <= chg <= -1.8),
                signal_tag=f"断板低开承接 · 竞价{chg:+.2f}%",
                reason_brief=f"昨日大面炸板后今日低开 {chg:+.2f}% 充分释放抛压，竞价主动承接占昨量 {pv:.1f}%，处于非弱势环境反抽修复窗。",
            )
        )
    return picks
