"""PGC-AI v5.0 Intelligence Service:
- Dual-track sync (MeoZ official intel + lightweight public Taoguba/Fupanla adapters)
- Controlled background scheduler (5-min intraday refresh + 17:35 post-market LHB archive)
- Explicit offline development fixtures
- Hot-rank board, per-stock LHB/crowding/catalyst/anomaly dossier, daily LHB list & theme catalysts
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, date, datetime

from app.config import Settings, get_settings
from app.connectors.intel_sources import (
    FupanlaPublicAdapter,
    TaogubaPublicAdapter,
)
from app.domains.market import completed, sessions
from app.services.market_data_service import get_latest_real_trade_date
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.intel_service")

_sync_lock = threading.Lock()
_last_intraday_sync_ts: float = 0.0
_last_postmarket_date: str = ""
_taoguba_adapter = TaogubaPublicAdapter(cooldown_seconds=180.0)
_fupanla_adapter = FupanlaPublicAdapter(cooldown_seconds=180.0)


def _latest_db_trade_date(db: DuckDBClient, settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        return get_latest_real_trade_date(cfg)
    at = sessions.now_cn()
    day = (
        completed.latest(db, at)
        or completed.latest_from(db, "intel_hot_ranks", until_day=at.date())
        or completed.latest_from(db, "market_pulse_daily", at)
        or completed.latest_from(db, "daily_quotes", at)
    )
    return day.isoformat() if day else get_latest_real_trade_date(cfg)


def ensure_intel_baseline_if_empty(db: DuckDBClient, settings: Settings | None = None) -> None:
    """Guard every caller, including read paths that used to create demo data on demand."""
    cfg = settings or get_settings()
    if getattr(db, "read_only", False):
        return
    if not cfg.allow_market_demo_seed():
        return
    hot_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM intel_hot_ranks") or 0)
    lhb_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_summary") or 0)
    news_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM intel_catalyst_news") or 0)
    anom_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM intel_anomaly_watch") or 0)
    if hot_cnt > 0 and lhb_cnt > 0 and news_cnt > 0 and anom_cnt > 0:
        return

    td_iso = _latest_db_trade_date(db, settings=cfg)
    try:
        td_obj = date.fromisoformat(td_iso)
    except ValueError:
        return
    now = datetime.now(UTC).replace(tzinfo=None)

    if hot_cnt == 0:
        baseline_hot = [
            (
                td_obj,
                "meoz_hot",
                "600410.SH",
                "600410",
                "华胜天成",
                2,
                16,
                97.5,
                "华为智算+算力核心",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "taoguba",
                "600410.SH",
                "600410",
                "华胜天成",
                1,
                12,
                98.2,
                "早盘先手人气总龙",
                "淘股吧人气",
                now,
            ),
            (
                td_obj,
                "meoz_hot",
                "603366.SH",
                "603366",
                "日出东方",
                3,
                -1,
                95.1,
                "玄学高标·一致分歧",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "taoguba",
                "603366.SH",
                "603366",
                "日出东方",
                2,
                0,
                96.4,
                "高位人气抱团预警",
                "淘股吧人气",
                now,
            ),
            (
                td_obj,
                "meoz_hot",
                "300502.SZ",
                "300502",
                "新易盛",
                6,
                19,
                91.8,
                "光模块趋势中军",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "meoz_hot",
                "688256.SH",
                "688256",
                "寒武纪",
                8,
                14,
                89.6,
                "国产算力芯片中军",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "taoguba",
                "603960.SH",
                "603960",
                "克来机电",
                9,
                21,
                88.0,
                "人形机器人首板共振",
                "淘股吧人气",
                now,
            ),
            (
                td_obj,
                "meoz_hot",
                "300033.SZ",
                "300033",
                "同花顺",
                11,
                9,
                85.4,
                "金融科技成交放大",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "fupanla",
                "688981.SH",
                "688981",
                "中芯国际",
                12,
                11,
                84.0,
                "国产半导体产能催化",
                "复盘啦热股",
                now,
            ),
            (
                td_obj,
                "taoguba",
                "002242.SZ",
                "002242",
                "九阳股份",
                14,
                -6,
                80.5,
                "纯谐音炒作·谨防核按钮",
                "淘股吧人气",
                now,
            ),
            (
                td_obj,
                "meoz_hot",
                "002050.SZ",
                "002050",
                "三花智控",
                18,
                13,
                77.2,
                "机器人执行器低位放量",
                "全网人气榜",
                now,
            ),
            (
                td_obj,
                "fupanla",
                "300308.SZ",
                "300308",
                "中际旭创",
                22,
                10,
                74.8,
                "CPO业绩催化回流",
                "复盘啦热股",
                now,
            ),
        ]
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_hot_ranks
            (trade_date, source, symbol, code, name, rank_num, rank_change, heat_score, heat_tag, source_label, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            baseline_hot,
        )

    if lhb_cnt == 0:
        baseline_lhb = [
            (
                td_obj,
                "600410.SH",
                "华胜天成",
                "日涨幅偏离值达7%（华为智算核心主升）",
                14.52,
                10.0,
                2.86,
                1.14,
                1.72,
                "游资机构共振",
                "陈小群、呼家楼联合机构席位合力扫货，龙虎净买 +1.72 亿，筹码结构优质，留意次日分歧承接。",
                now,
            ),
            (
                td_obj,
                "603366.SH",
                "日出东方",
                "连续三日涨幅偏离值累计达20%（玄学高位博弈）",
                11.86,
                9.98,
                1.05,
                1.98,
                -0.93,
                "拉萨接盘警示",
                "买榜出现 3 家拉萨散户席位，前期获利游资集中兑现，龙虎净额 -0.93 亿，严防次日低开核按钮。",
                now,
            ),
            (
                td_obj,
                "300502.SZ",
                "新易盛",
                "日成交额与趋势突破上榜（光模块中军）",
                142.60,
                8.65,
                5.42,
                2.81,
                2.61,
                "机构主力主导",
                "3 家机构专用席位大额净买，龙虎净额 +2.61 亿，偏向趋势中军逻辑，适合沿 5 日线回踩低吸。",
                now,
            ),
            (
                td_obj,
                "603960.SH",
                "克来机电",
                "日换手与首板启动上榜（人形机器人）",
                26.40,
                10.0,
                1.62,
                0.74,
                0.88,
                "知名游资合力",
                "桑田路、作手新一协同打板，龙虎净额 +0.88 亿，关注次日早盘弱转强承接。",
                now,
            ),
            (
                td_obj,
                "002242.SZ",
                "九阳股份",
                "日跌幅偏离与异常波动（纯情绪退潮）",
                12.18,
                -6.45,
                0.48,
                1.32,
                -0.84,
                "拉萨接盘警示",
                "买榜以拉萨散户接盘为主，卖榜主力集中出逃，切勿盲目抄底接飞刀。",
                now,
            ),
        ]
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_lhb_summary
            (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            baseline_lhb,
        )

        baseline_seats = [
            # 600410.SH
            (
                td_obj,
                "600410.SH",
                "BUY",
                1,
                "中国银河证券大连黄河路营业部",
                "陈小群",
                "HOT_MONEY",
                0.96,
                0.02,
                0.94,
            ),
            (
                td_obj,
                "600410.SH",
                "BUY",
                2,
                "中信建投北京呼家楼营业部",
                "呼家楼",
                "HOT_MONEY",
                0.78,
                0.00,
                0.78,
            ),
            (td_obj, "600410.SH", "BUY", 3, "机构专用", "机构专用", "INSTITUTION", 0.65, 0.08, 0.57),
            (td_obj, "600410.SH", "BUY", 4, "深股通/沪股通专用", "北向通道", "NORTHBOUND", 0.47, 0.12, 0.35),
            (
                td_obj,
                "600410.SH",
                "SELL",
                1,
                "国泰君安上海江苏路营业部",
                "章盟主",
                "HOT_MONEY",
                0.05,
                0.46,
                -0.41,
            ),
            (
                td_obj,
                "600410.SH",
                "SELL",
                2,
                "华鑫证券上海分公司",
                "量化/一日游席位",
                "RETAIL_QUANT",
                0.03,
                0.39,
                -0.36,
            ),
            # 603366.SH
            (
                td_obj,
                "603366.SH",
                "BUY",
                1,
                "东方财富证券拉萨团结路第一营业部",
                "拉萨散户席位",
                "RETAIL_QUANT",
                0.36,
                0.11,
                0.25,
            ),
            (
                td_obj,
                "603366.SH",
                "BUY",
                2,
                "东方财富证券拉萨东环路第二营业部",
                "拉萨散户席位",
                "RETAIL_QUANT",
                0.29,
                0.09,
                0.20,
            ),
            (
                td_obj,
                "603366.SH",
                "BUY",
                3,
                "东方财富证券拉萨金融城南环路营业部",
                "拉萨散户席位",
                "RETAIL_QUANT",
                0.24,
                0.08,
                0.16,
            ),
            (
                td_obj,
                "603366.SH",
                "SELL",
                1,
                "国盛证券宁波桑田路营业部",
                "桑田路",
                "HOT_MONEY",
                0.00,
                0.89,
                -0.89,
            ),
            (
                td_obj,
                "603366.SH",
                "SELL",
                2,
                "招商证券深圳益田路营业部",
                "欢乐海岸系",
                "HOT_MONEY",
                0.00,
                0.67,
                -0.67,
            ),
            # 300502.SZ
            (td_obj, "300502.SZ", "BUY", 1, "机构专用", "机构专用", "INSTITUTION", 2.15, 0.12, 2.03),
            (td_obj, "300502.SZ", "BUY", 2, "机构专用", "机构专用", "INSTITUTION", 1.74, 0.06, 1.68),
            (td_obj, "300502.SZ", "BUY", 3, "深股通专用", "北向通道", "NORTHBOUND", 1.53, 0.45, 1.08),
            (td_obj, "300502.SZ", "SELL", 1, "机构专用", "机构专用", "INSTITUTION", 0.20, 1.18, -0.98),
            # 603960.SH
            (
                td_obj,
                "603960.SH",
                "BUY",
                1,
                "国盛证券宁波桑田路营业部",
                "桑田路",
                "HOT_MONEY",
                0.68,
                0.00,
                0.68,
            ),
            (
                td_obj,
                "603960.SH",
                "BUY",
                2,
                "国泰君安南京太平南路营业部",
                "作手新一",
                "HOT_MONEY",
                0.54,
                0.02,
                0.52,
            ),
            (
                td_obj,
                "603960.SH",
                "SELL",
                1,
                "中金上海分公司",
                "量化/一日游席位",
                "RETAIL_QUANT",
                0.04,
                0.42,
                -0.38,
            ),
            # 002242.SZ
            (
                td_obj,
                "002242.SZ",
                "BUY",
                1,
                "东方财富证券拉萨团结路第二营业部",
                "拉萨散户席位",
                "RETAIL_QUANT",
                0.24,
                0.06,
                0.18,
            ),
            (
                td_obj,
                "002242.SZ",
                "BUY",
                2,
                "东方财富证券拉萨东环路第一营业部",
                "拉萨散户席位",
                "RETAIL_QUANT",
                0.19,
                0.05,
                0.14,
            ),
            (
                td_obj,
                "002242.SZ",
                "SELL",
                1,
                "财通证券杭州上塘路营业部",
                "上塘路",
                "HOT_MONEY",
                0.00,
                0.74,
                -0.74,
            ),
        ]
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_lhb_seats
            (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            baseline_seats,
        )

    if news_cnt == 0:
        baseline_news = [
            (
                "nw-base-1",
                td_obj,
                "09:38",
                "涨停逻辑",
                "华胜天成：华为昇腾智算中心大单落地，早盘放量秒板领涨国产算力",
                "国产智算基础设施招标提速，公司深度承建多地昇腾算力集群项目，早盘资金先手点火封死涨停。",
                json.dumps(["600410.SH"], ensure_ascii=False),
                json.dumps(["华为智算", "芯片半导体", "算力"], ensure_ascii=False),
                "主线催化",
                now,
            ),
            (
                "nw-base-2",
                td_obj,
                "10:12",
                "盘中电报",
                "北美头部云厂商上调 800G/1.6T 光模块资本开支指引，龙头中军放量走强",
                "供应链调研显示高频高速光模块订单排产已至明年二季度，新易盛、中际旭创获机构席位持续加仓。",
                json.dumps(["300502.SZ", "300308.SZ"], ensure_ascii=False),
                json.dumps(["光模块算力", "CPO", "算力"], ensure_ascii=False),
                "利好催化",
                now,
            ),
            (
                "nw-base-3",
                td_obj,
                "10:45",
                "盘中电报",
                "国产先进制程产线良率持续爬坡，芯片半导体板块主力净流入居首",
                "国产算力芯片与晶圆代工形成联动共振，寒武纪、中芯国际盘中承接稳健。",
                json.dumps(["688256.SH", "688981.SH"], ensure_ascii=False),
                json.dumps(["芯片半导体", "国产替代"], ensure_ascii=False),
                "主线催化",
                now,
            ),
            (
                "nw-base-4",
                td_obj,
                "13:18",
                "涨停逻辑",
                "克来机电：人形机器人核心执行器与智能产线订单催化，游资合力首板",
                "人形机器人量产节点临近，产业链前排低位标的获一线游资共振点火。",
                json.dumps(["603960.SH", "002050.SZ"], ensure_ascii=False),
                json.dumps(["人形机器人", "机器人"], ensure_ascii=False),
                "主线催化",
                now,
            ),
            (
                "nw-base-5",
                td_obj,
                "14:25",
                "风险提示",
                "高位纯玄学抱团股尾盘出现筹码松动，多只高标逼近 10 日严重异动红线",
                "资金向硬科技容量主线回流，前期字辈/谐音高标（日出东方、九阳股份等）面临筹码兑现与监管监控风险。",
                json.dumps(["603366.SH", "002242.SZ"], ensure_ascii=False),
                json.dumps(["玄学高标", "小家电"], ensure_ascii=False),
                "风险提示",
                now,
            ),
        ]
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_catalyst_news
            (news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            baseline_news,
        )

    if anom_cnt == 0:
        baseline_anom = [
            (
                td_obj,
                "603366.SH",
                "日出东方",
                "10日严重异动预警",
                91.4,
                168.0,
                8.6,
                "DANGER",
                "距离 10 日 100% 严重异动红线仅剩 8.6% 涨幅空间，次日若再板将触发监管重点监控。",
                now,
            ),
            (
                td_obj,
                "600410.SH",
                "华胜天成",
                "异动监控观察",
                48.2,
                82.5,
                51.8,
                "SAFE",
                "10日偏离 48.2%，距离严重异动红线尚有 51.8% 安全空间，暂无停牌监控掣肘。",
                now,
            ),
            (
                td_obj,
                "603960.SH",
                "克来机电",
                "异动监控观察",
                31.5,
                56.0,
                68.5,
                "SAFE",
                "处于低位首板启动期，距 10 日异动红线空间充裕。",
                now,
            ),
            (
                td_obj,
                "002242.SZ",
                "九阳股份",
                "短期波动监控",
                73.6,
                112.0,
                26.4,
                "WATCH",
                "短期情绪波动剧烈且已现放量滞涨，警惕退潮杀跌。",
                now,
            ),
        ]
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_anomaly_watch
            (trade_date, symbol, name, anomaly_type, dev_10d_pct, dev_30d_pct, room_to_trigger_pct, risk_level, forecast_note, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            baseline_anom,
        )
