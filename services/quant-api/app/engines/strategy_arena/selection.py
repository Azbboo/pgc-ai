"""Shared gates and evidence for the configurable daily strategies."""

from typing import Any

from app.engines.strategy_arena.board_scale import ScaleMode, board_scale_for_symbol
from app.engines.strategy_arena.models import STRATEGY_BY_ID, EvalContext
from app.engines.strategy_arena.observed import has_main_source, main_flow
from app.engines.strategy_arena.stock_dna import close_position, scan_dna
from app.engines.strategy_arena.upgrades import LEGACY_V1_PARAMS
from app.utils.math_safe import safe_div, safe_float


def effective_params(ctx: EvalContext, sid: str) -> dict[str, Any]:
    if not ctx.params:
        return STRATEGY_BY_ID[sid]["default_params"]
    return {**LEGACY_V1_PARAMS.get(sid, {}), **ctx.params}


def legacy_rules(sid: str, params: dict[str, Any] | None) -> bool:
    """Archived parameter sets predate the strategy-specific quality gates."""
    if not params or sid not in LEGACY_V1_PARAMS:
        return False
    added = STRATEGY_BY_ID[sid]["default_params"].keys() - LEGACY_V1_PARAMS[sid].keys()
    return not (params.keys() & (added - {"blocked_stages", "max_daily_picks"}))


def passes_dna(
    dna: dict[str, Any], params: dict[str, Any], *, scale_mode: ScaleMode = "daily",
) -> bool:
    if dna.get("depth", 0) < 5:
        return True
    auction = scale_mode == "auction"
    noodles = "noodle_cnt_20d_auction" if auction else "noodle_cnt_20d"
    amplitude = "avg_amp_20d_norm_auction" if auction else "avg_amp_20d_norm"
    for metric, lower, upper in (
        ("scumbag_rate_20d", None, "max_scumbag_rate"),
        ("zt_cnt_20d", "min_zt_20d", "max_zt_20d"),
        (noodles if noodles in dna else "noodle_cnt_20d", None, "max_noodle_20d"),
        (amplitude if amplitude in dna else "avg_amp_20d", "min_amp_20d", "max_amp_20d"),
    ):
        value = safe_float(dna.get(metric))
        if lower and lower in params and value < safe_float(params[lower]):
            return False
        if upper in params and value > safe_float(params[upper]):
            return False
    return not (
        "min_follow_cnt" in params
        and "weak_follow_avg" in params
        and dna["up_follow_cnt"] >= params["min_follow_cnt"]
        and dna["up_follow_avg"] <= params["weak_follow_avg"]
    )


def passes_hunter_sector(item: dict[str, Any], params: dict[str, Any], has_theme_map: bool | None) -> bool:
    """An absent snapshot has no score. Older callers without coverage metadata use score alone."""
    minimum = params.get("min_sector_score")
    if has_theme_map is False or minimum is None or safe_float(item.get("sector_score")) >= safe_float(minimum):
        return True
    return (
        has_theme_map is True and "min_prev_sector_zt" in params
        and safe_float(item.get("prev_sector_zt")) >= safe_float(params["min_prev_sector_zt"])
    )


def daily_evidence(
    ctx: EvalContext, sym: str, bar: dict[str, Any], params: dict[str, Any], *, legacy: bool = False,
) -> dict[str, Any] | None:
    pos = close_position(bar)
    if pos < params.get("min_close_pos", 0.0):
        return None
    if legacy:
        flow = (ctx.bundle.capital_flow_by_date.get(ctx.trade_date) or {}).get(sym) or {}
        return {"main_net_yi": safe_float(flow.get("main_net_yi"))}
    val = ctx.bundle.valuation_by_date.get(ctx.trade_date, {}).get(sym) or {}
    mv = safe_float(val.get("circ_mv_yi"))
    if 0 < mv < params.get("min_circ_mv_yi", 0):
        return None
    flows = ctx.bundle.capital_flow_by_date.get(ctx.trade_date) or {}
    amount = safe_float(bar.get("raw_amount_yi", bar.get("amount_yi")))
    net = main_flow(flows.get(sym), amount)
    ratio = safe_div(net, amount) if net is not None else None
    minimum = params.get("min_mf_ratio")
    if minimum is not None and (board_scale_for_symbol(sym) == 1 or params.get("_baseline")):
        if ratio is not None and ratio < minimum:
            return None
        if ratio is None and minimum > 0:
            if ctx.has_main_flow_source is None:
                ctx.has_main_flow_source = any(map(has_main_source, flows.values()))
            if ctx.has_main_flow_source:
                return None
    dna = scan_dna(ctx, sym)
    if not passes_dna(dna, params):
        return None
    return {
        **dna, "mf_ratio": ratio, "main_net_yi": net, "circ_mv_yi": mv,
        "close_pos": pos, "close_pos_pct": round(pos * 100, 1),
        "is_volume_projected": bool(bar.get("is_volume_projected")),
    }


