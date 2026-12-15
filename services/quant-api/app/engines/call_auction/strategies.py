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


def eval_r08_weak_to_strong_auction(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    emotion_stage: str,
    tick_features_map: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """R08 Filtered Weak-to-Strong (only rule positive in both IS & Bear OOS in 279-day test)."""
    if emotion_stage == "ebb":
        return []
    has_val = len(valuation_map) > 0
    out: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        pctx = prev_ctx.get(sym, {})
        if not pctx:
            continue
        name = str(r.get("name") or pctx.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue

        prev_broken = bool(pctx.get("prev_is_broken"))
        prev_open_times = int(pctx.get("prev_open_times") or 0)
        prev_two_day_zt_reclaim = bool(pctx.get("prev_two_day_zt_reclaim"))
        if not (prev_broken or prev_open_times >= 1 or prev_two_day_zt_reclaim):
            continue

        if safe_float(pctx.get("prev_amount_yi"), 0.0) < 5.0:
            continue
        if safe_float(pctx.get("ret_10d"), 0.0) >= 75.0:
            continue

        item = _enrich_base_fields(
            r,
            sector_result=sector_result,
            fd_map=fd_map,
            prev_ctx=prev_ctx,
            valuation_map=valuation_map,
        )
        if item["is_locked_yizi"]:
            continue
        if has_val and item["circ_mv_yi"] > 0 and item["circ_mv_yi"] < 30.0:
            continue

        sec_zt = int(pctx.get("prev_sector_zt") or 0)
        if item["sector_score"] < 14 and sec_zt < 2:
            continue

        low_p, high_p = (1.5, 8.5) if is_20cm_symbol(sym) else (1.0, 4.5)
        if not (low_p <= item["auc_pct_chg"] <= high_p):
            continue
        if item["auc_amt"] < 3e7:
            continue
        if item["auc_to_pre_vol_pct"] < 4.0:
            continue
        if item["auc_to_pre_auc_vol_ratio"] > 0 and item["auc_to_pre_auc_vol_ratio"] < 1.5:
            continue

        score = 72.0 + min(10.0, (item["sector_score"] - 10) * 1.0) + min(8.0, item["auc_to_pre_vol_pct"] * 0.9)
        if prev_broken:
            score += 4.0
        if item["seal_state"] == "gone":
            score -= 12.0
        score += _momentum(item)
        if item["auc_to_pre_vol_pct"] >= 12.0:
            score -= 8.0
        score = round(clamp(score, 50.0, 98.0), 1)
        out.append(
            {
                **item,
                "strategy_id": "r08_weak_to_strong",
                "hunter_score": score,
                "hunter_grade": "S" if score >= 85 else ("A" if score >= 70 else "B"),
                "chg_risk_flag": False,
                "score": score,
            }
        )

    _apply_tail_features(out, tick_features_map)
    out.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["score"], -x["auc_amt"]))
    return out[:25]


def eval_r03_leader_relay_auction(
    rows: list[dict[str, Any]],
    *,
    sector_result: dict[str, Any],
    fd_map: dict[str, dict[str, Any]],
    prev_ctx: dict[str, dict[str, Any]],
    valuation_map: dict[str, dict[str, Any]],
    emotion_stage: str,
    tick_features_map: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """R03 2~4-Board Mainline Leader Moderate Call-Auction Confirmation."""
    if emotion_stage in ("ebb", "climax"):
        return []
    has_val = len(valuation_map) > 0
    out: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        pctx = prev_ctx.get(sym, {})
        if not pctx:
            continue
        name = str(r.get("name") or pctx.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue

        prev_boards = int(pctx.get("prev_boards") or 0)
        if not (2 <= prev_boards <= 4) or bool(pctx.get("prev_is_broken")):
            continue
        if safe_float(pctx.get("prev_amount_yi"), 0.0) < 5.0:
            continue
        if safe_float(pctx.get("ret_10d"), 0.0) >= 75.0:
            continue

        item = _enrich_base_fields(
            r,
            sector_result=sector_result,
            fd_map=fd_map,
            prev_ctx=prev_ctx,
            valuation_map=valuation_map,
        )
        if item["is_locked_yizi"]:
            continue
        if has_val and item["circ_mv_yi"] > 0 and item["circ_mv_yi"] < 30.0:
            continue

        sec_zt = int(pctx.get("prev_sector_zt") or 0)
        if item["sector_score"] < 15 and sec_zt < 3:
            continue

        low_p, high_p = (1.5, 8.5) if is_20cm_symbol(sym) else (1.0, 4.5)
        if not (low_p <= item["auc_pct_chg"] <= high_p):
            continue
        if item["auc_amt"] < 2e7 or item["auc_to_pre_vol_pct"] < 3.0:
            continue

        score = 70.0 + min(8.0, prev_boards * 2.0) + min(10.0, (item["sector_score"] - 10) * 1.0)
        if item["seal_state"] == "gone":
            score -= 10.0
        score += _momentum(item)
        if item["auc_to_pre_vol_pct"] >= 12.0:
            score -= 8.0
        score = round(clamp(score, 50.0, 98.0), 1)
        out.append(
            {
                **item,
                "strategy_id": "r03_leader_relay",
                "hunter_score": score,
                "hunter_grade": "S" if score >= 85 else ("A" if score >= 70 else "B"),
                "chg_risk_flag": False,
                "score": score,
            }
        )

    _apply_tail_features(out, tick_features_map)
    out.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["score"], -x["auc_amt"]))
    return out[:20]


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
) -> list[dict[str, Any]]:
    """R09 Broken-Board Low-Open Anti-Nuke Catch (strictly disabled in BEAR regime or ebb stage)."""
    if emotion_stage == "ebb" or str(index_regime or "").upper() == "BEAR":
        return []
    has_val = len(valuation_map) > 0
    out: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        pctx = prev_ctx.get(sym, {})
        if not pctx:
            continue
        name = str(r.get("name") or pctx.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        if not bool(pctx.get("prev_is_broken")):
            continue
        if safe_float(pctx.get("prev_amount_yi"), 0.0) < 5.0:
            continue
        if safe_float(pctx.get("ret_10d"), 0.0) >= 70.0:
            continue

        item = _enrich_base_fields(
            r,
            sector_result=sector_result,
            fd_map=fd_map,
            prev_ctx=prev_ctx,
            valuation_map=valuation_map,
        )
        if has_val and item["circ_mv_yi"] > 0 and item["circ_mv_yi"] < 30.0:
            continue
        if not (-6.5 <= item["auc_pct_chg"] <= -1.8):
            continue
        if item["auc_amt"] < 2e7 or item["auc_to_pre_vol_pct"] < 1.5:
            continue

        score = 68.0 + min(10.0, (item["sector_score"] - 10) * 1.0) + min(8.0, item["auc_to_pre_vol_pct"] * 1.2)
        if item["kp_nuke_flag"]:
            score -= 10.0
        score = round(clamp(score, 48.0, 94.0), 1)
        out.append(
            {
                **item,
                "strategy_id": "r09_anti_nuke",
                "hunter_score": score,
                "hunter_grade": "A" if score >= 70 else "B",
                "chg_risk_flag": False,
                "score": score,
            }
        )

    _apply_tail_features(out, tick_features_map)
    out.sort(key=lambda x: (bool(x.get("tail_hard_block")), -x["score"], -x["auc_amt"]))
    return out[:20]
