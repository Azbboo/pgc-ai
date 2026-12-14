"""Flagship 3-Lens Mainline Diffusion & Low-Position Ambush Engine (PGC-AI v8.0).

Three switchable veteran-trader diffusion lenses sharing one strict purity & 5-day stock verification core:
  1. `relative_lag`     (相对滞涨埋伏): Excess purity + relative 5D lag vs parent mainline + today's acceleration.
  2. `leader_spillover` (龙头属性外溢): Tracks secondary sub-themes carried by today's mainline limit-up leaders.
  3. `industry_chain`   (产业链上下游): Maps parent mainlines along 4 structured chain tiers (上游→核心部件→设备→应用).
"""

from __future__ import annotations

from typing import Any

from app.domains.review.panoramic.diffusion_stocks import (
    LENS_META,
    STAGE_META,
    classify_relative_stage,
    load_stock_5d_metrics,
    pick_verified_branch_stocks,
)
from app.domains.review.panoramic.diffusion_taxonomy import (
    find_chain_spec,
    is_noise_sub_theme,
    match_chain_tier,
)
from app.utils.math_safe import safe_div, safe_float

__all__ = ["LENS_META", "STAGE_META", "build_diffusion_map", "load_stock_5d_metrics"]


def _build_lens_graph_for_parent(
    *,
    lens_key: str,
    pm: dict[str, Any],
    p_members: set[str],
    parent_ids_all: set[str],
    theme_today_map: dict[str, dict[str, Any]],
    theme_10d_stats: dict[str, dict[str, Any]],
    mem_map: dict[str, list[str]],
    snap_by_sym: dict[str, dict[str, Any]],
    zt_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float | None]],
) -> list[dict[str, Any]]:
    """Discover up to 5 pure sub-segment branches for ONE parent mainline under a specific lens."""
    p_sym = str(pm["theme_symbol"])
    p_name = str(pm["theme_name"])
    te = pm.get("trend_evidence") or {}
    p_cum5 = round(safe_float(te.get("cum_5d_pct"), pm.get("pct_chg", 0.0)), 2)
    if not p_members or te.get("cum_5d_pct") is None:
        return []
    universe = set(snap_by_sym).union(*mem_map.values())
    parent_share = len(p_members) / max(len(universe), len(p_members))
    mem_map = {code: pool for code, pool in mem_map.items()
               if (theme_10d_stats.get(code) or {}).get("cum_5d_pct") is not None}

    def _make_branch(
        sub_ts: str,
        sub_name: str,
        sub_members_list: list[str],
        overlap: int,
        purity_pct: int,
        lift_val: float,
        chain_tier: tuple[str, str] | None,
        lens_badge: str,
        lens_reason: str,
    ) -> dict[str, Any]:
        sub_meta = theme_today_map.get(sub_ts) or {}
        sub_pct = round(safe_float(sub_meta.get("pct_chg"), 0.0), 2)
        sub_net = round(safe_float(sub_meta.get("main_net_amount"), 0.0) / 1e8, 2)
        t10 = theme_10d_stats.get(sub_ts) or {}
        sub_cum5 = round(safe_float(t10.get("cum_5d_pct"), sub_pct), 2)
        sub_zt = sum(1 for s in set(sub_members_list) if s in zt_by_sym)
        sk, lag_5d, accel = classify_relative_stage(
            parent_cum5=p_cum5,
            sub_pct=sub_pct,
            sub_cum5=sub_cum5,
            sub_zt=sub_zt,
            sub_net_yi=sub_net,
        )
        s_lbl, s_tone, s_hint = STAGE_META[sk]
        anchor, default_picks, full_pool = pick_verified_branch_stocks(
            sub_name=sub_name,
            parent_name=p_name,
            sub_cum5=sub_cum5,
            sub_syms=sub_members_list,
            parent_sym_set=p_members,
            snap_by_sym=snap_by_sym,
            zt_by_sym=zt_by_sym,
            stock_5d_map=stock_5d_map,
        )
        return {
            "id": f"br_{lens_key}_{p_sym}_{sub_ts}",
            "parent_id": f"par_{p_sym}",
            "parent_name": p_name,
            "theme_symbol": sub_ts,
            "label": sub_name,
            "stage_key": sk,
            "stage_label": s_lbl,
            "stage_tone": s_tone,
            "stage_hint": s_hint,
            "pct_chg": sub_pct,
            "cum_5d_pct": sub_cum5,
            "lag_vs_parent_5d": lag_5d,
            "today_accel": accel,
            "main_net_yi": sub_net,
            "zt_count": sub_zt,
            "overlap_count": overlap,
            "purity_pct": purity_pct,
            "lift_score": round(lift_val, 1),
            "chain_matched": chain_tier is not None,
            "chain_tier_key": chain_tier[0] if chain_tier else "",
            "chain_tier_label": chain_tier[1] if chain_tier else "",
            "lens_badge": lens_badge,
            "lens_reason": lens_reason,
            "relevance_score": min(99, max(25, purity_pct + (15 if chain_tier else 0))),
            "anchor": anchor,
            "default_stocks": ([anchor] if anchor else []) + default_picks,
            "stock_pool": full_pool,
        }

    # --- Lens 1: Relative Lag & Excess Purity ---
    if lens_key == "relative_lag":
        scored: list[tuple[float, dict[str, Any]]] = []
        for sub_ts, sub_members_list in mem_map.items():
            if sub_ts == p_sym or sub_ts in parent_ids_all:
                continue
            sub_meta = theme_today_map.get(sub_ts)
            if not sub_meta:
                continue
            sub_name = str(sub_meta.get("theme_name") or "").strip()
            if is_noise_sub_theme(sub_name, parent_name=p_name):
                continue
            sub_set = set(sub_members_list)
            sub_len = len(sub_set)
            chain_tier = match_chain_tier(p_name, sub_name)
            max_len = 460 if chain_tier else 260
            if sub_len < 4 or sub_len > max_len:
                continue
            if not chain_tier and p_members and sub_len > max(125, int(len(p_members) * 1.15)):
                continue

            overlap = len(p_members & sub_set) if p_members else 0
            sub_in_parent = safe_div(overlap, sub_len, 0.0)
            lift = safe_div(sub_in_parent, parent_share, 0.0)
            purity_pct = int(round(min(100.0, sub_in_parent * 100.0)))

            if chain_tier is not None:
                if p_members and (overlap < 3 or (sub_in_parent < 0.14 and lift < 2.2)):
                    continue
            else:
                if overlap < 6 or sub_in_parent < 0.25 or lift < 3.2:
                    continue

            t10 = theme_10d_stats.get(sub_ts) or {}
            sub_pct = round(safe_float(sub_meta.get("pct_chg"), 0.0), 2)
            sub_cum5 = round(safe_float(t10.get("cum_5d_pct"), sub_pct), 2)
            lag_5d = p_cum5 - sub_cum5
            if sub_pct < -2.5 and lag_5d < 4.0:
                continue

            lens_badge = f"纯度 {purity_pct}%" + (f" · {chain_tier[1]}" if chain_tier else "")
            lens_reason = (
                f"成分与「{p_name}」重合 {overlap} 股（纯度 {purity_pct}% / 超额关联 {lift:.1f}x），"
                + (f"近 5 日落后母主线 {lag_5d:.1f}% ，能否补涨待核实" if lag_5d >= 2.0 else f"近 5 日已同步走强({sub_cum5:+.1f}%)")
            )
            br = _make_branch(sub_ts, sub_name, sub_members_list, overlap, purity_pct, lift, chain_tier, lens_badge, lens_reason)
            if not br["default_stocks"]:
                continue
            stage_w = 24.0 if br["stage_key"] == "IGNITING" else (20.0 if br["stage_key"] == "LURKING" else 5.0)
            rank_score = purity_pct * 0.6 + min(24.0, lift * 3.2) + (18.0 if chain_tier else 0.0) + stage_w + min(14.0, max(0.0, lag_5d))
            scored.append((rank_score, br))

        scored.sort(key=lambda x: (-x[0], -x[1]["purity_pct"]))
        chosen: list[dict[str, Any]] = []
        climax_cnt = 0
        for _, br in scored:
            if br["stage_key"] == "CLIMAX" and climax_cnt >= 2:
                continue
            chosen.append(br)
            if br["stage_key"] == "CLIMAX":
                climax_cnt += 1
            if len(chosen) >= 5:
                break
        return chosen

    # --- Lens 2: Leader Spillover (龙头属性外溢) ---
    if lens_key == "leader_spillover":
        leaders = [
            (s, int(zt_by_sym[s].get("limit_times") or 1), str((snap_by_sym.get(s) or {}).get("name") or s))
            for s in p_members
            if s in zt_by_sym
        ]
        leaders.sort(key=lambda x: (-x[1], -safe_float((snap_by_sym.get(x[0]) or {}).get("amount_yi"), 0.0)))
        if not leaders:
            leaders = [
                (s, 0, str((snap_by_sym.get(s) or {}).get("name") or s))
                for s in p_members
                if safe_float((snap_by_sym.get(s) or {}).get("pct_chg"), 0.0) >= 5.0
            ][:6]
        leader_syms = {x[0] for x in leaders[:10]}
        leader_name_map = {x[0]: f"{x[2]}({x[1]}板)" if x[1] >= 1 else x[2] for x in leaders[:10]}

        scored_sp: list[tuple[float, dict[str, Any]]] = []
        for sub_ts, sub_members_list in mem_map.items():
            if sub_ts == p_sym or sub_ts in parent_ids_all:
                continue
            sub_meta = theme_today_map.get(sub_ts)
            if not sub_meta:
                continue
            sub_name = str(sub_meta.get("theme_name") or "").strip()
            if is_noise_sub_theme(sub_name, parent_name=p_name):
                continue
            sub_set = set(sub_members_list)
            if len(sub_set) < 4 or len(sub_set) > 320:
                continue
            hit_leaders = [s for s in leader_syms if s in sub_set]
            if not hit_leaders:
                continue
            overlap = len(p_members & sub_set)
            sub_in_parent = safe_div(overlap, len(sub_set), 0.0)
            lift = safe_div(sub_in_parent, parent_share, 0.0)
            chain_tier = match_chain_tier(p_name, sub_name)
            # Strict parent-specific affinity gate: kill unrelated giant boards like 乡村振兴
            if sub_in_parent < 0.22 and not (chain_tier and sub_in_parent >= 0.14) and not (len(hit_leaders) >= 2 and sub_in_parent >= 0.18 and lift >= 2.2):
                continue

            indep_zt = sum(1 for s in sub_set if s in zt_by_sym and s not in leader_syms)
            strong_20cm = sum(
                1
                for s in sub_set
                if s not in leader_syms
                and s.split(".")[0].startswith(("300", "688"))
                and safe_float((snap_by_sym.get(s) or {}).get("pct_chg"), 0.0) >= 5.0
            )
            purity_pct = int(round(min(100.0, sub_in_parent * 100.0)))
            hit_names = "、".join(leader_name_map[s] for s in hit_leaders[:2])
            lens_badge = f"龙头共现 {len(hit_leaders)} 只 · 新增 {indep_zt} 板"
            lens_reason = f"与 {hit_names} 同属该分支，今日另有 {indep_zt} 只独立涨停、{strong_20cm} 只 20cm 大阳"
            br = _make_branch(sub_ts, sub_name, sub_members_list, overlap, purity_pct, lift, chain_tier, lens_badge, lens_reason)
            if not br["default_stocks"]:
                continue
            stage_w = 22.0 if br["stage_key"] == "IGNITING" else (16.0 if br["stage_key"] == "LURKING" else 4.0)
            sp_score = (
                len(hit_leaders) * 16.0
                + min(4, indep_zt) * 9.0
                + min(4, strong_20cm) * 5.0
                + purity_pct * 0.55
                + stage_w
                + (14.0 if chain_tier else 0.0)
            )
            scored_sp.append((sp_score, br))

        scored_sp.sort(key=lambda x: (-x[0], -x[1]["purity_pct"]))
        chosen_sp: list[dict[str, Any]] = []
        sp_climax = 0
        for _, br in scored_sp:
            if br["stage_key"] == "CLIMAX" and sp_climax >= 2:
                continue
            chosen_sp.append(br)
            if br["stage_key"] == "CLIMAX":
                sp_climax += 1
            if len(chosen_sp) >= 5:
                break
        if len(chosen_sp) < 3:
            used_ids = {b["id"] for b in chosen_sp}
            for _, br in scored_sp:
                if br["id"] not in used_ids:
                    chosen_sp.append(br)
                    used_ids.add(br["id"])
                if len(chosen_sp) >= 4:
                    break
        return chosen_sp

    # --- Lens 3: 4-Tier Industry Chain (产业链上下游) ---
    spec = find_chain_spec(p_name)
    chain_branches: list[dict[str, Any]] = []
    used_ts: set[str] = {p_sym}
    if spec is not None:
        for tier in spec.tiers:
            best: tuple[float, str, str, list[str], int, float] | None = None
            for sub_ts, sub_members_list in mem_map.items():
                if sub_ts in used_ts:
                    continue
                sub_meta = theme_today_map.get(sub_ts)
                if not sub_meta:
                    continue
                sub_name = str(sub_meta.get("theme_name") or "").strip()
                if is_noise_sub_theme(sub_name, parent_name=p_name):
                    continue
                kw_idx = next((i for i, kw in enumerate(tier.keywords) if kw in sub_name), -1)
                if kw_idx < 0:
                    continue
                sub_set = set(sub_members_list)
                if len(sub_set) < 4 or len(sub_set) > 700:
                    continue
                ov = len(p_members & sub_set) if p_members else 0
                in_p = safe_div(ov, len(sub_set), 0.0)
                kw_priority = max(0.0, 22.0 - kw_idx * 3.0)
                score_t = kw_priority + in_p * 55.0 + min(24.0, ov * 0.35) + (6.0 if safe_float(sub_meta.get("pct_chg"), 0.0) > 0 else 0.0)
                if best is None or score_t > best[0]:
                    best = (score_t, sub_ts, sub_name, sub_members_list, ov, in_p)
            if best is not None:
                _, sub_ts, sub_name, sub_members_list, ov, in_p = best
                used_ts.add(sub_ts)
                purity_pct = int(round(min(100.0, in_p * 100.0)))
                lift = safe_div(in_p, parent_share, 1.5)
                lens_badge = f"产业链 · {tier.tier_label}"
                lens_reason = f"「{p_name}」{tier.tier_label}名称匹配（重合 {ov} 股），产业链传导为推测，尚未验证订单关系"
                br = _make_branch(sub_ts, sub_name, sub_members_list, ov, purity_pct, lift, (tier.tier_key, tier.tier_label), lens_badge, lens_reason)
                if br["default_stocks"]:
                    chain_branches.append(br)
    return chain_branches


