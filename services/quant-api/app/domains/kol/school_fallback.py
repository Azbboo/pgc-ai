from typing import Any

from app.utils.math_safe import safe_float


def _synthesize_ai_school_offline(
    sym: str,
    stock_name: str,
    dossier: dict[str, Any],
    personas: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Deterministic pure-Chinese AI school perspective cards when zero real posts exist."""
    price = safe_float(dossier.get("price"), 0.0)
    pct = safe_float(dossier.get("pct_chg"), 0.0)
    boards = int(dossier.get("boards") or 0)
    crowd = dossier.get("crowding") or {}
    crowd_score = int(crowd.get("crowd_score") or 20)
    anom = dossier.get("anomaly") or {}
    anom_risk = str(anom.get("risk_level") or "SAFE")
    lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
    lhb_profile = str(lhb_latest.get("seat_profile") or "")

    selected: list[dict[str, Any]] = []
    target_ids = ("emotion_cycle", "leader_relay", "dip_anti_nuke", "capacity_trend")
    by_id = {str(p.get("persona_id") or ""): p for p in personas}
    for pid in target_ids:
        if pid in by_id:
            selected.append(by_id[pid])
        if len(selected) >= 3:
            break
    if not selected:
        selected = personas[:3]

    views: list[dict[str, str]] = []
    for p in selected:
        pid = str(p.get("persona_id") or "")
        pname = str(p.get("display_name") or "交易流派视角")
        if pid == "emotion_cycle":
            if anom_risk == "DANGER" or crowd_score >= 78:
                stance = "BEAR"
                summary = f"{stock_name}当前拥挤度偏高（{crowd_score}分）且逼近敏感位，情绪周期视角提示一致兑现风险，宜控仓防核按钮。"
                levels = "次日竞价承接 / 严防高开回落"
            elif boards >= 1 and pct >= 5.0:
                stance = "BULL"
                summary = f"{stock_name}今日涨停{boards}板（{pct:+.2f}%），留意次日集合竞价是否落在+1%~+4.5%温和放量超预期区间。"
                levels = "竞价+1%~+4.5%承接 / 分时均价线"
            else:
                stance = "DIVERGE"
                summary = f"{stock_name}当前涨跌幅{pct:+.2f}%，需结合两市涨停梯队温度确认是否转强，避免孤立杂毛冲动开仓。"
                levels = "5日线支撑 / 早盘量比确认"
        elif pid == "leader_relay":
            if anom_risk == "DANGER" or (boards >= 4 and "拉萨" in lhb_profile):
                stance = "BEAR"
                summary = (
                    f"{stock_name}连板位置较高且筹码承接偏散，龙头接力视角倾向回避高位硬接，防止一致杀跌。"
                )
                levels = "5日线防守位 / 单票仓位控制"
            elif boards >= 2:
                stance = "PULLBACK"
                summary = f"{stock_name}具备{boards}板辨识度，若次日盘中出现分歧回踩且板块梯队跟风尚在，可重点观察换手承接。"
                levels = "分时均价线 / 前高换手承接"
            else:
                stance = "DIVERGE"
                summary = (
                    f"{stock_name}暂未形成高连板核心带动效应，宜先观察能否放量卡位并带动同板块首板助攻。"
                )
                levels = f"参考价 ¥{price:.2f} / 板块联动强度" if price > 0 else "板块前排带动度"
        else:
            if pct <= -4.5 and boards == 0 and crowd_score < 60:
                stance = "PULLBACK"
                summary = f"{stock_name}回落{pct:+.2f}%，分歧低吸视角严禁左侧无序接飞刀，必须等待分时止跌放量大单承接后再评估。"
                levels = "10日线止跌确认 / 放量企稳"
            elif boards >= 1 and pct >= 7.0:
                stance = "DIVERGE"
                summary = f"{stock_name}日内走强至{pct:+.2f}%，当前不宜追高，耐心等待次日回踩分时均价线或5日线缩量分歧再看承接。"
                levels = "5日线回踩 / 均价线承接"
            else:
                stance = "PULLBACK"
                summary = f"{stock_name}当前量价波动平稳，关注缩量回踩重要均线后的右侧放量转强信号，不及预期及时止损。"
                levels = "5日线 / 右侧放量转强"

        views.append(
            {
                "author_name": f"{pname}（AI推演）",
                "stance": stance,
                "summary_text": summary[:180],
                "key_levels_text": levels[:120],
            }
        )
    return views
