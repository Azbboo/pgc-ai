"""High-fidelity 20-Trading-Day A-Share Empirical Seed Loader (Fallback & Test Fixture).

Populates all 11 DuckDB tables with cohesive, mathematically consistent 20-trading-day data
aligned with docs/01 PRD, docs/03 Quant Spec, and docs/05 OpenAPI Contract.
"""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any

from app.auth.security import ensure_demo_user
from app.config import get_settings
from app.domains.admin.settings_store import guest_workspace_enabled
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.pullback_validator import evaluate_pullback_4d
from app.storage.duckdb_client import DuckDBClient

# Rolling 20 trading days ending 2026-11-27
TRADING_DATES_20D: list[str] = [
    "2026-11-02",
    "2026-11-03",
    "2026-11-04",
    "2026-11-05",
    "2026-11-06",
    "2026-11-09",
    "2026-11-10",
    "2026-11-11",
    "2026-11-12",
    "2026-11-13",
    "2026-11-16",
    "2026-11-17",
    "2026-11-18",
    "2026-11-19",
    "2026-11-20",
    "2026-11-23",
    "2026-11-24",
    "2026-11-25",
    "2026-11-26",
    "2026-11-27",
]

MARKET_PULSE_SEED: list[dict[str, Any]] = [
    {"sh": 3272.1, "sh_p": -0.24, "cy_p": -0.82, "kc_p": -0.65, "amt": 14650, "zt": 64, "dt": 28, "seal": 68.2, "ceil": 4, "cb": 11, "pr": 26.5, "temp": 34, "reg": "冰点退潮末期·空仓等待先手破局标"},
    {"sh": 3310.4, "sh_p": 1.17, "cy_p": 2.15, "kc_p": 2.94, "amt": 16210, "zt": 112, "dt": 9, "seal": 76.4, "ceil": 5, "cb": 18, "pr": 38.0, "temp": 56, "reg": "冰点首阳修复·试错早盘先手主线"},
    {"sh": 3348.8, "sh_p": 1.16, "cy_p": 2.68, "kc_p": 3.41, "amt": 17840, "zt": 148, "dt": 6, "seal": 80.5, "ceil": 6, "cb": 24, "pr": 44.2, "temp": 68, "reg": "主线共振确立·锚定芯片与算力前排"},
    {"sh": 3369.5, "sh_p": 0.62, "cy_p": 1.45, "kc_p": 2.10, "amt": 18920, "zt": 176, "dt": 5, "seal": 82.1, "ceil": 7, "cb": 29, "pr": 48.0, "temp": 75, "reg": "主升加速阶段·去弱留强紧抱龙一"},
    {"sh": 3352.0, "sh_p": -0.52, "cy_p": -1.18, "kc_p": -0.92, "amt": 17120, "zt": 98, "dt": 14, "seal": 71.0, "ceil": 7, "cb": 19, "pr": 33.5, "temp": 58, "reg": "首次分歧洗盘·核心缩量回踩击球窗口"},
    {"sh": 3394.6, "sh_p": 1.27, "cy_p": 2.92, "kc_p": 4.18, "amt": 19540, "zt": 194, "dt": 4, "seal": 84.3, "ceil": 8, "cb": 31, "pr": 51.2, "temp": 82, "reg": "分歧转一致·硬科技与机器人双轮驱动"},
    {"sh": 3421.3, "sh_p": 0.79, "cy_p": 1.84, "kc_p": 2.55, "amt": 20310, "zt": 225, "dt": 3, "seal": 86.0, "ceil": 8, "cb": 36, "pr": 54.0, "temp": 87, "reg": "情绪高潮预警·严禁追午后跟风首板"},
    {"sh": 3388.9, "sh_p": -0.95, "cy_p": -2.36, "kc_p": -1.88, "amt": 19860, "zt": 86, "dt": 24, "seal": 64.8, "ceil": 5, "cb": 16, "pr": 28.4, "temp": 46, "reg": "高潮次日强分化·淘汰后排严守止损"},
    {"sh": 3361.2, "sh_p": -0.82, "cy_p": -1.94, "kc_p": -2.12, "amt": 16890, "zt": 72, "dt": 31, "seal": 61.5, "ceil": 4, "cb": 12, "pr": 22.0, "temp": 36, "reg": "退潮补跌期·防守为主仅看核心MA10承接"},
    {"sh": 3345.0, "sh_p": -0.48, "cy_p": -0.75, "kc_p": 0.42, "amt": 15240, "zt": 81, "dt": 19, "seal": 67.2, "ceil": 4, "cb": 14, "pr": 27.5, "temp": 42, "reg": "局部抗跌试探·半导体与光模块率先缩量企稳"},
    {"sh": 3379.4, "sh_p": 1.03, "cy_p": 2.41, "kc_p": 3.85, "amt": 17680, "zt": 136, "dt": 7, "seal": 78.6, "ceil": 5, "cb": 22, "pr": 41.0, "temp": 66, "reg": "二次启动拐点·先手资金回流华为智算"},
    {"sh": 3405.8, "sh_p": 0.78, "cy_p": 1.62, "kc_p": 2.74, "amt": 18450, "zt": 154, "dt": 6, "seal": 80.2, "ceil": 6, "cb": 26, "pr": 46.5, "temp": 72, "reg": "主线温和放量·1.5~3.0x甜区标的集中涌现"},
    {"sh": 3392.1, "sh_p": -0.40, "cy_p": -0.65, "kc_p": -0.48, "amt": 16920, "zt": 108, "dt": 11, "seal": 73.4, "ceil": 6, "cb": 21, "pr": 38.2, "temp": 61, "reg": "盘中良性分歧·玄学抱团放天量见顶警示"},
    {"sh": 3366.5, "sh_p": -0.75, "cy_p": -1.42, "kc_p": -0.35, "amt": 17420, "zt": 92, "dt": 26, "seal": 66.0, "ceil": 5, "cb": 15, "pr": 30.0, "temp": 49, "reg": "跷跷板切换日·日出东方等玄学字辈大面抽血"},
    {"sh": 3399.2, "sh_p": 0.97, "cy_p": 2.28, "kc_p": 3.92, "amt": 18290, "zt": 162, "dt": 5, "seal": 81.8, "ceil": 5, "cb": 25, "pr": 45.8, "temp": 74, "reg": "硬科技反包确认·机构北向大举回补算力"},
    {"sh": 3432.6, "sh_p": 0.98, "cy_p": 2.55, "kc_p": 4.46, "amt": 19150, "zt": 188, "dt": 4, "seal": 84.5, "ceil": 5, "cb": 28, "pr": 50.0, "temp": 80, "reg": "主升推进期·前排核心沿5日线趋势加速"},
    {"sh": 3418.4, "sh_p": -0.41, "cy_p": -0.88, "kc_p": 0.65, "amt": 17640, "zt": 124, "dt": 8, "seal": 76.2, "ceil": 5, "cb": 23, "pr": 42.1, "temp": 67, "reg": "黄金首阴回踩·华胜天成/新易盛进入低吸击球带"},
    {"sh": 3456.2, "sh_p": 1.11, "cy_p": 3.12, "kc_p": 5.28, "amt": 19680, "zt": 238, "dt": 3, "seal": 86.4, "ceil": 5, "cb": 34, "pr": 56.2, "temp": 88, "reg": "弱转强全面共振·芯片与智算集体点火"},
    {"sh": 3471.8, "sh_p": 0.45, "cy_p": 1.74, "kc_p": 3.16, "amt": 19940, "zt": 265, "dt": 4, "seal": 85.1, "ceil": 6, "cb": 38, "pr": 58.0, "temp": 91, "reg": "主线高潮加速·持仓为主严防午后跟风接力"},
    {"sh": 3601.3, "sh_p": 3.73, "cy_p": 11.61, "kc_p": 15.07, "amt": 20200, "zt": 417, "dt": 2, "seal": 89.0, "ceil": 6, "cb": 48, "pr": 64.5, "temp": 96, "reg": "全市场主线高潮·明日强分歧只低吸前排真核，严禁追午后补涨"},
]

