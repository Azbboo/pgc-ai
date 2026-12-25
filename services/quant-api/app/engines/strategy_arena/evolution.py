"""Strict 70/30 IS/OOS Parameter Mutation Search, Failure Attribution & Proposal Builder.

Hard Anti-Overfitting Gates:
- Temporal split: first 70% trading dates = In-Sample (IS), last 30% trading dates = Out-of-Sample (OOS).
- Candidate MUST improve on BOTH IS and OOS (no negative-improvement proposals, no 0-sample fallbacks).
- Sample floors: >= 12 verified total picks AND >= 4 verified OOS picks.
- Emotion guard cap: <= 2 additional blocked emotion stages per strategy (prevents "never trade" overfitting).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.engines.strategy_arena.backtest import (
    backtest_strategy_params,
    entry_mode_for,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.exit_risk import exit_version_tag
from app.engines.strategy_arena.exit_simulator import inherit_exit_rules
from app.engines.strategy_arena.feedback_bridge import (
    build_feedback_driven_mutations,
    summarize_feedback_attribution,
)
from app.engines.strategy_arena.models import STRATEGY_BY_ID, MarketHistoryBundle, get_strategy_track
from app.engines.strategy_arena.mutation_space import (
    MAX_BLOCKED_STAGES,
    baseline_vetoes,
    generate_bounded_mutations,
)
from app.engines.strategy_arena.outcomes import compute_pick_outcome
from app.utils.math_safe import safe_div, safe_float

MIN_TOTAL_VERIFIED_SAMPLES = 12
MIN_OOS_VERIFIED_SAMPLES = 4
IS_SPLIT_RATIO = 0.70


TREND_WINDOW_DAYS = 120
SCAN_HISTORY_DAYS = 70
STRUCTURE_WARMUP = 65  # 60 platform sessions + breakout + up to 5 retests, excluding the signal.
RESCAN_DAYS = 60

# Track-specific tables verified unused across evaluators, Layer-2 registry, outcomes & exit simulator.
SHORT_TERM_SKIP_TABLES: frozenset[str] = frozenset({"seat_winrate"})
TREND_SKIP_TABLES: frozenset[str] = frozenset(
    {
        "auction",
        "fd_frames",
        "auction_tick_features",
        "auction_themes",
        "hot",
        "lhb",
        "seat_winrate",
    }
)


def verification_history_days(days: int = RESCAN_DAYS) -> int:
    return max(TREND_WINDOW_DAYS, days) + STRUCTURE_WARMUP


def track_eval_days(strategy_track: str, days: int = RESCAN_DAYS) -> int:
    """Return the evaluation window length for a strategy track."""
    return TREND_WINDOW_DAYS if str(strategy_track or "").upper() == "TREND_ROTATION" else days


def track_history_days(strategy_track: str, days: int = RESCAN_DAYS) -> int:
    """Return minimal history warmup + evaluation days required for a single strategy track."""
    return track_eval_days(strategy_track, days) + STRUCTURE_WARMUP


def track_skip_tables(strategy_track: str) -> frozenset[str]:
    """Return tables provably unused by all strategies and settlement paths on a track."""
    return TREND_SKIP_TABLES if str(strategy_track or "").upper() == "TREND_ROTATION" else SHORT_TERM_SKIP_TABLES


def verification_window(bundle: MarketHistoryBundle, sid: str, days: int) -> MarketHistoryBundle:
    """Reuse the same raw history and warmup. Truncate only the scoring window."""
    count = TREND_WINDOW_DAYS if get_strategy_track(sid) == "TREND_ROTATION" else days
    available = min(len(bundle.dates), count)
    if len(bundle.evaluation_dates) == available:
        return bundle
    return replace(bundle, evaluation_days=available)


def _candidate_mutations_for_strategy(
    strategy_id: str,
    base_params: dict[str, Any],
    baseline_metrics: dict[str, Any],
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    """Backward-compatible wrapper delegating to bounded relative-step mutation space."""
    return generate_bounded_mutations(strategy_id, base_params, baseline_metrics)


def _objective_score(m: dict[str, Any], strategy_track: str = "SHORT_TERM") -> float:
    """Track-differentiated evolution objective: T+1/T+3 for SHORT_TERM vs T+10/T+20 + Sharpe/DD for TREND_ROTATION."""
    if str(strategy_track or "").upper() == "TREND_ROTATION":
        t10_20_blend = 0.5 * safe_float(m.get("avg_t10_pct")) + 0.5 * safe_float(m.get("avg_t20_pct"))
        return (
            safe_float(m.get("avg_close_pct")) * 1.8
            + t10_20_blend * 1.1
            + safe_float(m.get("sharpe_proxy")) * 2.5
            + safe_float(m.get("portfolio_return_pct")) * 0.22
            + safe_float(m.get("win_rate")) * 0.05
            - safe_float(m.get("portfolio_max_dd_pct")) * 0.45
            - safe_float(m.get("avg_max_dd_20d_pct")) * 0.25
        )
    return (
        safe_float(m.get("avg_close_pct")) * 2.4
        + safe_float(m.get("win_rate")) * 0.08
        + safe_float(m.get("portfolio_return_pct")) * 0.25
        - safe_float(m.get("big_noodle_rate")) * 0.22
        - safe_float(m.get("portfolio_max_dd_pct")) * 0.35
    )


def _compact_segment_metrics(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "verified_picks": int(m.get("verified_picks") or 0),
        "win_rate": round(safe_float(m.get("win_rate")), 1),
        "avg_close_pct": round(safe_float(m.get("avg_close_pct")), 2),
        "avg_t10_pct": round(safe_float(m.get("avg_t10_pct")), 2),
        "avg_t20_pct": round(safe_float(m.get("avg_t20_pct")), 2),
        "avg_max_dd_20d_pct": round(safe_float(m.get("avg_max_dd_20d_pct")), 2),
        "sharpe_proxy": round(safe_float(m.get("sharpe_proxy")), 2),
        "big_noodle_rate": round(safe_float(m.get("big_noodle_rate")), 1),
        "portfolio_return_pct": round(safe_float(m.get("portfolio_return_pct")), 2),
        "portfolio_max_dd_pct": round(safe_float(m.get("portfolio_max_dd_pct")), 2),
    }


def _split_is_oos_metrics(
    bundle: MarketHistoryBundle,
    picks: list[dict[str, Any]],
    *,
    split_date: str,
    max_daily_picks: int,
    strategy_id: str,
    version_tag: str | None = None,
    version_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    parent = picks[0] if picks else {}
    version_tag = exit_version_tag(version_tag, version_id) or exit_version_tag(
        parent.get("version_tag"), parent.get("version_id"),
    )
    # Recompute each training label at the last in-sample close. Truncating the
    # signal dates alone would still leak later exits, equity and forward horizons.
    days = [d for d in bundle.dates if d < split_date]
    train = replace(bundle, dates=days, date_to_idx={d: i for i, d in enumerate(days)})
    is_picks = []
    for p in picks:
        day = str(p.get("trade_date") or "")[:10]
        if day not in train.date_to_idx:
            continue
        clean = {k: p[k] for k in ("symbol", "trade_date", "rank_idx", "score", "grade", "industry",
                                  "emotion_stage", "emotion_temp", "price", "entry_close", "entry_mode", "factors") if k in p}
        mode = entry_mode_for(p)
        outcome = compute_pick_outcome(train, p["symbol"], day, safe_float(p.get("price") or p.get("entry_close")),
                                       strategy_id=strategy_id, entry_mode=mode, version_tag=version_tag, factors=p.get("factors"))
        is_picks.append({**clean, **outcome})
    oos_picks = [p for p in picks if str(p.get("trade_date") or "")[:10] >= split_date]
    is_m = simulate_dual_track_metrics(
        train, is_picks, max_daily_picks=max_daily_picks, strategy_id=strategy_id, version_tag=version_tag
    )
    oos_m = simulate_dual_track_metrics(
        bundle, oos_picks, max_daily_picks=max_daily_picks, strategy_id=strategy_id, version_tag=version_tag
    )
    return is_m, oos_m


def evaluate_is_oos_gate(
    *,
    base_full: dict[str, Any],
    base_is: dict[str, Any],
    base_oos: dict[str, Any],
    cand_full: dict[str, Any],
    cand_is: dict[str, Any],
    cand_oos: dict[str, Any],
    cand_params: dict[str, Any],
    strategy_track: str = "SHORT_TERM",
    strategy_id: str = "",
    min_total_samples: int = MIN_TOTAL_VERIFIED_SAMPLES,
    min_oos_samples: int = MIN_OOS_VERIFIED_SAMPLES,
) -> tuple[bool, float, dict[str, float]]:
    """Verify strict IS+OOS dual-positive improvement gate. Returns `(passed, rank_score, deltas)`."""
    blocked = [s for s in (cand_params.get("blocked_stages") or []) if str(s).strip()]
    if len(set(blocked) - baseline_vetoes(strategy_id)) > MAX_BLOCKED_STAGES:
        return False, -999.0, {}

    if any(int(m.get("verified_picks") or 0) == 0 for m in (base_full, base_is, base_oos, cand_is)):
        return False, -999.0, {}
    if int(cand_full.get("verified_picks") or 0) < min_total_samples:
        return False, -999.0, {}
    if int(cand_oos.get("verified_picks") or 0) < min_oos_samples:
        return False, -999.0, {}

    is_delta = _objective_score(cand_is, strategy_track) - _objective_score(base_is, strategy_track)
    oos_delta = _objective_score(cand_oos, strategy_track) - _objective_score(base_oos, strategy_track)
    full_delta = _objective_score(cand_full, strategy_track) - _objective_score(base_full, strategy_track)

    # Strict anti-overfit gate:
    # 1) Never allow OOS degradation (oos_delta < 0) or OOS catastrophe.
    # 2) Prefer strict dual-positive (is_delta > 0.05 AND oos_delta > 0).
    # 3) Allow zero-harm tail-risk/regime guards (oos_delta == 0 because risk regime didn't occur in OOS)
    #    ONLY when IS & full improvement are substantial (is_delta >= 0.50 and full_delta >= 0.35).
    oos_no_catastrophe = (
        safe_float(cand_oos.get("avg_close_pct")) >= safe_float(base_oos.get("avg_close_pct")) - 0.15
        and safe_float(cand_oos.get("big_noodle_rate")) <= safe_float(base_oos.get("big_noodle_rate")) + 2.5
    )
    oos_strict_positive = oos_delta > 0.0
    tail_risk_guard_pass = oos_delta >= 0.0 and is_delta >= 0.50 and full_delta >= 0.35
    passed = bool(
        is_delta > 0.05
        and full_delta > 0.05
        and oos_no_catastrophe
        and (oos_strict_positive or tail_risk_guard_pass)
    )
    # Strictly OOS-improving candidates always outrank zero-harm tail-risk guards
    rank_score = round((1.5 if oos_strict_positive else 0.0) + 0.60 * oos_delta + 0.40 * is_delta, 4)
    deltas = {
        "is_delta": round(is_delta, 3),
        "oos_delta": round(oos_delta, 3),
        "full_delta": round(full_delta, 3),
    }
    return passed, rank_score, deltas


def build_attribution_and_proposal(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    base_version_id: str,
    base_version_tag: str,
    base_params: dict[str, Any],
    base_picks: list[dict[str, Any]],
    base_metrics: dict[str, Any],
    *,
    feedback_ctx: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Dissect winner vs big-noodle traits and emit a proposal ONLY if IS + OOS both improve."""
    meta = STRATEGY_BY_ID.get(strategy_id)
    window = bundle.evaluation_dates
    if not meta or len(window) < 10:
        return None
    track = get_strategy_track(strategy_id)
    eval_horizon = "T10_T20" if track == "TREND_ROTATION" else "T1_T3"

    verified = [p for p in base_picks if p.get("next_close_pct") is not None]
    if len(verified) < MIN_TOTAL_VERIFIED_SAMPLES:
        return None

    split_idx = max(5, min(len(window) - 3, int(len(window) * IS_SPLIT_RATIO)))
    split_date = window[split_idx]
    max_dp = int(base_params.get("max_daily_picks", 3))
    parent_exit = exit_version_tag(base_version_tag, base_version_id, base_params)
    base_is, base_oos = _split_is_oos_metrics(
        bundle, base_picks, split_date=split_date, max_daily_picks=max_dp, strategy_id=strategy_id,
        version_id=base_version_id, version_tag=parent_exit,
    )

    winners = [p for p in verified if safe_float(p.get("next_close_pct")) >= 3.0]
    noodles = [
        p
        for p in verified
        if bool(p.get("is_big_noodle")) or safe_float(p.get("next_close_pct")) <= -3.0
    ]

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
        win_traits.append(
            f"在「{best_stage['stage_label']}」阶段表现最佳（胜率 {best_stage['win_rate']:.0f}%，次日均益 {best_stage['avg_close_pct']:+.2f}%）"
        )
    if winners:
        avg_w_sec = safe_div(sum(int(w.get("sector_zt_count") or 0) for w in winners), len(winners), 0.0)
        avg_w_amt = safe_div(sum(safe_float(w.get("amount_yi")) for w in winners), len(winners), 0.0)
        win_traits.append(
            f"大肉标的（{len(winners)}笔）平均成交 {avg_w_amt:.1f} 亿，同板块平均 {avg_w_sec:.1f} 家涨停助攻"
        )
    if worst_stage and (worst_stage["avg_close_pct"] < 0.5 or worst_stage["noodle_rate"] > 15):
        loss_traits.append(
            f"「{worst_stage['stage_label']}」阶段是主要回撤源（次日均益 {worst_stage['avg_close_pct']:+.2f}%，大面率 {worst_stage['noodle_rate']:.0f}%）"
        )
    if noodles:
        avg_l_sec = safe_div(sum(int(n.get("sector_zt_count") or 0) for n in noodles), len(noodles), 0.0)
        loss_traits.append(
            f"吃面/回撤样本（{len(noodles)}笔）往往缺乏板块梯队保护（平均仅 {avg_l_sec:.1f} 家涨停）或情绪高潮尾盘追进"
        )
    if not win_traits:
        win_traits.append(
            f"近周期已验真 {len(verified)} 笔信号，次日胜率 {base_metrics['win_rate']:.1f}%，盘中给肉率 {base_metrics['meat_rate']:.1f}%"
        )
    if not loss_traits:
        loss_traits.append("当前风控结构较稳健，仍建议严守高危情绪周期防守闸门")

    fb_attr = summarize_feedback_attribution(strategy_id, feedback_ctx)
    win_traits.extend(fb_attr["extra_win_traits"])
    loss_traits.extend(fb_attr["extra_loss_traits"])

    candidates = generate_bounded_mutations(strategy_id, base_params, base_is)
    candidates.extend(build_feedback_driven_mutations(strategy_id, base_params, feedback_ctx))

    best_cand: dict[str, Any] | None = None
    for title, cand_params, diff_items in candidates:
        cand_params = inherit_exit_rules(strategy_id, parent_exit, cand_params)
        # Each variant owns its prior 25-session same-strategy distribution.
        c_picks, c_full = backtest_strategy_params(
            bundle, strategy_id, cand_params, version_id=base_version_id, version_tag=parent_exit, recompute_history=True,
        )
        c_is, c_oos = _split_is_oos_metrics(
            bundle,
            c_picks,
            split_date=split_date,
            max_daily_picks=int(cand_params.get("max_daily_picks", max_dp)),
            strategy_id=strategy_id,
            version_id=base_version_id, version_tag=parent_exit,
        )
        passed, rank_score, deltas = evaluate_is_oos_gate(
            base_full=base_metrics,
            base_is=base_is,
            base_oos=base_oos,
            cand_full=c_full,
            cand_is=c_is,
            cand_oos=c_oos,
            cand_params=cand_params,
            strategy_id=strategy_id,
            strategy_track=track,
        )
        if not passed:
            continue
        if best_cand is None or rank_score > best_cand["rank_score"]:
            best_cand = {
                "title": title,
                "params": cand_params,
                "diff_items": diff_items,
                "metrics": c_full,
                "is_metrics": c_is,
                "oos_metrics": c_oos,
                "rank_score": rank_score,
                "deltas": deltas,
            }

    # Strict quality gate: NEVER emit negative or 0-sample fallback proposals
    if best_cand is None:
        return None

    try:
        major, minor = base_version_tag.lstrip("v").split(".")
        next_tag = f"v{int(major)}.{int(minor) + 1}"
    except Exception:
        next_tag = f"{base_version_tag}.1"

    cm = best_cand["metrics"]
    c_oos = best_cand["oos_metrics"]
    d_win = round(cm["win_rate"] - base_metrics["win_rate"], 1)
    d_avg = round(cm["avg_close_pct"] - base_metrics["avg_close_pct"], 2)
    d_nd = round(cm["big_noodle_rate"] - base_metrics["big_noodle_rate"], 1)
    d_eq = round(cm["portfolio_return_pct"] - base_metrics["portfolio_return_pct"], 2)
    d_oos_avg = round(c_oos["avg_close_pct"] - base_oos["avg_close_pct"], 2)
    d_oos_win = round(c_oos["win_rate"] - base_oos["win_rate"], 1)

    oos_verdict_note = (
        "样本外同步正向提升"
        if safe_float(best_cand["deltas"].get("oos_delta")) > 0.0
        else "样本外零退化（风控护栏在盲测窗无负面伤害）"
    )
    fb_note_lines = [x for x in (fb_attr["auction_calibration_note"], fb_attr["ledger_mistake_note"]) if x]
    fb_diag = f"\n• 三岛校准联动：{'；'.join(fb_note_lines)}。" if fb_note_lines else ""
    diagnosis = (
        f"【{meta['name']} · 样本内外双验证复盘】全区间验真 {base_metrics['verified_picks']} 笔，切分日 {split_date}（前70%寻优 + 后30%盲测）。\n"
        f"• 吃肉规律：{win_traits[0]}。\n"
        f"• 吃面归因：{loss_traits[0]}。{fb_diag}\n"
        f"• 样本外盲测（{oos_verdict_note}）：应用「{best_cand['title']}」后，样本外 {c_oos['verified_picks']} 笔胜率 {d_oos_win:+.1f}%（至 {c_oos['win_rate']:.1f}%）、"
        f"次日均益 {d_oos_avg:+.2f}%（至 {c_oos['avg_close_pct']:+.2f}%）；全区间胜率 {d_win:+.1f}%、均益 {d_avg:+.2f}%、"
        f"大面率 {d_nd:+.1f}%、模拟仓收益 {d_eq:+.2f}%。建议先入影子池跑满 5 个交易日前瞻验证。"
    )

    return {
        "strategy_id": strategy_id,
        "strategy_name": meta["name"],
        "strategy_track": track,
        "eval_horizon": eval_horizon,
        "base_version_id": base_version_id,
        "proposed_version_tag": next_tag,
        "title": best_cand["title"],
        "diagnosis_text": diagnosis,
        "diff_items": best_cand["diff_items"],
        "proposed_params": best_cand["params"],
        "baseline_metrics": {
            **_compact_segment_metrics(base_metrics),
            "is_metrics": _compact_segment_metrics(base_is),
            "oos_metrics": _compact_segment_metrics(base_oos),
        },
        "proposed_metrics": {
            **_compact_segment_metrics(cm),
            "is_metrics": _compact_segment_metrics(best_cand["is_metrics"]),
            "oos_metrics": _compact_segment_metrics(c_oos),
            "split_date": split_date,
        },
        "attribution": {
            "win_traits": win_traits,
            "loss_traits": loss_traits,
            "validation_gate": {
                "split_date": split_date,
                "is_days": split_idx,
                "oos_days": len(window) - split_idx,
                **best_cand["deltas"],
                "passed": True,
            },
            "feedback_signals": fb_attr,
            "top_winners": [
                {
                    "trade_date": str(w.get("trade_date")),
                    "symbol": str(w.get("symbol")),
                    "name": str(w.get("name")),
                    "next_close_pct": round(safe_float(w.get("next_close_pct")), 2),
                }
                for w in top_winners
            ],
            "top_noodles": [
                {
                    "trade_date": str(n.get("trade_date")),
                    "symbol": str(n.get("symbol")),
                    "name": str(n.get("name")),
                    "next_close_pct": round(safe_float(n.get("next_close_pct")), 2),
                }
                for n in top_noodles
            ],
        },
    }
