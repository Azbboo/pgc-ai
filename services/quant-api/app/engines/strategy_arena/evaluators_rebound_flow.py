"""Versioned leaderboard and broken-board rules."""


from __future__ import annotations

from typing import Any

from app.engines.call_auction.tail_guard import compute_tail_score_adjustment
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_float, safe_pct_change

from .auction_context import prior_board
from .board_scale import daily_scale
from .selection import passes_dna
from .stock_dna import scan_dna


def eval_hotmoney_resonance(ctx: EvalContext) -> list[dict[str, Any]]:
    if ctx.params.get("entry_mode") == "NEXT_OPEN":
        return _verified_resonance(ctx)
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    min_net_yi = safe_float(params.get("min_net_yi"), 0.2)
    max_hot_rank = int(params.get("max_hot_rank", 50))
    min_amt = safe_float(params.get("min_amount_yi"), 2.5)
    exclude_lasa = bool(params.get("exclude_lasa", True))

    published = bundle.dates[date_idx - 1] if date_idx else ""
    lhb_today = bundle.lhb_by_date.get(published, {})
    hot_today = bundle.hot_by_date.get(published, {})
    # If historical day lacks LHB cache (only recent days cached), use high-conviction capital proxy from real volume + early board + strong liquidity
    has_lhb_day = len(lhb_today) > 0

    if has_lhb_day:
        for bar in day_bars:
            name = str(bar.get("name") or "")
            if "ST" in name.upper() or "退" in name:
                continue
            sym = str(bar["symbol"])
            amt = safe_float(bar["amount_yi"])
            c = safe_float(bar["close"])
            pct = safe_float(bar["pct_chg"])
            if amt < min_amt or c <= 0:
                continue

            lhb = lhb_today.get(sym)
            hot = hot_today.get(sym)
            lp = lims_today.get(sym)
            st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
            ind = bundle.industry_map.get(sym, "A股")
            sec_zt = ind_zt_map.get(ind, 0)

            if not lhb and not hot:
                continue
            if lhb:
                profile_str = str(lhb.get("seat_profile") or "")
                if exclude_lasa and ("拉萨" in profile_str or "散户" in profile_str or "套壳" in profile_str):
                    continue
                net_yi = safe_float(lhb.get("net_yi"), 0.0)
                if net_yi < min_net_yi:
                    continue
            else:
                net_yi = 0.0
                # Must have rising hot rank and bullish momentum
                rk = int(hot.get("rank_num") or 999)
                if rk > max_hot_rank or pct < 2.0 or (hot.get("rank_change") or 0) <= 0:
                    continue

            boards = int(lp["limit_times"]) if (lp and lp.get("limit_type") == "u" and not lp.get("is_break")) else 0
            drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 8.0), consec_boards=boards)
            if drv.meta_pct > max_meta_pct:
                continue

            rk = int(hot.get("rank_num") or 0) if hot else 0
            rk_chg = int(hot.get("rank_change") or 0) if hot else 0
            profile_lbl = str(lhb.get("seat_profile") or "主力合力流入") if lhb else "高人气资金共振"

            score = 60.0
            if lhb:
                score += 18.0
                if "机构" in profile_lbl or "游资" in profile_lbl:
                    score += 8.0
            elif lp and not lp.get("is_break"):
                score += 14.0
            if 0 < rk <= 15 and rk_chg > 0:
                score += 10.0
            elif 0 < rk <= 3 and pct > 8.5 and boards >= 3:
                score -= 10.0  # Penalize extreme crowding at high board
            score += min(8.0, net_yi * 4.0)
            score += min(6.0, sec_zt * 2.0)
            score = round(clamp(score, 40.0, 98.0), 1)
            grade = "S" if score >= 82 else ("A" if score >= 70 else "B")

            ma5 = safe_float(st.get("ma5"), c)
            ma10 = safe_float(st.get("ma10"), c)
            levels = _make_trade_levels(c, ma5, ma10)
            sweet = score >= 72.0 and (1.0 <= pct <= 10.5)
            rk_txt = f"人气#{rk}（升{rk_chg}位）" if rk > 0 else f"成交{amt:.1f}亿"
            reason_txt = (
                f"{profile_lbl}（净买 {net_yi:+.2f} 亿），{rk_txt}，无拉萨散户接盘与玄学泡沫，属高辨识度资金共振标的。"
                if lhb
                else f"{profile_lbl}，{rk_txt}，资金人气形成合力，无拉萨散户接盘与玄学泡沫。"
            )

            picks.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": name,
                    "industry": ind,
                    "price": round(c, 2),
                    "pct_chg": round(pct, 2),
                    "amount_yi": round(amt, 2),
                    "score": score,
                    "grade": grade,
                    "emotion_stage": stage_key,
                    "emotion_temp": temp,
                    "sector_zt_count": sec_zt,
                    "signal_tag": f"{profile_lbl} · 净买{net_yi:+.2f}亿" if lhb else f"{profile_lbl} · {rk_txt}",
                    "reason_brief": reason_txt,
                    "quadrant": {"x": round(max(net_yi, amt * 0.04), 2), "y": round(pct, 2), "size": round(max(amt, net_yi * 10.0), 2), "sweet": sweet},
                    "factors": {"net_yi": net_yi, "hot_rank": rk, "seat_profile": profile_lbl, "sector_zt": sec_zt, "meta_pct": drv.meta_pct},
                    "levels": levels,
                }
            )

    return picks