# Master stock universe covering PICK cores, REJECT laggards, and WATCH_META anti-examples
STOCK_PROFILES: list[dict[str, Any]] = [
    {
        "symbol": "600410.SH",
        "name": "华胜天成",
        "theme_id": "HUAWEI",
        "theme_name": "华为智算",
        "pool_role": "PICK",
        "lenses": ["LEADER", "PULLBACK"],
        "niche": "华为昇腾智算中心总包 + 液冷算力核心",
        "base_price": 8.40,
        "drift": [1.2, 4.8, 9.98, 2.5, -3.1, 6.2, 4.1, -4.2, -1.8, 1.5, 9.97, 3.8, -2.6, 1.4, 5.1, 3.4, -3.2, 10.0, 4.2, 9.98],
        "vol_mults": [1.1, 1.9, 2.4, 2.1, 1.3, 2.2, 2.6, 1.5, 0.9, 1.4, 2.3, 1.9, 1.1, 1.2, 2.1, 1.8, 1.25, 2.45, 2.15, 2.35],
        "vol_peak_ratio": 0.62,
        "turnover_rate": 14.8,
        "dev_10d": 42,
        "dev_30d": 68,
        "consec_boards": 2,
        "inst_nb": 2.45,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": True,
        "why_pick": "早盘09:42率先回封确立华为智算龙一地位，近20日两次1.8~2.5x温和放量启动且回踩MA5缩量至62%，机构与一线游资锁仓共振。",
        "play_note": "严格守候 MA5 附近黄金击球带低吸，绝不在次日高开 +5% 以上追高；跌破止损位无条件执行风控。",
        "intraday_note": "早盘09:38放量突破均价黄线（VWAP）后全天沿黄线上方承接换手，10:15主力单笔万手点火封板，封单稳健。",
        "intraday_pattern": "strong_vwap_seal",
        "src_url": "https://meoz.cn/docs/stock/600410",
    },
    {
        "symbol": "300502.SZ",
        "name": "新易盛",
        "theme_id": "CPO",
        "theme_name": "光模块算力",
        "pool_role": "PICK",
        "lenses": ["LEADER", "PULLBACK"],
        "niche": "800G/1.6T高速光模块龙头 · 机构+北向重仓中军",
        "base_price": 98.0,
        "drift": [-0.8, 3.2, 5.4, 2.8, -2.4, 4.6, 3.1, -3.5, -1.9, 2.2, 5.8, 2.1, -1.5, 0.8, 4.9, 3.2, -2.1, 6.4, 2.8, 8.92],
        "vol_mults": [0.9, 1.7, 2.3, 1.8, 1.1, 2.0, 2.2, 1.4, 0.85, 1.6, 2.4, 1.7, 1.05, 1.1, 2.1, 1.8, 1.18, 2.5, 1.9, 2.42],
        "vol_peak_ratio": 0.58,
        "turnover_rate": 6.4,
        "dev_10d": 36,
        "dev_30d": 59,
        "consec_boards": 0,
        "inst_nb": 6.28,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": False,
        "why_pick": "深股通+机构席位单日净买入 6.28 亿，1.6T 订单排期饱满，属于高容量趋势中军，温和放量 2.4x 沿 MA5 上行。",
        "play_note": "趋势容量核心严守「买阴不买阳」，回踩分时均价黄线或 MA5 缩量分歧低吸，盈亏比高达 3.2:1。",
        "intraday_note": "全天回踩 VWAP 黄线三次均获大单承接拉起，尾盘机构扫货推升至 +8.92%，量价配合完美。",
        "intraday_pattern": "trend_vwap_grind",
        "src_url": "https://meoz.cn/docs/stock/300502",
    },
    {
        "symbol": "688256.SH",
        "name": "寒武纪",
        "theme_id": "CHIP",
        "theme_name": "芯片半导体",
        "pool_role": "PICK",
        "lenses": ["LEADER"],
        "niche": "国产AI算力芯片旗舰中军 · 科创50核心权重",
        "base_price": 398.0,
        "drift": [-0.5, 3.6, 6.1, 3.2, -1.9, 5.4, 2.9, -2.8, -1.4, 2.5, 6.8, 3.1, -1.2, 1.1, 5.6, 4.1, -1.6, 8.2, 3.5, 11.45],
        "vol_mults": [1.0, 1.8, 2.5, 1.9, 1.15, 2.2, 2.1, 1.35, 0.9, 1.65, 2.6, 1.95, 1.1, 1.2, 2.3, 2.0, 1.22, 2.7, 2.1, 2.65],
        "vol_peak_ratio": 0.64,
        "turnover_rate": 4.9,
        "dev_10d": 48,
        "dev_30d": 76,
        "consec_boards": 0,
        "inst_nb": 5.40,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": False,
        "why_pick": "国产算力替代核心中军，早盘 09:48 领涨科创 50 带动半导体板块 18 家涨停，688 属科创板规则零玄学水分。",
        "play_note": "科创板高弹性中军，逢分歧回踩 MA5 击球带低吸，避免情绪高潮日盘中急拉追单。",
        "intraday_note": "开盘 15 分钟即站稳均价黄线并逐级推升，午后虹吸资金回流封死高位强势区。",
        "intraday_pattern": "strong_vwap_seal",
        "src_url": "https://meoz.cn/docs/stock/688256",
    },
    {
        "symbol": "688981.SH",
        "name": "中芯国际",
        "theme_id": "CHIP",
        "theme_name": "芯片半导体",
        "pool_role": "PICK",
        "lenses": ["PULLBACK"],
        "niche": "先进制程晶圆代工压舱石 · 大资金容量锚",
        "base_price": 86.5,
        "drift": [-0.4, 2.8, 4.5, 1.9, -1.8, 4.2, 2.1, -2.5, -1.1, 1.8, 4.9, 2.2, -1.4, 0.6, 3.8, 2.9, -2.0, 5.5, 2.1, 7.65],
        "vol_mults": [0.95, 1.65, 2.2, 1.7, 1.05, 1.95, 1.85, 1.3, 0.88, 1.55, 2.25, 1.75, 1.0, 1.05, 1.9, 1.7, 1.12, 2.3, 1.8, 2.18],
        "vol_peak_ratio": 0.54,
        "turnover_rate": 5.2,
        "dev_10d": 28,
        "dev_30d": 49,
        "consec_boards": 0,
        "inst_nb": 8.90,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": False,
        "why_pick": "成交额百亿级主线容量锚，四维回踩核验全绿，回调缩量至前高 54% 且距 10 日异动红线余量 72%。",
        "play_note": "大资金底仓配置首选，回踩 MA5/MA10 黄金带低吸拿主升波段，不因单日振幅震出筹码。",
        "intraday_note": "早盘小幅回踩均价黄线后机构持续买盘托举，温和放量 2.18x 创 20 日收盘新高。",
        "intraday_pattern": "trend_vwap_grind",
        "src_url": "https://meoz.cn/docs/stock/688981",
    },
    {
        "symbol": "603960.SH",
        "name": "克来机电",
        "theme_id": "ROBOT",
        "theme_name": "人形机器人",
        "pool_role": "PICK",
        "lenses": ["LEADER"],
        "niche": "冰点破局空间最高板 · 机器人+新质生产力身位标",
        "base_price": 19.8,
        "drift": [0.5, 9.98, 9.99, 10.0, -4.5, 3.2, -2.1, -5.0, -2.8, 1.9, 10.0, 10.0, 9.98, -3.4, 9.99, 10.0, -2.5, 10.0, 10.0, 10.0],
        "vol_mults": [1.2, 2.1, 2.6, 2.8, 1.7, 1.5, 1.1, 1.6, 0.9, 1.55, 2.3, 2.5, 2.7, 1.65, 2.2, 2.4, 1.4, 2.5, 2.6, 2.72],
        "vol_peak_ratio": 0.68,
        "turnover_rate": 18.2,
        "dev_10d": 62,
        "dev_30d": 118,
        "consec_boards": 6,
        "inst_nb": 0.45,
        "hard_orders": False,
        "earnings_beat": False,
        "ice_breaker": True,
        "rebound_mem": True,
        "clarification_no_rev": True,
        "why_pick": "全市场 6 连板唯一空间高度标，确立冰点破局情绪身位溢价（注意：核心驱动为连板身位博弈而非业绩基本面）。",
        "play_note": "10 日异动偏离已达 62%，仅适合作为情绪风向标观察或极轻仓弱转强博弈，严防 70% 监管红线压制。",
        "intraday_note": "09:33 爆量换手秒板确立全市场 6 板高度，全天封单稳定未炸板，带动机器人梯队晋级。",
        "intraday_pattern": "strong_vwap_seal",
        "src_url": "https://meoz.cn/docs/stock/603960",
    },
    {
        "symbol": "300033.SZ",
        "name": "同花顺",
        "theme_id": "FINTECH",
        "theme_name": "金融科技",
        "pool_role": "PICK",
        "lenses": ["PULLBACK", "LEADER"],
        "niche": "两市 2 万亿成交量能弹性旗手 · 金融 AI 流量核心",
        "base_price": 238.0,
        "drift": [-1.2, 4.1, 6.8, 3.5, -2.8, 5.2, 3.6, -4.4, -2.5, 1.6, 4.8, 2.4, -1.9, -0.8, 4.5, 3.8, -2.6, 7.1, 3.4, 12.85],
        "vol_mults": [1.0, 1.85, 2.45, 2.0, 1.2, 2.15, 2.3, 1.6, 0.95, 1.5, 2.1, 1.8, 1.15, 1.05, 2.05, 1.9, 1.18, 2.6, 2.2, 2.85],
        "vol_peak_ratio": 0.61,
        "turnover_rate": 7.8,
        "dev_10d": 44,
        "dev_30d": 71,
        "consec_boards": 0,
        "inst_nb": 4.15,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": False,
        "why_pick": "两市成交突破 2.02 万亿时的高贝塔旗手，先手地位无可替代，回踩 MA5 缩量 61% 后放量突破前高。",
        "play_note": "紧盯两市预估成交额：若 09:25 竞价预估量能 >= 1.8 万亿可沿 MA5 击球带低吸；缩量则果断放弃。",
        "intraday_note": "10:05 伴随成交额破万亿率先拉升 8%，均价黄线斜率陡峭向上，尾盘放量收涨 +12.85%。",
        "intraday_pattern": "trend_vwap_grind",
        "src_url": "https://meoz.cn/docs/stock/300033",
    },
    {
        "symbol": "002050.SZ",
        "name": "三花智控",
        "theme_id": "ROBOT",
        "theme_name": "人形机器人",
        "pool_role": "PICK",
        "lenses": ["PULLBACK"],
        "niche": "特斯拉人形机器人执行器总成一供 · 趋势回踩真核",
        "base_price": 23.2,
        "drift": [-0.6, 2.9, 4.2, 2.1, -1.7, 3.9, 2.5, -2.9, -1.4, 1.7, 4.4, 2.6, -1.6, 0.9, 3.6, 2.8, -2.2, 5.1, 2.3, 6.84],
        "vol_mults": [0.9, 1.6, 2.1, 1.7, 1.1, 1.9, 1.85, 1.35, 0.85, 1.5, 2.15, 1.75, 1.08, 1.12, 1.95, 1.75, 1.14, 2.25, 1.85, 2.12],
        "vol_peak_ratio": 0.56,
        "turnover_rate": 4.1,
        "dev_10d": 24,
        "dev_30d": 42,
        "consec_boards": 0,
        "inst_nb": 3.62,
        "hard_orders": True,
        "earnings_beat": True,
        "rebound_mem": False,
        "why_pick": "机器人板块唯一机构硬逻辑容量中军，四维回踩全部绿灯，回调缩量至前高 56% 完美契合低吸击球带。",
        "play_note": "机器人分歧首阴低吸首选标的，严控止损于 MA10 下方，赔率 2.8:1。",
        "intraday_note": "早盘回踩均价黄线后逐波抬升，全天零破黄线，机构趋势盘口特征显著。",
        "intraday_pattern": "trend_vwap_grind",
        "src_url": "https://meoz.cn/docs/stock/002050",
    },
    # --- REJECTED LAGGARDS (Eliminated by Funnel Stage 3, used in Audit Modal) ---
    {
        "symbol": "600839.SH",
        "name": "四川长虹",
        "theme_id": "HUAWEI",
        "theme_name": "华为智算",
        "pool_role": "REJECT",
        "lenses": ["REF"],
        "niche": "华为智算午后跟风大屁股后排 · 漏斗阶段3淘汰样本",
        "base_price": 12.9,
        "drift": [0.4, 1.8, 3.5, 1.1, -3.8, 2.9, 9.95, -6.2, -4.1, -1.2, 2.1, 1.5, -2.8, -3.5, 1.9, 1.4, -2.1, 3.2, 4.5, 2.15],
        "vol_mults": [1.1, 1.3, 1.9, 1.4, 2.1, 1.6, 3.4, 2.8, 1.5, 0.9, 1.4, 1.2, 1.7, 1.9, 1.3, 1.1, 1.2, 1.8, 2.9, 2.4],
        "vol_peak_ratio": 0.92,
        "turnover_rate": 16.5,
        "dev_10d": 22,
        "dev_30d": 35,
        "consec_boards": 0,
        "inst_nb": -1.85,
        "hard_orders": False,
        "earnings_beat": False,
        "why_pick": "【漏斗淘汰样本】同属华为智算但启动晚于华胜天成 4 天，14:18 情绪高潮时被动跟风脉冲，套牢盘沉重次日极易冲高回落。",
        "play_note": "严禁因恐高华胜天成而退而求其次追买后排跟风标的，历史上追此类后排 D+5 平均回撤 -7.88%。",
        "intraday_note": "早盘全程水下弱势震荡，14:15 后借大盘普涨脉冲拉高后迅速回落至均价黄线附近，主力借拉升派发。",
        "intraday_pattern": "afternoon_fade",
        "src_url": "https://meoz.cn/docs/stock/600839",
    },
    {
        "symbol": "300703.SZ",
        "name": "创源股份",
        "theme_id": "ROBOT",
        "theme_name": "人形机器人",
        "pool_role": "REJECT",
        "lenses": ["REF"],
        "niche": "午后边缘跟风首板陷阱 · 漏斗阶段3淘汰样本",
        "base_price": 17.6,
        "drift": [-0.5, 1.2, 2.8, 0.9, -3.2, 1.8, 6.4, -5.8, -3.4, -0.8, 1.6, 0.9, -2.2, -3.1, 1.4, 0.8, -1.9, 2.4, 8.6, -3.45],
        "vol_mults": [0.9, 1.1, 1.7, 1.2, 1.9, 1.4, 3.2, 2.5, 1.3, 0.85, 1.2, 1.0, 1.5, 1.8, 1.1, 0.95, 1.1, 1.6, 3.6, 2.9],
        "vol_peak_ratio": 0.95,
        "turnover_rate": 24.8,
        "dev_10d": 19,
        "dev_30d": 28,
        "consec_boards": 0,
        "inst_nb": -0.72,
        "hard_orders": False,
        "earnings_beat": False,
        "why_pick": "【漏斗淘汰样本】前一日 14:22 情绪高潮尾盘偷袭拉升，今日高开低走大跌 -3.45%，典型后排补涨坑人样本。",
        "play_note": "已被阶段 3 同身位去重剔除，禁止锁仓或抄底。",
        "intraday_note": "开盘即跌破均价黄线且反抽无力，全天呈单边阴跌派发形态。",
        "intraday_pattern": "bleed_below_vwap",
        "src_url": "https://meoz.cn/docs/stock/300703",
    },
    # --- WATCH_META / BROKEN ANTI-EXAMPLES (Physically Blocked from Slot Locking!) ---
    {
        "symbol": "603366.SH",
        "name": "日出东方",
        "theme_id": "META_EBB",
        "theme_name": "玄学抱团退潮",
        "pool_role": "WATCH_META",
        "lenses": ["REF"],
        "niche": "东方字辈纯情绪玄学高标 · 13.90天量派发反例",
        "base_price": 11.2,
        "drift": [9.95, 10.0, 10.0, 4.2, -3.5, 9.98, 10.0, -5.8, -4.2, 3.1, 9.96, 6.5, -8.4, -9.98, -5.2, -3.1, -4.6, -6.8, -5.4, -7.85],
        "vol_mults": [2.2, 2.4, 2.9, 3.2, 2.1, 2.5, 3.1, 3.5, 2.2, 1.9, 2.8, 3.9, 4.1, 3.85, 2.6, 1.9, 2.1, 2.5, 2.8, 3.72],
        "vol_peak_ratio": 1.18,
        "turnover_rate": 38.6,
        "dev_10d": 88,
        "dev_30d": 165,
        "consec_boards": 0,
        "inst_nb": -3.10,
        "hard_orders": False,
        "earnings_beat": False,
        "clarification_no_rev": True,
        "under_monitor": True,
        "why_pick": "【玄学退潮参照反例】高位爆出 3.85x 天量长阴且所属东方字辈全线退潮团灭，硬科技拉升时被资金直线虹吸抽血。",
        "play_note": "系统物理锁仓拦截标的！切勿把玄学退潮天量杀跌误认为「龙头回踩低吸」。",
        "intraday_note": "09:45 硬科技主线点火瞬间直线跳水 -6.4%，全天死死压在均价黄线下方阴跌放量出货。",
        "intraday_pattern": "bleed_below_vwap",
        "src_url": "https://meoz.cn/docs/stock/603366",
    },
    {
        "symbol": "002242.SZ",
        "name": "九阳股份",
        "theme_id": "META_EBB",
        "theme_name": "玄学抱团退潮",
        "pool_role": "WATCH_META",
        "lenses": ["REF"],
        "niche": "“哈基米豆浆”网络热梗+阳字生肖谐音反例",
        "base_price": 10.6,
        "drift": [0.2, 0.8, 9.98, 9.99, -2.5, 1.2, -3.4, -4.8, -2.9, 0.6, 5.2, -4.1, -6.5, -5.8, -2.4, -1.8, -3.2, -4.5, -3.8, -5.62],
        "vol_mults": [1.0, 1.4, 2.8, 3.5, 2.4, 1.6, 2.2, 2.7, 1.5, 1.1, 3.1, 2.9, 3.6, 3.2, 1.8, 1.4, 1.9, 2.3, 2.6, 3.15],
        "vol_peak_ratio": 1.05,
        "turnover_rate": 22.4,
        "dev_10d": 54,
        "dev_30d": 72,
        "consec_boards": 0,
        "inst_nb": -1.45,
        "hard_orders": False,
        "earnings_beat": False,
        "clarification_no_rev": True,
        "extra_meme": "哈基米豆浆 阳字谐音",
        "why_pick": "【热梗玄学参照反例】公司已连续发布澄清公告仍被短期热梗炒作，无板块梯队保护，退潮期连续破位 MA10。",
        "play_note": "系统物理锁仓拦截标的！三维归因玄学占比超 70%，严禁当作回踩机会接飞刀。",
        "intraday_note": "早盘小幅高开诱多后快速击穿均价黄线，全天单边走低收跌 -5.62%。",
        "intraday_pattern": "bleed_below_vwap",
        "src_url": "https://meoz.cn/docs/stock/002242",
    },
    {
        "symbol": "300528.SZ",
        "name": "幸福蓝海",
        "theme_id": "META_EBB",
        "theme_name": "玄学抱团退潮",
        "pool_role": "WATCH_META",
        "lenses": ["REF"],
        "niche": "孤立破位独苗 A 杀反例 · 失守 MA10 警戒样本",
        "base_price": 13.4,
        "drift": [1.5, 4.2, 8.6, -2.1, -4.8, -3.2, -1.9, -5.4, -3.6, -1.2, 2.4, -3.8, -4.9, -5.2, -2.1, -3.4, -4.1, -3.6, -4.2, -6.18],
        "vol_mults": [1.3, 1.9, 3.1, 2.2, 2.6, 1.8, 1.4, 2.9, 1.9, 1.2, 2.1, 2.4, 2.8, 3.1, 1.6, 1.9, 2.2, 2.0, 2.5, 2.95],
        "vol_peak_ratio": 1.12,
        "turnover_rate": 19.2,
        "dev_10d": 15,
        "dev_30d": 21,
        "consec_boards": 0,
        "inst_nb": -0.95,
        "hard_orders": False,
        "earnings_beat": False,
        "clarification_no_rev": True,
        "why_pick": "【破位独苗反例】无主线板块涨停活口保护，连续多日收盘位于 MA10 下方且跌破突破阳线开盘价，典型 A 杀走势。",
        "play_note": "系统物理锁仓拦截标的！四维回踩核验空间与板块均亮红灯，严禁抄底。",
        "intraday_note": "低开低走跌穿关键支撑平台，均价黄线一路下压无任何主力承接迹象。",
        "intraday_pattern": "bleed_below_vwap",
        "src_url": "https://meoz.cn/docs/stock/300528",
    },
]

