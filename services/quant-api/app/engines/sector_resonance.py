"""Four-Dimensional Sector Resonance Engine & Lifecycle Classifier (ADR-007 Phase 2).

Pure deterministic, strictly zero-future-leakage engine scoring sectors across 3 levels:
  - SUPER: 12 L1 Super-Sectors (e.g. SUPER_CONSUMER aggregating 25 consumer sub-industries)
  - INDUSTRY: Fine-grained sub-industries (member_count >= 5)
  - CONCEPT: Curated JX/KPL concept themes

4 Dimensions (0 ~ 100):
  1. Breadth (25%): red_ratio_pct + median_pct + multi-sub-industry diffusion
  2. Trend & Relative Strength (30%): rs_1d / rs_5d / rank_delta_3d + MA10/MA20 position
  3. Volume & Capital/ETF Flow (30%): 5D mild volume expansion + main net flow / ETF share flow / turnover share delta
  4. Policy/News Catalyst Density (15%): rolling 72h catalyst count (cleanly re-normalized when news is quiet)

4 Lifecycle Stages (pure Chinese trader labels):
  - EMERGING (潜伏起势)
  - FERMENTING (主线发酵)
  - CROWDED (拥挤过热)
  - NEUTRAL (弱势轮动)
"""

from __future__ import annotations

from statistics import median
from typing import Any

from app.domains.market.pulse_fields import observed
from app.engines.sector_decision import assess, describe_phase
from app.utils.math_safe import clamp, safe_div, safe_float

LIFECYCLE_LABELS_CN: dict[str, str] = {
    "EMERGING": "潜伏起势",
    "FERMENTING": "主线发酵",
    "CROWDED": "拥挤过热",
    "NEUTRAL": "弱势轮动",
}


def _pctile_rank(values: list[float], x: float) -> float:
    """Strict smooth cross-sectional percentile in [0.0, 1.0] (tie-averaged)."""
    n = len(values)
    if n <= 1:
        return 0.5
    less = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return clamp((less + 0.5 * max(0, equal - 1)) / float(n - 1), 0.0, 1.0)


def _vol_sweet_score(vol_ratio_5d: float) -> float:
    """Inverted-U volume expansion score in [0.0, 1.0] peaking at healthy 1.20x ~ 2.40x expansion."""
    vr = safe_float(vol_ratio_5d, 1.0)
    if vr <= 0.65:
        return 0.15
    if vr < 1.15:
        return clamp(0.15 + (vr - 0.65) * 1.30, 0.15, 0.80)
    if vr <= 2.40:
        return clamp(0.80 + (1.0 - abs(vr - 1.65) / 0.85) * 0.20, 0.80, 1.0)
    if vr <= 3.50:
        return clamp(0.80 - (vr - 2.40) * 0.40, 0.35, 0.80)
    return 0.25


def _build_reason_brief(rec: dict[str, Any]) -> str:
    """Generate a concise pure-Chinese trader explanation with zero engineering jargon."""
    stage = str(rec.get("lifecycle_stage") or "NEUTRAL")
    red = safe_float(rec.get("red_ratio_pct"), 0.0)
    rs1 = safe_float(rec.get("rs_1d_pct"), 0.0)
    rs5 = safe_float(rec.get("rs_5d_pct"), 0.0)
    vr = safe_float(rec.get("vol_ratio_5d"), 1.0)
    zt = int(rec.get("zt_cnt") or 0)
    subs = int(rec.get("zt_sub_industries") or 0)
    etf5 = safe_float(rec.get("etf_net_5d_yi"), 0.0)
    mf5 = safe_float(rec.get("mf_net_5d_yi"), 0.0)
    cat = int(rec.get("catalyst_cnt_72h") or 0)

    parts: list[str] = []
    if stage == "CROWDED":
        parts.append("短期放量加速或高位分歧，警惕拥挤追高")
    elif rs1 >= 0.8 and red < 45.0:
        parts.append(f"弱市逆势抗跌（跑赢全市场 {rs1:+.2f}%）")
    elif red >= 65.0:
        parts.append(f"板块普涨红盘率 {red:.0f}%")
    elif rs5 >= 1.5:
        parts.append(f"近5日持续跑赢大盘 {rs5:+.2f}%")

    if subs >= 3 and zt >= 4:
        parts.append(f"{zt}家涨停横跨{subs}个细分方向形成合力")
    elif zt >= 2:
        parts.append(f"{zt}家涨停领涨")
    if vr >= 1.15:
        parts.append(f"成交额为近五日均值的 {vr:.2f} 倍")
    if rec.get("has_etf_5d") and etf5 > 0.2:
        parts.append(f"近5日行业基金估算净流入 {etf5:+.2f} 亿")
    elif rec.get("has_mf_5d") and mf5 > 1.0:
        parts.append(f"近5日主力净流入 {mf5:+.1f} 亿")
    if cat >= 1:
        parts.append(f"近3日政策/行业催化 {cat} 条")
    return "；".join(parts[:3]) if parts else f"红盘率 {red:.0f}%，近5日相对强弱 {rs5:+.2f}%。"


