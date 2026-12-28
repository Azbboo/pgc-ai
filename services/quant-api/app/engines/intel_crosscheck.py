"""Price-Volume x Sentiment Cross-Check Quant Engine (PGC-AI v5.0).

100% pure A-share trader Chinese conclusions — zero dev jargon.
Defends against division-by-zero and empty datasets per AGENTS.md redline #7.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.utils.math_safe import safe_float


@dataclass(frozen=True)
class CrowdingVerdict:
    signal_code: str      # LOW_RESONANCE | CROWDED_WARN | DIVERGENCE_WATCH | NEUTRAL
    signal_label: str     # 低位人气启动 | 高位一致预警 | 分歧换手观察 | 常态关注
    crowd_score: int      # 0 ~ 100
    tone: str             # up | warn | gold | neutral
    verdict_text: str


@dataclass(frozen=True)
class LhbProfileVerdict:
    seat_profile: str
    profile_note: str
    tone: str             # up | gold | warn | neutral


def summarize_lhb_profile(seats: list[dict[str, Any]], net_yi: float = 0.0) -> LhbProfileVerdict:
    """Summarize top-5 buy/sell LHB brokerage seats into an actionable pure-Chinese verdict."""
    if not seats:
        if net_yi >= 0.5:
            return LhbProfileVerdict(
                seat_profile="资金净买入",
                profile_note=f"龙虎榜净买入 {net_yi:+.2f} 亿，暂未披露完整席位明细。",
                tone="up",
            )
        if net_yi <= -0.5:
            return LhbProfileVerdict(
                seat_profile="主力净流出",
                profile_note=f"龙虎榜净卖出 {net_yi:+.2f} 亿，次日留意承接力度。",
                tone="warn",
            )
        return LhbProfileVerdict(
            seat_profile="多空平衡",
            profile_note="龙虎榜买卖力量大体均衡，重点看次日集合竞价表态。",
            tone="neutral",
        )

    buy_seats = [s for s in seats if str(s.get("side", "")).upper() == "BUY"]
    sell_seats = [s for s in seats if str(s.get("side", "")).upper() == "SELL"]

    buy_suspect = [s for s in buy_seats if str(s.get("auth_grade") or "") in ("SUSPECT", "SPOOF_RISK")]
    buy_hm = [
        s
        for s in buy_seats
        if s.get("seat_category") == "HOT_MONEY" and str(s.get("auth_grade") or "") not in ("SUSPECT", "SPOOF_RISK")
    ]
    buy_inst = [s for s in buy_seats if s.get("seat_category") == "INSTITUTION"]
    buy_retail = [s for s in buy_seats if s.get("seat_category") == "RETAIL_QUANT"]
    sell_hm = [s for s in sell_seats if s.get("seat_category") == "HOT_MONEY"]
    sell_inst = [s for s in sell_seats if s.get("seat_category") == "INSTITUTION"]

    hm_names = [str(s.get("hot_money_tag") or "").strip() for s in buy_hm if s.get("hot_money_tag")]
    hm_str = "、".join(list(dict.fromkeys(hm_names))[:3])

    if buy_suspect and not buy_hm and not buy_inst and net_yi <= 0.2:
        return LhbProfileVerdict(
            seat_profile="疑似套壳/混用席位",
            profile_note="买榜游资席位未通过真实性验真（体量或换手不匹配），谨防假席位借壳出货。",
            tone="warn",
        )

    if len(buy_retail) >= 3 or (len(buy_retail) >= 2 and net_yi < 0 and not buy_hm and not buy_inst):
        return LhbProfileVerdict(
            seat_profile="拉萨接盘警示",
            profile_note=(
                f"买榜出现 {len(buy_retail)} 家散户/量化一日游席位，龙虎净额 {net_yi:+.2f} 亿，"
                "筹码接力偏散，谨防次日低开核按钮与冲高兑现。"
            ),
            tone="warn",
        )

    if buy_hm and buy_inst and net_yi >= 0.3:
        return LhbProfileVerdict(
            seat_profile="游资机构共振",
            profile_note=(
                f"{hm_str or '一线游资'}联合 {len(buy_inst)} 家机构席位合力扫货，"
                f"龙虎净买 {net_yi:+.2f} 亿，筹码结构优质，留意次日分歧承接。"
            ),
            tone="up",
        )

    if len(buy_hm) >= 2 and net_yi >= 0.0:
        return LhbProfileVerdict(
            seat_profile="知名游资合力",
            profile_note=(
                f"{hm_str or '多家知名游资'}协同上榜买前五，净额 {net_yi:+.2f} 亿，"
                "短线人气与资金合力充足，避免一致顶一字追高，优先看分歧换手。"
            ),
            tone="up",
        )

    if len(buy_inst) >= 2 and net_yi >= 0.2:
        return LhbProfileVerdict(
            seat_profile="机构主力主导",
            profile_note=(
                f"{len(buy_inst)} 家机构专用席位大额买入，龙虎净额 {net_yi:+.2f} 亿，"
                "偏向趋势中军逻辑，适合沿 5 日线或分时均价线回踩低吸。"
            ),
            tone="gold",
        )

    if (len(sell_hm) >= 2 or len(sell_inst) >= 2) and net_yi <= -0.4:
        return LhbProfileVerdict(
            seat_profile="主力兑现派发",
            profile_note=(
                f"卖榜现游资/机构集中出货，龙虎净额 {net_yi:+.2f} 亿，"
                "若盘中反抽无力切忌盲目接飞刀。"
            ),
            tone="warn",
        )

    if buy_hm:
        return LhbProfileVerdict(
            seat_profile="游资主攻上榜",
            profile_note=(
                f"{hm_str or '游资席位'}现身买榜，龙虎净额 {net_yi:+.2f} 亿，"
                "关注次日开盘承接及所属题材梯队配合度。"
            ),
            tone="gold",
        )

    return LhbProfileVerdict(
        seat_profile="多空分歧博弈",
        profile_note=f"买卖席位分布均衡，龙虎净额 {net_yi:+.2f} 亿，以次日盘口强弱定去留。",
        tone="neutral",
    )


def evaluate_crowding_and_resonance(
    *,
    rank_num: int | None = None,
    rank_change: int = 0,
    pct_chg: float = 0.0,
    boards: int = 0,
    vol_mult: float | None = None,
    clip_bull_cnt: int = 0,
    lhb_profile: str = "",
    anomaly_risk: str = "SAFE",
    meta_pct: int = 0,
) -> CrowdingVerdict:
    """Evaluate popularity crowding vs early low-position resonance (anti-nuclear-button engine)."""
    rk = rank_num if (rank_num is not None and rank_num > 0) else 999
    pct = safe_float(pct_chg, 0.0)
    vm = safe_float(vol_mult, 0.0)

    # Compute 0~100 crowding heat score
    score = 20
    if rk <= 10:
        score += 40
    elif rk <= 25:
        score += 26
    elif rk <= 50:
        score += 14
    if boards >= 4:
        score += 24
    elif boards >= 2:
        score += 12
    elif boards == 1:
        score += 6
    if clip_bull_cnt >= 2:
        score += 15
    elif clip_bull_cnt == 1:
        score += 7
    if vm >= 3.5:
        score += 10
    if anomaly_risk == "DANGER":
        score += 12
    if meta_pct >= 55:
        score += 10
    score = max(5, min(99, int(score)))

    is_retail_lhb = "拉萨" in lhb_profile or "兑现" in lhb_profile

    # 1. High-position crowded warning (consistency trap!)
    if (
        (rk <= 15 and (boards >= 3 or vm >= 3.5 or clip_bull_cnt >= 2))
        or (boards >= 4 and anomaly_risk == "DANGER")
        or (score >= 78 and (boards >= 2 or meta_pct >= 55))
    ):
        reasons: list[str] = []
        if rk <= 15:
            reasons.append(f"全网人气冲至第 {rk} 名")
        if boards >= 3:
            reasons.append(f"已处 {boards} 板高位")
        if clip_bull_cnt >= 2:
            reasons.append(f"你的摘录中有 {clip_bull_cnt} 篇看多")
        if is_retail_lhb:
            reasons.append(f"龙虎榜现「{lhb_profile}」")
        if anomaly_risk == "DANGER":
            reasons.append("逼近监管异动红线")
        if meta_pct >= 55:
            reasons.append("纯情绪玄学占比偏高")
        detail = "、".join(reasons) if reasons else "人气高度一致且位置偏高"
        return CrowdingVerdict(
            signal_code="CROWDED_WARN",
            signal_label="高位一致预警",
            crowd_score=score,
            tone="warn",
            verdict_text=f"{detail}，市场预期过于一致，次日严防高开兑现或核按钮，切勿追高接力。",
        )

    # 2. Early low-position popularity resonance (high odds!)
    if (
        rk <= 45
        and boards <= 2
        and (rank_change >= 8 or (1 <= boards <= 2 and pct >= 5.0) or (1.4 <= vm <= 3.4 and pct >= 2.0))
        and not is_retail_lhb
        and anomaly_risk != "DANGER"
    ):
        volume_text = f"量比 {vm:.2f} 倍" if vm > 0 else "量比待补"
        jump_txt = f"排名飙升 {rank_change} 位" if rank_change >= 8 else f"人气位列第 {rk} 名"
        lhb_txt = f"，叠加龙虎榜「{lhb_profile}」" if lhb_profile and "多空" not in lhb_profile else ""
        return CrowdingVerdict(
            signal_code="LOW_RESONANCE",
            signal_label="低位人气启动",
            crowd_score=score,
            tone="up",
            verdict_text=f"{jump_txt}且处于启动/低位换手阶段（{volume_text}）{lhb_txt}，资金关注度初起，优先盯分歧回踩低吸点。",
        )

    # 3. Active divergence watch
    if rk <= 50 or boards >= 1 or clip_bull_cnt >= 1:
        return CrowdingVerdict(
            signal_code="DIVERGENCE_WATCH",
            signal_label="分歧换手观察",
            crowd_score=score,
            tone="gold",
            verdict_text="具备一定市场辨识度但尚未过度一致，观察次日早盘承接与所属板块涨停助攻强度。",
        )

    return CrowdingVerdict(
        signal_code="NEUTRAL",
        signal_label="常态关注",
        crowd_score=score,
        tone="neutral",
        verdict_text="当前舆情热度温和、筹码关注度未拥挤，回归均线趋势与板块主线逻辑本身研判。",
    )


def evaluate_clip_mention(
    *,
    stance: str,
    pct_chg: float,
    boards: int,
    vol_mult: float | None,
    crowding: CrowdingVerdict,
    lhb_profile: str,
    anomaly_risk: str,
    meta_pct: int,
) -> tuple[str, str]:
    """Cross-verify a blogger/forum stock mention against real market structure & LHB."""
    st = stance.upper()
    if st == "BEAR":
        return "谨慎回避", f"原帖提示风险/兑现；盘面现涨 {pct_chg:+.2f}%，建议尊重风控信号、不盲目接飞刀。"

    if crowding.signal_code == "CROWDED_WARN":
        return (
            "一致防坑",
            f"警惕吹票接盘！{crowding.verdict_text}",
        )

    if anomaly_risk == "DANGER" or (meta_pct >= 55 and boards >= 3):
        return (
            "高位回避",
            f"监管异动红线逼近或纯玄学高位博弈（{boards}板），虽有帖子看多但盈亏比极差，严禁追高。",
        )

    if "拉萨" in lhb_profile or "兑现" in lhb_profile:
        return "分歧观察", f"龙虎榜提示「{lhb_profile}」，留意次日承接。{crowding.verdict_text}"

    if crowding.signal_code == "UNAVAILABLE":
        return "分歧观察", crowding.verdict_text

    if crowding.signal_code == "LOW_RESONANCE" or (
        lhb_profile in ("游资机构共振", "知名游资合力", "机构主力主导") and boards <= 2
    ):
        return (
            "共振关注",
            f"舆情与盘面良性共振（{crowding.signal_label}，{lhb_profile or '量价健康'}），建议等分歧回踩 5 日线/分时均价线低吸。",
        )

    if st == "PULLBACK" and -5.0 <= pct_chg <= 4.0 and vol_mult is not None and 0 < vol_mult <= 1.5:
        return (
            "共振关注",
            f"贴合缩量回踩低吸逻辑（现涨 {pct_chg:+.2f}%，量比 {vol_mult:.2f}倍），盯紧 5 日/10 日线支撑与止损纪律。",
        )

    return (
        "分歧观察",
        f"当日涨跌 {pct_chg:+.2f}%（{boards}板），{crowding.signal_label}；建议结合次日竞价承接再定去留。",
    )