THEMES_META: list[dict[str, Any]] = [
    {
        "theme_id": "CHIP",
        "theme_name": "芯片半导体",
        "heat_20d": [-1, 1, 2, 2, 0, 3, 3, -1, -1, 1, 2, 2, 1, 1, 2, 3, 1, 3, 3, 3],
        "gain_latest": 6.84,
        "inflow_latest": 186.4,
        "zt_count": "18家涨停 / 0跌停",
        "catalyst": "国产先进制程良率突破 + 科创50大涨15.07%引领硬科技主线",
        "igniters": [
            {"symbol": "688256.SH", "name": "寒武纪", "role": "早盘09:48点火中军", "pct": "+11.45%"},
            {"symbol": "688981.SH", "name": "中芯国际", "role": "百亿容量锚", "pct": "+7.65%"},
        ],
        "assists": [
            {"symbol": "688041.SH", "name": "海光信息", "role": "国产CPU算力助攻", "pct": "+8.32%"},
        ],
        "laggards": [
            {"symbol": "002156.SZ", "name": "通富微电", "role": "14:25午后跟风冲高回落陷阱", "pct": "+2.40%"},
        ],
        "dip_rule": "半导体板块当日涨停 >= 5 家且中芯国际不破 MA5 时，寒武纪/中芯国际缩量回踩 5 日线果断低吸；高潮次日禁追后排封测杂毛。",
        "src_url": "https://meoz.cn/docs/theme/chip",
    },
    {
        "theme_id": "HUAWEI",
        "theme_name": "华为智算",
        "heat_20d": [-1, 2, 3, 2, 1, 2, 2, -1, -2, 0, 3, 2, 1, 1, 2, 2, 1, 3, 2, 3],
        "gain_latest": 5.92,
        "inflow_latest": 142.8,
        "zt_count": "14家涨停 / 0跌停",
        "catalyst": "昇腾910C智算集群交付提速 + 政企算力总包大单密集落地",
        "igniters": [
            {"symbol": "600410.SH", "name": "华胜天成", "role": "09:42早盘回封真核龙一", "pct": "+9.98%"},
        ],
        "assists": [
            {"symbol": "000977.SZ", "name": "浪潮信息", "role": "服务器容量中军", "pct": "+7.15%"},
        ],
        "laggards": [
            {"symbol": "600839.SH", "name": "四川长虹", "role": "14:18高潮跟风后排（套牢重）", "pct": "+2.15%"},
        ],
        "dip_rule": "华胜天成守稳 MA5 且板块维持 >= 3 家活口时，首阴缩量 45%~75% 击球带低吸；绝对禁止因恐高去追四川长虹等午后补涨后排。",
        "src_url": "https://meoz.cn/docs/theme/huawei",
    },
    {
        "theme_id": "CPO",
        "theme_name": "光模块算力",
        "heat_20d": [0, 1, 2, 2, 0, 2, 2, -1, -1, 1, 2, 2, 1, 1, 3, 2, 1, 3, 2, 3],
        "gain_latest": 6.15,
        "inflow_latest": 128.5,
        "zt_count": "9家涨停 / 0跌停",
        "catalyst": "北美云厂 1.6T 光模块指引大幅上修 + 机构北向单日扫货 6.28 亿",
        "igniters": [
            {"symbol": "300502.SZ", "name": "新易盛", "role": "机构北向锁仓容量龙一", "pct": "+8.92%"},
        ],
        "assists": [
            {"symbol": "300308.SZ", "name": "中际旭创", "role": "业绩白马共振中军", "pct": "+7.40%"},
        ],
        "laggards": [
            {"symbol": "300548.SZ", "name": "博创科技", "role": "14:30被动拉升无机构席位", "pct": "+3.10%"},
        ],
        "dip_rule": "光模块核心坚持「趋势买阴」铁律：只要北向与机构龙虎榜未出现单日 >5 亿派发，回踩 MA5/VWAP 黄线分歧即买点。",
        "src_url": "https://meoz.cn/docs/theme/cpo",
    },
    {
        "theme_id": "ROBOT",
        "theme_name": "人形机器人",
        "heat_20d": [0, 2, 2, 3, 1, 3, 2, -1, -1, 0, 2, 3, 2, 0, 2, 3, 1, 2, 3, 2],
        "gain_latest": 4.86,
        "inflow_latest": 96.2,
        "zt_count": "12家涨停 / 0跌停",
        "catalyst": "海外头部机器人量产节点提前 + 克来机电 6 连板打开空间高度",
        "igniters": [
            {"symbol": "603960.SH", "name": "克来机电", "role": "09:33 6连板空间标杆", "pct": "+10.00%"},
            {"symbol": "002050.SZ", "name": "三花智控", "role": "执行器机构容量核", "pct": "+6.84%"},
        ],
        "assists": [
            {"symbol": "601689.SH", "name": "拓普集团", "role": "丝杠总成助攻", "pct": "+5.42%"},
        ],
        "laggards": [
            {"symbol": "300703.SZ", "name": "创源股份", "role": "伪概念午后补涨大面陷阱", "pct": "-3.45%"},
        ],
        "dip_rule": "空间标克来机电未核按钮跌停前，优先低吸三花智控等真供应链容量核的缩量回踩，严拒伪机器人杂毛补涨。",
        "src_url": "https://meoz.cn/docs/theme/robot",
    },
    {
        "theme_id": "FINTECH",
        "theme_name": "金融科技",
        "heat_20d": [-1, 1, 2, 1, -1, 2, 2, -2, -2, 0, 1, 1, 0, -1, 2, 2, 0, 2, 2, 3],
        "gain_latest": 5.45,
        "inflow_latest": 114.0,
        "zt_count": "11家涨停 / 0跌停",
        "catalyst": "两市成交额重返 2.02 万亿触发券商/互联金融高弹性共振",
        "igniters": [
            {"symbol": "300033.SZ", "name": "同花顺", "role": "10:05放量破万亿点火旗手", "pct": "+12.85%"},
        ],
        "assists": [
            {"symbol": "300059.SZ", "name": "东方财富", "role": "权重流量中军", "pct": "+6.20%"},
        ],
        "laggards": [
            {"symbol": "601162.SH", "name": "天风证券", "role": "14:10情绪高潮边缘券商补涨", "pct": "+3.80%"},
        ],
        "dip_rule": "金融科技与两市量能强挂钩：2 万亿量能维持时回踩 MA5 低吸同花顺；若次日早盘缩量超 20%，坚决不抄底边缘金融股。",
        "src_url": "https://meoz.cn/docs/theme/fintech",
    },
    {
        "theme_id": "META_EBB",
        "theme_name": "玄学抱团退潮",
        "heat_20d": [3, 3, 2, 1, 0, 2, 2, -1, -2, 1, 2, 1, -2, -2, -1, -1, -2, -2, -2, -2],
        "gain_latest": -4.92,
        "inflow_latest": -84.6,
        "zt_count": "0家涨停 / 5跌停",
        "catalyst": "硬科技主线强吸金触发跷跷板抽血，东方字辈/生肖谐音/热梗全线退潮",
        "igniters": [],
        "assists": [],
        "laggards": [
            {"symbol": "603366.SH", "name": "日出东方", "role": "天量长阴派发抽血反例", "pct": "-7.85%"},
            {"symbol": "002242.SZ", "name": "九阳股份", "role": "哈基米热梗澄清破位反例", "pct": "-5.62%"},
            {"symbol": "300528.SZ", "name": "幸福蓝海", "role": "无主线孤立破位A杀反例", "pct": "-6.18%"},
        ],
        "dip_rule": "【绝对红线】玄学退潮期板块涨停=0且跌停>=3家，任何看似便宜的回调均为派发中继，严禁抄底！",
        "src_url": "https://meoz.cn/docs/theme/meta-ebb",
    },
]

