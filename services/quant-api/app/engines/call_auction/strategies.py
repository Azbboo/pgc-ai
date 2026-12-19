"""Four Empirical Call-Auction Strategies (Auction Hunter + R08 + R03 + R09)."""

from __future__ import annotations

from typing import Any

from app.engines.call_auction.seal_state_machine import (
    evaluate_seal_state,
    is_20cm_symbol,
    is_locked_yizi,
)
from app.engines.call_auction.sector_strength import compute_stock_sector_score
from app.engines.call_auction.tail_guard import apply_tail_guard_to_candidate
from app.utils.math_safe import clamp, safe_float


def _price_score_sweet_spot(symbol: str, auc_pct: float) -> tuple[int, bool]:
    """Board-normalized inverted-U sweet-spot price score (0~30) + chg_risk_flag."""
    scale = 2.0 if is_20cm_symbol(symbol) else 1.0
    norm_pct = auc_pct / scale
    if norm_pct < 0.0:
        return 0, False
    if norm_pct > 7.0:
        return 0, True
    if norm_pct > 5.5:
        return 10, True
    return (30 if norm_pct >= 2.0 else 16), False


def _volume_score_composite(vr: float, auc_to_pre_vol_pct: float, auc_amt_yuan: float) -> int:
    if 0 < auc_amt_yuan < 1.5e7:
        return 6
    if vr >= 3.0:
        base = 24
    elif vr >= 2.0:
        base = 19
    elif vr >= 1.0:
        base = 13
    elif vr >= 0.3:
        base = 6
    else:
        base = 0

    if auc_to_pre_vol_pct >= 12.0:
        pv_bonus = -8
    elif auc_to_pre_vol_pct >= 10.0:
        pv_bonus = 1
    elif auc_to_pre_vol_pct >= 3.0:
        pv_bonus = 6
    elif auc_to_pre_vol_pct >= 1.5:
        pv_bonus = 5
    else:
        pv_bonus = -2
    return int(clamp(base + pv_bonus, 0, 30))


def _open_bid_momentum_adj(norm_pct: float, open_bid_pct: float) -> int:
    if open_bid_pct <= -1.2:
        return -14 if norm_pct > 4.5 else -10
    if open_bid_pct <= -0.5:
        return -10 if norm_pct > 4.5 else -5
    return 2 if open_bid_pct >= 1.0 else 0


def _liquidity_commitment_bonus(auc_amt_yuan: float) -> int:
    if auc_amt_yuan >= 1.5e8:
        return 4
    return 2 if auc_amt_yuan >= 5e7 else 0


def _momentum(item: dict[str, Any]) -> int:
    scale = 2.0 if is_20cm_symbol(item["symbol"]) else 1.0
    return _open_bid_momentum_adj(item["auc_pct_chg"] / scale, item["open_bid_pct"])


def _apply_tail_features(
    candidates: list[dict[str, Any]], tick_features_map: dict[str, dict[str, Any]] | None
) -> None:
    if tick_features_map:
        for index, cand in enumerate(candidates):
            if cand["symbol"] in tick_features_map:
                candidates[index] = apply_tail_guard_to_candidate(cand, tick_features_map[cand["symbol"]])


def _passes_net_gate(rows: list[dict[str, Any]]) -> bool:
    """Return True if auc_net data is sufficiently populated (>=10 stocks) to enforce net gate."""
    non_zero_cnt = sum(1 for r in rows if abs(safe_float(r.get("auc_net"), 0.0)) > 0.0)
    return non_zero_cnt >= 10


