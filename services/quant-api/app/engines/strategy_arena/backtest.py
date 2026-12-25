"""Multi-horizon pick outcome verification & 100w disciplined dual-track portfolio simulator."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.exit_risk import exit_version_tag, risk_inputs
from app.engines.strategy_arena.exit_simulator import (
    get_exit_profile,
    simulate_multiday_slot_portfolio,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.models import (
    AUCTION_STRATEGY_IDS,
    EMOTION_STAGES,
    MarketHistoryBundle,
    get_strategy_track,
)
from app.engines.strategy_arena.outcomes import (
    compute_pick_outcome,
    entry_day,
    execution_mode,
    is_big_loss,
    portfolio_eligible,
    resolve_canonical_entry_price,
    unbuyable,
)
from app.engines.strategy_arena.registry import evaluate_strategy_on_date, ranked_scan
from app.engines.strategy_arena.selection import legacy_rules
from app.utils.math_safe import safe_div, safe_float


def entry_mode_for(pick: dict[str, Any]) -> str:
    factors = pick.get("factors") or {}
    mode = str(pick.get("entry_mode") or factors.get("entry_mode") or "")
    return execution_mode(str(pick.get("trade_date") or "")[:10], mode, factors)


def _pending(pick: dict[str, Any]) -> bool:
    # Only pre-execution archives can have an independent dated settlement without underlying bars.
    return pick.get("outcome_status") == "PENDING" and not pick.get("_archived_settlement")


def _saved_exit(pick: dict[str, Any], bundle: MarketHistoryBundle, buy_day: str) -> dict[str, Any] | None:
    """An incomplete snapshot cannot change the exit date of a settled order."""
    day = pick.get("exit_trade_date")
    net = pick.get("split_trail_ret_pct")
    if (pick.get("outcome_status") != "COMPLETE" or net is None or not day
            or day not in bundle.date_to_idx or buy_day not in bundle.date_to_idx):
        return None
    # A missing market day can collapse the apparent next open onto a confirmed sale.
    missing_buy = (day == buy_day and entry_mode_for(pick) == "NEXT_OPEN"
                   and str(pick["trade_date"])[:10] < day)
    if day <= buy_day and not missing_buy:
        return None
    duration = bundle.date_to_idx[day] - bundle.date_to_idx[buy_day]
    return dict(exit_trade_date=day, net_ret_pct=net, hold_days=pick.get("holding_days") or max(1, duration))


def simulate_dual_track_metrics(
    bundle: MarketHistoryBundle,
    picks_with_outcomes: list[dict[str, Any]],
    *,
    max_daily_picks: int = 3,
    cost_pct: float | None = None,
    strategy_id: str = "",
    version_tag: str | None = None,
) -> dict[str, Any]:
    """Compute Track A (signal stats + 6-emotion breakdown) & Track B (100w portfolio; split-TP multi-day for trend strategies)."""
    # Archive-only settlements historically deducted 0.20%. Real executions use two 0.15% legs.
    archive_cost = 0.20 if cost_pct is None else cost_pct
    cost_pct = 0.30 if cost_pct is None else cost_pct
    profile = get_exit_profile(strategy_id, version_tag)
    track = get_strategy_track(strategy_id)
    default = "AUCTION_OPEN" if strategy_id in AUCTION_STRATEGY_IDS else "CLOSE"
    if strategy_id == "hotmoney_resonance" and version_tag and not version_tag.startswith("v1."):
        default = "NEXT_OPEN"
    # Signal statistics include observable outcomes even if the portfolio cannot fund them.
    observations = [dict(p, entry_mode=entry_mode_for(p) or default) for p in picks_with_outcomes
                    if p.get("outcome_status") != "UNBUYABLE"]
    modes = {p["entry_mode"] for p in observations if portfolio_eligible(p)} or {default}
    is_auction, next_open = modes == {"AUCTION_OPEN"}, modes == {"NEXT_OPEN"}
    eval_horizon = "T10_T20" if track == "TREND_ROTATION" else "T1_T3"
    use_multiday = profile.mode == "split_trail"
    primary_metric_label = (
        "策略平仓均益" if use_multiday else ("次日兑现均益" if is_auction else "次日收盘均益")
    )
    primary_win_label = (
        "策略平仓胜率" if use_multiday else ("次日兑现胜率" if is_auction else "次日收盘胜率")
    )
    if next_open:
        primary_metric_label, primary_win_label = "次日开盘买入平仓均益", "次日开盘买入平仓胜率"
    portfolio_entries, closed_verified = [], []
    hold_days_list: list[int] = []
    tp1_hits = escape_3d_hits = 0
    for p in observations:
        mode = p["entry_mode"]
        td, sym = str(p["trade_date"])[:10], str(p["symbol"]).upper()
        day = entry_day(bundle, td, mode)
        at_open = mode in {"NEXT_OPEN", "AUCTION_OPEN"}
        saved = _saved_exit(p, bundle, day) if cost_pct == .30 else None
        quotes = bundle.bars_by_sym.get(sym, {})
        # Keep price-less legacy observations separate from executable orders.
        if not at_open and not use_multiday and not saved and day not in quotes:
            if not _pending(p) and p.get("next_close_pct") is not None:
                closed_verified.append(p)
                if portfolio_eligible(p):
                    portfolio_entries.append(dict(p, _metric_only=True))
            continue
        if not day or ((at_open or day in quotes) and not saved and unbuyable(bundle, sym, day, at_open)):
            continue
        stored = safe_float(p.get("canonical_entry_price") or p.get("entry_close") or p.get("price"))
        ep = resolve_canonical_entry_price(bundle, sym, td, stored, strategy_id=strategy_id, entry_mode=mode)
        if saved and (ep <= 0 or day == saved["exit_trade_date"]):
            ep = stored
        exit_td = str(p.get("next_trade_date") or "")[:10]
        # Only legacy closing observations without surviving quotes can stand in for a sale.
        archived = (not at_open and p.get("next_close_pct") is not None and exit_td > day
                    and (not bundle.dates or exit_td <= bundle.dates[-1])
                    and not any(d > day and safe_float(b.get("close")) > 0 for d, b in quotes.items()))
        ex = None
        if not _pending(p):
            if archived:
                ex = dict(exit_trade_date=exit_td, net_ret_pct=safe_float(p["next_close_pct"]) - archive_cost,
                          hold_days=1)
            elif ep > 0:
                ex = simulate_trade_exit_on_bundle(
                    bundle, sym, td, ep, profile, entry_mode=mode, one_way_cost=cost_pct / 200,
                    **risk_inputs(p.get("factors")),
                )
        if saved:
            ex = {**(ex or {}), **saved}
        elif (mode == "AUCTION_OPEN" and not use_multiday and "outcome_status" not in p
              and not p.get("next_trade_date") and p.get("next_close_pct") is not None):
            if exit_day := entry_day(bundle, day, "NEXT_OPEN"):
                ex = dict(exit_trade_date=exit_day, net_ret_pct=p["next_close_pct"] - cost_pct, hold_days=1)
        if ep <= 0 and ex is None:
            continue
        entry = {**p, "trade_date": day, "entry_close": ep,
                 "exit_trade_date": ex["exit_trade_date"] if ex else None,
                 "exit_net_ret_pct": ex["net_ret_pct"] if ex else None}
        if portfolio_eligible(entry):
            portfolio_entries.append(entry)
        if ex:
            closed_verified.append(entry)
            if use_multiday:
                hold_days_list.append(int(ex["hold_days"]))
                tp1_hits += bool(ex.get("tp1_hit"))
                escape_3d_hits += bool(ex.get("escape_3d"))

    # Portfolio time is determined by entries and the evaluation cutoff, even without a settlement.
    portfolio_by_date: dict[str, list[dict[str, Any]]] = {}
    for p in portfolio_entries:
        portfolio_by_date.setdefault(str(p["trade_date"])[:10], []).append(p)
    timeline = []
    if portfolio_by_date and bundle.dates:
        min_td = min(portfolio_by_date)
        max_td = bundle.dates[-1] if any(not p.get("_metric_only") for p in portfolio_entries) else max(portfolio_by_date)
        timeline = [d for d in bundle.dates if min_td <= d <= max_td]

    total_picks = len(picks_with_outcomes)
    v_cnt = len(closed_verified)
    opens = [safe_float(p["next_open_pct"]) for p in closed_verified if p.get("next_open_pct") is not None]
    highs = [safe_float(p["next_high_pct"]) for p in closed_verified if p.get("next_high_pct") is not None]
    closes = [safe_float(p["next_close_pct"]) for p in closed_verified if p.get("next_close_pct") is not None]
    t0_o2cs = [safe_float(p["t0_o2c_pct"]) for p in closed_verified if p.get("t0_o2c_pct") is not None]
    t3s = [safe_float(p["t3_close_pct"]) for p in closed_verified if p.get("t3_close_pct") is not None]
    t5s = [safe_float(p["t5_close_pct"]) for p in closed_verified if p.get("t5_close_pct") is not None]
    t10s = [safe_float(p["t10_close_pct"]) for p in closed_verified if p.get("t10_close_pct") is not None]
    t20s = [safe_float(p["t20_close_pct"]) for p in closed_verified if p.get("t20_close_pct") is not None]
    dd20s = [safe_float(p["max_dd_20d_pct"]) for p in closed_verified if p.get("max_dd_20d_pct") is not None]

    eval_rets = [safe_float(p.get("exit_net_ret_pct", p.get("next_close_pct"))) for p in closed_verified]
    wins = [c for c in eval_rets if c > 0]
    losses = [abs(c) for c in eval_rets if c < 0]
    win_rate = round(safe_div(len(wins), len(eval_rets), 0.0) * 100.0, 1)
    meat_rate = round(safe_div(sum(1 for h in highs if h >= 2.0), len(highs), 0.0) * 100.0, 1)
    noodles = sum(is_big_loss(v) for v in eval_rets)
    noodle_rate = round(safe_div(noodles, v_cnt, 0.0) * 100.0, 1)

    avg_win = safe_div(sum(wins), len(wins), 0.0)
    avg_loss = safe_div(sum(losses), len(losses), 0.0)
    pl_ratio = round(safe_div(avg_win, max(avg_loss, 0.25), 0.0), 2) if wins else 0.0

    port_res = simulate_multiday_slot_portfolio(
        bundle, timeline, portfolio_by_date, max_slots=max_daily_picks, max_per_industry=1, cost_pct=cost_pct,
    )
    eq_disc = port_res["eq_disc"]
    max_dd_disc = port_res["max_dd_disc"]
    eq_raw = port_res["eq_raw"]
    max_dd_raw = port_res["max_dd_raw"]
    equity_curve = port_res["equity_curve"]

    # 6-emotion-stage breakdown
    stage_matrix: list[dict[str, Any]] = []
    for st in EMOTION_STAGES:
        sk = st["key"]
        sub = [p for p in closed_verified if str(p.get("emotion_stage") or "start") == sk]
        cnt = len(sub)
        if cnt == 0:
            stage_matrix.append(
                {
                    "stage_key": sk,
                    "stage_label": st["label"],
                    "count": 0,
                    "win_rate": 0.0,
                    "avg_close_pct": 0.0,
                    "noodle_rate": 0.0,
                    "advice": "暂无样本" if v_cnt else "样本不足",
                }
            )
            continue
        sub_c = [
            safe_float(p["exit_net_ret_pct"]) if p.get("exit_net_ret_pct") is not None else safe_float(p["next_close_pct"])
            for p in sub
        ]
        sw = round(safe_div(sum(1 for c in sub_c if c > 0), cnt, 0.0) * 100.0, 1)
        sa = round(safe_div(sum(sub_c), cnt, 0.0), 2)
        sn = round(safe_div(sum(is_big_loss(v) for v in sub_c), cnt, 0.0) * 100.0, 1)
        if sa >= 1.2 and sw >= 55.0 and sn <= 18.0:
            adv = "黄金主推"
        elif sa > 0 and sw >= 48.0:
            adv = "适度参与"
        elif sn >= 28.0 or sa <= -1.2:
            adv = "建议空仓"
        else:
            adv = "谨慎轻仓"
        stage_matrix.append(
            {
                "stage_key": sk,
                "stage_label": st["label"],
                "count": cnt,
                "win_rate": sw,
                "avg_close_pct": sa,
                "noodle_rate": sn,
                "advice": adv,
            }
        )

    avg_eval_ret = safe_div(sum(eval_rets), len(eval_rets), 0.0)
    if len(eval_rets) >= 2:
        var_eval = sum((x - avg_eval_ret) ** 2 for x in eval_rets) / len(eval_rets)
        std_eval = var_eval ** 0.5
        sharpe_proxy = round(safe_div(avg_eval_ret, max(std_eval, 0.5), 0.0), 2)
    else:
        sharpe_proxy = 0.0

    return {
        "total_picks": total_picks,
        "verified_picks": v_cnt,
        "win_rate": win_rate,
        "meat_rate": meat_rate,
        "avg_open_pct": round(safe_div(sum(opens), len(opens), 0.0), 2),
        "avg_high_pct": round(safe_div(sum(highs), len(highs), 0.0), 2),
        "avg_close_pct": round(avg_eval_ret, 2),
        "avg_t1_close_pct": round(safe_div(sum(closes), len(closes), 0.0), 2),
        "avg_t0_o2c_pct": round(safe_div(sum(t0_o2cs), len(t0_o2cs), 0.0), 2) if t0_o2cs else 0.0,
        "is_auction_strategy": is_auction,
        "primary_metric_label": primary_metric_label,
        "primary_win_label": primary_win_label,
        "avg_t3_pct": round(safe_div(sum(t3s), len(t3s), 0.0), 2) if t3s else 0.0,
        "avg_t5_pct": round(safe_div(sum(t5s), len(t5s), 0.0), 2) if t5s else 0.0,
        "avg_t10_pct": round(safe_div(sum(t10s), len(t10s), 0.0), 2) if t10s else 0.0,
        "avg_t20_pct": round(safe_div(sum(t20s), len(t20s), 0.0), 2) if t20s else 0.0,
        "avg_max_dd_20d_pct": round(safe_div(sum(dd20s), len(dd20s), 0.0), 2) if dd20s else 0.0,
        "sharpe_proxy": sharpe_proxy,
        "strategy_track": track,
        "eval_horizon": eval_horizon,
        "profit_loss_ratio": pl_ratio,
        "big_noodle_rate": noodle_rate,
        "portfolio_return_pct": round(eq_disc - 100.0, 2),
        "portfolio_final_wan": round(eq_disc, 2),
        "portfolio_max_dd_pct": round(max_dd_disc, 2),
        "unconstrained_return_pct": round(eq_raw - 100.0, 2),
        "saved_dd_pct": round(max(0.0, max_dd_raw - max_dd_disc), 2),
        "exit_mode": profile.mode,
        "exit_mode_label": profile.label,
        "avg_hold_days": round(safe_div(sum(hold_days_list), len(hold_days_list), 1.0), 1) if hold_days_list else 1.0,
        "tp1_hit_rate": round(safe_div(tp1_hits, v_cnt, 0.0) * 100.0, 1) if use_multiday else 0.0,
        "escape_3d_rate": round(safe_div(escape_3d_hits, v_cnt, 0.0) * 100.0, 1) if use_multiday else meat_rate,
        "stage_matrix": stage_matrix,
        "equity_curve": equity_curve,
    }


def backtest_strategy_params(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    *,
    per_day_limit: int = 12,
    recompute_history: bool = False,
    version_tag: str | None = None,
    version_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run full historical scan + T+1/T+3/T+5 verification + dual-track metrics for any strategy params."""
    version_tag = exit_version_tag(version_tag, version_id, params)
    if version_tag is None and strategy_id != "first_board" and legacy_rules(strategy_id, params):
        version_tag = "v1.0"
    all_rows: list[dict[str, Any]] = []
    days = bundle.evaluation_dates
    start = bundle.date_to_idx[days[0]] if days else 0
    warmup = bundle.dates[max(0, start - 25):start]
    history = {} if recompute_history else {
        day: {strategy_id: bundle.score_history[day][strategy_id]} for day in warmup
        if strategy_id in bundle.score_history.get(day, {})
    }
    versions = {strategy_id: dict(params=params, version_tag=version_tag)}
    if recompute_history:
        for td in warmup:
            ranked_scan(bundle, td, versions, history, evaluate=evaluate_strategy_on_date)
    for td in days:
        picks = ranked_scan(bundle, td, versions, history, evaluate=evaluate_strategy_on_date)[strategy_id][:per_day_limit]
        for p in picks:
            out = compute_pick_outcome(bundle, p["symbol"], td, safe_float(p["price"]), strategy_id=strategy_id,
                                       entry_mode=entry_mode_for(p), version_tag=version_tag, factors=p.get("factors"))
            if entry_mode_for(p) == "NEXT_OPEN":
                p = {**p, "entry_close": out.get("canonical_entry_price")}
            all_rows.append(
                {
                    **p,
                    "trade_date": td,
                    "version_tag": version_tag,
                    **out,
                }
            )
    metrics = simulate_dual_track_metrics(
        bundle,
        all_rows,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
        strategy_id=strategy_id, version_tag=version_tag,
    )
    return all_rows, metrics