def eval_broken_board_rebound(ctx: EvalContext) -> list[dict[str, Any]]:
    if ctx.params.get("entry_mode") == "AUCTION_OPEN":
        return _red_open(ctx)
    # Archived v1 and v2 used the closing bar.
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct

    if date_idx < 1:
        return []

    min_open_pct = safe_float(params.get("min_open_pct"), 1.5)
    max_open_pct = safe_float(params.get("max_open_pct"), 8.5)
    min_break_pct = safe_float(params.get("min_break_day_pct"), -3.0)
    min_pre_boards = int(params.get("min_pre_boards", 1))
    min_1b_sector_zt = int(params.get("min_1b_sector_zt", 0))
    min_1b_amount_yi = safe_float(params.get("min_1b_amount_yi"), 0.0)
    max_gain_10d = safe_float(params.get("max_gain_10d_pct"), 999.0)
    min_amt = safe_float(params.get("min_amount_yi"), 1.8)

    prev_td = bundle.dates[date_idx - 1]
    prev_lims = bundle.limits_by_date.get(prev_td, {})
    prev2_td = bundle.dates[date_idx - 2] if date_idx >= 2 else ""
    prev2_lims = bundle.limits_by_date.get(prev2_td, {}) if prev2_td else {}

    picks: list[dict[str, Any]] = []
    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        amt = safe_float(bar["amount_yi"])
        o = safe_float(bar["open"])
        c = safe_float(bar["close"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or o <= 0 or c <= 0:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        prev_bar = st.get("prev_bar")
        if not prev_bar:
            continue
        prev_close = safe_float(prev_bar.get("close"), 0.0)
        if prev_close <= 0:
            continue

        # Check if yesterday (prev_td) was a broken-board day:
        # Either sealed ZT on t-2 and NOT sealed ZT on t-1, OR intraday broken ZT on t-1
        lp_prev = prev_lims.get(sym)
        lp_prev2 = prev2_lims.get(sym)
        was_sealed_prev = bool(lp_prev and lp_prev.get("limit_type") == "u" and not lp_prev.get("is_break"))
        if was_sealed_prev:
            continue
        was_zhban_prev = bool(lp_prev and lp_prev.get("limit_type") == "u" and lp_prev.get("is_break"))
        was_zt_prev2 = bool(lp_prev2 and lp_prev2.get("limit_type") == "u" and not lp_prev2.get("is_break"))
        if not (was_zt_prev2 or was_zhban_prev):
            continue

        pre_boards = int(lp_prev2.get("limit_times") or 1) if was_zt_prev2 else max(1, int((lp_prev or {}).get("limit_times") or 1))
        if pre_boards < min_pre_boards:
            continue

        break_day_pct = round(safe_float(prev_bar.get("pct_chg"), 0.0), 2)
        if break_day_pct < min_break_pct:
            continue

        open_pct = round(safe_pct_change(o, prev_close, 0.0), 2)
        if not (min_open_pct <= open_pct <= max_open_pct):
            continue

        gain_10d = safe_float(st.get("pre_10d_pct"), 0.0)
        if gain_10d > max_gain_10d:
            continue

        vm = safe_float(st.get("vol_mult_5d"), 1.0)
        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        if pre_boards == 1 and (sec_zt < min_1b_sector_zt or amt < min_1b_amount_yi):
            continue

        drv = attribute_stock_drivers(
            symbol=sym,
            name=name,
            has_hard_tech_orders=(sec_zt >= 2 or amt >= 5.0),
            consec_boards=pre_boards,
        )
        if drv.meta_pct > max_meta_pct:
            continue

        # Score aligned with 279-day anti-consensus empirical curve (sweet spot +1.5%~+4.5%)
        score = 54.0
        if pre_boards == 2:
            score += 18.0
        elif pre_boards >= 3:
            score += 14.0
        else:
            score += 5.0

        if 1.5 <= open_pct <= 4.5:
            score += 14.0
        elif (1.2 <= open_pct < 1.5) or (4.5 < open_pct <= 5.5):
            score += 7.0
        else:
            score -= 6.0

        if c > o:
            score += 8.0
        else:
            score -= 4.0

        if was_zhban_prev and break_day_pct >= 0.0:
            score += 6.0
        elif break_day_pct >= 0.0:
            score += 3.0

        score += min(8.0, sec_zt * 2.5)
        if drv.meta_pct >= 50:
            score -= 10.0
        score = round(clamp(score, 40.0, 98.0), 1)
        grade = "S" if score >= 80 else ("A" if score >= 68 else "B")
        sweet = (1.5 <= open_pct <= 4.5) and (pre_boards >= 2 or sec_zt >= 2)

        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        levels = _make_trade_levels(c, ma5, ma10)
        shape_lbl = f"昨{pre_boards}板炸板红" if (was_zhban_prev and break_day_pct >= 0) else f"昨{pre_boards}板断({break_day_pct:+.1f}%)"

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": round(pct, 2),
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": stage_key,
                "emotion_temp": temp,
                "sector_zt_count": sec_zt,
                "signal_tag": f"{shape_lbl} · 红开{open_pct:+.1f}%",
                "reason_brief": f"{shape_lbl}后今日温和红开 {open_pct:+.2f}%（避开 >5.5% 一致高开与10日异动红线，量比 {vm:.2f} 倍），属高胜率断板弱转强反包结构。",
                "quadrant": {"x": open_pct, "y": break_day_pct, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    "open_pct": open_pct,
                    "break_day_pct": break_day_pct,
                    "pre_boards": pre_boards,
                    "was_zhban": was_zhban_prev,
                    "gain_10d_pct": gain_10d,
                    "vol_mult": vm,
                    "sector_zt": sec_zt,
                    "meta_pct": drv.meta_pct,
                },
                "levels": levels,
            }
        )

    return picks