INTRADAY_MINUTES: list[str] = [
    "09:25", "09:30", "09:35", "09:40", "09:45", "09:50", "09:55", "10:00",
    "10:05", "10:15", "10:30", "10:45", "11:00", "11:15", "11:30",
    "13:05", "13:15", "13:30", "13:45", "14:00", "14:15", "14:30", "14:45", "15:00",
]


def _generate_intraday_vwap(prev_close: float, final_close: float, pattern: str) -> list[tuple[str, float, float, float]]:
    """Generate realistic 24-point 09:25..15:00 intraday price & VWAP curves."""
    n = len(INTRADAY_MINUTES)
    target_pct = ((final_close - prev_close) / max(prev_close, 0.01)) * 100.0
    bars: list[tuple[str, float, float, float]] = []
    cum_pv = 0.0
    cum_v = 0.0

    for i, label in enumerate(INTRADAY_MINUTES):
        t = i / max(1, n - 1)
        if pattern == "strong_vwap_seal":
            if t < 0.25:
                pct = target_pct * (0.28 + 2.8 * t)
            elif t < 0.45:
                pct = target_pct * min(1.0, 0.92 + 0.12 * math.sin(t * 14))
            else:
                pct = target_pct
            vol_r = 2.6 if i in (1, 2, 3, 4, 8) else 0.75
        elif pattern == "trend_vwap_grind":
            wave = 0.75 * math.sin(t * math.pi * 4.5)
            pct = target_pct * (0.18 + 0.82 * (t ** 0.85)) + wave * (1 - t * 0.6)
            vol_r = 1.9 if i in (1, 8, 15, 22) else 1.05
        elif pattern == "afternoon_fade":
            if t < 0.72:
                pct = -0.8 + 0.6 * math.sin(t * 9)
            elif t < 0.88:
                pct = target_pct + 2.6
            else:
                pct = target_pct
            vol_r = 2.8 if i in (19, 20, 21) else 0.85
        else:  # bleed_below_vwap
            if t < 0.15:
                pct = 0.9 - 14.0 * t
            else:
                pct = target_pct * (0.45 + 0.55 * t) - 0.6 * math.sin(t * 10)
            vol_r = 3.1 if i in (3, 4, 5, 16) else 1.25

        if i == n - 1:
            price = round(final_close, 2)
        else:
            price = round(max(0.01, prev_close * (1.0 + pct / 100.0)), 2)

        cum_pv += price * vol_r
        cum_v += vol_r
        vwap = round(cum_pv / max(cum_v, 1e-6), 2)
        bars.append((label, price, vwap, round(vol_r, 2)))
    return bars


