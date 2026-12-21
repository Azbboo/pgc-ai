"""Versioned, explainable conditions shared by ranking, audit and historical snapshots."""
from __future__ import annotations

from typing import Any

RULESET = "2026.12.2"
Row = dict[str, Any]


def assess(c: Row) -> tuple[str, Row]:
    """Evaluate the two discovery lanes separately. Missing evidence is not a failed test."""
    crowded = (
        c["rs_20d_pct"] >= 18
        or (c["vol_ratio_5d"] >= 2.6 and c["mkt_amt_share_pct"] >= c["_prev20_sh_max"] * .90
            and c["rs_5d_pct"] >= 6)
        or (c["_had_recent_climax"] and c["red_ratio_pct"] < 35 and c["avg_pct"] <= -1)
    )
    ready = c["consecutive_days"] >= 21
    broad = c["red_ratio_pct"] >= 65
    across = c["zt_sub_industries"] >= 4
    incoming = c["has_mf_5d"] and c["mf_net_5d_yi"] > 0
    fund = c["has_etf_5d"] and c["etf_net_5d_yi"] > 0
    supported = across or broad or incoming or fund
    strengthening = (
        c["rank_delta_3d"] >= 2 or c["rs_1d_pct"] >= .8
        or (broad and c["zt_sub_industries"] >= 3)
        or (c["rs_5d_pct"] >= .5 and c["vol_ratio_5d"] >= 1.05)
        or fund or across
    )
    rank = c["rank_today"] <= 5
    short_strength = c["rs_5d_pct"] >= 1 or c["_s_ret_5d"] >= 3
    formal = rank and c["resonance_score"] >= 64 and c["above_ma10"] and short_strength and supported
    rising = (c["rank_today"] <= 25 and c["rank_delta_3d"] >= 25
              and (c["red_ratio_pct"] >= 55 or (c.get("mf_net_yi") or 0) > 0 or (c.get("zt_cnt") or 0) >= 2))
    early = (rank or rising) and c["resonance_score"] >= 54 and c["rs_20d_pct"] < 14 and strengthening
    stage = "CROWDED" if crowded else "FERMENTING" if formal else "EMERGING" if early else "NEUTRAL"

    def gate(label: str, ok: bool, actual: str, uncertain: bool = False) -> Row:
        return {"condition": label, "state": "pass" if ok else "unknown" if uncertain else "miss", "actual": actual}

    common = [
        gate("连续 21 个交易日", ready, f"{c['consecutive_days']} 日", True),
        gate("共振排名前五", rank, f"第 {c['rank_today']} 名"),
        gate("未触发拥挤条件", not crowded, "已触发" if crowded else "未触发"),
    ]
    shared = [gate("共振至少 64 分", c["resonance_score"] >= 64, f"{c['resonance_score']:.1f} 分"),
              gate("站上 10 日线", c["above_ma10"], "线上" if c["above_ma10"] else "线下"),
              gate("近五日超额至少 1 点，或涨幅至少 3%", short_strength,
                   f"超额 {c['rs_5d_pct']:+.2f} 点，涨跌 {c['_s_ret_5d']:+.2f}%"),
              gate("红盘至少六成半、涨停覆盖四个行业或五日资金净流入", supported,
                   f"红盘 {c['red_ratio_pct']:.1f}% · " +
                   ("资金流入" if incoming or fund else "多行业涨停" if across else "未见其他支持"),
                   not (c["has_mf_5d"] and c["has_etf_5d"] and c["has_limits"]))]
    signals = [
        gate("共振至少 54 分", c["resonance_score"] >= 54, f"{c['resonance_score']:.1f} 分"),
        gate("20 日超额低于 14 点", c["rs_20d_pct"] < 14, f"{c['rs_20d_pct']:+.2f} 点"),
        gate("排名、相对强度、广度或资金增强", strengthening,
             f"三日排名 {c['rank_delta_3d']:+d} · 当日超额 {c['rs_1d_pct']:+.2f} 点",
             not c["has_etf_5d"] or not c["has_limits"]),
        gate("尚未正式确认", not formal, "符合确认条件" if formal else "可单独观察"),
    ]
    # Raw stage is available to diagnostics. Discovery requires a full observation window.
    early_common = [common[0], gate("排名前五或前二十五且三日跃升并获盘面验证", rank or rising,
                                    f"第{c['rank_today']}名，三日上升{c['rank_delta_3d']}位"),common[2]]
    return stage, {
        "version": RULESET,
        "early": early_common + signals if ready else common[:1],
        "confirmed": common + shared if ready else common[:1],
    }


def describe_phase(row: Row, before: Row | None) -> str:
    if row["consecutive_days"] < 21:
        return "样本积累"
    previous = before.get("lifecycle_stage") if before else ""
    stage = row["lifecycle_stage"]
    if stage == "CROWDED":
        return "高位分歧" if row["avg_pct"] < 0 else "拥挤"
    if stage == "FERMENTING":
        return "延续" if previous == stage else "正式确认"
    if stage == "EMERGING":
        return "重复验证" if previous == stage else "初现迹象"
    if before and previous in ("FERMENTING", "EMERGING"):
        return "退出确认" if previous == "FERMENTING" else "线索失效"
    if row["rank_delta_3d"] > 0 and row["rs_1d_pct"] > 0:
        return "修复" if before and before["rs_1d_pct"] <= 0 else "轮动"
    return "观察中"