def _verified_resonance(ctx: EvalContext) -> list[dict[str, Any]]:
    p = ctx.params
    picks = []
    for sym, profile in ctx.bundle.seat_profiles_by_date.get(ctx.trade_date, {}).items():
        if any(profile[key] for key in ("has_fake_inst", "has_lasa_crowd", "has_quant_dominant", "is_buy1_solo")):
            continue
        inst, hot = profile["high_inst_net_yi"], profile["high_hot_net_yi"]
        joint = hot > 0 and profile["high_hot_cnt"] > 0 and inst + hot >= p["min_net_yi"]
        streak = profile["inst_3d_days"] >= 2 and profile["inst_3d_net_yi"] >= p["min_net_yi"]
        if inst <= 0 or not (joint or streak):
            continue
        st = _compute_symbol_rolling_stats(ctx.bundle, sym, ctx.date_idx)
        bar = st.get("cur") or {}
        c, amt = safe_float(bar.get("close")), safe_float(bar.get("amount_yi"))
        if st.get("trade_date") != ctx.trade_date or c <= 0 or amt < p["min_amount_yi"]:
            continue
        prev = st["prev_bars"]
        if len(prev) < 10 or safe_pct_change(c, prev[-10]["close"]) >= p["max_gain_10d_pct"] * daily_scale(sym):
            continue
        dna = scan_dna(ctx, sym, scale_mode="auction")
        if not passes_dna(dna, p, scale_mode="auction"):
            continue
        ind = ctx.bundle.industry_map.get(sym, "未分类")
        assists = ctx.ind_zt_map.get(ind, 0)
        driver = attribute_stock_drivers(symbol=sym, name=bar["name"], has_hard_tech_orders=assists >= 2 or amt >= 8,
                                         consec_boards=int(ctx.lims_today.get(sym, {}).get("limit_times") or 0))
        if driver.meta_pct > ctx.max_meta_pct:
            continue
        label = "机构游资共振" if joint else f"机构连续{profile['inst_3d_days']}日净买"
        detail = f"游资净买 {hot:.2f} 亿" if joint else f"近三日机构合计净买 {profile['inst_3d_net_yi']:.2f} 亿"
        score = round(min(98, 65 + joint * 6 + streak * 5 + min(10, inst * 5) + dna["dna_score"] / 8), 1)
        pct = safe_float(bar.get("pct_chg"))
        picks.append(dict(
            symbol=sym, code=sym.split(".")[0], name=bar["name"], industry=ind, price=round(c, 2),
            pct_chg=pct, amount_yi=amt, score=score, grade="S" if score >= 82 else "A",
            emotion_stage=ctx.stage_key, emotion_temp=ctx.temp, sector_zt_count=assists,
            signal_tag=label + " · 次日开盘买点",
            reason_brief=f"{label}，今日机构净买 {inst:.2f} 亿，{detail}。榜后等次日开盘，一字涨停不买。",
            factors={**profile, **dna, "entry_mode": "NEXT_OPEN", "meta_pct": driver.meta_pct},
            quadrant=dict(x=round(inst + hot, 2), y=pct, size=amt, sweet=joint and streak),
            levels=_make_trade_levels(c, st["ma5"], st["ma10"]),
        ))
    return picks