def seed_database_if_empty(db: DuckDBClient, force: bool = False) -> dict[str, Any]:
    """Seed DuckDB with the full 20-trading-day empirical dataset if empty or forced."""
    if getattr(db, "read_only", False):
        return {"seeded": False, "reason": "read_only_olap"}
    if get_settings().pgc_env == "development" and guest_workspace_enabled(db):
        ensure_demo_user(db)
    existing_days = int(db.fetch_scalar("SELECT COUNT(*) FROM market_pulse_daily") or 0)
    if existing_days >= 20 and not force:
        return {"seeded": False, "existing_days": existing_days}

    if force:
        for tbl in (
            "market_pulse_daily",
            "daily_quotes",
            "intraday_vwap_bars",
            "sector_anomalies",
            "theme_rotation_daily",
            "theme_intraday_bars",
            "stock_selection_pool",
            "echelon_ladder_daily",
        ):
            db.execute(f"DELETE FROM {tbl}")

    # 1. market_pulse_daily
    pulse_rows = []
    for td, m in zip(TRADING_DATES_20D, MARKET_PULSE_SEED, strict=False):
        mmdd = td[5:]
        pulse_rows.append((
            date.fromisoformat(td),
            mmdd,
            m["sh"],
            m["sh_p"],
            m["cy_p"],
            m["kc_p"],
            float(m["amt"]),
            int(m["zt"]),
            int(m["dt"]),
            float(m["seal"]),
            int(m["ceil"]),
            int(m["cb"]),
            float(m["pr"]),
            int(m["temp"]),
            m["reg"],
        ))
    db.executemany(
        """
        INSERT OR REPLACE INTO market_pulse_daily
        (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
         limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
         promotion_rate, sentiment_temp, regime_label)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        pulse_rows,
    )

    # 2. daily_quotes + intraday_vwap_bars + stock_selection_pool
    quote_rows = []
    vwap_rows = []
    pool_rows = []

    for sp in STOCK_PROFILES:
        closes: list[float] = []
        price = float(sp["base_price"])
        day_records: list[dict[str, Any]] = []

        for idx, td in enumerate(TRADING_DATES_20D):
            prev_c = price
            pct = float(sp["drift"][idx])
            close_p = round(prev_c * (1.0 + pct / 100.0), 2)
            open_p = round(prev_c * (1.0 + (pct * 0.25) / 100.0), 2)
            high_p = round(max(open_p, close_p) * (1.0 + (0.018 if pct >= 0 else 0.012)), 2)
            low_p = round(min(open_p, close_p) * (1.0 - (0.014 if pct >= 0 else 0.018)), 2)
            closes.append(close_p)

            ma5 = round(sum(closes[-5:]) / len(closes[-5:]), 2)
            ma10 = round(sum(closes[-10:]) / len(closes[-10:]), 2)
            ma20 = round(sum(closes[-20:]) / len(closes[-20:]), 2)
            window = closes[-20:]
            mean_w = sum(window) / len(window)
            std_w = math.sqrt(sum((x - mean_w) ** 2 for x in window) / max(len(window), 1))
            boll_up = round(mean_w + 2.0 * std_w, 2)
            boll_low = round(max(0.01, mean_w - 2.0 * std_w), 2)

            v_mult = float(sp["vol_mults"][idx])
            turnover_yi = round(max(2.5, (close_p * v_mult * (0.45 if close_p < 30 else 0.14))), 2)
            boards = int(sp["consec_boards"]) if idx == 19 else (max(0, int(sp["consec_boards"]) - (19 - idx)) if sp["consec_boards"] > 0 and pct > 9.5 else (1 if pct > 9.5 else 0))

            scale = (idx + 1) / 20.0
            dev10 = round(float(sp["dev_10d"]) * (0.45 + 0.55 * scale), 1)
            dev30 = round(float(sp["dev_30d"]) * (0.45 + 0.55 * scale), 1)

            quote_rows.append((
                date.fromisoformat(td),
                sp["symbol"],
                sp["name"],
                open_p,
                high_p,
                low_p,
                close_p,
                prev_c,
                pct,
                turnover_yi,
                float(sp["turnover_rate"]),
                v_mult,
                ma5,
                ma10,
                ma20,
                boll_up,
                boll_low,
                dev10,
                dev30,
                boards,
            ))
            day_records.append({
                "td": td,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "prev": prev_c,
                "pct": pct,
                "ma5": ma5,
                "ma10": ma10,
                "ma20": ma20,
                "v_mult": v_mult,
                "dev10": dev10,
                "dev30": dev30,
                "boards": boards,
            })

            # Generate intraday VWAP bars for the latest 5 trading days (and key milestones)
            if idx >= 15 or idx in (4, 10, 13):
                for m_lbl, m_px, m_vwap, m_vr in _generate_intraday_vwap(prev_c, close_p, sp["intraday_pattern"]):
                    vwap_rows.append((date.fromisoformat(td), sp["symbol"], m_lbl, m_px, m_vwap, m_vr))

            price = close_p

        # Build stock_selection_pool entries for every trading date so time-machine works across all 20 days
        attr = attribute_stock_drivers(
            symbol=sp["symbol"],
            name=sp["name"],
            inst_net_buy_yi=float(sp.get("inst_nb", 0.0)),
            has_hard_tech_orders=bool(sp.get("hard_orders", False)),
            earnings_beat=bool(sp.get("earnings_beat", False)),
            consec_boards=int(sp.get("consec_boards", 0)),
            is_ice_breaker_leader=bool(sp.get("ice_breaker", False)),
            has_rebound_memory=bool(sp.get("rebound_mem", False)),
            clarification_no_revenue=bool(sp.get("clarification_no_rev", False)),
            extra_meme_text=str(sp.get("extra_meme", "")),
        )

        is_meta_theme = sp["theme_id"] == "META_EBB"
        for _idx, rec in enumerate(day_records):
            pb = evaluate_pullback_4d(
                close=rec["close"],
                ma5=rec["ma5"],
                ma10=rec["ma10"],
                prev_close=rec["prev"],
                vol_ratio_vs_peak=float(sp["vol_peak_ratio"]),
                vol_mult_5d=rec["v_mult"],
                turnover_rate=float(sp["turnover_rate"]),
                pct_chg=rec["pct"],
                sector_zt_count=0 if is_meta_theme else 12,
                sector_dt_count=5 if is_meta_theme else 0,
                high_leader_nuked=is_meta_theme,
                dev_10d_pct=rec["dev10"],
                dev_30d_pct=rec["dev30"],
                under_monitor_warning=bool(sp.get("under_monitor", False)),
                is_strong_trend=(sp["pool_role"] == "PICK"),
            )
            trig_p = round((pb.strike_low + pb.strike_high) / 2.0, 2)
            stop_p = round(min(pb.strike_low * 0.945, rec["ma10"] * 0.96), 2)
            target_p = round(max(rec["close"] * 1.18, trig_p * 1.20), 2)
            drv_cls = "reject" if sp["pool_role"] == "REJECT" else attr.drv_class
            short_tag = (
                "淘汰后排"
                if sp["pool_role"] == "REJECT"
                else ("玄学/破位警示" if sp["pool_role"] == "WATCH_META" else attr.drv_tag)
            )
            pool_rows.append((
                date.fromisoformat(rec["td"]),
                sp["symbol"],
                sp["name"],
                sp["pool_role"],
                json.dumps(sp["lenses"], ensure_ascii=False),
                sp["niche"],
                short_tag,
                sp["theme_name"],
                drv_cls,
                pb.strike_low,
                pb.strike_high,
                trig_p,
                stop_p,
                target_p,
                round(rec["ma10"], 2),
                json.dumps([{"ok": c.ok, "txt": c.txt} for c in pb.checks], ensure_ascii=False),
                attr.fund_pct,
                attr.pos_pct,
                attr.meta_pct,
                attr.meta_note,
                sp["why_pick"],
                sp["play_note"],
                sp["intraday_note"],
                sp["src_url"],
            ))

    db.executemany(
        """
        INSERT OR REPLACE INTO daily_quotes
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg,
         turnover_yi, turnover_rate, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low,
         dev_10d_pct, dev_30d_pct, consec_boards)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        quote_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO intraday_vwap_bars
        (trade_date, symbol, minute_label, price, vwap_price, vol_ratio, import_batch)
        VALUES (?, ?, ?, ?, ?, ?, NULL)
        """,
        vwap_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO stock_selection_pool
        (trade_date, symbol, name, pool_role, lenses_json, niche_desc, drv_tag, short_tag,
         drv_class, strike_low, strike_high, trig_price, stop_price, target_price, ref_cost_price,
         pb_checks_json, fund_pct, pos_pct, meta_pct, meta_note, why_pick, play_note,
         intraday_note, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        pool_rows,
    )

    # 3. theme_rotation_daily (20 x 6 matrix)
    rot_rows = []
    for idx, td in enumerate(TRADING_DATES_20D):
        for tm in THEMES_META:
            heat = int(tm["heat_20d"][idx])
            gain = round(tm["gain_latest"] if idx == 19 else heat * 1.95 + (0.4 if heat > 0 else -0.3), 2)
            inflow = round(tm["inflow_latest"] if idx == 19 else heat * 38.5, 1)
            zt_str = tm["zt_count"] if idx == 19 else f"{max(0, heat * 4 + 2)}家涨停 / {max(0, -heat * 2)}跌停"
            rot_rows.append((
                date.fromisoformat(td),
                tm["theme_id"],
                tm["theme_name"],
                heat,
                gain,
                inflow,
                zt_str,
                tm["catalyst"],
                json.dumps(tm["igniters"], ensure_ascii=False),
                json.dumps(tm["assists"], ensure_ascii=False),
                json.dumps(tm["laggards"], ensure_ascii=False),
                tm["dip_rule"],
                tm["src_url"],
            ))
    db.executemany(
        """
        INSERT OR REPLACE INTO theme_rotation_daily
        (trade_date, theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi,
         zt_count, catalyst_note, igniters_json, assists_json, laggards_json,
         dip_linkage_rule, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rot_rows,
    )

    # 4. theme_intraday_bars (09:25..15:00 4-camp seesaw curves for latest 5 days + key dates)
    seesaw_camps = [
        ("CHIP", "芯片半导体", [0.4, 0.9, 1.5, 2.2, 2.8, 3.1, 3.4, 3.7, 4.1, 4.4, 4.7, 5.0, 5.2, 5.4, 5.5, 5.6, 5.8, 6.0, 6.2, 6.4, 6.5, 6.6, 6.7, 6.84]),
        ("HUAWEI", "华为智算", [0.3, 0.7, 1.4, 2.4, 3.1, 3.3, 3.6, 3.9, 4.2, 4.5, 4.6, 4.8, 4.9, 5.0, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.85, 5.92]),
        ("CPO", "光模块算力", [0.2, 0.6, 1.1, 1.7, 2.1, 2.4, 2.8, 3.2, 3.5, 3.9, 4.2, 4.4, 4.6, 4.8, 4.9, 5.1, 5.3, 5.5, 5.6, 5.8, 5.9, 6.0, 6.08, 6.15]),
        ("META_EBB", "玄学抱团退潮", [0.8, 0.5, -0.4, -1.8, -3.4, -3.9, -4.1, -4.3, -4.5, -4.4, -4.6, -4.8, -4.7, -4.8, -4.9, -4.7, -4.8, -5.0, -5.1, -5.0, -4.9, -4.95, -4.9, -4.92]),
    ]
    ti_rows = []
    for idx, td in enumerate(TRADING_DATES_20D):
        factor = 1.0 if idx == 19 else round(0.45 + 0.03 * idx, 2)
        for tid, tname, curve in seesaw_camps:
            for m_lbl, val in zip(INTRADAY_MINUTES, curve, strict=False):
                ti_rows.append((
                    date.fromisoformat(td),
                    m_lbl,
                    tid,
                    tname,
                    round(val * factor, 2),
                    round(val * factor * 18.5, 1),
                ))
    db.executemany(
        """
        INSERT OR REPLACE INTO theme_intraday_bars
        (trade_date, minute_label, theme_id, theme_name, gain_pct, net_inflow_yi)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        ti_rows,
    )

    # 5. sector_anomalies (flash wire events)
    flash_templates = [
        ("ev-01", "09:33", "ROBOT", "人形机器人", "IGNITE", 3.12, 5, "603960.SH", "克来机电09:33爆量回封6连板，人形机器人率先点燃早盘空间", "5分钟涨速+2.4%，打开全市场空间天花板，带动三花智控等容量核心跟进。"),
        ("ev-02", "09:42", "HUAWEI", "华为智算", "IGNITE", 3.65, 8, "600410.SH", "华胜天成万手点火秒封2板，华为昇腾智算板块5分钟飙升+2.3%", "早盘先手主线确立，液冷与智算总包分支出现梯队助攻。"),
        ("ev-03", "09:45", "META_EBB", "玄学抱团退潮", "BLEED", -3.45, 0, "603366.SH", "【跷跷板抽血警报】硬科技爆拉触发东方字辈直线急杀-3.4%，日出东方放量跳水", "科技主线涨幅突破+2.2%窗口内，前期玄学抱团15分钟急杀超-3.4%，严禁抄底！"),
        ("ev-04", "09:48", "CHIP", "芯片半导体", "IGNITE", 4.18, 12, "688256.SH", "寒武纪/中芯国际联袂拉升，科创50放量冲高点燃国产芯片主升浪", "机构+外资百亿大单回流先进制程与AI芯片，板块涨停迅速扩容至12家。"),
        ("ev-05", "10:05", "FINTECH", "金融科技", "IGNITE", 4.52, 7, "300033.SZ", "两市成交额快速破万亿，同花顺大单直线拉升+8%带动金融科技共振", "高成交量能直接催化流量旗手，非边缘金融补涨，属主动点火。"),
        ("ev-06", "10:28", "CPO", "光模块算力", "IGNITE", 4.35, 6, "300502.SZ", "新易盛机构+深股通净买入超6亿，800G/1.6T光模块沿均价黄线推升", "趋势容量真核全天零破VWAP黄线，验证硬逻辑主线承接。"),
        ("ev-07", "13:20", "META_EBB", "玄学抱团退潮", "BLEED", -4.85, 0, "002242.SZ", "【二次抽血】午后算力再拉升，九阳股份/幸福蓝海破位跌超-5%", "无主线保护的孤立热梗股与破位独苗持续失血，四维回踩核验红灯拦截。"),
        ("ev-08", "14:18", "HUAWEI", "华为智算", "LAGGARD", 5.80, 14, "600839.SH", "【高潮后排警示】上涨家数超4,500家，四川长虹14:18脉冲跟风拉升", "典型午后情绪高潮被动补涨，套牢盘厚重，次日高分化低开风险极高，禁追！"),
        ("ev-09", "14:26", "ROBOT", "人形机器人", "LAGGARD", 4.86, 12, "300703.SZ", "【伪概念补涨陷阱】创源股份等后排边缘股午后异动，切勿替代前排追高", "已被四级漏斗Stage 3淘汰，历史上情绪高潮追午后补涨D+5均值亏损显著。"),
    ]
    anom_rows = []
    for idx, td in enumerate(TRADING_DATES_20D):
        if idx < 15 and idx not in (4, 10, 13):
            # Insert top 4 events for older dates so every date has rich telemetry
            use_list = flash_templates[:4]
        else:
            use_list = flash_templates
        for ev_id, ev_t, tid, sname, kind, gain, ztc, sym, head, detail in use_list:
            anom_rows.append((
                date.fromisoformat(td),
                ev_id,
                ev_t,
                tid,
                sname,
                kind,
                gain,
                ztc,
                sym,
                head,
                detail,
                f"https://meoz.cn/docs/anomaly/{ev_id}",
            ))
    db.executemany(
        """
        INSERT OR REPLACE INTO sector_anomalies
        (trade_date, event_id, event_time, theme_id, sector_name, anomaly_kind,
         sector_gain_pct, zt_count, igniter_symbol, headline, detail_note, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        anom_rows,
    )

    # 6. echelon_ladder_daily (latest 5 trading days for full 5-day promotion evolution!)
    echelon_spec = [
        # (symbol, name, theme_id, theme_name, boards_by_last5, tier_role, drv_class, drv_label, seal_time, seal_yi, pct_latest, turn_yi, status_by_last5, note)
        ("603960.SH", "克来机电", "ROBOT", "人形机器人", [2, 3, 4, 5, 6], "HIGH_LEADER", "pos", "身位筹码博弈", "09:33", 4.8, 10.00, 14.2, ["PROMOTED", "PROMOTED", "PROMOTED", "PROMOTED", "PROMOTED"], "全场唯一6板空间高度标杆"),
        ("002222.SZ", "福晶科技", "CPO", "光模块算力", [1, 2, 3, 4, 4], "MID_CORE", "hard", "硬逻辑主线", "09:40", 3.1, 10.01, 22.6, ["NEW_1B", "PROMOTED", "PROMOTED", "PROMOTED", "PROMOTED"], "光学晶体上游核心4连板"),
        ("600410.SH", "华胜天成", "HUAWEI", "华为智算", [1, 0, 1, 2, 2], "MID_CORE", "hard", "硬逻辑主线", "09:42", 5.6, 9.98, 28.4, ["NEW_1B", "BROKEN", "NEW_1B", "PROMOTED", "PROMOTED"], "首阴缩量反包2板·华为智算真核"),
        ("002371.SZ", "北方华创", "CHIP", "芯片半导体", [0, 0, 0, 1, 2], "MID_CORE", "hard", "硬逻辑主线", "10:02", 6.2, 10.00, 56.8, ["TREND", "TREND", "TREND", "NEW_1B", "PROMOTED"], "半导体设备业绩中军2连板"),
        ("688256.SH", "寒武纪", "CHIP", "芯片半导体", [0, 0, 0, 0, 0], "TREND_CAP", "hard", "硬逻辑主线", "09:48", 0.0, 11.45, 89.5, ["TREND", "TREND", "TREND", "TREND", "TREND"], "国产AI芯片容量趋势中军"),
        ("300502.SZ", "新易盛", "CPO", "光模块算力", [0, 0, 0, 0, 0], "TREND_CAP", "hard", "硬逻辑主线", "10:28", 0.0, 8.92, 94.2, ["TREND", "TREND", "TREND", "TREND", "TREND"], "北向+机构6.28亿锁仓中军"),
        ("300033.SZ", "同花顺", "FINTECH", "金融科技", [0, 0, 0, 0, 0], "TREND_CAP", "hard", "硬逻辑主线", "10:05", 0.0, 12.85, 118.4, ["TREND", "TREND", "TREND", "TREND", "TREND"], "2万亿量能金融科技旗手"),
        ("002050.SZ", "三花智控", "ROBOT", "人形机器人", [0, 0, 0, 0, 0], "TREND_CAP", "hard", "硬逻辑主线", "10:12", 0.0, 6.84, 52.1, ["TREND", "TREND", "TREND", "TREND", "TREND"], "机器人执行器总成回踩真核"),
        ("600536.SH", "中国软件", "HUAWEI", "华为智算", [0, 0, 0, 0, 1], "FIRST_BOARD", "hard", "硬逻辑主线", "10:15", 2.9, 10.00, 34.5, ["TREND", "TREND", "TREND", "TREND", "NEW_1B"], "鸿蒙信创早盘先手首板"),
        ("603366.SH", "日出东方", "META_EBB", "玄学抱团退潮", [4, 5, 0, 0, 0], "BROKEN", "meta", "玄学热梗警示", "—", 0.0, -7.85, 31.2, ["PROMOTED", "BROKEN", "ELIMINATED", "ELIMINATED", "ELIMINATED"], "东方字辈天量见顶连杀淘汰"),
        ("002242.SZ", "九阳股份", "META_EBB", "玄学抱团退潮", [2, 0, 0, 0, 0], "BROKEN", "meta", "玄学热梗警示", "—", 0.0, -5.62, 12.4, ["BROKEN", "ELIMINATED", "ELIMINATED", "ELIMINATED", "ELIMINATED"], "哈基米热梗澄清退潮淘汰"),
        ("600839.SH", "四川长虹", "HUAWEI", "华为智算", [1, 0, 0, 0, 0], "BROKEN", "reject", "淘汰后排", "—", 0.0, 2.15, 42.6, ["BROKEN", "ELIMINATED", "ELIMINATED", "ELIMINATED", "ELIMINATED"], "午后被动跟风后排淘汰"),
    ]
    ech_rows = []
    last5 = TRADING_DATES_20D[-5:]
    for sym, name, tid, tname, b_arr, role, dcls, dlbl, stime, syi, pct_l, tyi, st_arr, note in echelon_spec:
        for i, td in enumerate(last5):
            b_cnt = b_arr[i]
            status = st_arr[i]
            pct_day = pct_l if i == 4 else (10.0 if b_cnt > 0 else (-5.2 if status in ("BROKEN", "ELIMINATED") else 3.4))
            ech_rows.append((
                date.fromisoformat(td),
                sym,
                name,
                tid,
                tname,
                b_cnt,
                role if i == 4 else ("BROKEN" if status in ("BROKEN", "ELIMINATED") else role),
                dcls,
                dlbl,
                stime if b_cnt > 0 else "—",
                syi if b_cnt > 0 else 0.0,
                pct_day,
                tyi,
                status,
                note,
            ))
    # Also ensure earlier dates have baseline echelon entries so clicking any dayIdx shows valid data
    for td in TRADING_DATES_20D[:-5]:
        for sym, name, tid, tname, b_arr, role, dcls, dlbl, stime, syi, pct_l, tyi, st_arr, note in echelon_spec[:9]:
            ech_rows.append((
                date.fromisoformat(td),
                sym,
                name,
                tid,
                tname,
                b_arr[0],
                role,
                dcls,
                dlbl,
                stime if b_arr[0] > 0 else "—",
                syi if b_arr[0] > 0 else 0.0,
                pct_l * 0.65,
                tyi * 0.85,
                st_arr[0],
                note,
            ))

    db.executemany(
        """
        INSERT OR REPLACE INTO echelon_ladder_daily
        (trade_date, symbol, name, theme_id, theme_name, board_count, tier_role,
         drv_class, drv_label, seal_time, seal_amount_yi, pct_chg, turnover_yi,
         promotion_status, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ech_rows,
    )

    return {"seeded": True, "days": len(TRADING_DATES_20D), "stocks": len(STOCK_PROFILES)}