def _assemble_lens_payload(parent_nodes: list[dict[str, Any]], branches: list[dict[str, Any]]) -> dict[str, Any]:
    """Assemble clean deduplicated branch/stock/link payload for one lens."""
    stock_map: dict[str, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []
    clean_branches: list[dict[str, Any]] = []

    for br in branches:
        default_stks = br.get("default_stocks") or []
        clean_branches.append({k: v for k, v in br.items() if k not in ("default_stocks", "anchor")})
        for stk in default_stks:
            sid = f"dstk_{stk['symbol']}"
            ex = stock_map.get(sid)
            if ex is None:
                stock_map[sid] = {"id": sid, **stk, "branch_ids": [br["id"]], "parent_ids": [br["parent_id"]]}
            else:
                if br["id"] not in ex["branch_ids"]:
                    ex["branch_ids"].append(br["id"])
                if br["parent_id"] not in ex["parent_ids"]:
                    ex["parent_ids"].append(br["parent_id"])
                if stk["role_type"] == "ANCHOR":
                    ex["role"] = "分支锚标"
                    ex["role_type"] = "ANCHOR"
            links.append(
                {
                    "id": f"dlnk_{len(links) + 1}",
                    "parent_id": br["parent_id"],
                    "branch_id": br["id"],
                    "stock_id": sid,
                    "symbol": stk["symbol"],
                    "stock_name": stk["name"],
                    "stage_key": br["stage_key"],
                    "role_type": stk["role_type"],
                    "weight": max(1.0, float(br.get("purity_pct") or 20) / 10.0),
                    "reason": stk["reason"],
                }
            )

    active_pids = {b["parent_id"] for b in clean_branches}
    active_parents = [p for p in parent_nodes if p["id"] in active_pids] or parent_nodes
    stocks = list(stock_map.values())
    return {
        "summary": {
            "parent_count": len(active_parents),
            "branch_count": len(clean_branches),
            "igniting_count": sum(1 for b in clean_branches if b["stage_key"] == "IGNITING"),
            "lurking_count": sum(1 for b in clean_branches if b["stage_key"] == "LURKING"),
            "climax_count": sum(1 for b in clean_branches if b["stage_key"] == "CLIMAX"),
            "lurk_stock_count": sum(1 for s in stocks if s["role_type"] in ("LURK", "CATCHUP")),
        },
        "parent_nodes": active_parents,
        "branch_nodes": clean_branches,
        "stock_nodes": stocks,
        "links": links,
    }


def build_diffusion_map(
    *,
    target_td: str,
    mainlines: list[dict[str, Any]],
    all_themes_today: list[dict[str, Any]],
    theme_10d_stats: dict[str, dict[str, Any]],
    mem_map: dict[str, list[str]],
    snap_by_sym: dict[str, dict[str, Any]],
    zt_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float | None]] | None = None,
) -> dict[str, Any]:
    """Build complete 3-lens Diffusion Map payload with backwards-compatible top-level default lens."""
    empty_lens = {
        "summary": {"parent_count": 0, "branch_count": 0, "igniting_count": 0, "lurking_count": 0, "climax_count": 0, "lurk_stock_count": 0},
        "parent_nodes": [],
        "branch_nodes": [],
        "stock_nodes": [],
        "links": [],
    }
    if not mainlines:
        return {
            "trade_date": target_td,
            "default_lens": "relative_lag",
            "available_lenses": LENS_META,
            "lenses": {"relative_lag": empty_lens, "leader_spillover": empty_lens, "industry_chain": empty_lens},
            **empty_lens,
        }

    s5_map = stock_5d_map or {}
    ferment_priority = {"持续主线": 0, "主线发酵": 1, "新启动试错": 2, "支线轮动": 3, "超跌反抽": 4}
    ordered_parents = sorted(
        mainlines,
        key=lambda m: (ferment_priority.get(str(m.get("tier_tag") or ""), 5), int(m.get("rank") or 99)),
    )[:5]
    parent_ids_all = {str(m["theme_symbol"]) for m in ordered_parents}
    theme_today_map = {str(tr.get("theme_symbol") or ""): tr for tr in all_themes_today if tr.get("theme_symbol")}

    parent_nodes: list[dict[str, Any]] = []
    for pm in ordered_parents:
        te = pm.get("trend_evidence") or {}
        p_cum5 = round(safe_float(te.get("cum_5d_pct"), pm.get("pct_chg", 0.0)), 2)
        parent_nodes.append(
            {
                "id": f"par_{pm['theme_symbol']}",
                "theme_symbol": str(pm["theme_symbol"]),
                "label": str(pm["theme_name"]),
                "tier_tag": str(pm.get("tier_tag") or "支线轮动"),
                "trend_pos": str(pm.get("trend_pos") or "震荡整理"),
                "pct_chg": round(safe_float(pm.get("pct_chg"), 0.0), 2),
                "cum_5d_pct": p_cum5,
                "cum_10d_pct": round(safe_float(te.get("cum_10d_pct"), p_cum5), 2),
                "net_5d_yi": round(safe_float(te.get("net_5d_yi"), pm.get("main_net_yi", 0.0)), 1),
                "zt_count": int(pm.get("zt_count") or 0),
                "catalyst_reason": str(pm.get("catalyst_reason") or ""),
            }
        )

    lenses_out: dict[str, dict[str, Any]] = {}
    for lens_key in ("relative_lag", "leader_spillover", "industry_chain"):
        lens_branches: list[dict[str, Any]] = []
        for pm in ordered_parents:
            p_sym = str(pm["theme_symbol"])
            brs = _build_lens_graph_for_parent(
                lens_key=lens_key,
                pm=pm,
                p_members=set(mem_map.get(p_sym, [])),
                parent_ids_all=parent_ids_all,
                theme_today_map=theme_today_map,
                theme_10d_stats=theme_10d_stats,
                mem_map=mem_map,
                snap_by_sym=snap_by_sym,
                zt_by_sym=zt_by_sym,
                stock_5d_map=s5_map,
            )
            lens_branches.extend(brs)
        lenses_out[lens_key] = _assemble_lens_payload(parent_nodes, lens_branches)

    return {
        "trade_date": target_td,
        "default_lens": "relative_lag",
        "available_lenses": LENS_META,
        "lenses": lenses_out,
        **lenses_out["relative_lag"],
    }