def _red_open(ctx: EvalContext) -> list[dict[str, Any]]:
    """Only yesterday's published context and the uncrossing print can affect the ranking."""
    b, i, td, p = ctx.bundle, ctx.date_idx, ctx.trade_date, ctx.params
    if i < 1:
        return []
    prev = b.dates[i - 1]
    opening = {bar["symbol"]: bar for bar in ctx.day_bars}
    picks = []
    for sym, auc in b.auction_by_date.get(td, {}).items():
        amount = safe_float(auc.get("auc_amt")) / 1e8
        if amount < p["min_auc_amt_yi"]:
            continue
        history = b.bars_by_sym.get(sym, {})
        yesterday = history.get(prev, {})
        prev_amt = safe_float(yesterday.get("amount_yi"))
        break_pct = safe_float(yesterday.get("pct_chg"))
        if prev_amt < p["min_amount_yi"] or break_pct < p["min_break_day_pct"]:
            continue
        state = prior_board(b, sym, i)
        if not state["prev_was_duanban"]:
            continue
        lp = b.limits_by_date.get(b.dates[i - 2], {}).get(sym, {}) if i >= 2 else {}
        boards = int(lp.get("limit_times") or 1) if not lp.get("is_break") else 1
        ind = b.industry_map.get(sym, "未分类")
        assists = ctx.ind_zt_map.get(ind, 0)
        if boards < p["min_pre_boards"] or (boards == 1 and (
            prev_amt < p["min_1b_amount_yi"] or (ctx.ind_zt_map and assists < p["min_1b_sector_zt"])
        )):
            continue
        bar = opening.get(sym, {})
        price = safe_float(auc.get("m_price")) or safe_float(bar.get("raw_open", bar.get("open")))
        pct = safe_float(auc.get("auc_pct_chg"), safe_pct_change(price, yesterday.get("close")))
        if price <= 0 or not p["min_open_pct"] <= pct <= p["max_open_pct"]:
            continue
        tail = b.auction_tick_features_by_date.get(td, {}).get(sym)
        adjustment, blocked, _ = compute_tail_score_adjustment(tail)
        if blocked or (tail or {}).get("late_smash_zt"):
            continue
        st = _compute_symbol_rolling_stats(b, sym, i - 1)
        prev_bars = st["prev_bars"]
        if len(prev_bars) < 10 or safe_pct_change(yesterday["close"], prev_bars[-10]["close"]) >= p["max_gain_10d_pct"]:
            continue
        dna = scan_dna(ctx, sym, scale_mode="auction")
        if not passes_dna(dna, p, scale_mode="auction"):
            continue
        name = yesterday["name"]
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=assists >= 2 or prev_amt >= 5,
                                      consec_boards=boards)
        if drv.meta_pct > ctx.max_meta_pct:
            continue
        sweet = 1.5 <= pct <= 4.5
        score = round(clamp(56 + 9 * sweet + min(10, boards * 4) + min(8, assists * 2)
                            + min(7, amount * 6) + dna["dna_score"] / 10 + adjustment, 40, 98), 1)
        shape = "炸板" if state["prev_is_broken"] else "断板"
        picks.append(dict(
            symbol=sym, code=sym.split(".")[0], name=name, industry=ind, price=round(price, 4), pct_chg=pct,
            amount_yi=round(amount, 3), score=score, grade="S" if score >= 82 else ("A" if score >= 68 else "B"),
            emotion_stage=ctx.stage_key, emotion_temp=ctx.temp, sector_zt_count=assists,
            signal_tag=f"昨日{shape} · 竞价红开{pct:+.1f}%",
            reason_brief=f"昨日{shape}，成交 {prev_amt:.1f} 亿。今早竞价高开 {pct:.2f}%，成交 {amount:.2f} 亿。{dna['dna_tag']}。",
            factors={**dna, "entry_mode": "AUCTION_OPEN", "entry_price": price, "open_pct": pct,
                     "prev_sector_zt": assists, "pre_boards": boards, "prev_amount_yi": prev_amt,
                     "tail_pattern": (tail or {}).get("tail_pattern"), "meta_pct": drv.meta_pct},
            quadrant=dict(x=pct, y=break_pct, size=amount, sweet=sweet),
            levels=_make_trade_levels(price, st["ma5"], st["ma10"]),
        ))
    return picks
