"""V3 Core Buy-Point Confirmation & Split-TP/Structural-Stop Lifecycle Engine (PGC-S03).

Ported directly from `research/pipelines/step2_backtest_engine.py` & `step6c_stress_test.py`
(`V3_核心版`: Calmar 2.75, +38.04% return, -12.89% max drawdown):
- Triple Entry Gate: market above MA10 / non-ebb + stock above MA20 + theme above MA10 & net inflow > 0
- Three Buy-Point Modes: RIGHT_DIP (缩量右侧翻红), BREAKOUT_RETEST (首阴反包), AUC_CONFIRM (竞价强承接)
- Dual-Layer Structural Stop + Split TP1: refuses intraday washouts before TP1, raises stop to breakeven (+0.3%) after TP1
- Observation Elimination: structure break, climax distribution, >+18% runaway chase, or timeout
"""

from __future__ import annotations

from typing import Any

from app.utils.math_safe import safe_div, safe_float

VALID_LIFECYCLE_STAGES: tuple[str, ...] = (
    "WATCHING",
    "TRIGGERED",
    "HOLDING",
    "EXITED",
    "ELIMINATED",
)

LIFECYCLE_LABELS_CN: dict[str, str] = {
    "WATCHING": "观察等买点",
    "TRIGGERED": "买点已触发",
    "HOLDING": "持仓防守中",
    "EXITED": "已止盈/止损",
    "ELIMINATED": "观察已淘汰",
}

ENTRY_MODE_LABELS_CN: dict[str, str] = {
    "RIGHT_DIP": "缩量右侧回踩确认",
    "BREAKOUT_RETEST": "首阴反包突破确认",
    "AUC_CONFIRM": "竞价温和强承接",
}


def infer_default_entry_mode(
    *,
    source_tag: str = "",
    pattern_label: str = "",
    has_today_zt: bool = False,
) -> str:
    """Choose the best V3 buy-point mode from stock pattern & strategy origin."""
    src = f"{source_tag} {pattern_label}"
    if any(k in src for k in ("竞价", "弱转强", "反核", "龙头接力", "r08", "r03", "r09", "auction")):
        return "AUC_CONFIRM"
    if has_today_zt or any(k in src for k in ("首板", "打板", "断板", "连板", "爆发")):
        return "BREAKOUT_RETEST"
    return "RIGHT_DIP"


def compute_v3_defense_levels(
    *,
    entry_price: float,
    struct_low: float,
    entry_mode: str = "RIGHT_DIP",
    high_since_entry: float = 0.0,
    ma5: float = 0.0,
    ma10: float = 0.0,
) -> dict[str, Any]:
    """Compute TP1 split-profit target, hard intraday stop & structural/trailing defense stop."""
    ep = max(0.01, safe_float(entry_price, 0.0))
    is_burst = entry_mode in ("BREAKOUT_RETEST", "AUC_CONFIRM")
    hard_pct = 0.075 if is_burst else 0.085
    tp1_pct = 0.08 if is_burst else 0.10
    trail_dd = 0.06 if is_burst else 0.075

    hard_stop = round(ep * (1.0 - hard_pct), 2)
    tp1_price = round(ep * (1.0 + tp1_pct), 2)
    s_low = safe_float(struct_low, ep * 0.96)
    struct_stop = round(min(ep * 0.965, max(hard_stop, s_low * 0.992)), 2)

    peak = max(ep, safe_float(high_since_entry, ep))
    tp1_hit = peak >= tp1_price
    if tp1_hit:
        be_floor = round(ep * 1.003, 2)
        trail_ma_raw = safe_float(ma5, 0.0) if is_burst else safe_float(ma10, 0.0)
        ma_floor = round(trail_ma_raw * 0.992, 2) if trail_ma_raw > 0 else be_floor
        dd_floor = round(peak * (1.0 - trail_dd), 2)
        trailing_stop = round(max(be_floor, ma_floor, dd_floor), 2)
        note = f"曾触及第一目标 {tp1_price:.2f}，移动防守参考 {trailing_stop:.2f}，请核对实际持仓"
    else:
        trailing_stop = struct_stop
        note = (
            f"分批止盈目标 {tp1_price:.2f}（+{int(tp1_pct * 100)}%），"
            f"收盘结构防守 {struct_stop:.2f}（防盘中假洗出），极端硬止损 {hard_stop:.2f}"
        )

    return {
        "tp1_price": tp1_price,
        "hard_stop_price": hard_stop,
        "struct_stop_price": struct_stop,
        "trailing_stop": trailing_stop,
        "tp1_hit": tp1_hit,
        "defense_note": note,
    }


