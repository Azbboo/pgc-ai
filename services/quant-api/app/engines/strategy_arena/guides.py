"""Strategy scenario categories, pure-Chinese trader playbooks & active parameter translators."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.exit_simulator import get_exit_profile
from app.engines.strategy_arena.models import EMOTION_LABEL_MAP, STRATEGY_BY_ID
from app.engines.strategy_arena.selection import legacy_rules
from app.engines.strategy_arena.upgrades import LEGACY_V1_PARAMS
from app.utils.math_safe import safe_float

STRATEGY_CATEGORIES: list[dict[str, Any]] = [
    {"key": "auction", "label": "早盘竞价", "order": 1, "default_collapsed": False},
    {"key": "breakout", "label": "盘中突破打板", "order": 2, "default_collapsed": False},
    {"key": "pullback", "label": "分歧反包低吸", "order": 3, "default_collapsed": False},
    {"key": "trend_rotation", "label": "趋势轮动（波段）", "order": 4, "default_collapsed": False},
    {"key": "flow", "label": "资金共振", "order": 5, "default_collapsed": False},
    {"key": "observation", "label": "观察位策略", "order": 6, "default_collapsed": True},
]

CATEGORY_BY_KEY: dict[str, dict[str, Any]] = {c["key"]: c for c in STRATEGY_CATEGORIES}

_STRATEGY_CATEGORY_MAP: dict[str, str] = {
    "r08_weak_to_strong": "auction",
    "auction_hunter": "auction",
    "r03_leader_relay": "auction",
    "r09_anti_nuke": "observation",
    "first_board": "breakout",
    "vol_breakout": "breakout",
    "weak_to_strong": "observation",
    "broken_board_rebound": "pullback",
    "mainline_leader_dip": "pullback",
    "chan_structure_buy": "trend_rotation",
    "breakout_pullback_vcp": "trend_rotation",
    "sector_resonance_trend": "trend_rotation",
    "inst_vcp_breakout": "trend_rotation",
    "trend_core_dip_v2": "trend_rotation",
    "consumer_dividend_rotation": "trend_rotation",
    "hotmoney_resonance": "flow",
    "first_board_pullback": "observation",
}

def _exit_note(sid: str, version_tag: str | None = None) -> str:
    profile = get_exit_profile(sid, version_tag)
    if profile.mode == "t1_close":
        return profile.label
    days = profile.trail_ma.removeprefix("ma")
    structure = "收盘跌破结构支撑也离场。" if profile.use_close_struct_stop else ""
    weak = "按近期波动只放宽止损。仅在持仓第5个交易日检查，若尚未分批止盈、收盘不高于成本且跌破5日线，提前离场。" if profile.dynamic else ""
    return (
        f"涨{profile.tp1_pct * 100:g}%先兑现一半，余仓设保本位，沿{days}日线或高点回撤"
        f"{profile.trail_dd_pct * 100:g}%防守。硬止损{profile.hard_stop_pct * 100:g}%，"
        f"最长持有{profile.max_hold}个交易日。{structure}{weak}"
    )


STRATEGY_GUIDES: dict[str, dict[str, Any]] = {
    "chan_structure_buy": {
        "core_logic": "日线三买看回踩至中枢上沿之上8%以内且不触及上沿。背驰二买看下跌力度减弱，反弹后回踩不破前低。",
        "best_stage_note": "关注主线起势或分歧后企稳，回避拥挤板块。",
        "entry_discipline": "回踩均量低于上攻均量的八成半，等右侧底分型收阳确认，收盘不能低于20日线的99%。",
        "risk_warnings": ["跌回中枢或跌破一买低点，支撑失效。"],
        "exit_discipline": _exit_note("chan_structure_buy"),
    },
    "breakout_pullback_vcp": {
        "core_logic": "平台整理二十至六十日，振幅和成交量收敛后，放量收盘突破箱顶。",
        "best_stage_note": "关注板块起势和发酵期，回避拥挤板块。",
        "entry_discipline": "突破日不追。随后一至五日缩量回踩颈线，等收阳站稳。",
        "risk_warnings": ["突破日长上影、回踩放量或跌破支撑时放弃。"],
        "exit_discipline": _exit_note("breakout_pullback_vcp"),
    },
    "r08_weak_to_strong": {
        "core_logic": "断板、炸板或开板回封后，观察竞价能否带量转强。主线热度和昨日同板块涨停家数可相互印证。",
        "best_stage_note": "退潮期回避。",
        "entry_discipline": "09:25看竞价占昨量和抢筹力度，优先看冲高回落少、上涨后有溢价的个股。",
        "risk_warnings": ["尾段砸盘不进核心候选。", "缺少题材记录时，留意孤立上涨风险。"],
        "exit_discipline": "按次日收盘复盘，若开盘承接转弱，留意冲高回落。",
    },
    "auction_hunter": {
        "core_logic": (
            "围绕早盘 09:25 集合竞价的资金抢筹信号，结合主线题材强度、竞价量比与开盘溢价甜区，"
            "筛选开盘即获合力资金认同、具备冲板或强势拉升潜力的早盘核心标的。"
        ),
        "best_stage_note": "主升启动与发酵期胜率最高；高潮一致后次日需缩小单笔仓位防高开低走。",
        "entry_discipline": "题材强度与昨日同行涨停家数满足其一即可。缺题材记录时仍看竞价成交额、打分和股性，防范孤立高开。",
        "risk_warnings": [
            "09:20 前的虚假高开挂单不可轻信，必须以 09:25 真实成交定格结果为准。",
            "全市场情绪退潮或主线明显熄火时，高开抢筹极易演变为一日游闷杀。",
            "避免追买同题材第 4 名以后的跟风后排，一旦前排炸板后排回撤最快。",
        ],
        "exit_discipline": "开盘 15 分钟若量能萎缩且跌破开盘价 1.5% 以上需果断防守；次日不板兑现利润。",
    },
    "r03_leader_relay": {
        "core_logic": "从昨日封住3至5板的龙头里，筛选换手活跃、竞价温和高开的个股。",
        "best_stage_note": "回避退潮和高潮期。",
        "entry_discipline": "看近20日振幅与竞价占昨量，连板高度和板块助攻同时参考。",
        "risk_warnings": ["一字板缺少承接验证。", "竞价尾段砸盘不进核心候选。"],
        "exit_discipline": "按次日收盘复盘，断板后留意集中抛压。",
    },
    "r09_anti_nuke": {
        "core_logic": "观察昨日炸板或断板后，次日低开有承接的个股。近期大跌和冲高回落过多时回避。",
        "best_stage_note": "回避退潮和熊市，冰点期需沪深300守住10日线。",
        "entry_discipline": "仅供已有持仓观察日内反抽，不据此追买。",
        "risk_warnings": ["日内反抽可能无法延续至次日。", "低开后承接转弱，仍可能继续下探。"],
        "exit_discipline": "用次日收盘检验隔夜风险，已有持仓留意日内反抽。",
    },
    "first_board": {
        "core_logic": (
            "在盘中实时追踪首次涨停的换手健康首板，剔除一字板与高开透支板，"
            "并叠加封单成比、开板次数与所属板块涨停助攻数双重校验，防止在炸板潮中盲目打板吃面。"
        ),
        "best_stage_note": "情绪启动期与发酵期赚钱效应最强；全市场炸板率飙升或退潮期必须自动空仓停手。",
        "entry_discipline": "优先选择早盘及午盘前完成首次封板、板块至少有 2 家以上涨停助攻、封单充足的领涨首板。",
        "risk_warnings": [
            "盘中全市场炸板率超过警戒线时，打板极易当天大幅回撤吃面。",
            "尾盘偷袭封板或反复开板超过 1 次的烂板，次日溢价往往偏低。",
            "前期 10 日涨幅已透支或下方均线未走平的高位首板，易成为出货诱多。",
        ],
        "exit_discipline": "次日集合竞价低于预期且开盘半小时不能转强冲板，按纪律及时兑现或止损。",
    },
    "vol_breakout": {
        "core_logic": "寻找温和放量的阳线，收盘站上5日和20日线。剔除近期涨停、大跌或冲高回落频繁的个股。",
        "best_stage_note": "启动和发酵期观察，分歧与退潮期回避。",
        "entry_discipline": "看量比、收盘位置与主力净买占比，盘中量能按成交进度折算。",
        "risk_warnings": ["盘中放量未必能延续到收盘。", "前期涨幅过大，突破后容易遇到抛压。"],
        "exit_discipline": _exit_note("vol_breakout"),
    },
    "weak_to_strong": {
        "core_logic": "观察曾有涨停的活跃股，昨日炸板或分歧，今日放量反包且收盘靠近高点。",
        "best_stage_note": "启动和发酵期观察，分歧与退潮期回避。",
        "entry_discipline": "仅作观察，优先关注09:25的主线分歧弱转强。",
        "risk_warnings": ["盘中追高有隔日接盘风险。", "主力净买不足时不跟随。"],
        "exit_discipline": "按次日收盘复盘，警惕反包失败后低开。",
    },
    "broken_board_rebound": {
        "core_logic": (
            "追踪前期曾走出 2 板以上或强主线涨停但昨日炸板分歧的标的，次日早盘选择温和红开（+1.2%~+5.5%），"
            "既能承接昨日炸板获利盘，又避开过高一致高开与监管异动红线，博弈反包二波。"
        ),
        "best_stage_note": "仅建议在启动与发酵期使用；冰点、分歧加剧与退潮期断板反包成功率明显下降。",
        "entry_discipline": "关注早盘温和红开在 +1.5%~+4.5% 甜区且开盘迅速承接昨日炸板区间筹码的标的，回踩均价线低吸。",
        "risk_warnings": [
            "高开超过 +5.5% 容易引来昨日被套资金集中兑现，形成高开低走大面。",
            "近 10 日累计涨幅过大触发监管异动红线的标的，接力性价比急剧降低。",
            "断板日若放巨量长阴跌破核心支撑且板块无新催化，不宜强行博反包。",
        ],
        "exit_discipline": "以当日开盘价下方 2% 或昨日断板低点做防守，反包不涨停次日冲高兑现。",
    },
    "mainline_leader_dip": {
        "core_logic": "在大成交的趋势中军里找缩量回踩5日线、收盘有承接的个股。",
        "best_stage_note": "适合主线轮动和分歧后的回踩。",
        "entry_discipline": "先排除业绩风险，再看均线是否向上、近20日是否出现大跌。",
        "risk_warnings": ["回踩时放量长阴，留意资金撤退。", "强阳线后次日反复走弱，承接存疑。"],
        "exit_discipline": _exit_note("mainline_leader_dip"),
    },
    "hotmoney_resonance": {
        "core_logic": (
            "结合龙虎榜真实游资与机构席位净买入合力（自动剔除散户集中营与量化对倒干扰），"
            "叠加市场人气升温但尚未过度拥挤的阈值区间，筛选有大资金真金白银锁仓做多的共振标的。"
        ),
        "best_stage_note": "适合启动、发酵及良性分歧期；当人气排名过度拥挤或大盘退潮时需防合力瓦解。",
        "entry_discipline": "确认游资/机构净买额达标且市场人气排名温和靠前时，趁次日分歧回踩均价线或 5 日线承接低吸。",
        "risk_warnings": [
            "市场名人和散户一致看多、情绪过热拥挤时，往往意味着接盘资金耗尽。",
            "若榜上买一为短线一日游量化席位且次日直接低开核按钮，不可盲信昨日榜单。",
            "需核对个股是否仍处于主线核心，远离纯冷门题材的偶发上榜股。",
        ],
        "exit_discipline": "跟随主流席位锁仓节奏，放量滞涨或跌破上榜日均价防守位及时离场。",
    },
    "first_board_pullback": {
        "core_logic": "低位换手首板后第2至4日观察缩量浅调，关注起涨位和20日线附近的承接。",
        "best_stage_note": "退潮期回避，其余阶段仅供观察。",
        "entry_discipline": "量能缩至首板日的25%至65%，留意收盘位置和下影线。",
        "risk_warnings": ["一字首板缺少换手。", "连续冲高回落或跌破起涨位，可能由洗盘转为走弱。"],
        "exit_discipline": _exit_note("first_board_pullback"),
    },
    "sector_resonance_trend": {
        "core_logic": "在起势、发酵或共振分较高的板块中，筛选近20日跑赢大盘、收盘靠近高点的放量阳线。",
        "best_stage_note": "轮动市看强势板块，避开拥挤方向。",
        "entry_discipline": "站稳20日线，结合换手、主力净买和股性判断。",
        "risk_warnings": ["板块过热时谨防集中兑现。", "对照行情不足时，超额涨幅仅供参考。"],
        "exit_discipline": _exit_note("sector_resonance_trend"),
    },
    "inst_vcp_breakout": {
        "core_logic": "股价接近60日高点，前5日振幅较此前收窄，随后放量收出强势阳线。",
        "best_stage_note": "关注趋势上行阶段的整理突破。",
        "entry_discipline": "看主力净买、量比和收盘位置，回避近期涨停、大跌或长上影频繁的个股。",
        "risk_warnings": ["重新跌回箱体可能是假突破。", "阳线后反复低开走弱要防一日游。"],
        "exit_discipline": _exit_note("inst_vcp_breakout"),
    },
    "trend_core_dip_v2": {
        "core_logic": "在低波动、少回撤的趋势中军里，找缩量回踩10日线和20日线的机会。",
        "best_stage_note": "震荡轮动期关注，板块拥挤时回避。",
        "entry_discipline": "看20日涨幅和均线偏离，成交不能过低，收盘需要有承接。",
        "risk_warnings": ["放量跌破支撑要防趋势转弱。", "业绩预亏或出现重大风险时回避。"],
        "exit_discipline": _exit_note("trend_core_dip_v2"),
    },
    "consumer_dividend_rotation": {
        "core_logic": "在红利公用、金融地产和大消费中，寻找弱市逆势走强、近期振幅小的个股。",
        "best_stage_note": "全市场涨跌幅中位数不超过0.3%时观察。",
        "entry_discipline": "站稳20日线，看主力净买和逆势超额。高股息、低估值和业绩向好可加分。",
        "risk_warnings": ["板块过热时回避。", "股息与盈利数据不足时，不能据此判断估值便宜。"],
        "exit_discipline": _exit_note("consumer_dividend_rotation"),
    },
}

RESONANCE_GUIDE: dict[str, Any] = {
    "category": "resonance",
    "category_label": "跨策略合流",
    "core_logic": "同一只股票由两套及以上不同主战策略命中。排除仅供观察、触发保护和历史条件不全的信号。多次使用同一份量价或资金数据只计一组依据。",
    "best_stage_note": "逐一检查各策略的阶段保护，再合并同一股票的命中记录。",
    "entry_discipline": "先核对量价、资金、板块、环境四组依据，再看每套策略的分数与限制。",
    "risk_warnings": [
        "策略命中数只能说明有多少套规则选中该股，不能代表上涨概率。",
        "少于两套允许进入核心的策略时，不进入共振场景的核心跟踪。",
    ],
    "exit_discipline": "跟踪原始依据和反证。若保护条件触发，回到单项策略复核。",
    "thresholds": [
        {"label": "纳入策略口径", "value": "仅纳入正式主战策略（自动剔除观察位与空仓保护策略）"},
        {"label": "最小共振数", "value": "至少被 2 套主战策略同时命中"},
        {"label": "排序优先级", "value": "原始明细按命中套数、代表策略分、成交额排序。精选先看不同依据，再看研究排序分。"},
        {"label": "研究排序分", "value": "取一套代表策略的评分乘跟踪权重，命中次数不另加分"},
    ],
}


def get_strategy_category(spec: dict[str, Any]) -> dict[str, Any]:
    """Return scenario category metadata for a strategy spec."""
    sid = str(spec.get("strategy_id") or "")
    if spec.get("is_observation_demoted"):
        cat_key = "observation"
    else:
        cat_key = _STRATEGY_CATEGORY_MAP.get(sid, "pullback")
    cat = CATEGORY_BY_KEY.get(cat_key, CATEGORY_BY_KEY["pullback"])
    return {
        "category": cat["key"],
        "category_label": cat["label"],
        "category_order": int(cat["order"]),
    }


def _fmt_num(val: Any, digits: int = 1) -> str:
    num = safe_float(val, 0.0)
    if digits == 0:
        return f"{int(round(num))}"
    return f"{num:.{digits}f}"


def format_active_params_thresholds(strategy_id: str, params: dict[str, Any]) -> list[dict[str, str]]:
    """Translate active_params dict into pure-Chinese trader-readable threshold rows."""
    p = params or {}
    legacy = legacy_rules(strategy_id, p)
    rows: list[dict[str, str]] = []

    if p.get("entry_mode"):
        rows.append({"label": "买入时点", "value": "次日开盘买点" if p["entry_mode"] == "NEXT_OPEN" else "当日竞价开盘"})
    if "min_vol_mult" in p or "max_vol_mult" in p:
        if "min_vol_mult" in p and "max_vol_mult" in p:
            rows.append(
                {
                    "label": "5日量比区间",
                    "value": f"{safe_float(p['min_vol_mult']):g} ~ {safe_float(p['max_vol_mult']):g} 倍",
                }
            )
        elif "min_vol_mult" in p:
            rows.append({"label": "5日量比下限", "value": f"≥ {_fmt_num(p['min_vol_mult'], 2)} 倍"})
        elif "max_vol_mult" in p:
            rows.append({"label": "5日量比上限", "value": f"≤ {_fmt_num(p['max_vol_mult'], 2)} 倍（缩量踩线）"})

    if "min_pct" in p or "max_pct" in p:
        lo = _fmt_num(p.get("min_pct", 0.0))
        hi = _fmt_num(p.get("max_pct", 20.0))
        strict = strategy_id in {"trend_core_dip_v2", "mainline_leader_dip"}
        op = "＜" if strict else "≤"
        rows.append({"label": "当日涨跌幅", "value": f"{lo}% {op} 涨跌幅 {op} {hi}%"})

    if "min_today_pct" in p:
        rows.append({"label": "反包涨幅下限", "value": f"≥ +{_fmt_num(p['min_today_pct'])}%"})
    if "max_prev_pct" in p:
        rows.append({"label": "昨日分歧上限", "value": f"昨日涨幅 ≤ +{_fmt_num(p['max_prev_pct'])}%"})

    if "before_time" in p:
        rows.append({"label": "首封最晚时间", "value": f"{p['before_time']} 前完成首次封板"})
    if "max_open_times" in p:
        rows.append({"label": "开板次数上限", "value": f"≤ {int(p['max_open_times'])} 次"})
    if p.get("exclude_yizi"):
        rows.append({"label": "一字板过滤", "value": "自动剔除全天一字板（确保盘中有换手买点）"})
    if "max_open_pct" in p and strategy_id == "first_board":
        rows.append({"label": "早盘高开上限", "value": f"开盘涨幅 ≤ +{_fmt_num(p['max_open_pct'])}%"})
    if "min_fd_ratio" in p and safe_float(p["min_fd_ratio"]) > 0:
        rows.append({"label": "最低封成比", "value": f"≥ {_fmt_num(safe_float(p['min_fd_ratio']) * 100)}%"})
    if "min_fd_yi" in p and safe_float(p["min_fd_yi"]) > 0:
        rows.append({"label": "最低封单金额", "value": f"≥ {_fmt_num(p['min_fd_yi'], 2)} 亿"})
    if "max_pre_10d_pct" in p and safe_float(p["max_pre_10d_pct"]) < 200:
        rows.append({"label": "前10日涨幅上限", "value": f"≤ +{_fmt_num(p['max_pre_10d_pct'], 0)}%（防高位诱多）"})

    if strategy_id == "broken_board_rebound" and ("min_open_pct" in p or "max_open_pct" in p):
        opening = f"+{_fmt_num(p.get('min_open_pct', 1.2))}% ~ +{_fmt_num(p.get('max_open_pct', 5.5))}%"
        rows.append({"label": "次日竞价高开", "value": opening})
    if "min_break_day_pct" in p:
        rows.append({"label": "断板日收盘底线", "value": f"≥ {_fmt_num(p['min_break_day_pct'])}%"})
    if "min_pre_boards" in p:
        rows.append({"label": "前期连板门槛", "value": f"≥ {int(p['min_pre_boards'])} 板或强主线"})
    if "max_gain_10d_pct" in p and safe_float(p["max_gain_10d_pct"]) < 200:
        op = "＜" if p.get("entry_mode") or strategy_id in {"chan_structure_buy", "breakout_pullback_vcp"} else "≤"
        rows.append({"label": "10日涨幅红线", "value": f"{op} +{_fmt_num(p['max_gain_10d_pct'], 0)}%（避监管异动）"})

    if "min_trend_5d_pct" in p and "max_trend_5d_pct" in p:
        rows.append(
            {
                "label": "近5日趋势强度",
                "value": f"+{_fmt_num(p['min_trend_5d_pct'])}% ~ +{_fmt_num(p['max_trend_5d_pct'])}%",
            }
        )
    if "min_ma5_dev_pct" in p and "max_ma5_dev_pct" in p:
        rows.append(
            {
                "label": "距5日线偏离度",
                "value": f"{_fmt_num(p['min_ma5_dev_pct'])}% ~ +{_fmt_num(p['max_ma5_dev_pct'])}%",
            }
        )
    if "max_ma20_dev_pct" in p:
        rows.append({"label": "距20日线偏离上限", "value": f"≤ +{_fmt_num(p['max_ma20_dev_pct'])}%"})
    if "min_rs_20d" in p:
        rows.append({"label": "20日相对超额下限", "value": f"≥ +{_fmt_num(p['min_rs_20d'])}%"})
    if "min_rs_1d" in p:
        rows.append({"label": "当日逆势超额下限", "value": f"≥ +{_fmt_num(p['min_rs_1d'])}%"})
    if "min_dv_ratio" in p:
        note = "与估值、业绩或板块热度择一" if legacy else "仅加分"
        rows.append({"label": "参考股息率门槛", "value": f"≥ {_fmt_num(p['min_dv_ratio'])}%（{note}）"})
    if "min_circ_mv_yi" in p:
        rows.append({"label": "流通市值下限", "value": f"≥ {_fmt_num(p['min_circ_mv_yi'], 0)} 亿"})
    if "min_close_pos" in p:
        rows.append({"label": "收盘位置下限", "value": f"≥ {_fmt_num(safe_float(p['min_close_pos']) * 100, 0)}%"})

    if "min_shrink_ratio" in p or "max_shrink_ratio" in p:
        lo = _fmt_num(safe_float(p.get("min_shrink_ratio", 0.3)) * 100, 0)
        hi = _fmt_num(safe_float(p.get("max_shrink_ratio", 0.6)) * 100, 0)
        rows.append({"label": "较首板缩量比", "value": f"{lo}% ~ {hi}%"})
    if "lookback_days" in p:
        rows.append({"label": "调整观察窗口", "value": f"首板后 {int(p['lookback_days'])} 个交易日内"})
    if p.get("above_ma10_only"):
        rows.append({"label": "短期均线支撑", "value": "收盘站稳 10 日均线之上"})
    if p.get("require_above_ma20"):
        note = "守住20日线下方1%以内" if strategy_id == "first_board_pullback" else "股价处于 20 日均线之上"
        rows.append({"label": "中期趋势支撑", "value": note})

    if "min_sector_score" in p:
        alternative = f"或昨日板块涨停至少{p['min_prev_sector_zt']}家，缺题材记录时仅加分" if "min_prev_sector_zt" in p else ""
        rows.append({"label": "主线题材热度分", "value": f"≥ {int(p['min_sector_score'])} 分{alternative}"})
    if "min_hunter_score" in p:
        rows.append({"label": "竞价综合打分", "value": f"≥ {int(p['min_hunter_score'])} 分"})
    if "min_auc_amt_yi" in p:
        rows.append({"label": "早盘竞价成交额", "value": f"≥ {_fmt_num(p['min_auc_amt_yi'], 2)} 亿"})
    if "min_pv_pct" in p:
        rows.append({"label": "竞价占昨量比", "value": f"≥ {_fmt_num(p['min_pv_pct'])}%"})
    if "min_boards" in p and "max_boards" in p:
        rows.append({"label": "连板高度区间", "value": f"{int(p['min_boards'])} ~ {int(p['max_boards'])} 板"})

    if "min_net_yi" in p:
        rows.append({"label": "游资机构净买入", "value": f"≥ {_fmt_num(p['min_net_yi'], 2)} 亿"})
    if "max_hot_rank" in p and p.get("entry_mode") != "NEXT_OPEN":
        rows.append({"label": "人气榜排名区间", "value": f"前 {int(p['max_hot_rank'])} 名（避过度拥挤）"})
    if p.get("exclude_lasa"):
        rows.append({"label": "散户席位过滤", "value": "自动剔除拉萨等纯散户接盘席位主导股"})

    if "min_amount_yi" in p and safe_float(p["min_amount_yi"]) > 0:
        rows.append({"label": "日成交额底线", "value": f"≥ {_fmt_num(p['min_amount_yi'])} 亿（保障流动性）"})
    if "min_sector_zt" in p and int(p["min_sector_zt"]) > 0:
        rows.append({"label": "板块涨停助攻", "value": f"同板块 ≥ {int(p['min_sector_zt'])} 家涨停"})

    for key, label, unit in (
        ("min_mf_ratio", "主力净买占比下限", "成"),
        ("max_scumbag_rate", "近20日冲高回落占比上限", "成"),
        ("min_amp_20d", "近20日平均振幅下限", "%"),
        ("max_box_amp_pct", "平台振幅上限", "%"),
        ("max_amp_20d", "近20日平均振幅上限", "%"),
        ("min_zt_20d", "近20日涨停下限", "次"),
        ("max_zt_20d", "近20日涨停上限", "次"),
        ("max_noodle_20d", "近20日大面上限", "次"),
        ("max_atr_pct", "近14日平均真实波幅上限", "%"),
        ("max_tight_ratio", "前5日振幅比上限", "倍"),
        ("min_high60_ratio", "收盘占60日最高价下限", "成"),
        ("min_ret_20d", "20日涨幅下限", "%"),
        ("max_ret_20d", "20日涨幅上限", "%"),
        ("max_market_med_pct", "全市场涨跌幅中位数上限", "%"),
        ("max_turnover_pct", "换手率上限", "%"),
        ("min_resonance_score", "非起势、发酵板块共振分下限", "分"),
        ("min_ma20_dev_pct", "距20日线偏离下限", "%"),
        ("max_ma10_dev_pct", "距10日线偏离上限", "%"),
        ("max_pe_ttm", "参考市盈率上限" if legacy else "市盈率加分上限", "倍"),
        ("max_pv_pct", "竞价占昨量上限", "%"),
        ("min_prev_amount_yi", "昨日成交额下限", "亿"),
        ("min_prev_pct", "昨日涨跌幅下限", "%"),
        ("max_ret_10d", "近10日涨幅须低于", "%"),
        ("min_pct_chg", "调整日涨跌幅下限", "%"),
        ("max_pct_chg", "调整日涨跌幅上限", "%"),
        ("min_pullback_pct", "较首板收盘跌幅底线", "%"),
        ("max_pullback_pct", "较首板收盘涨幅上限", "%"),
        ("max_lower_shadow_pct", "下影线长度上限", "%"),
        ("max_pre_fb_10d_pct", "首板前10日涨幅上限", "%"),
        ("min_days_since_fb", "距首板至少", "个交易日"),
    ):
        if key in p:
            value = safe_float(p[key])
            text = f"{100 * value:g}%" if unit == "成" else f"{value:g}{unit}"
            rows.append({"label": label, "value": text})
    if "min_norm_auc" in p and "max_norm_auc" in p:
        rows.append({"label": "按涨停幅度折算的竞价涨跌", "value": f"{safe_float(p['min_norm_auc']):g}% 至 {safe_float(p['max_norm_auc']):g}%"})
    if "min_open_bid_pct" in p:
        op = "≥" if strategy_id == "r09_anti_nuke" else "＞"
        rows.append({"label": "竞价抢筹幅度", "value": f"{op} {safe_float(p['min_open_bid_pct']):g}%"})
    blocked = [EMOTION_LABEL_MAP.get(str(s), str(s)) for s in (p.get("blocked_stages") or [])]
    if blocked:
        rows.append({"label": "自动空仓禁区", "value": f"{'、'.join(blocked)}期自动防守避险"})
    if "max_daily_picks" in p:
        rows.append({"label": "每日回测精选数", "value": f"前 {int(p['max_daily_picks'])} 只"})

    return rows


_V1_LOGIC = {
    "auction_hunter": "看竞价高开、量比和封单，以竞价综合打分和成交额筛选。",
    "vol_breakout": "寻找放量收阳、收盘守住5日线下方1%以内的个股。",
    "mainline_leader_dip": "寻找均线向上、回踩5日线的主线中军，关注缩量承接。",
    "first_board_pullback": "观察首板后缩量回踩，留意10日线和首板起涨位附近的支撑。",
    "weak_to_strong": "昨日炸板或冲高回落，今日放量收阳并反包昨日实体。",
    "sector_resonance_trend": "寻找板块走强、放量跑赢大盘且守住20日线附近的个股。",
    "inst_vcp_breakout": "关注接近60日高点、放量走强的个股，比较突破前后的振幅。",
    "trend_core_dip_v2": "关注趋势中军缩量回踩10日线和20日线，流通盘偏小时需有更高成交额。",
    "consumer_dividend_rotation": "防御板块中结合股息、估值、业绩或板块热度，观察10日线支撑。",
    "r08_weak_to_strong": "昨日出现分歧，今日竞价温和高开，关注主线热度和竞价量能。",
    "r03_leader_relay": "昨日连板且未炸板，今日竞价温和高开，有板块助攻。",
    "r09_anti_nuke": "昨日炸板，今日低开，观察早盘抛压能否消化。",
}


def get_strategy_guide(
    strategy_id: str, active_params: dict[str, Any] | None = None, *, version_tag: str | None = None,
) -> dict[str, Any]:
    """Build complete trader-facing strategy explanation payload for `selected_strategy.guide`."""
    if strategy_id == "resonance":
        return dict(RESONANCE_GUIDE)
    cat_key = get_strategy_category(STRATEGY_BY_ID.get(strategy_id, {}))["category"]
    cat = CATEGORY_BY_KEY.get(cat_key, CATEGORY_BY_KEY["pullback"])
    raw = STRATEGY_GUIDES.get(strategy_id) or {
        "core_logic": "结合量价结构、板块强度与市场情绪周期，筛选具备高赔率启动特征的强势候选标的。",
        "best_stage_note": "优先在情绪启动与发酵期使用，退潮期注意严控总仓位。",
        "entry_discipline": "关注分时承接与均价线支撑，不追脱离支撑位的日内情绪脉冲。",
        "risk_warnings": ["大盘情绪进入退潮期时应优先防守。"],
        "exit_discipline": "跌破关键均线或支撑位及时止损，严守交易纪律。",
    }
    legacy = strategy_id in _V1_LOGIC and (version_tag == "v1.0" or legacy_rules(strategy_id, active_params))
    params = active_params or (LEGACY_V1_PARAMS[strategy_id] if legacy else STRATEGY_BY_ID.get(strategy_id, {}).get("default_params", {}))
    if strategy_id == "r03_leader_relay" and "min_boards" in params and "max_boards" in params:
        raw = {**raw, "core_logic": f"从昨日封住{params['min_boards']}至{params['max_boards']}板的龙头里，筛选竞价温和高开的个股。"}
    elif strategy_id == "first_board_pullback" and "min_days_since_fb" in params and "lookback_days" in params:
        raw = {**raw, "core_logic": f"低位换手首板后第{params['min_days_since_fb']}至{params['lookback_days']}日观察缩量浅调。",
               "entry_discipline": "注意较首板日的缩量幅度、收盘位置和下影线。"}
    elif strategy_id == "consumer_dividend_rotation" and "max_market_med_pct" in params:
        raw = {**raw, "best_stage_note": f"全市场涨跌幅中位数不超过{params['max_market_med_pct']:g}%时观察。"}
    if params.get("entry_mode") == "NEXT_OPEN":
        raw = {**raw, "core_logic": "真机构与高可信游资合力，或真机构连续两至三日净买。",
               "best_stage_note": "关注启动、发酵阶段的真实净买，退潮时留意兑现压力。",
               "entry_discipline": "榜单公布后等次日开盘买点，封死一字涨停不买。",
               "risk_warnings": ["回避拉萨集中接盘、假机构、量化主导和买一独大。"],
               "exit_discipline": "买入当天不能卖出，最早在下一个交易日兑现。"}
    elif params.get("entry_mode") == "AUCTION_OPEN":
        raw = {**raw, "entry_discipline": "昨日断板后看今早竞价。首板须有足够成交额，有行业记录时还须有涨停助攻。尾段砸盘放弃。",
               "exit_discipline": "最早次日收盘兑现，封死跌停则顺延。"}
    elif params.get("require_leadership"):
        raw = {**raw, "core_logic": "主线中军缩量回踩5日或10日线，收阳站稳后确认。缺板块资料时按量价和股性筛选。"}
    elif params.get("require_healthy_pullback"):
        raw = {**raw, "entry_discipline": "回踩缩量收阳，有资金记录时要求净买，守住笔低点优先。"}
    elif strategy_id == "r03_leader_relay" and ("min_open_pct" in params or "max_open_pct" in params):
        stages = "、".join(label for key, label in EMOTION_LABEL_MAP.items() if key not in (params.get("blocked_stages") or []))
        lo, hi = safe_float(params.get("min_open_pct", -100)), safe_float(params.get("max_open_pct", 100))
        cap = f"，近十日涨幅低于{safe_float(params['max_ret_10d']):g}%" if "max_ret_10d" in params else ""
        timing = f"关注{stages}期" if stages else "各阶段均回避"
        raw = {**raw, "best_stage_note": f"{timing}，竞价涨幅{lo:g}%至{hi:g}%{cap}。"}
    if legacy:
        raw = {
            "core_logic": _V1_LOGIC[strategy_id],
            "best_stage_note": "结合前一日情绪和板块强弱判断承接，弱市注意仓位。",
            "entry_discipline": "对照下方筛选条件，关注量价配合，避免追高。",
            "risk_warnings": ["成交不足或冲高回落时，留意次日抛压。"],
            "exit_discipline": _exit_note(strategy_id, "v1.0"),
        }
    return {
        "category": cat["key"],
        "category_label": cat["label"],
        "core_logic": raw["core_logic"],
        "best_stage_note": raw["best_stage_note"],
        "entry_discipline": raw["entry_discipline"],
        "risk_warnings": list(raw["risk_warnings"]),
        "exit_discipline": raw["exit_discipline"],
        "thresholds": format_active_params_thresholds(strategy_id, params),
    }
