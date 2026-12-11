"""KPL Sector Strength v3 Engine (Cross-Sectional Percentile + Bidirectional Breadth + Peer-Rank Discount)."""

from __future__ import annotations

from typing import Any

from app.engines.call_auction.seal_state_machine import is_20cm_symbol
from app.utils.math_safe import safe_float


def _strict_percentile(vals: list[float], x: float) -> float:
    if not vals:
        return 0.5
    less = sum(1 for v in vals if v < x)
    return less / float(len(vals))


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

    ranked_themes = sorted(
        theme_scores.values(),
        key=lambda x: (-int(x["sector_score"]), -int(bool(x.get("is_burst_anomaly"))), -float(x["auc_net"]), -int(x["strong_cnt"])),
    )
    return {
        "themes": ranked_themes,
        "theme_scores": theme_scores,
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