def quality_note(evidence: dict[str, Any]) -> str:
    if "dna_tag" not in evidence:
        return ""
    prefix = "量能按盘中进度折算，" if evidence["is_volume_projected"] else ""
    return f"{prefix}{evidence['dna_tag']}。"


def theme_assists(ctx: EvalContext) -> dict[str, int]:
    """Count sealed leaders once per theme with membership published by this close."""
    counts: dict[str, int] = {}
    memberships = ctx.bundle.symbol_themes_by_date.get(ctx.trade_date, {})
    for sym, limit in ctx.lims_today.items():
        if limit.get("limit_type") == "u" and not limit.get("is_break"):
            for code, _ in set(memberships.get(sym, [])):
                counts[code] = counts.get(code, 0) + 1
    return counts


def filter_auction_candidates_by_params(
    strategy_id: str,
    candidates: list[dict[str, Any]],
    params: dict[str, Any],
    *,
    emotion_stage: str,
    has_theme_map: bool | None = None,
) -> list[dict[str, Any]]:
    """Apply evolved ACTIVE strategy thresholds and emotion blocked_stages to 09:25 candidates."""
    blocked = {str(s).strip() for s in (params.get("blocked_stages") or []) if str(s).strip()}
    if emotion_stage and emotion_stage in blocked:
        return []

    min_sec = params.get("min_sector_score")
    min_amt = params.get("min_auc_amt_yi")
    min_pv = params.get("min_pv_pct")
    min_hs = params.get("min_hunter_score")
    max_open = params.get("max_open_pct")

    filtered: list[dict[str, Any]] = []
    for item in candidates:
        if strategy_id == "auction_hunter":
            if not passes_dna(item.get("dna") or {}, params, scale_mode="auction"):
                continue
            if not passes_hunter_sector(item, params, has_theme_map):
                continue
        elif min_sec is not None and safe_float(item.get("sector_score"), 0.0) < safe_float(min_sec, 0.0):
            continue
        if min_amt is not None and safe_float(item.get("auc_amt_yi"), 0.0) < safe_float(min_amt, 0.0):
            continue
        if min_pv is not None and safe_float(item.get("auc_to_pre_vol_pct"), 0.0) < safe_float(min_pv, 0.0):
            continue
        if (
            strategy_id == "auction_hunter"
            and min_hs is not None
            and safe_float(item.get("hunter_score"), 0.0) < safe_float(min_hs, 0.0)
        ):
            continue
        if max_open is not None and safe_float(item.get("auc_pct_chg"), 0.0) > safe_float(max_open, 99.0):
            continue
        filtered.append(item)
    return filtered


def finalize_hunter_candidates(
    candidates: list[dict[str, Any]], ticks: dict[str, dict[str, Any]], params: dict[str, Any], *,
    emotion_stage: str, has_theme_map: bool,
) -> list[dict[str, Any]]:
    """Apply the same per-symbol tail evidence before any entry floor or top-30 cut."""
    from app.engines.call_auction.tail_guard import apply_tail_guard_to_candidate

    adjusted = [apply_tail_guard_to_candidate(r, ticks.get(r["symbol"])) for r in candidates]
    eligible = filter_auction_candidates_by_params(
        "auction_hunter", adjusted, params, emotion_stage=emotion_stage, has_theme_map=has_theme_map,
    )
    eligible.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["hunter_score"], -x["sector_score"],
                                 -x["auc_amt"], x["symbol"]))
    return eligible[:30]
