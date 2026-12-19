"""Bounded Relative-Step Parameter Mutation Space & Emotion Guard Cap (Anti-Overfitting).

Invariants:
- Every strategy mutates around its CURRENT active parameters via bounded +/-1 steps (both tighten & loosen).
- No strategy may block more than `MAX_BLOCKED_STAGES` (2) emotion stages — prevents "never trade" overfitting.
- All diff descriptions use 100% pure A-share trader Chinese with zero dev/vendor jargon.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from app.engines.strategy_arena.models import EMOTION_LABEL_MAP, get_strategy_track
from app.utils.math_safe import safe_float

MAX_BLOCKED_STAGES = 2
_STAGE_SEVERITY_ORDER = ("ebb", "ice", "diverge", "climax", "start", "ferment")


@dataclass(frozen=True)
class NumericKnob:
    key: str
    label: str
    low: float
    high: float
    step: float
    default: float
    unit: str = ""
    decimals: int = 1
    is_int: bool = False
    higher_is_tighter: bool = True

    def format_value(self, val: float) -> str:
        if self.is_int:
            return f"{int(round(val))}{self.unit}"
        if self.unit == "%(ratio)":
            return f"{int(round(val * 100))}%"
        return f"{val:.{self.decimals}f}{self.unit}"


@dataclass(frozen=True)
class ChoiceKnob:
    key: str
    label: str
    choices: tuple[str, ...]
    default: str
    unit: str = ""

    def format_value(self, val: str) -> str:
        return f"{val}{self.unit}"


KnobSpec = NumericKnob | ChoiceKnob

PARAM_KNOBS_BY_STRATEGY: dict[str, tuple[KnobSpec, ...]] = {
    "chan_structure_buy": (
        NumericKnob("min_amount_yi", "最低成交额", 2, 6, 0.5, 3, "亿"),
        NumericKnob("min_close_pos", "确认日收盘位置下限", 0.55, 0.8, 0.05, 0.55, "%(ratio)", 2),
        NumericKnob("max_scumbag_rate", "冲高回落占比上限", 0.05, 0.25, 0.05, 0.15, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "breakout_pullback_vcp": (
        NumericKnob("min_amount_yi", "最低成交额", 2, 6, 0.5, 3, "亿"),
        NumericKnob("min_close_pos", "回踩日收盘位置下限", 0.55, 0.8, 0.05, 0.55, "%(ratio)", 2),
        NumericKnob("max_scumbag_rate", "冲高回落占比上限", 0.05, 0.25, 0.05, 0.15, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "vol_breakout": (
        NumericKnob("max_vol_mult", "量比上限", 2.2, 4.2, 0.4, 2.6, "倍", 1, higher_is_tighter=False),
        NumericKnob("min_amount_yi", "最低成交额", 1.5, 6.0, 1.0, 3.0, "亿", 1, higher_is_tighter=True),
        NumericKnob("min_pct", "启动涨幅下限", 1.5, 4.5, 0.5, 2.2, "%", 1, higher_is_tighter=True),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.1, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_mf_ratio", "主力净买占比下限", 0.01, 0.10, 0.01, 0.03, "%(ratio)", 2),
    ),
    "first_board": (
        ChoiceKnob("before_time", "最晚首封时间", ("10:30", "11:00", "11:30", "13:30", "14:00"), "13:30", "前"),
        NumericKnob("min_fd_ratio", "封成比防炸门槛", 0.02, 0.10, 0.02, 0.03, "%(ratio)", 2, higher_is_tighter=True),
        NumericKnob("min_amount_yi", "最低成交额", 2.0, 6.0, 1.0, 3.0, "亿", 1, higher_is_tighter=True),
    ),
    "first_board_pullback": (
        NumericKnob("max_shrink_ratio", "回调缩量上限", 0.45, 0.75, 0.05, 0.65, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_amount_yi", "最低成交额", 1.0, 4.5, 0.5, 2.0, "亿", 1, higher_is_tighter=True),
        NumericKnob("max_pre_fb_10d_pct", "首板前10日上限", 10.0, 25.0, 5.0, 20.0, "%", 0, higher_is_tighter=False),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.2, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "mainline_leader_dip": (
        NumericKnob("min_amount_yi", "中军容量门槛", 4.0, 14.0, 2.0, 6.0, "亿", 0, higher_is_tighter=True),
        NumericKnob("max_ma5_dev_pct", "距5日线乖离上限", 1.5, 4.5, 0.5, 2.2, "%", 1, higher_is_tighter=False),
        NumericKnob("max_vol_mult", "回踩量比上限", 0.85, 1.6, 0.1, 1.25, "倍", 2, higher_is_tighter=False),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.1, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "weak_to_strong": (
        NumericKnob("min_today_pct", "反包涨幅门槛", 2.0, 5.5, 0.5, 4.0, "%", 1, higher_is_tighter=True),
        NumericKnob("max_vol_mult", "承接量比上限", 2.0, 4.0, 0.4, 2.8, "倍", 1, higher_is_tighter=False),
        NumericKnob("min_amount_yi", "最低成交额", 1.5, 5.0, 1.0, 3.0, "亿", 1, higher_is_tighter=True),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.2, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_mf_ratio", "主力净买占比下限", 0.01, 0.10, 0.01, 0.05, "%(ratio)", 2),
    ),
    "hotmoney_resonance": (
        NumericKnob("min_net_yi", "龙虎净买门槛", 0.15, 0.90, 0.15, 0.20, "亿", 2, higher_is_tighter=True),
        NumericKnob("max_meta_pct", "玄学情绪上限", 30.0, 70.0, 10.0, 50.0, "%", 0, is_int=True, higher_is_tighter=False),
        NumericKnob("min_amount_yi", "最低成交额", 1.5, 5.5, 1.0, 2.5, "亿", 1, higher_is_tighter=True),
    ),
    "broken_board_rebound": (
        NumericKnob("min_open_pct", "红开下限", 0.8, 2.4, 0.4, 1.2, "%", 1, higher_is_tighter=True),
        NumericKnob("max_open_pct", "红开上限", 3.5, 6.5, 0.5, 5.5, "%", 1, higher_is_tighter=False),
        NumericKnob("max_gain_10d_pct", "10日涨幅红线", 50.0, 85.0, 10.0, 75.0, "%", 0, higher_is_tighter=False),
    ),
    "r08_weak_to_strong": (
        NumericKnob("min_pv_pct", "竞价占昨量比", 1.5, 6.0, 0.5, 2.5, "%", 1, higher_is_tighter=True),
        NumericKnob("min_sector_score", "主线板块强度", 10.0, 20.0, 2.0, 14, "分", 0, is_int=True, higher_is_tighter=True),
        NumericKnob("min_auc_amt_yi", "竞价成交额下限", 0.15, 0.60, 0.10, 0.15, "亿", 2, higher_is_tighter=True),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.22, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "auction_hunter": (
        NumericKnob("min_sector_score", "主线强度下限", 10, 20, 2, 14, "分", 0, is_int=True),
        NumericKnob("min_hunter_score", "猎手起评线", 56.0, 80.0, 4.0, 64.0, "分", 0, is_int=True, higher_is_tighter=True),
        NumericKnob("min_auc_amt_yi", "竞价成交额下限", 0.10, 0.45, 0.05, 0.15, "亿", 2, higher_is_tighter=True),
    ),
    "r03_leader_relay": (
        NumericKnob("min_pv_pct", "竞价占昨量比", 1.5, 6.0, 0.5, 2.0, "%", 1, higher_is_tighter=True),
        NumericKnob("min_sector_score", "主线板块强度", 10.0, 20.0, 2.0, 15, "分", 0, is_int=True, higher_is_tighter=True),
        NumericKnob("min_amp_20d", "近20日平均振幅下限", 3.0, 6.0, 0.5, 4.0, "%"),
    ),
    "r09_anti_nuke": (
        NumericKnob("min_pv_pct", "竞价占昨量比", 1.5, 6.0, 0.5, 2.0, "%", 1, higher_is_tighter=True),
        NumericKnob("min_auc_amt_yi", "竞价成交额下限", 0.10, 0.50, 0.10, 0.15, "亿", 2, higher_is_tighter=True),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.25, "%(ratio)", 2, higher_is_tighter=False),
    ),
    # ADR-007 Trend-Rotation track bounded knobs
    "sector_resonance_trend": (
        NumericKnob("min_rs_20d", "20日相对超额下限", 0.0, 8.0, 2.0, 3.0, "%", 1, higher_is_tighter=True),
        NumericKnob("min_vol_mult", "启动量比下限", 1.0, 1.8, 0.1, 1.15, "倍", 2, higher_is_tighter=True),
        NumericKnob("min_amount_yi", "最低成交额", 1.5, 5.5, 1.0, 2.5, "亿", 1, higher_is_tighter=True),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.15, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_mf_ratio", "主力净买占比下限", 0.01, 0.10, 0.01, 0.02, "%(ratio)", 2),
    ),
    "inst_vcp_breakout": (
        NumericKnob("min_high60_ratio", "距60日高点比例", 0.82, 0.94, 0.03, 0.9, "%(ratio)", 2, higher_is_tighter=True),
        NumericKnob("min_close_pos", "阳线实体收盘位", 0.55, 0.80, 0.05, 0.78, "%(ratio)", 2, higher_is_tighter=True),
        NumericKnob("min_vol_mult", "突破量比下限", 1.1, 2.1, 0.1, 1.25, "倍", 2, higher_is_tighter=True),
        NumericKnob("max_tight_ratio", "收敛振幅比上限", 0.7, 1.0, 0.05, 0.95, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.1, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_mf_ratio", "主力净买占比下限", 0.01, 0.10, 0.01, 0.04, "%(ratio)", 2),
    ),
    "trend_core_dip_v2": (
        NumericKnob("min_circ_mv_yi", "中军流通市值锚", 80.0, 200.0, 20.0, 120.0, "亿", 0, higher_is_tighter=True),
        NumericKnob("max_vol_mult", "回踩量比上限", 1.0, 1.75, 0.15, 1.15, "倍", 2, higher_is_tighter=False),
        NumericKnob("max_ma20_dev_pct", "距20日线乖离上限", 2.5, 6.5, 1.0, 3.5, "%", 1, higher_is_tighter=False),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.1, "%(ratio)", 2, higher_is_tighter=False),
    ),
    "consumer_dividend_rotation": (
        NumericKnob("min_rs_1d", "当日逆势超额下限", 0.2, 2.6, 0.4, 0.8, "%", 1, higher_is_tighter=True),
        NumericKnob("min_dv_ratio", "股息率加分下限", 1.0, 3.5, 0.5, 2.0, "%", 1, higher_is_tighter=True),
        NumericKnob("min_amount_yi", "最低成交额", 1.0, 4.0, 0.5, 2.0, "亿", 1, higher_is_tighter=True),
        NumericKnob("max_market_med_pct", "市场涨跌中位数上限", -0.5, 0.6, 0.1, 0.3, "%", higher_is_tighter=False),
        NumericKnob("max_scumbag_rate", "近20日冲高回落占比上限", 0.0, 0.30, 0.05, 0.05, "%(ratio)", 2, higher_is_tighter=False),
        NumericKnob("min_mf_ratio", "主力净买占比下限", 0.01, 0.10, 0.01, 0.02, "%(ratio)", 2),
    ),
}


def cap_blocked_stages(
    stages: list[str] | set[str],
    *,
    stage_matrix: list[dict[str, Any]] | None = None,
    max_stages: int = MAX_BLOCKED_STAGES,
) -> list[str]:
    """Keep at most `max_stages` (default 2) highest-risk emotion stages to prevent 'never trade' overfitting."""
    clean = [str(s).strip() for s in stages if str(s).strip() in EMOTION_LABEL_MAP]
    unique = list(dict.fromkeys(clean))
    if len(unique) <= max_stages:
        return sorted(unique)

    stat_map = {str(s.get("stage_key")): s for s in (stage_matrix or []) if s.get("stage_key")}

    def _risk_sort_key(sk: str) -> tuple[int, float, int]:
        # Always prioritize blocking ebb (0) when present, then worst avg_close_pct, then severity order
        ebb_prio = 0 if sk == "ebb" else 1
        st = stat_map.get(sk)
        avg_ret = safe_float(st.get("avg_close_pct"), 0.0) if st and int(st.get("count") or 0) > 0 else 0.0
        sev = _STAGE_SEVERITY_ORDER.index(sk) if sk in _STAGE_SEVERITY_ORDER else 99
        return (ebb_prio, avg_ret, sev)

    ranked = sorted(unique, key=_risk_sort_key)
    return sorted(ranked[:max_stages])


def _stage_labels(stages: list[str] | set[str]) -> str:
    ordered = sorted(stages)
    return "、".join(EMOTION_LABEL_MAP.get(s, s) for s in ordered) if ordered else "全周期出手"


def _step_knob_candidates(
    knob: KnobSpec,
    base_params: dict[str, Any],
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    out: list[tuple[str, dict[str, Any], list[dict[str, str]]]] = []
    if isinstance(knob, ChoiceKnob):
        cur = str(base_params.get(knob.key) or knob.default)
        idx = knob.choices.index(cur) if cur in knob.choices else knob.choices.index(knob.default)
        for delta, verb in ((-1, "收紧"), (1, "放宽")):
            nxt_idx = idx + delta
            if 0 <= nxt_idx < len(knob.choices):
                nxt = knob.choices[nxt_idx]
                p = copy.deepcopy(base_params)
                p[knob.key] = nxt
                out.append(
                    (
                        f"{verb}{knob.label}至 {knob.format_value(nxt)}",
                        p,
                        [{"field": knob.label, "old": knob.format_value(cur), "new": knob.format_value(nxt)}],
                    )
                )
        return out

    cur_v = safe_float(base_params.get(knob.key), knob.default)
    for sign in (1, -1):
        raw_nxt = cur_v + sign * knob.step
        clamped = max(knob.low, min(knob.high, round(raw_nxt, 4)))
        if knob.is_int:
            clamped = float(int(round(clamped)))
        if abs(clamped - cur_v) < 1e-6:
            continue
        tightening = (sign > 0 and knob.higher_is_tighter) or (sign < 0 and not knob.higher_is_tighter)
        verb = "收严" if tightening else "适度放宽"
        p = copy.deepcopy(base_params)
        p[knob.key] = int(clamped) if knob.is_int else round(clamped, 4)
        out.append(
            (
                f"{verb}{knob.label}至 {knob.format_value(clamped)}",
                p,
                [{"field": knob.label, "old": knob.format_value(cur_v), "new": knob.format_value(clamped)}],
            )
        )
    return out


def generate_bounded_mutations(
    strategy_id: str,
    base_params: dict[str, Any],
    baseline_metrics: dict[str, Any],
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    """Generate 6~10 bounded relative-step (+/-1) & emotion-guard candidates around `base_params`."""
    cands: list[tuple[str, dict[str, Any], list[dict[str, str]]]] = []
    stage_matrix = baseline_metrics.get("stage_matrix") or []
    cur_blocked = [str(x) for x in (base_params.get("blocked_stages") or []) if str(x) in EMOTION_LABEL_MAP]
    cur_blocked_set = set(cur_blocked)

    # 1. Emotion cycle guard (SHORT_TERM only; TREND_ROTATION uses broad-index + counter-trend RS instead of short-term ebb veto)
    track = get_strategy_track(strategy_id)
    if track == "TREND_ROTATION":
        pass
    elif len(cur_blocked_set) > MAX_BLOCKED_STAGES:
        healed = cap_blocked_stages(cur_blocked_set, stage_matrix=stage_matrix, max_stages=MAX_BLOCKED_STAGES)
        p_heal = copy.deepcopy(base_params)
        p_heal["blocked_stages"] = healed
        cands.append(
            (
                f"解除过度空仓限制（仅保留{_stage_labels(healed)}2期防守）",
                p_heal,
                [{"field": "情绪空仓保护", "old": _stage_labels(cur_blocked_set), "new": f"仅{_stage_labels(healed)}期观望"}],
            )
        )
    else:
        losing_stages = [
            s
            for s in stage_matrix
            if int(s.get("count") or 0) >= 3
            and (safe_float(s.get("avg_close_pct")) <= -0.8 or safe_float(s.get("noodle_rate")) >= 28.0)
            and str(s.get("stage_key")) not in cur_blocked_set
        ]
        losing_stages.sort(key=lambda s: (safe_float(s.get("avg_close_pct")), -safe_float(s.get("noodle_rate"))))
        if losing_stages and len(cur_blocked_set) < MAX_BLOCKED_STAGES:
            add_one = str(losing_stages[0]["stage_key"])
            new_blocked = cap_blocked_stages(cur_blocked_set | {add_one}, stage_matrix=stage_matrix)
            if set(new_blocked) != cur_blocked_set:
                p_blk = copy.deepcopy(base_params)
                p_blk["blocked_stages"] = new_blocked
                cands.append(
                    (
                        f"叠加高危周期空仓闸门（{_stage_labels(new_blocked)}期观望）",
                        p_blk,
                        [{"field": "情绪空仓保护", "old": _stage_labels(cur_blocked_set), "new": f"{_stage_labels(new_blocked)}期观望"}],
                    )
                )
        elif not cur_blocked_set:
            p_ebb = copy.deepcopy(base_params)
            p_ebb["blocked_stages"] = ["ebb"]
            cands.append(
                (
                    "叠加退潮期空仓防守闸门",
                    p_ebb,
                    [{"field": "情绪空仓保护", "old": "全周期出手", "new": "退潮期观望"}],
                )
            )

    # 2. Bounded +/-1 step single-knob mutations (tighten + loosen)
    knobs = PARAM_KNOBS_BY_STRATEGY.get(strategy_id, ())
    tightened_pair: list[tuple[KnobSpec, dict[str, Any], dict[str, str]]] = []
    for knob in knobs:
        stepped = _step_knob_candidates(knob, base_params)
        for title, params_c, diffs in stepped:
            # Ensure every candidate respects the <= 2 blocked_stages cap
            if len(set(params_c.get("blocked_stages") or [])) > MAX_BLOCKED_STAGES:
                params_c["blocked_stages"] = cap_blocked_stages(
                    params_c.get("blocked_stages") or [], stage_matrix=stage_matrix
                )
            cands.append((title, params_c, diffs))
        if stepped and len(tightened_pair) < 2:
            # First generated move in _step_knob_candidates is tightening when available
            tightened_pair.append((knob, stepped[0][1], stepped[0][2][0]))

    # 3. Combined 2-knob synergy mutation (first two knobs tightened together)
    if len(tightened_pair) == 2:
        k1, p1, d1 = tightened_pair[0]
        k2, p2, d2 = tightened_pair[1]
        combo = copy.deepcopy(base_params)
        combo[k1.key] = p1[k1.key]
        combo[k2.key] = p2[k2.key]
        if len(set(combo.get("blocked_stages") or [])) > MAX_BLOCKED_STAGES:
            combo["blocked_stages"] = cap_blocked_stages(combo.get("blocked_stages") or [], stage_matrix=stage_matrix)
        cands.append(
            (
                f"联动微调 {k1.label} + {k2.label}",
                combo,
                [d1, d2],
            )
        )

    return cands
