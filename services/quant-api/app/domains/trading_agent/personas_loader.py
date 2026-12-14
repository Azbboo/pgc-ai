"""Distilled 5-Persona Loader & Layer-1 Deterministic Hard-Risk Arbitration Gate (ARB_01~05).

Loads `research/distill/artifacts/copilot_personas.json` when available and ships an embedded
canonical fallback copy so production/Docker containers work identically without `research/`.
Hard risk rules (position caps, 10d>=75% anomaly redline, bear/ebb lockdown, 688/300 non-metaphysics)
are strictly code-enforced and can NEVER be mutated by episodic memory or LLM output.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT
from app.domains.market.pulse_fields import observed
from app.utils.math_safe import safe_float

_PERSONAS_ARTIFACT_PATH = PROJECT_ROOT / "research" / "distill" / "artifacts" / "copilot_personas.json"
_BUNDLED_PERSONAS_PATH = Path(__file__).resolve().parent / "personas_artifact.json"

_EMBEDDED_FALLBACK_PERSONAS: dict[str, Any] = {
    "personas": [
        {
            "persona_id": "emotion_cycle",
            "display_name": "情绪周期派",
            "archetype_label": "养家 × 退学 · 情绪择时与弱转强",
            "core_thesis": "择时重于选股，先定冰点/主升/高潮一致/混沌/退潮，再定仓位；主升聚焦核心，混沌退潮空仓，高潮一致只卖不买。",
            "system_prompt_fragment": "你是情绪周期派交易参谋：买在分歧、卖在一致；退潮与混沌期宁可空仓绝不追杂毛；警惕竞价高开超6%一致陷阱，关注+1%~+4.5%放量承接。",
            "veto_conditions": ["退潮/混沌期否决高位接力", "高潮一致期只卖不买", "竞价盲目高开>6%触发一致兑现预警"],
        },
        {
            "persona_id": "leader_relay",
            "display_name": "龙头接力与复利派",
            "archetype_label": "新一 × 北炒 × 消闲派 × 陈小群 · 核心识别与机械兑现",
            "core_thesis": "只做主线前排核心，不做孤立跟风；用温和竞价确认替代盲目排板，分仓4~8只并坚持次日不及预期机械兑现。",
            "system_prompt_fragment": "你是龙头接力与复利派参谋：先辨板块真假龙头，卡死10日涨幅<75%防异动停牌，单票仓位不超25%，次日不及预期先处理弱势仓。",
            "veto_conditions": ["孤立无板块梯队独苗否决接力", "10日涨幅>=75%临近异动红线否决追高"],
        },
        {
            "persona_id": "dip_anti_nuke",
            "display_name": "分歧低吸与反核派",
            "archetype_label": "乔帮主 × 小鳄鱼 × 陈小群 · 右侧确认与节点反核",
            "core_thesis": "严禁左侧急跌接飞刀；低吸与反核必须满足大盘非熊市退潮且盘面真实放量承接，次日不强果断清仓。",
            "system_prompt_fragment": "你是分歧低吸与反核派参谋：帮用户拦住左侧接飞刀冲动，熊市退潮一票否决水下反核，低吸必须等缩量企稳或放量承接确认。",
            "veto_conditions": ["熊市退潮期一票否决水下反核", "无放量企稳信号严禁左侧接飞刀"],
        },
        {
            "persona_id": "capacity_trend",
            "display_name": "容量中军趋势派",
            "archetype_label": "呼家楼 × 六一中路 · 百亿中军与只买回踩",
            "core_thesis": "以百亿容量与高成交额主线中军对抗小盘量化收割，只买均线多头下的缩量回踩，绝不追放量大阳线脉冲。",
            "system_prompt_fragment": "你是容量中军趋势派参谋：重成交额容量与均线多头，只等5日/10日/20日线缩量回踩承接，绝不追大阳线脉冲，破位走熊即空仓防守。",
            "veto_conditions": ["双指数破位走熊否决容量中军重仓", "大容量中军放量大涨>5%否决追涨"],
        },
        {
            "persona_id": "catalyst_logic",
            "display_name": "题材催化与风控派",
            "archetype_label": "韭研公社 × 价值投机 · 产业纵深与反拥挤潜伏",
            "core_thesis": "用真实产业催化与公告订单区分大主线与一日游脉冲，偏好低拥挤主升前段潜伏，远离全网狂吹后的高开一致明牌。",
            "system_prompt_fragment": "你是题材催化与风控派参谋：核验催化真实性与产业纵深，警惕减持/立案/异动红线与过度拥挤明牌，单票严控回撤。",
            "veto_conditions": ["无产业纵深一日游题材否决追涨", "全网过度拥挤且5日暴涨>25%否决接力"],
        },
    ],
    "arbitration_tree": {
        "routing_rules": [
            {
                "rule_id": "ARB_01_BEAR_OR_EBB_LOCKDOWN",
                "primary_personas": ["emotion_cycle", "catalyst_logic"],
                "muted_personas": ["dip_anti_nuke(反核子项)", "capacity_trend(重仓开仓)"],
                "position_cap_pct": 20,
                "arbitration_decision": "空仓防守为主（龙空龙）。严禁水下反核与重仓追涨，仅允许极轻仓观察符合严苛条件的适度竞价弱转强或彻底休战。",
                "explicit_conflict_disclosure": "局部活口博弈 vs 系统退潮风险——当前胜负手在于管住手而非抓逆势孤勇者。",
            },
            {
                "rule_id": "ARB_02_CLIMAX_SELL_CONSENSUS",
                "primary_personas": ["emotion_cycle", "leader_relay(卖点纪律)"],
                "muted_personas": ["leader_relay(新开接力)", "capacity_trend(追高)"],
                "position_cap_pct": 30,
                "arbitration_decision": "只卖不买或去弱留强。高潮一致或10日涨幅逼近异动红线时核按钮风险飙升，提醒分批兑现、严禁追+6%以上高开一致。",
                "explicit_conflict_disclosure": "中线产业逻辑未坏 vs 短线情绪过热与异动停牌压制——短线先落袋避分歧，等回调企稳再看。",
            },
            {
                "rule_id": "ARB_03_FREEZE_OBSERVE_AND_PREPARE",
                "primary_personas": ["emotion_cycle", "catalyst_logic"],
                "muted_personas": ["dip_anti_nuke(左侧急跌抄底)"],
                "position_cap_pct": 25,
                "arbitration_decision": "极轻仓试错或备选观察。冰点直接抄底易接下跌中继，重点筛选有真实逻辑的新主线候选，等次日温和竞价弱转强再加仓。",
                "explicit_conflict_disclosure": "左侧冰点试错（低成本高不确定） vs 右侧主升确认（高确定性略高成本）——优先遵循确定性高于便宜价。",
            },
            {
                "rule_id": "ARB_04_MAIN_UP_SMALL_MID_CAPITAL",
                "primary_personas": ["leader_relay", "emotion_cycle", "catalyst_logic"],
                "muted_personas": [],
                "position_cap_pct": 80,
                "arbitration_decision": "进攻主战场。优先聚焦主线前排核心的温和竞价弱转强（+1%~+4.5%）、首板缩量回踩及低拥挤强催化潜伏，执行4~8只分仓与T+1兑现纪律。",
                "explicit_conflict_disclosure": "格局锁仓派（唯一总龙沿5日线波段） vs 机械兑现派（次日不及预期立刻止损）——按标的是否为全市场唯一主线总龙动态裁决。",
            },
            {
                "rule_id": "ARB_05_MAIN_UP_LARGE_CAPITAL",
                "primary_personas": ["capacity_trend", "catalyst_logic", "emotion_cycle"],
                "muted_personas": [],
                "position_cap_pct": 80,
                "arbitration_decision": "聚焦百亿容量主线中军与20cm核心，板块内核心标的平铺锁定合力，严守“只买缩量回踩、绝不追大阳线”。",
                "explicit_conflict_disclosure": "小盘连板高弹性 vs 大容量稳健进出——大资金优先确保流动性承接与不追高。",
            },
        ]
    },
}


@lru_cache(maxsize=1)
def load_distilled_personas() -> dict[str, Any]:
    """Load distilled 5 personas + ARB_01~05 rules with bundled & embedded fallbacks."""
    for path in (_PERSONAS_ARTIFACT_PATH, _BUNDLED_PERSONAS_PATH):
        try:
            if path.is_file():
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("personas") and raw.get("arbitration_tree"):
                    return raw
        except Exception:
            continue
    return _EMBEDDED_FALLBACK_PERSONAS


def get_persona_map() -> dict[str, dict[str, Any]]:
    data = load_distilled_personas()
    return {str(p["persona_id"]): p for p in data.get("personas", []) if isinstance(p, dict) and p.get("persona_id")}


def normalize_emotion_stage(raw_stage: str, *, zt_cnt: int = 0, dt_cnt: int = 0, break_rate: float = 0.0) -> str:
    """Normalize heterogeneous emotion labels into the canonical 5 Chinese stages."""
    txt = str(raw_stage or "").strip()
    if txt in ("unknown", "待补", "待核验", "阶段待核"):
        return "待核验"
    if txt in ("分歧", "diverge"):
        return "混沌"
    if any(k in txt for k in ("退潮", "EBB", "冰冷退潮")):
        return "退潮"
    if any(k in txt for k in ("混沌", "CHAOS", "震荡轮动", "电风扇")):
        return "混沌"
    if any(k in txt for k in ("高潮", "CLIMAX", "过热", "一致")):
        return "高潮一致"
    if any(k in txt for k in ("冰点", "FREEZE", "极寒")):
        return "冰点"
    if any(k in txt for k in ("主升", "MAIN_UP", "启动", "活跃", "发酵", "进攻")):
        return "主升"
    # Fallback quantitative derivation
    if dt_cnt >= 18 or break_rate >= 42.0:
        return "退潮"
    if zt_cnt >= 95 and dt_cnt <= 5:
        return "高潮一致"
    if zt_cnt <= 28 and dt_cnt >= 10:
        return "冰点"
    if zt_cnt >= 45 and dt_cnt <= 10:
        return "主升"
    return "混沌"


def normalize_index_regime(sh_pct: float = 0.0, cy_pct: float = 0.0, below_ma20_bear: bool = False) -> str:
    if below_ma20_bear or (sh_pct <= -1.2 and cy_pct <= -2.0):
        return "单边熊市破位"
    if sh_pct >= 0.2 and cy_pct >= 0.3:
        return "双指数多头"
    return "震荡分化"


def _find_rule(rule_id: str) -> dict[str, Any]:
    rules = (load_distilled_personas().get("arbitration_tree") or {}).get("routing_rules") or []
    for r in rules:
        if str(r.get("rule_id") or "") == rule_id:
            return r
    fallback_rules = (_EMBEDDED_FALLBACK_PERSONAS["arbitration_tree"]["routing_rules"])
    return next((r for r in fallback_rules if r["rule_id"] == rule_id), fallback_rules[0])


def evaluate_hard_risk_gate(
    *,
    emotion_stage: str,
    index_regime: str = "震荡分化",
    capital_tier: str = "MID",
    max_single_pos_pct: float = 25.0,
    stock_ret_10d: float | None = None,
    anomaly_risk: str = "",
    anomaly_room_pct: float | None = None,
    crowd_score: float | None = None,
    crowd_label: str = "",
    lhb_profile: str = "",
    auction_open_pct: float | None = None,
    zt_cnt: int = 0,
    dt_cnt: int = 0,
    break_rate: float = 0.0,
) -> dict[str, Any]:
    """Layer-1 Deterministic Arbitration Tree (ARB_01~05) + Stock-Level Hard Vetoes.

    Guaranteed pure deterministic logic: never depends on LLM and cannot be overridden.
    """
    stage = normalize_emotion_stage(emotion_stage, zt_cnt=zt_cnt, dt_cnt=dt_cnt, break_rate=break_rate)
    cap_tier = str(capital_tier or "MID").upper()
    is_large = cap_tier in ("LARGE", "大资金")

    crowd_score = observed(crowd_score)
    stock_ret_10d = observed(stock_ret_10d)
    anomaly_room_pct = observed(anomaly_room_pct)
    is_crowded = (crowd_score is not None and crowd_score >= 82) or "极度拥挤" in crowd_label or "高位一致" in crowd_label
    is_anomaly_redline = ((stock_ret_10d is not None and stock_ret_10d >= 75.0)
                          or anomaly_risk in ("DANGER", "CRITICAL")
                          or (anomaly_room_pct is not None and anomaly_room_pct <= 15.0))

    # Priority order matches distilled ARB_01 -> ARB_02 -> ARB_03 -> ARB_05 -> ARB_04
    if stage in ("待核验", "退潮", "混沌") or index_regime == "单边熊市破位":
        rule = _find_rule("ARB_01_BEAR_OR_EBB_LOCKDOWN")
    elif stage == "高潮一致" or is_anomaly_redline or is_crowded:
        rule = _find_rule("ARB_02_CLIMAX_SELL_CONSENSUS")
    elif stage == "冰点":
        rule = _find_rule("ARB_03_FREEZE_OBSERVE_AND_PREPARE")
    elif is_large and index_regime == "双指数多头":
        rule = _find_rule("ARB_05_MAIN_UP_LARGE_CAPITAL")
    else:
        rule = _find_rule("ARB_04_MAIN_UP_SMALL_MID_CAPITAL")

    pos_cap = 0 if stage == "待核验" else int(rule.get("position_cap_pct", 30))
    single_cap = min(max(0.0, safe_float(max_single_pos_pct)), float(pos_cap))

    hard_vetoes: list[str] = []
    if stage == "待核验":
        hard_vetoes.append("当日市场记录不足，只核对已有证据，暂停给出新开仓结论")
    if stage in ("退潮", "混沌"):
        cause = "情绪退潮" if stage == "退潮" else "行情分化"
        hard_vetoes.append(f"{cause}，防守规则排除急跌抢反弹和高位重仓接力")
    if index_regime == "单边熊市破位":
        hard_vetoes.append("指数破位，暂停新增仓位的研究建议")
    if stage == "高潮一致":
        hard_vetoes.append("全市场高潮一致：只卖不买或去弱留强，严禁追高后排补涨")
    if is_anomaly_redline:
        reasons = []
        if stock_ret_10d is not None:
            reasons.append(f"10日涨幅 {stock_ret_10d:.1f}%")
        if anomaly_room_pct is not None:
            reasons.append(f"距异动余量 {anomaly_room_pct:.1f}%")
        why = " / ".join(reasons) or "当日异动警示"
        hard_vetoes.append(f"触及异动红线（{why}），暂停高位接力")
    if is_crowded:
        score = f"（拥挤度 {int(crowd_score)} 分）" if crowd_score is not None else ""
        hard_vetoes.append(f"交易拥挤{score}，注意次日集中兑现风险")
    if "拉萨" in lhb_profile or "接盘" in lhb_profile or "派发" in lhb_profile:
        hard_vetoes.append(f"龙虎榜席位警示（{lhb_profile}）：散户/一日游接盘结构，严禁盲目接飞刀")
    if auction_open_pct is not None and auction_open_pct >= 6.0:
        hard_vetoes.append(f"集合竞价高开 {auction_open_pct:+.2f}%（>= +6% 过度一致陷阱）：触发防追高预警")

    allow_new_buy = single_cap > 0 and not hard_vetoes

    return {
        "emotion_stage": stage,
        "index_regime": index_regime,
        "capital_tier": cap_tier,
        "arbitration_rule_id": str(rule.get("rule_id") or "ARB_01_BEAR_OR_EBB_LOCKDOWN"),
        "position_cap_pct": pos_cap,
        "single_pos_cap_pct": round(single_cap, 1),
        "primary_personas": list(rule.get("primary_personas") or ["emotion_cycle", "catalyst_logic"]),
        "muted_personas": list(rule.get("muted_personas") or []),
        "arbitration_decision": hard_vetoes[0] if stage == "待核验" else str(rule.get("arbitration_decision") or ""),
        "explicit_conflict_disclosure": str(rule.get("explicit_conflict_disclosure") or ""),
        "hard_vetoes": hard_vetoes,
        "allow_new_buy": allow_new_buy,
    }


def with_stock_limits(market: dict[str, Any], **factors: Any) -> dict[str, Any]:
    """Applying stock-specific risk factors can only tighten the market and member limits."""
    stock = evaluate_hard_risk_gate(**factors)
    for field in ("position_cap_pct", "single_pos_cap_pct"):
        if market.get(field) is not None:
            stock[field] = min(stock[field], market[field])
    stock["single_pos_cap_pct"] = min(stock["single_pos_cap_pct"], stock["position_cap_pct"])
    stock["hard_vetoes"] = list(dict.fromkeys([*(market.get("hard_vetoes") or []), *stock["hard_vetoes"]]))
    stock["allow_new_buy"] = bool(stock["allow_new_buy"] and market.get("allow_new_buy", True)
                                  and market.get("market_known") is not False and not stock["hard_vetoes"]
                                  and stock["position_cap_pct"] > 0 and stock["single_pos_cap_pct"] > 0)
    return {**market, **stock}
