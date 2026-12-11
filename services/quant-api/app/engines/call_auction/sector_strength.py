"""KPL Sector Strength v3 Engine (Cross-Sectional Percentile + Bidirectional Breadth + Peer-Rank Discount)."""

from __future__ import annotations

from typing import Any

from app.engines.call_auction.seal_state_machine import is_20cm_symbol
from app.utils.math_safe import clamp, safe_float


def _strict_percentile(vals: list[float], x: float) -> float:
    if not vals:
        return 0.5
    less = sum(1 for v in vals if v < x)
    return less / float(len(vals))


def _mid_percentile(vals: list[float], x: float) -> float | None:
    """Mid-rank cross-sectional percentile in [0, 1]; returns None when sample < 5."""
    n = len(vals)
    if n < 5:
        return None
    less = 0
    equal = 0
    for v in vals:
        if v < x:
            less += 1
        elif v == x:
            equal += 1
    return (less + 0.5 * equal) / float(n)


def _sat(val: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 0.0
    return clamp((val - lo) / (hi - lo), 0.0, 1.0)


def _concave(ratio: float, power: float = 0.72) -> float:
    r = clamp(ratio, 0.0, 1.0)
    return r**power if r > 0.0 else 0.0


def _blend(abs_ratio: float, rel_pct: float | None) -> float:
    if rel_pct is None:
        return abs_ratio
    return 0.70 * abs_ratio + 0.30 * rel_pct


def classify_sector_strength_grade(score: int) -> tuple[str, str]:
    """Map 0~100 auction sector strength score to trader grade & Chinese label."""
    if score >= 80:
        return "S", "绝对主线"
    if score >= 65:
        return "A", "强势发酵"
    if score >= 50:
        return "B", "活跃轮动"
    return "C", "偏弱观察"


def fallback_strength_from_legacy_score(sector_score: int) -> tuple[int, str, str]:
    """Graceful 0~100 fallback when only legacy 10~20 sector_score is available."""
    sc = int(clamp(round(32.0 + max(0, int(sector_score) - 10) * 6.0), 20.0, 92.0))
    grade, label = classify_sector_strength_grade(sc)
    return sc, grade, label


def _row_has_full_net_data(row: dict[str, Any]) -> bool:
    """True only when real buy/sell or bs_ratio capital flow data exists (not burst main_net alone)."""
    has_flow_sides = (
        safe_float(row.get("auc_buy"), 0.0) > 0.0
        or safe_float(row.get("auc_sell"), 0.0) > 0.0
        or safe_float(row.get("bs_ratio"), 0.0) > 0.0
    )
    if has_flow_sides:
        return True
    return bool(row.get("has_net_data")) and abs(safe_float(row.get("auc_net"), 0.0)) > 0.0


def enrich_sector_strength_100(
    themes: list[dict[str, Any]],
    *,
    bellwether_counts: dict[str, int] | None = None,
    sort_output: bool = True,
) -> list[dict[str, Any]]:
    """Attach pure 09:25 0~100 sector strength score, S/A/B/C grade & 4-dim breakdown.

    Strictly causal (never reads post-09:30 live prices or premiums) and keeps legacy
    `sector_score` (10~20) completely untouched for strategy/backtest compatibility.
    """
    if not themes:
        return []

    bell_map = bellwether_counts or {}
    working: list[dict[str, Any]] = [dict(t) for t in themes]
    main_pool = [t for t in working if int(t.get("stock_count") or 0) >= 15]
    ref_pool = main_pool if len(main_pool) >= 5 else working
    full_net_cnt = sum(1 for t in ref_pool if _row_has_full_net_data(t))
    pool_has_net = full_net_cnt >= (2 if len(ref_pool) >= 5 else 1)

    net_vals = [safe_float(t.get("auc_net"), 0.0) for t in ref_pool]
    bs_vals = [safe_float(t.get("bs_ratio"), 0.0) for t in ref_pool]
    s5_vals = [float(int(t.get("strong_cnt") or 0)) for t in ref_pool]
    s5r_vals = [safe_float(t.get("strong_ratio"), 0.0) for t in ref_pool]
    chg_vals = [safe_float(t.get("avg_chg"), 0.0) for t in ref_pool]
    vr_vals = [safe_float(t.get("avg_vr"), 0.0) for t in ref_pool]

    for rec in working:
        n = max(1, int(rec.get("stock_count") or 1))
        s5 = max(0, int(rec.get("strong_cnt") or 0))
        s5_ratio = safe_float(rec.get("strong_ratio"), s5 / float(n))
        net = safe_float(rec.get("auc_net"), 0.0)
        bs = safe_float(rec.get("bs_ratio"), 0.0)
        out_ratio = safe_float(rec.get("out_ratio"), 0.5)
        avg_chg = safe_float(rec.get("avg_chg"), 0.0)
        avg_vr = safe_float(rec.get("avg_vr"), 0.0)
        has_full_net = _row_has_full_net_data(rec)
        rec["has_net_data"] = has_full_net

        is_small = bool(rec.get("is_emerging_small"))
        is_fake = bool(rec.get("is_fake_strong"))
        is_burst = bool(rec.get("is_burst_anomaly"))
        burst_ratio = safe_float(rec.get("burst_ratio"), 0.0)
        tcode = str(rec.get("theme_code") or "")
        tname = str(rec.get("theme_name") or "")
        bell_cnt = max(0, int(bell_map.get(tcode, bell_map.get(tname, 0))))

        use_net_mode = pool_has_net and has_full_net
        capital_max = 35 if use_net_mode else 0
        breadth_max = 30 if use_net_mode else 50
        momentum_max = 25 if use_net_mode else 40

        if use_net_mode:
            net_wan = net / 1e4
            size_scale = max(0.35, min(1.0, n / 15.0)) if n < 15 else 1.0
            if net_wan <= 0.0:
                abs_net = 0.15 * _sat(net_wan, -5000.0 * size_scale, 0.0)
            else:
                abs_net = 0.22 + 0.78 * _concave(_sat(net_wan, 0.0, 12000.0 * size_scale), 0.70)
            abs_bs = _concave(_sat(bs, 0.6, 2.2), 0.78)
            out_factor = 1.0 - 0.55 * _sat(out_ratio, 0.42, 0.75)
            net_part = 22.0 * _blend(abs_net, _mid_percentile(net_vals, net))
            bs_part = 13.0 * _blend(abs_bs, _mid_percentile(bs_vals, bs))
            capital_score = round(clamp((net_part + bs_part) * out_factor, 0.0, float(capital_max)), 1)
        else:
            capital_score = 0.0

        cnt_hi = max(2.5, n * 0.35) if n < 15 else 6.0
        abs_cnt = _concave(_sat(float(s5), 0.0, cnt_hi), 0.72)
        abs_ratio = _concave(_sat(s5_ratio, 0.0, 0.22), 0.72)
        if s5 == 0:
            raw_b = 0.0
        else:
            raw_b = 0.55 * _blend(abs_cnt, _mid_percentile(s5_vals, float(s5))) + 0.45 * _blend(
                abs_ratio, _mid_percentile(s5r_vals, s5_ratio)
            )
        breadth_score = round(clamp(raw_b * float(breadth_max), 0.0, float(breadth_max)), 1)

        abs_chg = _concave(_sat(avg_chg, -0.8, 2.8), 0.78)
        abs_vr = _concave(_sat(avg_vr, 0.6, 3.0), 0.75)
        raw_m = 0.60 * _blend(abs_chg, _mid_percentile(chg_vals, avg_chg)) + 0.40 * _blend(
            abs_vr, _mid_percentile(vr_vals, avg_vr)
        )
        momentum_score = round(clamp(raw_m * float(momentum_max), 0.0, float(momentum_max)), 1)

        burst_pts = (6.0 if burst_ratio >= 3.0 else (4.0 if burst_ratio >= 2.0 else 2.0)) if is_burst else 0.0
        bell_pts = min(4.0, float(bell_cnt) * 2.0)
        small_pts = 3.0 if is_small else 0.0
        catalyst_bonus = min(10.0, burst_pts + bell_pts + small_pts)

        base_sum = capital_score + breadth_score + momentum_score
        uncapped_total = base_sum + catalyst_bonus
        capped_total = uncapped_total
        risk_cap_note: str | None = None

        if n < 15 and not is_small:
            capped_total = min(capped_total, 48.0)
            risk_cap_note = "小样本未达突围门槛"
        elif n < 15 and is_small:
            if capped_total > 86.0:
                capped_total = 86.0
                risk_cap_note = "小容量封顶86分"

        if s5 == 0:
            capped_total = min(capped_total, 42.0)
            risk_cap_note = "无5%以上抢筹强股"
        elif has_full_net and net < 0.0 and out_ratio >= 0.45:
            capped_total = min(capped_total, 45.0)
            risk_cap_note = "净流出且大面积派发"
        elif is_fake:
            capped_total = min(capped_total, 58.0)
            risk_cap_note = "谨防虚强出货封顶"

        cap_penalty = max(0.0, uncapped_total - capped_total)
        final_score = int(round(clamp(capped_total, 0.0, 100.0)))
        effective_adj = round(catalyst_bonus - cap_penalty, 1)
        grade, label = classify_sector_strength_grade(final_score)

        rec["strength_score"] = final_score
        rec["strength_grade"] = grade
        rec["strength_label"] = label
        rec["strength_breakdown"] = {
            "capital_score": capital_score,
            "capital_max": capital_max,
            "breadth_score": breadth_score,
            "breadth_max": breadth_max,
            "momentum_score": momentum_score,
            "momentum_max": momentum_max,
            "catalyst_adj": effective_adj,
            "bellwether_cnt": bell_cnt,
            "has_net_data": use_net_mode,
            "risk_cap_note": risk_cap_note,
        }

    if sort_output:
        working.sort(
            key=lambda x: (
                -int(x.get("strength_score") or 0),
                -int(x.get("sector_score") or 10),
                -int(bool(x.get("is_burst_anomaly"))),
                -safe_float(x.get("auc_net"), 0.0),
                -int(x.get("strong_cnt") or 0),
            )
        )
    return working


def compute_sector_strength_v3(
    auction_rows: list[dict[str, Any]],
    kpl_members: list[dict[str, Any]],
    *,
    is_live_today: bool = False,
    live_fallback_members: list[dict[str, Any]] | None = None,
    burst_themes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute KPL sector strength v3 (10~20) + per-theme peer ranks.

    History-immutable invariant: `live_fallback_members` is merged ONLY when
    `is_live_today=True` and a symbol has zero coverage in `kpl_members`.
    """
    auc_by_sym: dict[str, dict[str, Any]] = {}
    for r in auction_rows:
        sym = str(r.get("symbol") or "").strip().upper()
        if sym:
            auc_by_sym[sym] = r

    # Build symbol -> list[(theme_code, theme_name)]
    sym_themes: dict[str, list[tuple[str, str]]] = {}
    seen_pairs: set[tuple[str, str]] = set()
    for m in kpl_members:
        tcode = str(m.get("theme_code") or "").strip()
        tname = str(m.get("theme_name") or tcode).strip()
        sym = str(m.get("symbol") or "").strip().upper()
        if tcode and sym and (tcode, sym) not in seen_pairs:
            seen_pairs.add((tcode, sym))
            sym_themes.setdefault(sym, []).append((tcode, tname))

    if is_live_today and live_fallback_members:
        for m in live_fallback_members:
            tcode = str(m.get("theme_code") or "").strip()
            tname = str(m.get("theme_name") or tcode).strip()
            sym = str(m.get("symbol") or "").strip().upper()
            if not tcode or not sym or sym in sym_themes:
                continue
            if (tcode, sym) not in seen_pairs:
                seen_pairs.add((tcode, sym))
                sym_themes.setdefault(sym, []).append((tcode, tname))

    # Invert to theme_code -> {theme_name, members: [sym]}
    theme_buckets: dict[str, dict[str, Any]] = {}
    for sym, pairs in sym_themes.items():
        auc = auc_by_sym.get(sym)
        if not auc:
            continue
        chg = safe_float(auc.get("auc_pct_chg"), 0.0)
        vr = safe_float(auc.get("auc_vol_ratio"), 0.0)
        net = safe_float(auc.get("auc_net"), 0.0)
        buy = safe_float(auc.get("auc_buy"), 0.0)
        sell = safe_float(auc.get("auc_sell"), 0.0)
        strong_thresh = 10.0 if is_20cm_symbol(sym) else 5.0
        is_s5 = chg >= strong_thresh

        for tcode, tname in pairs:
            b = theme_buckets.setdefault(
                tcode,
                {
                    "theme_code": tcode,
                    "theme_name": tname,
                    "n": 0,
                    "chg_sum": 0.0,
                    "vr_sum": 0.0,
                    "net_sum": 0.0,
                    "buy_sum": 0.0,
                    "sell_sum": 0.0,
                    "s5": 0,
                    "pos": 0,
                    "neg": 0,
                    "has_net_data": False,
                    "peers": [],
                },
            )
            b["n"] += 1
            b["chg_sum"] += chg
            b["vr_sum"] += vr
            b["net_sum"] += net
            b["buy_sum"] += buy
            b["sell_sum"] += sell
            if is_s5:
                b["s5"] += 1
            if net > 0:
                b["pos"] += 1
                b["has_net_data"] = True
            elif net < 0:
                b["neg"] += 1
                b["has_net_data"] = True
            if buy > 0 or sell > 0:
                b["has_net_data"] = True
            b["peers"].append((sym, chg))

    # Precompute factors + filter n < 5
    pre_list: list[dict[str, Any]] = []
    main_rank_pool: list[dict[str, Any]] = []
    theme_peer_ranks: dict[str, dict[str, int]] = {}

    for tcode, b in theme_buckets.items():
        n = int(b["n"])
        if n < 5:
            continue
        peers_sorted = sorted(b["peers"], key=lambda x: -x[1])
        theme_peer_ranks[tcode] = {sym: idx for idx, (sym, _chg) in enumerate(peers_sorted, start=1)}

        avg_vr = b["vr_sum"] / n
        avg_chg = b["chg_sum"] / n
        s5_ratio = b["s5"] / n
        buy_sum = b["buy_sum"]
        sell_sum = b["sell_sum"]
        bs = (buy_sum / sell_sum) if sell_sum > 0 else (1.5 if buy_sum > 0 else 0.0)
        pn_total = b["pos"] + b["neg"]
        out_ratio = (b["neg"] / pn_total) if (b["has_net_data"] and pn_total > 0) else 0.5

        rec = {
            "theme_code": tcode,
            "theme_name": b["theme_name"],
            "stock_count": n,
            "strong_cnt": int(b["s5"]),
            "strong_ratio": round(s5_ratio, 4),
            "auc_net": round(b["net_sum"], 2),
            "auc_buy": round(buy_sum, 2),
            "auc_sell": round(sell_sum, 2),
            "bs_ratio": round(bs, 3),
            "out_ratio": round(out_ratio, 4),
            "avg_vr": round(avg_vr, 3),
            "avg_chg": round(avg_chg, 3),
            "has_net_data": bool(b["has_net_data"]),
            "sector_score": 10,
            "is_emerging_small": False,
            "is_fake_strong": False,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        }
        pre_list.append(rec)
        if n >= 15:
            main_rank_pool.append(rec)

    pool_has_net = any(x["has_net_data"] for x in main_rank_pool)
    net_vals = [x["auc_net"] for x in main_rank_pool]
    bs_vals = [x["bs_ratio"] for x in main_rank_pool]
    s5r_vals = [x["strong_ratio"] for x in main_rank_pool]
    s5_vals = [float(x["strong_cnt"]) for x in main_rank_pool]
    vr_vals = [x["avg_vr"] for x in main_rank_pool]
    chg_vals = [x["avg_chg"] for x in main_rank_pool]

    burst_by_key: dict[str, dict[str, Any]] = {}
    for bt in burst_themes or []:
        bcode = str(bt.get("theme_symbol") or bt.get("theme_code") or "").strip()
        bname = str(bt.get("theme_name") or "").strip()
        if bcode:
            burst_by_key[bcode] = bt
            burst_by_key[f"{bcode}k"] = bt
        if bname:
            burst_by_key[bname] = bt

    theme_scores: dict[str, dict[str, Any]] = {}
    for rec in pre_list:
        n = rec["stock_count"]
        s5 = rec["strong_cnt"]
        net = rec["auc_net"]
        out_ratio = rec["out_ratio"]
        s5_ratio = rec["strong_ratio"]

        if n < 15:
            # Emerging small-sample fast-track: 5 <= n < 15
            net_ok = (net > 0 and out_ratio < 0.45) if rec["has_net_data"] else (rec["avg_chg"] >= 1.8)
            if s5 >= 2 and s5_ratio >= 0.25 and net_ok:
                net_bonus = min(4.0, net / 5e7) if rec["has_net_data"] else min(3.0, max(0.0, rec["avg_chg"] * 0.6))
                raw_small = round(10.0 + min(4.0, s5_ratio * 10.0) + net_bonus)
                rec["sector_score"] = max(12, min(18, int(raw_small)))
                rec["is_emerging_small"] = True
            else:
                rec["sector_score"] = 10
        else:
            if pool_has_net:
                pct_score = (
                    0.30 * _strict_percentile(net_vals, net)
                    + 0.20 * _strict_percentile(bs_vals, rec["bs_ratio"])
                    + 0.15 * _strict_percentile(s5r_vals, s5_ratio)
                    + 0.15 * _strict_percentile(s5_vals, float(s5))
                    + 0.10 * _strict_percentile(vr_vals, rec["avg_vr"])
                    + 0.10 * _strict_percentile(chg_vals, rec["avg_chg"])
                )
            else:
                # Historical days without auc_net: renormalize across breadth, surge & volume ratio
                pct_score = (
                    0.30 * _strict_percentile(s5r_vals, s5_ratio)
                    + 0.30 * _strict_percentile(s5_vals, float(s5))
                    + 0.20 * _strict_percentile(vr_vals, rec["avg_vr"])
                    + 0.20 * _strict_percentile(chg_vals, rec["avg_chg"])
                )
            score = max(10, min(20, round(pct_score * 20.0)))
            if s5 == 0:
                score = 10
            elif rec["has_net_data"] and net < 0 and out_ratio >= 0.45:
                score = 10
            elif rec["has_net_data"] and net >= 0 and out_ratio > 0.55:
                score = min(score, 14)
                rec["is_fake_strong"] = True
            rec["sector_score"] = int(score)

        bt = burst_by_key.get(rec["theme_code"]) or burst_by_key.get(rec["theme_name"])
        if bt:
            burst_val = round(safe_float(bt.get("bid_volume_burst"), 0.0), 2)
            rec["is_burst_anomaly"] = True
            rec["burst_ratio"] = burst_val
            if not rec["has_net_data"] and safe_float(bt.get("main_net_amount"), 0.0) != 0.0:
                rec["auc_net"] = round(safe_float(bt.get("main_net_amount"), 0.0), 2)
            if not rec["is_fake_strong"]:
                boost = 2 if burst_val >= 3.0 else 1
                rec["sector_score"] = min(20, max(14, int(rec["sector_score"]) + boost))

        theme_scores[rec["theme_code"]] = rec

    ranked_themes = enrich_sector_strength_100(list(theme_scores.values()), sort_output=True)
    enriched_map = {str(t["theme_code"]): t for t in ranked_themes}
    return {
        "themes": ranked_themes,
        "theme_scores": enriched_map,
        "sym_themes": sym_themes,
        "theme_peer_ranks": theme_peer_ranks,
    }


def compute_stock_sector_score(
    symbol: str,
    sym_themes: dict[str, list[tuple[str, str]]],
    theme_scores: dict[str, dict[str, Any]],
    theme_peer_ranks: dict[str, dict[str, int]],
) -> tuple[str, int, int]:
    """Return `(best_theme_name, adjusted_sector_score, peer_rank)` with peer-rank discount."""
    sym = str(symbol or "").upper()
    pairs = sym_themes.get(sym, [])
    if not pairs:
        return "", 10, 99

    best_tcode = ""
    best_tname = ""
    best_raw = -1
    best_n = 1
    for tcode, tname in pairs:
        info = theme_scores.get(tcode)
        if not info:
            continue
        sc = int(info.get("sector_score") or 10)
        if sc > best_raw or (sc == best_raw and int(info.get("stock_count") or 0) > best_n):
            best_raw = sc
            best_tcode = tcode
            best_tname = str(info.get("theme_name") or tname)
            best_n = max(1, int(info.get("stock_count") or 1))

    if not best_tcode or best_raw < 0:
        return pairs[0][1], 10, 99

    peer_rank = int((theme_peer_ranks.get(best_tcode) or {}).get(sym, 99))
    if peer_rank <= 3 or (peer_rank / float(best_n)) <= 0.10:
        adj = best_raw
    elif peer_rank <= 8:
        adj = max(10, round(best_raw * 0.85))
    else:
        adj = min(12, best_raw)
    return best_tname, int(adj), peer_rank
