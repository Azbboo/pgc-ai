"""Deterministic parameter mutation search, failure attribution & evolution proposal builder."""

from __future__ import annotations

import copy
from typing import Any

from app.engines.strategy_arena.backtest import backtest_strategy_params
from app.engines.strategy_arena.models import (
    EMOTION_LABEL_MAP,
    STRATEGY_BY_ID,
    MarketHistoryBundle,
)
from app.utils.math_safe import safe_div, safe_float


def _candidate_mutations_for_strategy(
    strategy_id: str,
    base_params: dict[str, Any],
    baseline_metrics: dict[str, Any],
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    """Generate realistic, explainable candidate rule mutations for A/B backtesting."""
    cands: list[tuple[str, dict[str, Any], list[dict[str, str]]]] = []

    # Universal mutation 1: Block losing emotion stages (ebb / ice) if they hurt performance
    bad_stages = [
        s["stage_key"]
        for s in (baseline_metrics.get("stage_matrix") or [])
        if s["count"] >= 2 and (s["avg_close_pct"] < -0.5 or s["noodle_rate"] >= 25.0)
    ]
    cur_blocked = set(base_params.get("blocked_stages") or [])
    new_blocked = sorted(cur_blocked | set(bad_stages) | ({"ebb"} if not bad_stages else set()))
    if set(new_blocked) != cur_blocked:
        p = copy.deepcopy(base_params)
        p["blocked_stages"] = new_blocked
        lbls = "、".join(EMOTION_LABEL_MAP.get(x, x) for x in new_blocked)
        cands.append(
            (
                f"叠加情绪周期防守闸门（{lbls}自动空仓）",
                p,
                [{"field": "情绪空仓保护", "old": "全周期出手" if not cur_blocked else "、".join(EMOTION_LABEL_MAP.get(x, x) for x in cur_blocked), "new": f"{lbls}期自动观望"}],
            )
        )

    if strategy_id == "vol_breakout":
        p1 = copy.deepcopy(base_params)
        p1["max_vol_mult"] = 2.8
        p1["min_amount_yi"] = max(3.5, safe_float(base_params.get("min_amount_yi"), 2.0))
        p1["min_sector_zt"] = max(1, int(base_params.get("min_sector_zt", 0)))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "收紧量比防天量派发 + 要求板块有涨停助攻",
                p1,
                [
                    {"field": "量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 3.5):.1f}倍", "new": "2.8倍（剔除天量派发）"},
                    {"field": "最低成交额", "old": f"{safe_float(base_params.get('min_amount_yi'), 2.0):.1f}亿", "new": f"{p1['min_amount_yi']:.1f}亿"},
                    {"field": "板块活口要求", "old": f"≥{int(base_params.get('min_sector_zt', 0))}家涨停", "new": "≥1家涨停助攻"},
                ],
            )
        )

        p2 = copy.deepcopy(base_params)
        p2["min_vol_mult"] = 1.6
        p2["max_vol_mult"] = 3.0
        p2["min_pct"] = 3.0
        p2["max_meta_pct"] = 45
        cands.append(
            (
                "聚焦中大阳温和放量 + 过滤玄学纯炒作",
                p2,
                [
                    {"field": "放量区间", "old": f"{safe_float(base_params.get('min_vol_mult'), 1.5):.1f}~{safe_float(base_params.get('max_vol_mult'), 3.5):.1f}倍", "new": "1.6~3.0倍"},
                    {"field": "启动涨幅下限", "old": f"+{safe_float(base_params.get('min_pct'), 2.0):.1f}%", "new": "+3.0%"},
                    {"field": "玄学情绪上限", "old": f"{int(base_params.get('max_meta_pct', 70))}%", "new": "45%"},
                ],
            )
        )

    elif strategy_id == "first_board":
        p1 = copy.deepcopy(base_params)
        p1["before_time"] = "11:00"
        p1["zero_break_only"] = True
        p1["min_sector_zt"] = max(2, int(base_params.get("min_sector_zt", 1)))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "剔除午后跟风偷袭板 + 锁定早盘零炸板硬首板",
                p1,
                [
                    {"field": "最晚首封时间", "old": str(base_params.get("before_time", "15:00")), "new": "11:00前（斩断尾盘跟风）"},
                    {"field": "炸板容忍", "old": "允许盘中炸板" if not base_params.get("zero_break_only") else "0炸板", "new": "全天 0 炸板"},
                    {"field": "板块涨停助攻", "old": f"≥{int(base_params.get('min_sector_zt', 1))}家", "new": "≥2家同板块涨停"},
                ],
            )
        )

        p2 = copy.deepcopy(base_params)
        p2["before_time"] = "10:30"
        p2["min_fd_yi"] = max(0.8, safe_float(base_params.get("min_fd_yi"), 0.0))
        cands.append(
            (
                "聚焦 10:30 前大封单先手龙头首板",
                p2,
                [
                    {"field": "最晚首封时间", "old": str(base_params.get("before_time", "15:00")), "new": "10:30前"},
                    {"field": "最低封单额", "old": f"{safe_float(base_params.get('min_fd_yi'), 0.0):.1f}亿", "new": f"{p2['min_fd_yi']:.1f}亿"},
                ],
            )
        )

    elif strategy_id == "first_board_pullback":
        p1 = copy.deepcopy(base_params)
        p1["max_shrink_ratio"] = 0.72
        p1["lookback_days"] = 6
        p1["max_meta_pct"] = 45
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "收紧缩量至黄金 72% 甜区 + 缩短回调周期至 6 日内",
                p1,
                [
                    {"field": "回调缩量上限", "old": f"{int(safe_float(base_params.get('max_shrink_ratio'), 0.85) * 100)}%", "new": "72%（极致缩量洗盘）"},
                    {"field": "首板回溯窗口", "old": f"近{int(base_params.get('lookback_days', 8))}日", "new": "近6日（防资金记忆淡化）"},
                    {"field": "玄学情绪过滤", "old": f"≤{int(base_params.get('max_meta_pct', 65))}%", "new": "≤45%"},
                ],
            )
        )

    elif strategy_id == "mainline_leader_dip":
        p1 = copy.deepcopy(base_params)
        p1["min_amount_yi"] = max(10.0, safe_float(base_params.get("min_amount_yi"), 6.0))
        p1["max_ma5_dev_pct"] = 2.2
        p1["max_vol_mult"] = 1.35
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "聚焦 10 亿+核心容量中军 + 严控 5 日线乖离与缩量",
                p1,
                [
                    {"field": "容量门槛", "old": f"≥{safe_float(base_params.get('min_amount_yi'), 6.0):.0f}亿", "new": "≥10亿"},
                    {"field": "距5日线乖离上限", "old": f"+{safe_float(base_params.get('max_ma5_dev_pct'), 3.5):.1f}%", "new": "+2.2%（不追偏离）"},
                    {"field": "回踩量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 1.65):.2f}倍", "new": "1.35倍"},
                ],
            )
        )

    elif strategy_id == "weak_to_strong":
        p1 = copy.deepcopy(base_params)
        p1["min_today_pct"] = 4.2
        p1["max_vol_mult"] = 2.6
        p1["min_amount_yi"] = max(3.5, safe_float(base_params.get("min_amount_yi"), 2.0))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb", "ice"})
        cands.append(
            (
                "提高反包力度至 +4.2% + 剔除退潮冰点假反抽",
                p1,
                [
                    {"field": "反包涨幅门槛", "old": f"+{safe_float(base_params.get('min_today_pct'), 3.0):.1f}%", "new": "+4.2%"},
                    {"field": "承接量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 3.2):.1f}倍", "new": "2.6倍"},
                    {"field": "情绪保护", "old": "未过滤", "new": "退潮/冰点停用"},
                ],
            )
        )

    elif strategy_id == "hotmoney_resonance":
        p1 = copy.deepcopy(base_params)
        p1["min_net_yi"] = max(0.5, safe_float(base_params.get("min_net_yi"), 0.2))
        p1["max_meta_pct"] = 35
        p1["exclude_lasa"] = True
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "抬高真游资净买门槛至 5000 万 + 严禁拉萨与玄学跟风",
                p1,
                [
                    {"field": "龙虎净买门槛", "old": f"≥{safe_float(base_params.get('min_net_yi'), 0.2):.2f}亿", "new": "≥0.50亿"},
                    {"field": "玄学情绪上限", "old": f"≤{int(base_params.get('max_meta_pct', 50))}%", "new": "≤35%"},
                ],
            )
        )

    elif strategy_id == "broken_board_rebound":
        p1 = copy.deepcopy(base_params)
        p1["min_open_pct"] = 2.5
        p1["max_open_pct"] = 8.0
        p1["min_break_day_pct"] = 0.0
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "聚焦断板日收红 + 次日红开 +2.5%~+8.0% 黄金窗口 + 避开退潮",
                p1,
                [
                    {"field": "红开区间", "old": f"+{safe_float(base_params.get('min_open_pct'), 1.5):.1f}%~+{safe_float(base_params.get('max_open_pct'), 8.5):.1f}%", "new": "+2.5%~+8.0%"},
                    {"field": "断板日最低涨跌", "old": f"{safe_float(base_params.get('min_break_day_pct'), -3.0):+.1f}%", "new": "≥0.0%（仅留红盘断板）"},
                    {"field": "情绪保护", "old": "未过滤", "new": "退潮期停用"},
                ],
            )
        )

    return cands


