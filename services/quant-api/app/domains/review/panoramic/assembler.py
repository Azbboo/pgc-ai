"""Final panoramic post-market review payload assembler & next-day game script composer."""

from __future__ import annotations

from typing import Any

from app.domains.review.panoramic.helpers import (
    STAGE_META,
)


def _assemble_final_payload(
    *,
    target_td: str,
    quote_td: str,
    stage_key: str,
    stage_label: str,
    stage_idx: int,
    inflection_tag: str,
    temperature: int,
    pulse_metrics: dict[str, Any],
    cycle_15d: list[dict[str, Any]],
    mainlines: list[dict[str, Any]],
    space_dragons: list[dict[str, Any]],
    yesterday_high_feedback: list[dict[str, Any]],
    ladder_gaps: list[dict[str, Any]],
    gap_alert: str,
    dragon_tiger: dict[str, Any],
    flow_map: dict[str, Any],
    diffusion_map: dict[str, Any] | None = None,
    broken_board_watch: list[dict[str, Any]] | None = None,
    broken_boards: list[dict[str, Any]],
    limit_downs_and_nukes: list[dict[str, Any]],
    deep_retrace_traps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Synthesize sharp veteran hot-money commentary, anchors, and tomorrow's game script."""
    real_mainlines = [m for m in mainlines if m.get("tier_tag") in ("持续主线", "主线发酵")]
    oversold_rebounds = [m for m in mainlines if m.get("tier_tag") == "超跌反抽"]
    top_theme_names = [m["theme_name"] for m in (real_mainlines[:3] if real_mainlines else mainlines[:3])]
    top_theme_str = " + ".join(top_theme_names) if top_theme_names else "核心主线"
    top_dragon = space_dragons[0] if space_dragons else None

    # Find top capacity core across top 2 mainlines for Anchor #2
    top_cap_core: dict[str, Any] | None = None
    for ml in mainlines[:3]:
        for rl in ml.get("roles", []):
            if rl["role"] == "容量中军":
                top_cap_core = {**rl, "theme_name": ml["theme_name"]}
                break
        if top_cap_core:
            break
    if top_cap_core is None and mainlines and mainlines[0].get("roles"):
        r0 = mainlines[0]["roles"][0]
        top_cap_core = {**r0, "theme_name": mainlines[0]["theme_name"]}

    # Find top hot-money attack stock for Anchor #3
    top_hm_stock: dict[str, Any] | None = None
    for ls in dragon_tiger.get("listed_stocks", []):
        if ls["category"] in ("hotmoney", "inst") and ls["pct_chg"] >= 3.0:
            if not top_dragon or ls["symbol"] != top_dragon["symbol"]:
                top_hm_stock = ls
                break

    # Position cap & veteran tactical stance
    if stage_key == "climax":
        pos_cap = 50
        relay_diff = "去弱留强"
        tomorrow_exp = "高潮次日强分歧预期 · 去弱留强只做前排核心"
        regime_preset = "高潮次日强分歧·去弱留强（控仓<=50%，严禁追高开一致后排）"
        one_liner = (
            f"今日两市成交{pulse_metrics['turnover_yi']/10000:.2f}万亿（较昨日{pulse_metrics['turnover_diff_yi']:+.0f}亿）、"
            f"{pulse_metrics['up_count']}家红盘普涨高潮，但高潮次日必迎强分歧——先手盯紧前排去弱留强，无先手绝不追高开一致，耐心等分歧回踩核心。"
        )
        first_hand = (
            f"手里有「{top_theme_str}」前排先手的，明早看 09:25 竞价是否超预期溢价：强封或分时稳在均价线上方继续格局；"
            "后排跟风若早盘冲高滞涨或跌破分时均价线，果断逢高兑现落袋，别把大肉坐成过山车。"
        )
        second_hand = (
            "空仓或轻仓选手明早严禁开盘抢跑追高！高潮次日大概率先洗后排，只盯两条路："
            f"①「{top_theme_names[0] if top_theme_names else '核心主线'}」前排真核分歧回踩 5 日线/分时均价线低吸；"
            "② 竞价唯一逆势弱转强卡位的核心标，其余一律目送。"
        )
    elif stage_key == "ferment":
        pos_cap = 65
        relay_diff = "顺风接力"
        tomorrow_exp = "主线发酵延续 · 顺势聚焦前排龙头与容量中军"
        regime_preset = "主线发酵顺风进攻（控仓<=65%，紧抱前排核心与趋势中军）"
        one_liner = (
            f"情绪温度 {temperature}° 处于主线发酵期，涨停 {pulse_metrics['zt_count']} 家、连板晋级率 {pulse_metrics['l2_up_rate']:.0f}%，"
            f"资金正围绕「{top_theme_str}」正向聚焦，顺势紧抱前排核心，拒绝分心做杂毛轮动。"
        )
        first_hand = (
            f"持仓属于「{top_theme_str}」前排核心或趋势容量中军的，沿 5 日线与分时均价线耐心锁仓吃主升；"
            "非主线掉队票趁情绪暖和果断换强，不恋战弱势反抽。"
        )
        second_hand = (
            f"有增量资金配合时（成交 {pulse_metrics['turnover_yi']/10000:.2f} 万亿），优先做「{top_theme_names[0] if top_theme_names else '主线'}」"
            "早盘换手晋级（1进2/2进3）或容量中军盘中分歧回踩低吸，严禁 14:00 后去接午后被动跟风板。"
        )
    elif stage_key == "start":
        pos_cap = 50
        relay_diff = "去弱留强"
        tomorrow_exp = "情绪回暖启动 · 先手试错新周期核心前排"
        regime_preset = "启动试错·聚焦主线先手（控仓<=50%，只做早盘率先表态前排）"
        one_liner = (
            f"情绪自低位回暖启动（红盘率 {pulse_metrics['red_ratio_pct']:.0f}%，跌停收敛至 {pulse_metrics['dt_count']} 家），"
            f"「{top_theme_str}」率先走强试错，盯紧明日能否放量确认真主线，轻仓先手不重仓赌单一支线。"
        )
        first_hand = (
            "今日先手拿到早盘率先封板核心的，明早重点看板块是否继续有梯队助攻——若板块一日游无跟随，冲高即兑现；若继续放量加强则格局持有。"
        )
        second_hand = (
            "新周期启动初期最怕轮动电风扇，明天只做 09:30—10:00 放量表态最强、且有至少 3 家以上涨停助攻的方向前排，拒绝追隔日轮动旧题材。"
        )
    elif stage_key == "diverge":
        pos_cap = 40
        relay_diff = "高难度博弈"
        tomorrow_exp = "分歧延续淘汰赛 · 盯核心抗跌活口与弱转强"
        regime_preset = "强分歧淘汰赛·严控追高（控仓<=40%，只低吸抗跌活口）"
        one_liner = (
            f"盘面分歧明显放大（炸板率 {pulse_metrics['break_rate_pct']:.1f}%、大面 {pulse_metrics['big_noodle_count']} 家），"
            "后排跟风批量掉队，明天只看谁能在分歧中扛住抛压走出弱转强，半路追高极易吃面。"
        )
        first_hand = (
            "手里持仓明日早盘若低开无承接、反抽不过分时均价线，第一时间果断降仓止损；只有逆势红盘抗跌、守住 5 日线的主线真核才值得多看一眼。"
        )
        second_hand = (
            "分歧日是最考验耐心的节点：上午前 30 分钟先看核按钮释放完毕，绝不盲目接高位断板飞刀，只等 10:30 后主线真核缩量回踩低吸或唯一卡位弱转强。"
        )
    elif stage_key == "ebb":
        pos_cap = 15
        relay_diff = "空仓防守"
        tomorrow_exp = "退潮惯性补跌 · 管住手空仓防守为主"
        regime_preset = "退潮亏钱期·严防补跌（控仓<=15%，管住手绝不抄底破位股）"
        one_liner = (
            f"亏钱效应主导盘面（跌停 {pulse_metrics['dt_count']} 家、炸板率 {pulse_metrics['break_rate_pct']:.1f}%、大面 {pulse_metrics['big_noodle_count']} 家），"
            "高位接力正在批量退潮补跌——此刻管住手就是跑赢 90% 的散户，严禁抄底任何高位破位股。"
        )
        first_hand = (
            "高标与退潮题材持仓切忌心存幻想，开盘按止损纪律果断减仓离场，保留现金等待退潮末段的情绪冰点。"
        )
        second_hand = (
            "总仓位死守 15% 以内甚至空仓观望！退潮期任何盘中脉冲拉升大概率都是诱多出货，等跌停家数明显收敛、出现逆势穿越活口后再动手。"
        )
    else:  # ice
        pos_cap = 20
        relay_diff = "空仓防守"
        tomorrow_exp = "冰点次日博弈修复 · 严等恐慌盘出清再轻仓试错"
        regime_preset = "情绪极致冰点·守候反攻试错（控仓<=20%，等待次日恐慌出清）"
        one_liner = (
            f"情绪砸到极致冰点（红盘仅 {pulse_metrics['red_ratio_pct']:.0f}%、跌停 {pulse_metrics['dt_count']} 家），"
            "恐慌盘集中宣泄往往离反攻不远，但左侧别急着伸手接刀，等明早恐慌释放后的第一个逆势破局活口。"
        )
        first_hand = (
            "已被深套的破位弱势股在冰点反抽时借反弹果断调仓，切忌在绝望冰点盲目补仓摊薄劣质杂毛。"
        )
        second_hand = (
            "冰点次日只盯两个信号：一是跌停板有没有撬板回流，二是谁在指数探底时率先逆势拉板带起新题材；没看到止跌放量前绝不重仓。"
        )

    # Relay verdict for Height Battle card
    nuke_yes_cnt = sum(1 for y in yesterday_high_feedback if y["close_pct"] <= -4.0)
    prom_yes_cnt = sum(1 for y in yesterday_high_feedback if y["promoted"])
    if yesterday_high_feedback:
        relay_verdict = (
            f"昨日 2 板及以上共 {len(yesterday_high_feedback)} 只，今日晋级 {prom_yes_cnt} 只、断板大跌 {nuke_yes_cnt} 只，"
            f"连板平均溢价 {pulse_metrics['yes_high_avg_pct']:+.2f}%。"
            + ("高位接力负反馈较重，明早谨防中位踩踏。" if nuke_yes_cnt >= 3 or pulse_metrics["yes_high_avg_pct"] < 0 else "高位承接尚可，前排辨识度标的仍享有溢价。")
        )
    else:
        relay_verdict = (
            f"当前最高连板 {pulse_metrics['max_board']} 板，连板晋级率 {pulse_metrics['l2_up_rate']:.0f}%，炸板率 {pulse_metrics['break_rate_pct']:.1f}%。"
            + ("短线接力生态偏暖，重点看前排换手承接。" if pulse_metrics["break_rate_pct"] < 28 else "炸板分歧偏高，打板容错率下降，重低吸轻追高。")
        )

    # Loss summary for Noodle Warnings tab
    loss_parts: list[str] = []
    if broken_boards:
        loss_parts.append(f"炸板 {pulse_metrics['break_count']} 家（代表：{broken_boards[0]['name']} 高点回撤 {abs(broken_boards[0]['high_drawdown_pct']):.1f}%）")
    if limit_downs_and_nukes:
        loss_parts.append(f"跌停/高标核按钮 {len(limit_downs_and_nukes)} 家（代表：{limit_downs_and_nukes[0]['name']} {limit_downs_and_nukes[0]['pct_chg']:+.1f}%）")
    if deep_retrace_traps:
        loss_parts.append(f"冲高回落深面 {len(deep_retrace_traps)} 家（代表：{deep_retrace_traps[0]['name']} 回撤 {abs(deep_retrace_traps[0]['drawdown_pct']):.1f}%）")
    loss_summary = (
        "今日盘面亏钱效应主要集中在：" + "；".join(loss_parts) + "。复盘看亏钱的人怎么亏，明天才能绕开同样的大坑。"
        if loss_parts
        else "今日全市场亏钱效应极轻，炸板与跌停稀少，但越是普涨顺风越要防范次日后排跟风补跌。"
    )

    avoid_note_items: list[str] = []
    if broken_boards:
        avoid_note_items.append(f"昨日炸板大面标（如 {broken_boards[0]['name']} 等）次日若低开无强反包，严禁抄底")
    if limit_downs_and_nukes:
        avoid_note_items.append(f"高位核按钮/跌停标（如 {limit_downs_and_nukes[0]['name']}）拒绝伸手接飞刀")
    lasa_stocks = [s["name"] for s in dragon_tiger.get("listed_stocks", []) if s["category"] == "lasa"][:2]
    if lasa_stocks:
        avoid_note_items.append(f"龙虎榜拉萨天团高位接盘标（{'、'.join(lasa_stocks)}）谨防散户踩踏")
    suspect_stocks = [s["name"] for s in dragon_tiger.get("listed_stocks", []) if s["category"] == "suspect"][:2]
    if suspect_stocks:
        avoid_note_items.append(f"疑似套壳/蹭席位标的（{'、'.join(suspect_stocks)}）切忌迷信营业部名号追高抬轿")
    if oversold_rebounds and not any(m.get("tier_tag") == "持续主线" for m in mainlines):
        avoid_note_items.append(f"前期深跌的超跌反抽题材（如 {oversold_rebounds[0]['theme_name']}）切勿当成大主升浪无脑格局")
    if not avoid_note_items:
        avoid_note_items.append("严禁追买 14:00 后无板块助攻的午后跟风首板与高位放量烂板")
    avoid_list_note = "；".join(avoid_note_items) + "。"

    # Build 09:25 call-auction concrete anchors
    anchors: list[dict[str, Any]] = []
    if top_dragon:
        anchors.append(
            {
                "role": "最高空间龙锚定",
                "symbol": top_dragon["symbol"],
                "code": top_dragon["code"],
                "name": top_dragon["name"],
                "boards": top_dragon["boards"],
                "pct_chg": top_dragon["pct_chg"],
                "amount_yi": top_dragon["amount_yi"],
                "watch_point": f"{top_dragon['boards']}板全场高度标杆（{top_dragon['seal_quality']}）：明早高开稳住则连板情绪延续，若低开核按钮立刻降仓防守。",
            }
        )
    if top_cap_core and (not top_dragon or top_cap_core["symbol"] != top_dragon["symbol"]):
        anchors.append(
            {
                "role": "主线容量中军锚定",
                "symbol": top_cap_core["symbol"],
                "code": top_cap_core["code"],
                "name": top_cap_core["name"],
                "boards": top_cap_core.get("boards", 0),
                "pct_chg": top_cap_core["pct_chg"],
                "amount_yi": top_cap_core["amount_yi"],
                "watch_point": f"「{top_cap_core.get('theme_name', '主线')}」大成交核心（{top_cap_core['amount_yi']:.1f}亿）：看早盘有没有资金主动承接翻红，中军不倒主线就能反复做。",
            }
        )
    if top_hm_stock and all(a["symbol"] != top_hm_stock["symbol"] for a in anchors):
        hm_label = top_hm_stock["hot_money_tags"][0] if top_hm_stock["hot_money_tags"] else top_hm_stock["structure_tag"]
        anchors.append(
            {
                "role": "游资人气风向标",
                "symbol": top_hm_stock["symbol"],
                "code": top_hm_stock["code"],
                "name": top_hm_stock["name"],
                "boards": 0,
                "pct_chg": top_hm_stock["pct_chg"],
                "amount_yi": top_hm_stock["amount_yi"],
                "watch_point": f"龙虎榜（{hm_label}）：看明日游资是大格局锁仓继续推升，还是早盘核按钮一日游兑现。",
            }
        )

    has_sustained = any(m.get("tier_tag") == "持续主线" for m in mainlines)
    if has_sustained:
        theme_read_clause = f"真主线聚焦「{top_theme_str}」"
    elif real_mainlines:
        theme_read_clause = f"当前尚无走出右侧大趋势的持续主线，「{top_theme_str}」正处前期深跌后的超跌修复/发酵阶段"
    elif oversold_rebounds:
        theme_read_clause = f"领涨的「{'、'.join(m['theme_name'] for m in oversold_rebounds[:2])}」多属下降通道超跌反抽，暂按反弹轮动看待"
    else:
        theme_read_clause = f"资金轮动聚焦「{top_theme_str}」"

    market_read = (
        f"今日处于情绪周期「{stage_label}」阶段（温度 {temperature}°，{inflection_tag}）。"
        f"全市场红盘 {pulse_metrics['up_count']} 家 / 绿盘 {pulse_metrics['down_count']} 家，两市成交 {pulse_metrics['turnover_yi']/10000:.2f} 万亿"
        f"（较昨日 {pulse_metrics['turnover_diff_yi']:+.0f} 亿）；涨停 {pulse_metrics['zt_count']} 家、炸板率 {pulse_metrics['break_rate_pct']:.1f}%、"
        f"跌停 {pulse_metrics['dt_count']} 家，昨日涨停今日平均溢价 {pulse_metrics['yes_zt_avg_pct']:+.2f}%。"
        f"{theme_read_clause}"
        + (f"，空间高度由 {top_dragon['name']}（{top_dragon['boards']}板）锚定。" if top_dragon else "。")
    )

    anchor_lines = "\n".join(
        f"  - [{a['role']}] {a['name']}({a['code']})：{a['watch_point']}" for a in anchors
    ) or "  - 盯紧当日最高连板标与成交额前排主线中军 09:25 竞价反馈。"

    hm_highlight = ""
    if dragon_tiger.get("active_traders"):
        top_tr = dragon_tiger["active_traders"][:3]
        hm_highlight = "；".join(
            f"{tr['name']}（{tr['action_tag']} {tr['net_buy_wan']:+.0f}万，代表：{tr['stocks'][0]['name']}）"
            for tr in top_tr
            if tr.get("stocks")
        )

    full_review_text = "\n".join(
        [
            f"【{target_td} 游资盘后复盘与明日博弈剧本】",
            f"一、盘面定调：{stage_label}（{temperature}° · {inflection_tag}）｜建议总仓位 ≤ {pos_cap}%",
            f"  {market_read}",
            f"二、聚焦主线：{top_theme_str}" + (f"\n  龙虎榜动向：{hm_highlight}" if hm_highlight else ""),
            "三、明早 09:25 核心锚定风向标：",
            anchor_lines,
            f"四、先手/持仓应对：{first_hand}",
            f"五、后手/空仓打法：{second_hand}",
            f"六、避坑红线：{avoid_list_note}",
        ]
    )

    return {
        "trade_date": target_td,
        "quote_date": quote_td,
        "emotion_header": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "stage_index": stage_idx,
            "stages": STAGE_META,
            "inflection_tag": inflection_tag,
            "temperature": temperature,
            "position_cap_pct": pos_cap,
            "tomorrow_expectation": tomorrow_exp,
            "one_liner": one_liner,
            "pulse_metrics": pulse_metrics,
            "cycle_15d": cycle_15d,
        },
        "mainline_and_height": {
            "mainlines": mainlines,
            "height_battle": {
                "space_dragons": space_dragons,
                "yesterday_high_feedback": yesterday_high_feedback,
                "ladder_gaps": ladder_gaps,
                "gap_alert": gap_alert,
                "relay_difficulty": relay_diff,
                "relay_verdict": relay_verdict,
            },
        },
        "dragon_tiger": dragon_tiger,
        "flow_map": flow_map,
        "diffusion_map": diffusion_map
        or {
            "trade_date": target_td,
            "summary": {
                "parent_count": 0,
                "branch_count": 0,
                "igniting_count": 0,
                "lurking_count": 0,
                "climax_count": 0,
                "lurk_stock_count": 0,
            },
            "parent_nodes": [],
            "branch_nodes": [],
            "stock_nodes": [],
            "links": [],
        },
        "broken_board_watch": broken_board_watch or [],
        "noodle_warnings": {
            "loss_summary": loss_summary,
            "noodle_stats": {
                "broken_count": pulse_metrics["break_count"],
                "dt_count": pulse_metrics["dt_count"],
                "deep_retrace_count": pulse_metrics["big_noodle_count"],
                "high_nuke_count": sum(1 for x in limit_downs_and_nukes if x["risk_tag"] == "高标断板核"),
            },
            "broken_boards": broken_boards,
            "limit_downs_and_nukes": limit_downs_and_nukes,
            "deep_retrace_traps": deep_retrace_traps,
        },
        "play_script": {
            "headline": f"{stage_label} · {tomorrow_exp}",
            "regime_preset": regime_preset,
            "main_theme_line": top_theme_str,
            "market_read": market_read,
            "first_hand_plan": first_hand,
            "second_hand_plan": second_hand,
            "avoid_list_note": avoid_list_note,
            "anchors": anchors,
            "full_review_text": full_review_text,
        },
    }