def _enrich_base_fields(
    row: dict[str, Any],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    sym = str(row.get("symbol") or "").upper()
    auc_pct = round(safe_float(row.get("auc_pct_chg"), 0.0), 2)
    auc_amt = safe_float(row.get("auc_amt"), 0.0)
    vr = round(safe_float(row.get("auc_vol_ratio"), 0.0), 2)
    pv_pct = round(safe_float(row.get("auc_to_pre_vol_pct"), 0.0), 2)
    pre_auc_vr = round(safe_float(row.get("auc_to_pre_auc_vol_ratio"), 0.0), 2)
    auc_net = safe_float(row.get("auc_net"), 0.0)

    fd_row = fd_map.get(sym, {})
    s20 = safe_float(fd_row.get("ztwme_0920"), 0.0)
    s25 = safe_float(fd_row.get("ztwme_0925"), 0.0)
    pctx = prev_ctx.get(sym, {})
    prev_amt_yi = safe_float(pctx.get("prev_amount_yi"), 0.0)
    seal_state, seal_score, fd_ratio = evaluate_seal_state(s20, s25, prev_amount_yi=prev_amt_yi)

    best_theme, sector_score, peer_rank = compute_stock_sector_score(
        sym,
        sector_result.get("sym_themes", {}),
        sector_result.get("theme_scores", {}),
        sector_result.get("theme_peer_ranks", {}),
    )
    val = valuation_map.get(sym, {})
    circ_mv_yi = safe_float(val.get("circ_mv_yi"), 0.0)

    return {
        "symbol": sym,
        "code": sym.split(".")[0],
        "name": str(row.get("name") or pctx.get("name") or sym)[:32],
        "m_price": round(safe_float(row.get("m_price"), 0.0), 2),
        "auc_pct_chg": auc_pct,
        "open_bid_pct": round(safe_float(row.get("open_bid_pct")), 2),
        "auc_amt": auc_amt,
        "auc_amt_yi": round(auc_amt / 1e8, 3),
        "auc_vol_ratio": vr,
        "auc_to_pre_vol_pct": pv_pct,
        "auc_to_pre_auc_vol_ratio": pre_auc_vr,
        "auc_net": auc_net,
        "auc_net_wan": round(auc_net / 1e4, 1),
        "kp_nuke_flag": bool(row.get("kp_nuke_flag")),
        "ztwme_0920": s20,
        "ztwme_0925": s25,
        "seal_state": seal_state,
        "seal_score": seal_score,
        "fd_ratio": fd_ratio,
        "sector_name": best_theme or str(pctx.get("industry") or "A股"),
        "sector_score": sector_score,
        "peer_rank": peer_rank,
        "circ_mv_yi": round(circ_mv_yi, 1),
        "is_locked_yizi": is_locked_yizi(sym, auc_pct, s25),
    }


def score_auction_hunter_candidates(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    tick_features_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Optimized Auction Hunter: returns `(buyable_candidates, locked_yizi_bellwethers)`."""
    enforce_net = _passes_net_gate(rows)
    has_val = len(valuation_map) > 0
    buyable: list[dict[str, Any]] = []
    bellwethers: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        name = str(r.get("name") or "")
        if not sym or "ST" in name.upper() or "退" in name:
            continue
        item = _enrich_base_fields(
            r,
            sector_result=sector_result,
            fd_map=fd_map,
            prev_ctx=prev_ctx,
            valuation_map=valuation_map,
        )
        if item["is_locked_yizi"]:
            bellwethers.append({**item, "strategy_id": "auction_hunter", "hunter_score": 90.0, "hunter_grade": "A"})
            continue

        if item["auc_amt"] > 0 and item["auc_amt"] < 1.5e7:
            continue
        if has_val and item["circ_mv_yi"] > 0 and item["circ_mv_yi"] < 25.0:
            continue
        if enforce_net and item["auc_net"] <= -5_000_000.0:
            continue

        ps, chg_risk = _price_score_sweet_spot(sym, item["auc_pct_chg"])
        if ps <= 0 or item["auc_to_pre_vol_pct"] >= 12.0:
            continue
        vs = _volume_score_composite(item["auc_vol_ratio"], item["auc_to_pre_vol_pct"], item["auc_amt"])
        if vs < 14:
            continue
        ss = int(item["seal_score"])
        sc = int(item["sector_score"])
        obp_adj = _momentum(item)
        liq_b = _liquidity_commitment_bonus(item["auc_amt"])
        total = int(clamp(ps + vs + ss + sc + obp_adj + liq_b, 0, 100))
        if total < 64:
            continue

        grade = "S" if total >= 95 else ("A" if total >= 70 else "B")
        buyable.append(
            {
                **item,
                "strategy_id": "auction_hunter",
                "price_score": ps,
                "volume_score": vs,
                "hunter_score": float(total),
                "hunter_grade": grade,
                "chg_risk_flag": chg_risk,
                "score": float(total),
            }
        )

    _apply_tail_features(buyable, tick_features_map)
    buyable.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["hunter_score"], -x["sector_score"], -x["auc_amt"]))
    bellwethers.sort(key=lambda x: (-x["ztwme_0925"], -x["sector_score"], -x["auc_pct_chg"]))
    return buyable[:30], bellwethers[:15]


def _legacy_score(
    sid: str, item: dict[str, Any], prev: dict[str, Any], params: dict[str, Any],
) -> float | None:
    """Original entry windows and scores, still subject to causal inputs and the tail guard."""
    relay = sid == "r03_leader_relay"
    rebound = sid == "r09_anti_nuke"
    if safe_float(prev.get("prev_amount_yi")) < 5 or safe_float(prev.get("ret_10d")) >= (70 if rebound else 75):
        return None
    if 0 < item["circ_mv_yi"] < 30 or item["auc_amt_yi"] < params.get("min_auc_amt_yi", 0.2):
        return None
    pv, sec, chg = item["auc_to_pre_vol_pct"], item["sector_score"], item["auc_pct_chg"]
    if pv < params["min_pv_pct"] or chg > params.get("max_open_pct", 100):
        return None
    broken = bool(prev.get("prev_is_broken"))
    sector_bonus = min(10.0, sec - 10)
    if rebound:
        if not broken or not -6.5 <= chg <= -1.8:
            return None
        score = 68 + sector_bonus + min(8.0, pv * 1.2) - (10 if item["kp_nuke_flag"] else 0)
        return round(clamp(score, 48, 94), 1)
    low, high = (1.5, 8.5) if is_20cm_symbol(item["symbol"]) else (1.0, 4.5)
    if item["is_locked_yizi"] or not low <= chg <= high:
        return None
    if relay:
        boards = int(safe_float(prev.get("prev_boards")))
        if broken or not params["min_boards"] <= boards <= params["max_boards"]:
            return None
        if sec < 15 and safe_float(prev.get("prev_sector_zt")) < 3:
            return None
        score = 70 + min(8, boards * 2) + sector_bonus
    else:
        if not (broken or safe_float(prev.get("prev_open_times")) >= 1 or prev.get("prev_two_day_zt_reclaim")):
            return None
        if sec < params["min_sector_score"] or 0 < item["auc_to_pre_auc_vol_ratio"] < 1.5:
            return None
        score = 72 + sector_bonus + min(8.0, pv * 0.9) + (4 if broken else 0)
    if item["seal_state"] == "gone":
        score -= 10 if relay else 12
    score += _momentum(item) - (8 if pv >= 12 else 0)
    return round(clamp(score, 50, 98), 1)


def _auction_candidates(
    sid: str, rows: list[dict[str, Any]], *, sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]], prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]], emotion_stage: str, index_regime: str = "",
    tick_features_map: dict[str, dict[str, Any]] | None, params: dict[str, Any] | None,
    prev_hs300_above_ma10: bool | None = None, limit: int | None,
) -> list[dict[str, Any]]:
    # Import lazily: the arena registers all four auction scorers on package initialization.
    from app.engines.strategy_arena.models import EMOTION_LABEL_MAP, STRATEGY_BY_ID
    from app.engines.strategy_arena.selection import legacy_rules, passes_dna
    from app.engines.strategy_arena.stock_dna import limit_up_threshold
    from app.engines.strategy_arena.upgrades import LEGACY_V1_PARAMS, LEGACY_V2_PARAMS

    p = {**LEGACY_V1_PARAMS[sid], **params} if params else STRATEGY_BY_ID[sid]["default_params"]
    legacy = legacy_rules(sid, p)
    relay = sid == "r03_leader_relay"
    rebound = sid == "r09_anti_nuke"
    strict_relay = relay and not legacy and ("min_open_pct" in p or "max_open_pct" in p)
    defaults = STRATEGY_BY_ID[sid]["default_params"]
    if relay:
        # The original relay had the same stage exclusions as v2. Explicit [] requests raw signals.
        fallback = LEGACY_V2_PARAMS[sid] if legacy else defaults
        vetoes = p.get("blocked_stages", fallback["blocked_stages"]) or []
        if strict_relay and vetoes and emotion_stage not in EMOTION_LABEL_MAP:
            return []
    else:
        vetoes = defaults["blocked_stages"]
    if emotion_stage in vetoes or emotion_stage in (p.get("blocked_stages") or []):
        return []
    if rebound and index_regime.upper() == "BEAR":
        return []
    out = []
    for row in rows:
        sym = str(row.get("symbol") or "").upper()
        prev = prev_ctx.get(sym)
        if not prev:
            continue
        name = str(row.get("name") or prev.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        boards = int(safe_float(prev.get("prev_boards")))
        broken = bool(prev.get("prev_is_broken"))
        lost = bool(prev.get("prev_was_duanban")) or broken
        if legacy:
            item = _enrich_base_fields(
                row, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=valuation_map,
            )
            score = _legacy_score(sid, item, prev, p)
            if score is not None:
                out.append({
                    **item, "strategy_id": sid, "score": score, "hunter_score": score,
                    "hunter_grade": "S" if score >= 85 and not rebound else ("A" if score >= 70 else "B"),
                    "chg_risk_flag": False, "prev_sector_zt": prev.get("prev_sector_zt", 0),
                })
            continue
        if safe_float(prev.get("prev_amount_yi")) < p.get("min_prev_amount_yi", 0):
            continue
        if safe_float(prev.get("ret_10d")) >= p.get("max_ret_10d", float("inf")):
            continue
        if strict_relay and not (
            safe_float(p.get("min_open_pct", -100)) <= safe_float(row.get("auc_pct_chg"))
            <= safe_float(p.get("max_open_pct", 100))
        ):
            continue
        if relay:
            if broken or not p["min_boards"] <= boards <= p["max_boards"]:
                continue
        elif rebound:
            above = prev.get("prev_hs300_above_ma10") if prev_hs300_above_ma10 is None else prev_hs300_above_ma10
            if not lost or (emotion_stage == "ice" and not above):
                continue
            if prev.get("prev_pct_chg") is not None and safe_float(prev["prev_pct_chg"]) < p.get("min_prev_pct", float("-inf")):
                continue
        elif not (lost or prev.get("prev_two_day_zt_reclaim") or (
            boards >= p.get("min_boards", 1) and safe_float(prev.get("prev_open_times")) >= p.get("min_open_times", 1)
        )):
            continue
        dna = prev.get("dna") or {}
        if not passes_dna(dna, p):
            continue
        item = _enrich_base_fields(
            row, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=valuation_map,
        )
        scale = (limit_up_threshold(sym) + 0.5) / 10
        norm = safe_float(row.get("auc_pct_chg")) / scale
        if scale == 3:
            item["is_locked_yizi"] = item["auc_pct_chg"] >= limit_up_threshold(sym)
        if not p.get("min_norm_auc", norm) <= norm <= p.get("max_norm_auc", norm) or item["is_locked_yizi"]:
            continue
        mv = safe_float((valuation_map.get(sym) or {}).get("circ_mv_yi"))
        if 0 < mv < p.get("min_circ_mv_yi", 0) or item["auc_amt"] < p.get("min_auc_amt_yi", 0) * 1e8:
            continue
        pv = safe_float(row.get("auc_to_pre_vol_pct"))
        bid = safe_float(row.get("open_bid_pct"))
        if pv < p["min_pv_pct"] or (not relay and item["auc_pct_chg"] > p.get("max_open_pct", 100)):
            continue
        # Historical callers without a parameter set or trading history request the
        # original S37 score (including adverse bids). Both production paths supply params.
        legacy_score = not relay and params is None and not any(
            key in prev for key in ("dna", "prev_was_duanban", "prev_pct_chg", "prev_hs300_above_ma10")
        )
        if not legacy_score:
            if pv > p.get("max_pv_pct", pv):
                continue
            bid_floor = p.get("min_open_bid_pct", float("-inf"))
            if bid < bid_floor or (not rebound and bid == bid_floor):
                continue

        sec, assists = item["sector_score"], int(safe_float(prev.get("prev_sector_zt")))
        if not rebound and sector_result.get("sym_themes"):
            if sec < p.get("min_sector_score", 0) and assists < p.get("min_prev_sector_zt", 1):
                continue
        score = 62.0 + min(10, max(0, sec - 10)) + min(6, assists * 1.5) + min(8, pv * 0.9)
        if rebound:
            score += 4 if not item["kp_nuke_flag"] else -6
        else:
            score += min(10, boards * 2) if relay else (5 if lost else 1)
            if "bonus_open_bid_pct" in p and bid >= p["bonus_open_bid_pct"]:
                score += 3
            if dna.get("depth", 0) >= 5:
                if not relay and safe_float(dna.get("scumbag_rate_20d"), 1) <= p.get("clean_scumbag_rate", -1):
                    score += 4
                if safe_float(dna.get("up_follow_avg")) >= p.get("bonus_up_follow_avg", float("inf")):
                    score += 3
            if item["seal_state"] == "gone":
                score -= 10
            if legacy_score:
                score += _momentum(item) - (8 if pv >= 12 else 0)
        score = round(clamp(score, 48, 98), 1)
        out.append({
            **item, "strategy_id": sid, "score": score, "hunter_score": score,
            "hunter_grade": "S" if score >= 85 and not rebound else ("A" if score >= 70 else "B"),
            "chg_risk_flag": False, "prev_sector_zt": assists, "prev_boards": boards,
            "prev_is_broken": broken, "prev_was_duanban": bool(prev.get("prev_was_duanban")),
            "norm_auc": norm, "dna": dna,
        })
    return rank_auction_candidates(out, tick_features_map, limit)


def rank_auction_candidates(
    candidates: list[dict[str, Any]], tick_features_map: dict[str, dict[str, Any]] | None, limit: int | None,
) -> list[dict[str, Any]]:
    """Apply tail evidence once before selecting the per-strategy shortlist."""
    _apply_tail_features(candidates, tick_features_map)
    candidates.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["score"], -x["auc_amt"]))
    return candidates[:limit]


def eval_r08_weak_to_strong_auction(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    emotion_stage: str,
    tick_features_map: dict[str, dict[str, Any]] | None = None,
    params: dict[str, Any] | None = None,
    limit: int | None = 25,
) -> list[dict[str, Any]]:
    return _auction_candidates(
        "r08_weak_to_strong", rows, sector_result=sector_result, fd_map=fd_map,
        prev_ctx=prev_ctx, valuation_map=valuation_map, emotion_stage=emotion_stage,
        tick_features_map=tick_features_map, params=params, limit=limit,
    )


def eval_r03_leader_relay_auction(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    emotion_stage: str,
    tick_features_map: dict[str, dict[str, Any]] | None = None,
    params: dict[str, Any] | None = None,
    limit: int | None = 20,
) -> list[dict[str, Any]]:
    return _auction_candidates(
        "r03_leader_relay", rows, sector_result=sector_result, fd_map=fd_map,
        prev_ctx=prev_ctx, valuation_map=valuation_map, emotion_stage=emotion_stage,
        tick_features_map=tick_features_map, params=params, limit=limit,
    )


def eval_r09_anti_nuke_auction(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    emotion_stage: str,
    index_regime: str,
    tick_features_map: dict[str, dict[str, Any]] | None = None,
    prev_hs300_above_ma10: bool | None = None,
    params: dict[str, Any] | None = None,
    limit: int | None = 20,
) -> list[dict[str, Any]]:
    return _auction_candidates(
        "r09_anti_nuke", rows, sector_result=sector_result, fd_map=fd_map,
        prev_ctx=prev_ctx, valuation_map=valuation_map, emotion_stage=emotion_stage,
        index_regime=index_regime or "", prev_hs300_above_ma10=prev_hs300_above_ma10,
        tick_features_map=tick_features_map, params=params, limit=limit,
    )
