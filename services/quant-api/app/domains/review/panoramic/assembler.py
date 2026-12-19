"""Final panoramic post-market review payload assembler & next-day game script composer."""

from __future__ import annotations

from typing import Any

from app.domains.market.emotion_cycle import EMOTION_CAP_MAP
from app.domains.review.panoramic.briefing import capital_lines, focus_lines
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
    temperature: int | None,
    pulse_metrics: dict[str, Any],
    cycle_15d: list[dict[str, Any]],
    mainlines: list[dict[str, Any]],
    space_dragons: list[dict[str, Any]],
    yesterday_high_feedback: list[dict[str, Any]],
    ladder_gaps: list[dict[str, Any]],
    gap_alert: str,
    capital_camps: dict[str, Any],
    focus_watchlist: dict[str, Any],
    dragon_tiger: dict[str, Any],
    flow_map: dict[str, Any],
    diffusion_map: dict[str, Any] | None = None,
    broken_board_watch: list[dict[str, Any]] | None = None,
    broken_boards: list[dict[str, Any]],
    limit_downs_and_nukes: list[dict[str, Any]],
    deep_retrace_traps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Describe the selected session and give testable questions for the next one."""
    real_mainlines = [m for m in mainlines if m.get("tier_tag") in ("持续主线", "主线发酵")]
    oversold_rebounds = [m for m in mainlines if m.get("tier_tag") == "超跌反抽"]
    top_theme_names = [m["theme_name"] for m in (real_mainlines[:3] if real_mainlines else mainlines[:3])]
    top_theme_str = " + ".join(top_theme_names) if top_theme_names else "尚无同日题材记录"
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

    pos_cap = EMOTION_CAP_MAP.get(stage_key)
    tomorrow_exp = {
        "climax": "留意涨停家数与次日红盘比例是否同时回落。",
        "ferment": "观察领涨方向的涨停家数能否扩散到更多成分股。",
        "start": "对照今日成交额，观察涨多跌少的局面能否延续。" if pulse_metrics.get("feel_tag") == "涨多跌少"
                 else "观察成交额与上涨家数能否同步回升。",
        "diverge": "先看今日连板股的开盘表现，再核对板块内跟涨家数。",
        "ebb": "核对跌停家数是否收窄，留意高位断板股的开盘表现。",
        "ice": "观察跌停家数与红盘比例是否同时改善。",
    }.get(stage_key, "补齐所选日期的收盘记录后再作比较。")
    regime_preset = f"{stage_label} · {tomorrow_exp}"
    relay_diff = "连板反馈" if yesterday_high_feedback else "待核对"
    pm = pulse_metrics
    facts = []
    if pm["up_count"] is not None and pm["down_count"] is not None:
        facts.append(f"{pm['up_count']} 家上涨，{pm['down_count']} 家下跌")
    if pm["zt_count"] is not None and pm["dt_count"] is not None:
        facts.append(f"涨停 {pm['zt_count']} 家，跌停 {pm['dt_count']} 家")
    if pm["big_noodle_count"]:
        facts.append(f"{pm['big_noodle_count']} 家冲高回落")
    one_liner = "，".join(facts) + "。" if facts else "当日收盘记录不足，暂时无法判断强弱。"
    if pm["turnover_yi"] is not None:
        facts.append(f"成交 {pm['turnover_yi']:,.0f} 亿")
    if pm["break_rate_pct"] is not None:
        facts.append(f"炸板率 {pm['break_rate_pct']:.1f}%")
    if pm["yes_zt_avg_pct"] is not None:
        facts.append(f"上一交易日涨停样本 {pm['yes_sample_count']} 家，今日平均涨跌 {pm['yes_zt_avg_pct']:+.2f}%")
    market_read = ("，".join(facts) + "。" if facts else one_liner) + pm["coverage_note"] + "。"
    first_hand = "对照建仓时写下的依据和失效条件，标记今天出现的新证据。"
    second_hand = tomorrow_exp
    if yesterday_high_feedback:
        n = len(yesterday_high_feedback)
        promoted = sum(1 for item in yesterday_high_feedback if item["promoted"])
        falls = sum(1 for item in yesterday_high_feedback if item["close_pct"] <= -4.0)
        relay_verdict = f"列出的 {n} 只昨日连板股中，{promoted} 只确认晋级，{falls} 只收跌至少 4%。"
    elif pm["yes_high_avg_pct"] is not None:
        relay_verdict = f"有收盘记录的 {pm['yes_high_count']} 只昨日连板股，平均涨跌 {pm['yes_high_avg_pct']:+.2f}%。"
    else:
        relay_verdict = "缺少昨日连板股与今日行情的配对记录。"

    loss_parts: list[str] = []
    avoid_note_items: list[str] = []
    if broken_boards:
        first = broken_boards[0]
        loss_parts.append(f"{first['name']} 开板后收盘距高点 {abs(first['high_drawdown_pct']):.1f}%")
        avoid_note_items.append(f"核对 {first['name']} 开板后能否收复当日高点")
    if limit_downs_and_nukes:
        first = limit_downs_and_nukes[0]
        loss_parts.append(f"{first['name']} 收盘 {first['pct_chg']:+.1f}%")
        avoid_note_items.append(f"观察 {first['name']} 的开盘承接")
    if deep_retrace_traps:
        first = deep_retrace_traps[0]
        loss_parts.append(f"{first['name']} 从高点回落 {abs(first['drawdown_pct']):.1f}%")
    loss_summary = "，".join(loss_parts) + "。" if loss_parts else "当日记录中没有可核对的风险样本。"
    if oversold_rebounds:
        avoid_note_items.append(f"核对「{oversold_rebounds[0]['theme_name']}」的反弹是否有持续成交支持")
    avoid_list_note = "，".join(avoid_note_items) + "。" if avoid_note_items else "尚无可核对的次日风险线索。"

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
                "watch_point": f"{top_dragon['boards']}板连板样本（{top_dragon['seal_quality']}）：比较次日开盘涨跌与同梯队表现。",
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
                "watch_point": f"「{top_cap_core.get('theme_name', '主线')}」大成交核心（{top_cap_core['amount_yi']:.1f}亿）：观察次日早盘能否与板块同步走强。",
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
                "watch_point": f"龙虎榜（{hm_label}）：观察次日量价变化，席位历史记录无法确认持仓。",
            }
        )

    avoid_symbols = set(focus_watchlist["blocked_symbols"])
    anchors = [a for a in anchors if a["symbol"] not in avoid_symbols]
    anchor_lines = "\n".join(
        f"  - [{a['role']}] {a['name']}({a['code']})：{a['watch_point']}" for a in anchors
    ) or "  - 当日暂无可定位的锚点。"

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
            f"【{target_td} 每日盘后实战简报】",
            f"一、市场情绪与量能　{stage_label} · {inflection_tag}",
            market_read,
            f"二、主线方向与连板高度　{top_theme_str}",
            "、".join(f"{r['name']} {r['boards']}板" for r in space_dragons) or "暂无连板记录",
            *([f"龙虎榜动向　{hm_highlight}"] if hm_highlight else []),
            "三、五大资金阵营与资金排雷",
            *capital_lines(capital_camps),
            "四、次日 3+1 分层关注池与执行剧本",
            *focus_lines(focus_watchlist),
            "次日 09:25 观察名单",
            anchor_lines,
            second_hand,
            "五、当日回撤跌停与成交纪律",
            loss_summary, avoid_list_note, first_hand,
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
        "capital_camps": capital_camps,
        "focus_watchlist": focus_watchlist,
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
            "broken_boards": broken_boards[:12],
            "limit_downs_and_nukes": limit_downs_and_nukes[:12],
            "deep_retrace_traps": deep_retrace_traps[:12],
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