def evaluate_v3_pool_state(
    *,
    current_stage: str,
    entry_mode: str,
    entry_ref_price: float,
    entry_price: float | None,
    watch_days: int,
    bar: dict[str, Any],
    prev_bar: dict[str, Any] | None = None,
    ma5: float = 0.0,
    ma10: float = 0.0,
    ma20: float = 0.0,
    vol_mult: float | None = None,
    auc_pct: float | None = None,
    auc_vol_ratio: float | None = None,
    market_above_ma10: bool | None = None,
    theme_above_ma10: bool | None = None,
    theme_mf_net_yi: float | None = None,
    high_since_entry: float = 0.0,
    prior_high_since_entry: float | None = None,
    prior_defense: float = 0.0,
    struct_low: float | None = None,
    can_exit_today: bool = True,
) -> dict[str, Any]:
    """Deterministically evaluate V3 entry gate, buy-point trigger, holding defense & elimination."""
    stage = (current_stage or "WATCHING").strip().upper()
    if stage not in VALID_LIFECYCLE_STAGES:
        stage = "WATCHING"
    mode = (entry_mode or "RIGHT_DIP").strip().upper()
    if mode not in ENTRY_MODE_LABELS_CN:
        mode = "RIGHT_DIP"

    o = safe_float(bar.get("open"), 0.0)
    h = safe_float(bar.get("high"), o)
    l_px = safe_float(bar.get("low"), o)
    c = safe_float(bar.get("close"), o)
    pct = safe_float(bar.get("pct_chg"), 0.0)
    vm = safe_float(vol_mult, 0.0)
    m5 = safe_float(ma5, 0.0)
    m10 = safe_float(ma10, 0.0)
    m20 = safe_float(ma20, 0.0)
    ref_px = safe_float(entry_ref_price, c) if safe_float(entry_ref_price, 0.0) > 0 else c
    cpos = safe_div(c - l_px, max(h - l_px, 0.01), 0.5) if h > l_px else 0.5
    s_low = safe_float(struct_low, min(l_px, m10 * 0.985))

    has_prices = all(safe_float(bar.get(field), 0.0) > 0 for field in ("open", "high", "low", "close")) and (
        l_px <= min(o, c) <= max(o, c) <= h
    )
    trend_ok = has_prices and m20 > 0 and c >= m20 * 0.995
    trend_text = (
        "价格资料不完整"
        if not has_prices
        else "可用日线不足，二十日均线待补"
        if not m20 > 0
        else f"收盘 {c:.2f}，二十日线 {m20:.2f}，允许低于均线 0.5%"
    )

    gate_checks: list[dict[str, Any]] = [
        {
            "ok": bool(market_above_ma10),
            "label": "市场环境",
            "detail": (
                "大盘状态待补，暂缓确认"
                if market_above_ma10 is None
                else "大盘情绪平稳"
                if market_above_ma10
                else "大盘偏弱或处于退潮期"
            ),
        },
        {
            "ok": trend_ok,
            "label": "二十日趋势",
            "detail": trend_text,
        },
    ]
    th_ok = theme_above_ma10 is True and theme_mf_net_yi is not None and safe_float(theme_mf_net_yi) > 0
    net = (
        f"主力净流入 {safe_float(theme_mf_net_yi):+.2f} 亿" if theme_mf_net_yi is not None else "资金数据待补"
    )
    trend = (
        "十日均线待补" if theme_above_ma10 is None else ("站上十日线" if theme_above_ma10 else "低于十日线")
    )
    gate_checks.append({"ok": th_ok, "label": "题材趋势与资金", "detail": f"{trend}，{net}"})
    if mode == "AUC_CONFIRM":
        ready = auc_pct is not None and safe_float(auc_vol_ratio) > 0
        detail = "竞价涨幅或量比待补"
    elif mode == "BREAKOUT_RETEST":
        previous_open = safe_float((prev_bar or {}).get("open"))
        previous_close = safe_float((prev_bar or {}).get("close"))
        ready = m5 > 0 and vm > 0 and 0 < previous_close < previous_open
        detail = "需前一日收阴、可用的五日线和量比"
    else:
        ready = m10 > 0 and vm > 0
        detail = "十日线或量比待补"
    if not ready:
        gate_checks.append({"ok": False, "label": ENTRY_MODE_LABELS_CN[mode], "detail": detail})
    v3_gate_passed = all(g["ok"] for g in gate_checks)

    anchor_entry = (
        safe_float(entry_price, 0.0) if (entry_price is not None and safe_float(entry_price, 0.0) > 0) else c
    )
    defense = compute_v3_defense_levels(
        entry_price=anchor_entry,
        struct_low=s_low,
        entry_mode=mode,
        high_since_entry=max(
            safe_float(high_since_entry, 0.0), h if (stage == "HOLDING" and can_exit_today) else 0.0
        ),
        ma5=m5,
        ma10=m10,
    )

    next_stage = stage
    exit_reason = ""
    action_hint = defense["defense_note"]

    if not has_prices:
        action_hint = "价格资料不完整，保留原观察状态"
    elif stage in ("WATCHING", "TRIGGERED"):
        max_watch = 5 if mode in ("BREAKOUT_RETEST", "AUC_CONFIRM") else 8
        # 1. Elimination checks (prevent buying broken/climax/runaway stocks)
        if m10 > 0 and c < m10 * 0.965 and c < s_low * 0.97:
            next_stage = "ELIMINATED"
            exit_reason = "收盘跌破10日线与入池结构底线，观察自动淘汰"
            action_hint = exit_reason
        elif vm >= 2.8 and pct <= -3.5:
            next_stage = "ELIMINATED"
            exit_reason = f"高位爆量长阴（量比 {vm:.1f}倍、跌幅 {pct:+.1f}%），派发特征自动淘汰"
            action_hint = exit_reason
        elif ref_px > 0 and c >= ref_px * 1.18:
            next_stage = "ELIMINATED"
            exit_reason = "入池后已拉升超 +18%，拒绝高位接盘自动淘汰"
            action_hint = exit_reason
        elif watch_days >= max_watch and stage == "WATCHING":
            next_stage = "ELIMINATED"
            exit_reason = f"连续观察 {watch_days} 个交易日未出现确认买点，超时淘汰"
            action_hint = exit_reason
        else:
            # 2. Buy-point trigger checks
            triggered = False
            trigger_note = ""
            if v3_gate_passed:
                if mode == "AUC_CONFIRM":
                    vr_ok = safe_float(auc_vol_ratio, 0.0) >= 1.2
                    if 0.5 <= safe_float(auc_pct, -99.0) <= 4.5 and vr_ok:
                        triggered = True
                        trigger_note = f"早盘竞价温和强承接（{safe_float(auc_pct):+.2f}%），竞价量比 {safe_float(auc_vol_ratio):.2f} 倍，待核对"
                elif mode == "BREAKOUT_RETEST":
                    reclaim_ok = c >= previous_open * 0.998
                    if (
                        c > o
                        and cpos >= 0.65
                        and 1.5 <= pct <= 8.0
                        and 0.8 <= vm <= 2.5
                        and c >= m5 * 0.995
                        and reclaim_ok
                    ):
                        triggered = True
                        trigger_note = (
                            f"首阴后右侧反包确认（涨 {pct:+.2f}%、量比 {vm:.2f}倍），站稳5日线触发买点"
                        )
                else:  # RIGHT_DIP
                    if c > o and cpos >= 0.60 and 0.5 <= pct <= 7.0 and vm <= 1.35 and c >= m10 * 0.985:
                        triggered = True
                        trigger_note = (
                            f"缩量回踩后右侧翻红确认（涨 {pct:+.2f}%、量比 {vm:.2f}倍），守稳10日线触发买点"
                        )

            if triggered:
                next_stage = "TRIGGERED"
                action_hint = trigger_note
            else:
                next_stage = "WATCHING"
                action_hint = (
                    "市场、个股和题材条件已满足，仍待入场条件确认"
                    if v3_gate_passed
                    else "趋势或资金条件尚未确认，继续观察"
                )

    elif stage == "HOLDING" and can_exit_today:
        # Today's high cannot retroactively move the protection level for today's low.
        earlier_peak = high_since_entry if prior_high_since_entry is None else prior_high_since_entry
        protected = safe_float(earlier_peak) >= defense["tp1_price"]
        active_hard = (
            max(defense["hard_stop_price"], round(anchor_entry * 1.003, 2))
            if protected
            else defense["hard_stop_price"]
        )
        defense["trailing_stop"] = max(defense["trailing_stop"], safe_float(prior_defense))
        if l_px > 0 and l_px <= active_hard:
            next_stage = "EXITED"
            exit_reason = (
                f"盘中触及保本防守线 {active_hard:.2f}，请核对持仓"
                if protected
                else f"触发盘中极端硬止损 {active_hard:.2f}，请核对持仓"
            )
            action_hint = exit_reason
        elif not defense["tp1_hit"] and c > 0 and c < defense["struct_stop_price"]:
            next_stage = "EXITED"
            exit_reason = f"收盘有效跌破结构防守线 {defense['struct_stop_price']:.2f}，请核对持仓"
            action_hint = exit_reason
        elif defense["tp1_hit"] and c > 0 and c < defense["trailing_stop"]:
            next_stage = "EXITED"
            exit_reason = f"分批止盈后收盘跌破移动防守线 {defense['trailing_stop']:.2f}，请核对持仓"
            action_hint = exit_reason

    return {
        "lifecycle_stage": next_stage,
        "lifecycle_label": LIFECYCLE_LABELS_CN.get(next_stage, next_stage),
        "entry_mode": mode,
        "entry_mode_label": ENTRY_MODE_LABELS_CN.get(mode, mode),
        "tp1_price": defense["tp1_price"],
        "hard_stop_price": defense["hard_stop_price"],
        "trailing_stop": defense["trailing_stop"],
        "tp1_hit": defense["tp1_hit"],
        "exit_reason": exit_reason,
        "action_hint": action_hint,
        "v3_gate": {
            "passed": v3_gate_passed,
            "checks": gate_checks,
        },
    }