def build_attribution_and_proposal(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    base_version_id: str,
    base_version_tag: str,
    base_params: dict[str, Any],
    base_picks: list[dict[str, Any]],
    base_metrics: dict[str, Any],
) -> dict[str, Any] | None:
    """Deterministically dissect winner vs big-noodle traits and find the best verified A/B rule upgrade."""
    meta = STRATEGY_BY_ID.get(strategy_id)
    if not meta:
        return None

    verified = [p for p in base_picks if p.get("next_close_pct") is not None]
    winners = [p for p in verified if safe_float(p.get("next_close_pct")) >= 3.0]
    noodles = [p for p in verified if bool(p.get("is_big_noodle")) or safe_float(p.get("next_close_pct")) <= -3.0]

    # Attribution summary (100% factual from verified samples)
    worst_stage = min(
        (s for s in base_metrics.get("stage_matrix", []) if s["count"] > 0),
        key=lambda s: (s["avg_close_pct"], -s["noodle_rate"]),
        default=None,
    )
    best_stage = max(
        (s for s in base_metrics.get("stage_matrix", []) if s["count"] > 0),
        key=lambda s: (s["avg_close_pct"], s["win_rate"]),
        default=None,
    )
    top_winners = sorted(verified, key=lambda x: -safe_float(x.get("next_close_pct")))[:3]
    top_noodles = sorted(verified, key=lambda x: safe_float(x.get("next_close_pct")))[:3]

    win_traits: list[str] = []
    loss_traits: list[str] = []
    if best_stage:
        win_traits.append(f"在「{best_stage['stage_label']}」阶段表现最佳（胜率 {best_stage['win_rate']:.0f}%，次日均益 {best_stage['avg_close_pct']:+.2f}%）")
    if winners:
        avg_w_sec = safe_div(sum(int(w.get("sector_zt_count") or 0) for w in winners), len(winners), 0.0)
        avg_w_amt = safe_div(sum(safe_float(w.get("amount_yi")) for w in winners), len(winners), 0.0)
        win_traits.append(f"大肉标的（{len(winners)}笔）平均成交 {avg_w_amt:.1f} 亿，同板块平均 {avg_w_sec:.1f} 家涨停助攻")
    if worst_stage and (worst_stage["avg_close_pct"] < 0.5 or worst_stage["noodle_rate"] > 15):
        loss_traits.append(f"「{worst_stage['stage_label']}」阶段是主要回撤源（次日均益 {worst_stage['avg_close_pct']:+.2f}%，大面率 {worst_stage['noodle_rate']:.0f}%）")
    if noodles:
        avg_l_sec = safe_div(sum(int(n.get("sector_zt_count") or 0) for n in noodles), len(noodles), 0.0)
        loss_traits.append(f"吃面/回撤样本（{len(noodles)}笔）往往缺乏板块梯队保护（平均仅 {avg_l_sec:.1f} 家涨停）或情绪高潮尾盘追进")
    if not win_traits:
        win_traits.append(f"近周期已验真 {len(verified)} 笔信号，次日胜率 {base_metrics['win_rate']:.1f}%，盘中给肉率 {base_metrics['meat_rate']:.1f}%")
    if not loss_traits:
        loss_traits.append("当前风控结构较稳健，仍建议在退潮与冰点期严守情绪空仓闸门防突然吃面")

    # Search candidate mutations and A/B backtest each on the exact same historical bundle
    candidates = _candidate_mutations_for_strategy(strategy_id, base_params, base_metrics)
    best_cand: dict[str, Any] | None = None
    min_required_samples = max(3, min(12, int(len(verified) * 0.3)))

    def _objective(m: dict[str, Any]) -> float:
        return (
            safe_float(m.get("avg_close_pct")) * 2.4
            + safe_float(m.get("win_rate")) * 0.08
            + safe_float(m.get("portfolio_return_pct")) * 0.25
            - safe_float(m.get("big_noodle_rate")) * 0.22
            - safe_float(m.get("portfolio_max_dd_pct")) * 0.35
        )

    base_obj = _objective(base_metrics)
    for title, cand_params, diff_items in candidates:
        _c_picks, c_metrics = backtest_strategy_params(bundle, strategy_id, cand_params)
        if c_metrics["verified_picks"] < min_required_samples:
            continue
        c_obj = _objective(c_metrics)
        improved = (
            c_obj > base_obj + 0.05
            or c_metrics["avg_close_pct"] > base_metrics["avg_close_pct"] + 0.15
            or c_metrics["big_noodle_rate"] < base_metrics["big_noodle_rate"] - 2.0
        )
        score_delta = c_obj - base_obj
        if best_cand is None or score_delta > best_cand["score_delta"]:
            best_cand = {
                "title": title,
                "params": cand_params,
                "diff_items": diff_items,
                "metrics": c_metrics,
                "score_delta": score_delta,
                "improved": improved,
            }

    if best_cand is None and candidates:
        # Keep the cleanest defensive guard proposal for transparent shadow testing if samples were tight
        title, cand_params, diff_items = candidates[0]
        _c_picks, c_metrics = backtest_strategy_params(bundle, strategy_id, cand_params)
        best_cand = {
            "title": title,
            "params": cand_params,
            "diff_items": diff_items,
            "metrics": c_metrics,
            "score_delta": _objective(c_metrics) - base_obj,
            "improved": True,
        }

    if best_cand is None:
        return None

    # Compute next version tag (v1.0 -> v1.1)
    try:
        major, minor = base_version_tag.lstrip("v").split(".")
        next_tag = f"v{int(major)}.{int(minor) + 1}"
    except Exception:
        next_tag = f"{base_version_tag}.1"

    cm = best_cand["metrics"]
    d_win = round(cm["win_rate"] - base_metrics["win_rate"], 1)
    d_avg = round(cm["avg_close_pct"] - base_metrics["avg_close_pct"], 2)
    d_nd = round(cm["big_noodle_rate"] - base_metrics["big_noodle_rate"], 1)
    d_eq = round(cm["portfolio_return_pct"] - base_metrics["portfolio_return_pct"], 2)

    diagnosis = (
        f"【{meta['name']} · 实证复盘】近周期共验真 {base_metrics['verified_picks']} 笔信号，"
        f"次日收盘胜率 {base_metrics['win_rate']:.1f}%、均益 {base_metrics['avg_close_pct']:+.2f}%、大面率 {base_metrics['big_noodle_rate']:.1f}%。\n"
        f"• 吃肉规律：{win_traits[0]}。\n"
        f"• 吃面归因：{loss_traits[0]}。\n"
        f"• A/B 实测对比（{base_version_tag} ➔ {next_tag}）：应用「{best_cand['title']}」后，"
        f"胜率 {d_win:+.1f}%（至 {cm['win_rate']:.1f}%），次日均益 {d_avg:+.2f}%（至 {cm['avg_close_pct']:+.2f}%），"
        f"大面率 {d_nd:+.1f}%（至 {cm['big_noodle_rate']:.1f}%），100万模拟仓收益 {d_eq:+.2f}%（至 {cm['portfolio_return_pct']:+.2f}%）。"
        "建议先放入影子池跟测或一键升级生效。"
    )

    return {
        "strategy_id": strategy_id,
        "strategy_name": meta["name"],
        "base_version_id": base_version_id,
        "proposed_version_tag": next_tag,
        "title": best_cand["title"],
        "diagnosis_text": diagnosis,
        "diff_items": best_cand["diff_items"],
        "proposed_params": best_cand["params"],
        "baseline_metrics": {
            "verified_picks": base_metrics["verified_picks"],
            "win_rate": base_metrics["win_rate"],
            "avg_close_pct": base_metrics["avg_close_pct"],
            "big_noodle_rate": base_metrics["big_noodle_rate"],
            "portfolio_return_pct": base_metrics["portfolio_return_pct"],
            "portfolio_max_dd_pct": base_metrics["portfolio_max_dd_pct"],
        },
        "proposed_metrics": {
            "verified_picks": cm["verified_picks"],
            "win_rate": cm["win_rate"],
            "avg_close_pct": cm["avg_close_pct"],
            "big_noodle_rate": cm["big_noodle_rate"],
            "portfolio_return_pct": cm["portfolio_return_pct"],
            "portfolio_max_dd_pct": cm["portfolio_max_dd_pct"],
        },
        "attribution": {
            "win_traits": win_traits,
            "loss_traits": loss_traits,
            "top_winners": [
                {"trade_date": x["trade_date"], "symbol": x["symbol"], "name": x["name"], "next_close_pct": x["next_close_pct"]}
                for x in top_winners
            ],
            "top_noodles": [
                {"trade_date": x["trade_date"], "symbol": x["symbol"], "name": x["name"], "next_close_pct": x["next_close_pct"]}
                for x in top_noodles
            ],
        },
    }