def compute_sector_universe_series(
    *,
    dates: list[str],
    level: str,
    sector_defs: dict[str, dict[str, Any]],
    bars_by_date: dict[str, list[dict[str, Any]]],
    limits_by_date: dict[str, dict[str, dict[str, Any]]],
    industry_map: dict[str, str],
    capital_flow_by_date: dict[str, dict[str, dict[str, Any]]] | None = None,
    etf_flow_by_date: dict[str, list[dict[str, Any]]] | None = None,
    theme_flow_by_date: dict[str, dict[str, dict[str, Any]]] | None = None,
    catalyst_counts_by_date: dict[str, dict[str, int]] | None = None,
    definitions: dict[str, dict[str, dict[str, Any]]] | None = None,
    prior_etf_day: str | None = None,
    min_members: int = 5,
    industries_by_date: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Compute strictly causal (zero-future-leakage) daily resonance rows for one sector level.

    `sector_defs` maps `sector_code -> {sector_name, parent_sector_id, members: set[str]}`.
    """
    ordered_dates = sorted(set(dates))
    if not ordered_dates or (not sector_defs and not definitions):
        return []

    cf_by_d = capital_flow_by_date or {}
    etf_by_d = etf_flow_by_date or {}
    tf_by_d = theme_flow_by_date or {}
    cat_by_d = catalyst_counts_by_date or {}

    # Running causal state per sector (updated strictly chronologically t = 0..T-1)
    mkt_idx = 1000.0
    mkt_idx_hist: list[float] = []
    sec_idx: dict[str, float] = {}
    sec_idx_hist: dict[str, list[float]] = {}
    sec_amt_hist: dict[str, list[float]] = {}
    sec_share_hist: dict[str, list[float]] = {}
    sec_mf_hist: dict[str, list[float]] = {}
    sec_etf_hist: dict[str, list[float]] = {}
    sec_rank_hist: dict[str, list[int]] = {}
    sec_red_hist: dict[str, list[float]] = {}
    sec_vr_hist: dict[str, list[float]] = {}

    mf_coverage: dict[str, list[bool]] = {}
    etf_coverage: dict[str, list[bool]] = {}
    previous: dict[str, dict[str, Any]] = {}
    last_seen: dict[str, int] = {}
    all_rows: list[dict[str, Any]] = []

    for position, td in enumerate(ordered_dates):
        industries = industries_by_date.get(td, {}) if industries_by_date is not None else industry_map
        day_bars = bars_by_date.get(td, [])
        if not day_bars:
            continue
        non_st_bars: dict[str, dict[str, Any]] = {}
        pcts_mkt: list[float] = []
        mkt_total_amt = 0.0
        for b in day_bars:
            nm = str(b.get("name") or "")
            if "ST" in nm.upper() or "退" in nm:
                continue
            sym = str(b.get("symbol") or "").upper()
            if not sym:
                continue
            p = safe_float(b.get("pct_chg"), 0.0)
            a = max(0.0, safe_float(b.get("amount_yi"), 0.0))
            non_st_bars[sym] = b
            pcts_mkt.append(p)
            mkt_total_amt += a

        if not pcts_mkt:
            continue
        mkt_avg_pct = sum(pcts_mkt) / float(len(pcts_mkt))
        mkt_idx = max(1.0, mkt_idx * (1.0 + mkt_avg_pct / 100.0))
        mkt_idx_hist.append(mkt_idx)
        mkt_5d_base = mkt_idx_hist[-6] if len(mkt_idx_hist) >= 6 else mkt_idx_hist[0]
        mkt_20d_base = mkt_idx_hist[-21] if len(mkt_idx_hist) >= 21 else mkt_idx_hist[0]
        mkt_ret_5d = ((mkt_idx / mkt_5d_base) - 1.0) * 100.0 if mkt_5d_base > 0 else 0.0
        mkt_ret_20d = ((mkt_idx / mkt_20d_base) - 1.0) * 100.0 if mkt_20d_base > 0 else 0.0

        day_lims = limits_by_date.get(td, {})
        zt_syms = {
            sym.upper()
            for sym, lp in day_lims.items()
            if lp.get("limit_type") == "u"
            and not bool(lp.get("is_break"))
            and "ST" not in str(lp.get("name") or "").upper()
            and "退" not in str(lp.get("name") or "")
        }

        day_cf = cf_by_d.get(td, {})
        day_tf = tf_by_d.get(td, {})
        day_cat = cat_by_d.get(td, {})

        # Aggregate ETF daily net inflow per super_sector_id
        etf_today_by_super: dict[str, float] = {}
        prev_td = ordered_dates[position - 1] if position else prior_etf_day
        published = etf_by_d.get(prev_td, ()) if prev_td and prev_td < td else ()
        for er in published:
            sid = str(er.get("super_sector_id") or "")
            flow = observed(er.get("est_net_inflow_yi"))
            if sid and flow is not None:
                etf_today_by_super[sid] = etf_today_by_super.get(sid, 0.0) + safe_float(flow)

        day_candidates: list[dict[str, Any]] = []
        available = definitions.get(td, {}) if definitions is not None else sector_defs
        for scode, sdef in available.items():
            members = sdef.get("members") or set()
            matched_syms = sorted(s for s in members if s in non_st_bars)
            n = len(matched_syms)
            if n < min_members:
                continue

            if last_seen.get(scode, position - 1) != position - 1:
                # Missing sessions invalidate lookbacks, including the comparison to market.
                for history in (sec_idx, sec_idx_hist, sec_amt_hist, sec_share_hist, sec_mf_hist, sec_etf_hist,
                                sec_rank_hist, sec_red_hist, sec_vr_hist, previous, mf_coverage, etf_coverage):
                    history.pop(scode, None)
            last_seen[scode] = position
            pcts = [safe_float(non_st_bars[s].get("pct_chg"), 0.0) for s in matched_syms]
            amts = [max(0.0, safe_float(non_st_bars[s].get("amount_yi"), 0.0)) for s in matched_syms]
            adv_cnt = sum(1 for p in pcts if p > 0.0)
            strong_3_cnt = sum(1 for p in pcts if p >= 3.0)
            red_ratio = round(100.0 * adv_cnt / float(n), 1)
            avg_pct = round(sum(pcts) / float(n), 2)
            med_pct = round(float(median(pcts)), 2)
            amt_yi = round(sum(amts), 2)
            amt_share = round(safe_div(amt_yi, mkt_total_amt, 0.0) * 100.0, 3)

            sec_zt_syms = [s for s in matched_syms if s in zt_syms]
            zt_cnt = len(sec_zt_syms)
            zt_inds = {industries.get(s, "") for s in sec_zt_syms if industries.get(s, "")}
            strong_inds = {
                industries.get(s, "")
                for s in matched_syms
                if safe_float(non_st_bars[s].get("pct_chg"), 0.0) >= 3.0 and industries.get(s, "")
            }
            zt_sub_industries = len(zt_inds)

            # Synthetic compounded sector index & MA10/MA20 (strictly causal)
            prev_c = sec_idx.get(scode, 1000.0)
            cur_c = round(max(1.0, prev_c * (1.0 + avg_pct / 100.0)), 4)
            sec_idx[scode] = cur_c
            idx_h = sec_idx_hist.setdefault(scode, [])
            idx_h.append(cur_c)
            ma10 = sum(idx_h[-10:]) / float(len(idx_h[-10:]))
            ma20 = sum(idx_h[-20:]) / float(len(idx_h[-20:]))
            above_ma10 = cur_c >= ma10 if len(idx_h) >= 2 else (avg_pct >= 0.0)
            above_ma20 = cur_c >= ma20 if len(idx_h) >= 2 else above_ma10

            s_5d_base = idx_h[-6] if len(idx_h) >= 6 else idx_h[0]
            s_20d_base = idx_h[-21] if len(idx_h) >= 21 else idx_h[0]
            s_ret_5d = ((cur_c / s_5d_base) - 1.0) * 100.0 if s_5d_base > 0 else avg_pct
            s_ret_20d = ((cur_c / s_20d_base) - 1.0) * 100.0 if s_20d_base > 0 else s_ret_5d

            rs_1d = round(avg_pct - mkt_avg_pct, 2)
            rs_5d = round(s_ret_5d - mkt_ret_5d, 2)
            rs_20d = round(s_ret_20d - mkt_ret_20d, 2)

            # Volume ratio vs strictly prior 5 trading days
            a_hist = sec_amt_hist.setdefault(scode, [])
            prev5_amt = a_hist[-5:]
            avg_prev5_amt = sum(prev5_amt) / float(len(prev5_amt)) if len(prev5_amt) >= 2 else 0.0
            vol_ratio_5d = round(safe_div(amt_yi, avg_prev5_amt, 1.0), 2) if avg_prev5_amt > 0 else 1.0
            a_hist.append(amt_yi)

            sh_hist = sec_share_hist.setdefault(scode, [])
            prev5_sh = sh_hist[-5:]
            avg_prev5_sh = sum(prev5_sh) / float(len(prev5_sh)) if len(prev5_sh) >= 2 else amt_share
            share_delta_5d = round(amt_share - avg_prev5_sh, 4)
            prev20_sh_max = max(sh_hist[-20:]) if len(sh_hist) >= 5 else amt_share
            sh_hist.append(amt_share)

            # Capital flow & ETF flow
            flows = [day_cf[s]["main_net_yi"] for s in matched_syms
                     if s in day_cf and day_cf[s].get("main_net_yi") is not None]
            theme_total = (day_tf.get(scode) or {}).get("mf_net_yi") if level == "CONCEPT" else None
            use_theme = theme_total is not None and len(flows) < n
            mf_today = round(safe_float(theme_total) if use_theme else sum(safe_float(v) for v in flows), 3)
            mf_days = mf_coverage.setdefault(scode, [])
            mf_days.append(use_theme or len(flows) == n)
            mf_h = sec_mf_hist.setdefault(scode, [])
            mf_h.append(mf_today)
            mf_5d = round(sum(mf_h[-5:]), 3)

            parent_id = str(sdef.get("parent_sector_id") or (scode if level == "SUPER" else ""))
            etf_today = round(etf_today_by_super.get(parent_id, 0.0), 3) if parent_id else 0.0
            etf_days = etf_coverage.setdefault(scode, [])
            etf_days.append(bool(parent_id and parent_id in etf_today_by_super))
            etf_h = sec_etf_hist.setdefault(scode, [])
            etf_h.append(etf_today)
            etf_5d = round(sum(etf_h[-5:]), 3) if len(etf_days) >= 5 and all(etf_days[-5:]) else None

            cat_cnt = int(day_cat.get(scode, 0) or day_cat.get(parent_id, 0) or 0)
            strong_ratio = safe_div(strong_3_cnt, n, 0.0)
            breadth_diff = (
                zt_sub_industries * 2.8
                + min(zt_cnt, 20) * 0.55
                + len(strong_inds) * 0.50
                + strong_ratio * 12.0
            )

            # Previous-day climax reversal check (strictly prior days)
            prev_reds = sec_red_hist.get(scode, [])
            prev_vrs = sec_vr_hist.get(scode, [])
            had_recent_climax = (
                len(prev_reds) >= 2
                and max(prev_reds[-2:]) >= 80.0
                and max(prev_vrs[-2:], default=1.0) >= 1.20
            )

            day_candidates.append(
                {
                    "trade_date": td,
                    "level": level,
                    "sector_code": scode,
                    "sector_name": str(sdef.get("sector_name") or scode),
                    "parent_sector_id": parent_id,
                    "member_count": n,
                    "member_date": sdef.get("member_date"),
                    "member_source": sdef.get("source", "directory"),
                    "member_total": len(members),
                    "consecutive_days": len(idx_h),
                    "has_limits": bool(day_lims),
                    "has_mf": use_theme or bool(flows),
                    "mf_covered": n if use_theme else len(flows),
                    "has_mf_5d": len(mf_days) >= 5 and all(mf_days[-5:]),
                    "has_etf_5d": etf_5d is not None,
                    "adv_count": adv_cnt,
                    "red_ratio_pct": red_ratio,
                    "avg_pct": avg_pct,
                    "median_pct": med_pct,
                    "rs_1d_pct": rs_1d,
                    "rs_5d_pct": rs_5d,
                    "rs_20d_pct": rs_20d,
                    "amount_yi": amt_yi,
                    "vol_ratio_5d": vol_ratio_5d,
                    "mkt_amt_share_pct": amt_share,
                    "mf_net_yi": mf_today,
                    "mf_net_5d_yi": mf_5d,
                    "etf_net_5d_yi": etf_5d,
                    "zt_cnt": zt_cnt,
                    "zt_sub_industries": zt_sub_industries,
                    "catalyst_cnt_72h": cat_cnt,
                    "close_idx": cur_c,
                    "above_ma10": above_ma10,
                    "above_ma20": above_ma20,
                    # Auxiliary internal scoring features (stripped before DB write)
                    "_breadth_diff": breadth_diff,
                    "_share_delta_5d": share_delta_5d,
                    "_prev20_sh_max": prev20_sh_max,
                    "_had_recent_climax": had_recent_climax,
                    "_s_ret_5d": round(s_ret_5d, 2),
                }
            )

        if not day_candidates:
            continue

        # Cross-sectional vectors for percentile scoring
        reds = [c["red_ratio_pct"] for c in day_candidates]
        meds = [c["median_pct"] for c in day_candidates]
        bdiffs = [c["_breadth_diff"] for c in day_candidates]
        rs1s = [c["rs_1d_pct"] for c in day_candidates]
        rs5s = [c["rs_5d_pct"] for c in day_candidates]
        mf5s = [c["mf_net_5d_yi"] for c in day_candidates if c["has_mf_5d"]]
        etf5s = [c["etf_net_5d_yi"] for c in day_candidates if c["has_etf_5d"]]
        sh_deltas = [c["_share_delta_5d"] for c in day_candidates]
        cats = [float(c["catalyst_cnt_72h"]) for c in day_candidates]

        has_any_cat = any(c["catalyst_cnt_72h"] > 0 for c in day_candidates)

        # Preliminary rank delta using prior 3-day rank history
        prelim_scores: list[tuple[str, float]] = []
        for c in day_candidates:
            s_breadth = (
                0.35 * _pctile_rank(reds, c["red_ratio_pct"])
                + 0.30 * _pctile_rank(meds, c["median_pct"])
                + 0.35 * _pctile_rank(bdiffs, c["_breadth_diff"])
            )
            ma_bonus = (0.5 if c["above_ma10"] else 0.0) + (0.5 if c["above_ma20"] else 0.0)
            s_trend_pre = (
                0.35 * _pctile_rank(rs1s, c["rs_1d_pct"])
                + 0.45 * _pctile_rank(rs5s, c["rs_5d_pct"])
                + 0.20 * ma_bonus
            )
            v_sweet = _vol_sweet_score(c["vol_ratio_5d"])
            sh_p = _pctile_rank(sh_deltas, c["_share_delta_5d"])
            has_real_mf = c["has_mf_5d"]
            has_real_etf = c["has_etf_5d"]
            if has_real_mf and has_real_etf:
                s_vol = 0.45 * v_sweet + 0.35 * _pctile_rank(mf5s, c["mf_net_5d_yi"]) + 0.20 * _pctile_rank(etf5s, c["etf_net_5d_yi"])
            elif has_real_mf:
                s_vol = 0.50 * v_sweet + 0.50 * _pctile_rank(mf5s, c["mf_net_5d_yi"])
            elif has_real_etf:
                s_vol = 0.55 * v_sweet + 0.25 * sh_p + 0.20 * _pctile_rank(etf5s, c["etf_net_5d_yi"])
            else:
                s_vol = 0.60 * v_sweet + 0.40 * sh_p

            c["_s_breadth"] = s_breadth
            c["_s_trend_pre"] = s_trend_pre
            c["_s_vol"] = s_vol
            prelim_scores.append((c["sector_code"], 0.30 * s_breadth + 0.35 * s_trend_pre + 0.35 * s_vol))

        prelim_sorted = sorted(prelim_scores, key=lambda x: -x[1])
        prelim_rank_map = {code: r for r, (code, _) in enumerate(prelim_sorted, start=1)}

        rank_deltas: list[float] = []
        for c in day_candidates:
            rh = sec_rank_hist.get(c["sector_code"], [])
            prev_ref = rh[-3] if len(rh) >= 3 else (rh[0] if rh else prelim_rank_map[c["sector_code"]])
            delta = int(prev_ref - prelim_rank_map[c["sector_code"]])
            c["rank_delta_3d"] = delta
            rank_deltas.append(float(delta))

        for c in day_candidates:
            s_trend = 0.85 * c["_s_trend_pre"] + 0.15 * _pctile_rank(rank_deltas, float(c["rank_delta_3d"]))
            if has_any_cat:
                cat_abs = min(1.0, c["catalyst_cnt_72h"] / 12.0)
                s_cat = 0.65 * _pctile_rank(cats, float(c["catalyst_cnt_72h"])) + 0.35 * cat_abs
                raw_score = (0.28 * c["_s_breadth"] + 0.27 * s_trend + 0.27 * c["_s_vol"] + 0.18 * s_cat) * 100.0
            else:
                raw_score = (0.32 * c["_s_breadth"] + 0.34 * s_trend + 0.34 * c["_s_vol"]) * 100.0
            c["resonance_score"] = round(clamp(raw_score, 0.0, 99.5), 1)

        day_candidates.sort(key=lambda x: (-x["resonance_score"], -x["rs_5d_pct"], -x["zt_cnt"], x["sector_code"]))
        for rank_idx, c in enumerate(day_candidates, start=1):
            c["rank_today"] = rank_idx
            # Re-compute exact rank_delta_3d against final rank
            rh = sec_rank_hist.setdefault(c["sector_code"], [])
            prev_ref = rh[-3] if len(rh) >= 3 else (rh[0] if rh else rank_idx)
            c["rank_delta_3d"] = int(prev_ref - rank_idx)
            rh.append(rank_idx)

            sec_red_hist.setdefault(c["sector_code"], []).append(c["red_ratio_pct"])
            sec_vr_hist.setdefault(c["sector_code"], []).append(c["vol_ratio_5d"])

            stage, c["decision"] = assess(c)
            c["lifecycle_stage"] = stage
            c["phase"] = describe_phase(c, previous.get(c["sector_code"]))
            previous[c["sector_code"]] = c
            c["lifecycle_label"] = LIFECYCLE_LABELS_CN[stage]
            c["reason_brief"] = _build_reason_brief(c)
            all_rows.append({k: v for k, v in c.items() if not k.startswith("_")})

    return all_rows
