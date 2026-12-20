"""OpenAI-compatible Tool Schemas & Pure-Chinese Display Labels for Trading Agent (ADR-005 / R3)."""

from __future__ import annotations

from typing import Any

ARB_RULE_CN_LABELS: dict[str, str] = {
    "ARB_01_BEAR_OR_EBB_LOCKDOWN": "退潮破位防守纪律",
    "ARB_02_CLIMAX_SELL_CONSENSUS": "高潮一致兑现纪律",
    "ARB_03_FREEZE_OBSERVE_AND_PREPARE": "冰点轻仓观察纪律",
    "ARB_04_MAIN_UP_SMALL_MID_CAPITAL": "主升核心进攻纪律",
    "ARB_05_MAIN_UP_LARGE_CAPITAL": "主升中军趋势纪律",
}

TOOL_DISPLAY_LABELS: dict[str, str] = {
    "search_live_catalysts": "实时检索公告与财经快讯",
    "get_market_regime_and_gate": "核验大盘情绪周期与仓位水位",
    "get_stock_chan_structure": "核对缠论结构与确认日期",
    "get_stock_full_dossier": "核对量价、缠论与平台结构、筹码和席位",
    "get_auction_snapshot": "调取09:25集合竞价强度、封单变化与题材热度",
    "get_sector_echelon_and_anomalies": "扫描板块涨停梯队与盘面异动",
    "get_sector_resonance_radar": "扫描双引擎四维板块共振（大类主线/细分行业潜伏起势与拥挤过热）",
    "get_strategy_arena_signals": "调取策略赛马实时共振信号与历史战绩",
    "get_user_portfolio_and_plan": "核对个人自选与明日作战池持仓",
    "search_user_clips_and_memories": "检索历史同周期复盘得失教训",
    "propose_battle_plan_action": "生成明日低吸与止损作战提案",
    "propose_monitor_rule_action": "生成盘中关键价位盯盘提醒提案",
    "propose_risk_book_slot": "生成风控账本分仓槽位计划提案",
    "propose_strategy_evolution_shadow": "生成策略参数影子进化提案（需人工审批）",
}

RULE_TYPE_CN_LABELS: dict[str, str] = {
    "PRICE_BELOW": "到价低吸",
    "PRICE_ABOVE": "突破追击",
    "STOP_LOSS": "破位止损",
    "PCT_SURGE": "盘中急拉",
    "VOL_SPIKE": "放量异动",
}


def humanize_arb_rule_id(rule_id: str) -> str:
    return ARB_RULE_CN_LABELS.get(str(rule_id or "").strip(), "盘面仓位风控纪律")


def get_openai_tool_schemas(market: str = "CN_A") -> list[dict[str, Any]]:
    """OpenAI-compatible tool specifications exposed to Layer-2 ReAct Trading Advisor."""
    if market != "CN_A":
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": "search_live_catalysts",
                "description": "实时检索公告与财经快讯。只填公开主题词或股票代码。",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}, "symbol": {"type": "string"}},
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_regime_and_gate",
                "description": "获取当前A股情绪周期阶段、指数体制、仲裁规则(ARB_01~05)与硬仓位上限",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stock_chan_structure",
                "description": "查询指定股票日线、周线或月线的中枢上下沿、笔、已确认买卖点和背驰。默认按日线前复权查询。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "period": {"type": "string", "enum": ["day", "week", "month"]},
                        "adjust": {"type": "string", "enum": ["qfq", "none"]},
                    },
                    "required": ["symbol"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stock_full_dossier",
                "description": "获取指定A股标的的真实日线与缠论中枢、二三买、平台回踩、股性、五大阵营连续净买、竞价尾段和筹码密集峰、5/10日涨幅、龙虎榜买卖席位、题材资金流、竞价快照、人气拥挤度与异动安全上限价",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "6位股票代码或标准代码如600519.SH"}
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_auction_snapshot",
                "description": "获取09:25早盘集合竞价全市场精选、主线题材竞价强度或指定个股竞价涨幅/尾段抢筹砸盘/封单/综合评分",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {
                            "type": "string",
                            "description": "可选股票代码，留空则返回全市场早盘强题材与高分候选",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sector_echelon_and_anomalies",
                "description": "获取当日板块涨停梯队活口数量与最新催化情报摘要",
                "parameters": {
                    "type": "object",
                    "properties": {"industry": {"type": "string", "description": "可选板块或行业关键字"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sector_resonance_radar",
                "description": "获取双引擎四维板块共振排行（广度红盘率/相对大盘超额/5日量比/基金流/72h催化），返回当日潜伏起势与主线发酵 Top 5 板块、拥挤过热警示与领涨核心股",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "level": {
                            "type": "string",
                            "enum": ["SUPER", "INDUSTRY", "CONCEPT"],
                            "description": "板块层级：SUPER(12大超级主线，默认) | INDUSTRY(细分行业) | CONCEPT(题材概念)",
                        },
                        "limit": {"type": "integer", "description": "返回前 N 个板块（默认 8，最大 15）"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_strategy_arena_signals",
                "description": "获取策略赛马各战法实时命中信号、跨策略共振名单、情绪周期适配度与多日分批止盈历史战绩",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "strategy_id": {
                            "type": "string",
                            "description": "可选策略ID（如 resonance / r08_weak_to_strong / first_board / first_board_pullback），默认返回共振视图",
                        },
                        "limit": {"type": "integer", "description": "返回前 N 只候选标的（默认 8，最大 15）"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_user_portfolio_and_plan",
                "description": "读取当前登录用户的自选、明日作战计划与仓位槽位（仅限本人数据）",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_user_clips_and_memories",
                "description": "检索相关历史复盘错题教训卡（公共+本人）与本人复盘剪报",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "emotion_stage": {"type": "string", "description": "情绪阶段如主升/退潮/混沌"}
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_battle_plan_action",
                "description": "生成一条待用户审批的明日作战计划提案（不直接修改业务表，自动受风控仓位上限约束）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "strike_low": {"type": "number"},
                        "strike_high": {"type": "number"},
                        "stop_price": {"type": "number"},
                        "planned_pct": {"type": "integer"},
                        "rationale": {"type": "string"},
                    },
                    "required": ["symbol", "rationale"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_monitor_rule_action",
                "description": "生成一条待用户审批的盘中盯盘预警规则提案（回踩低吸/止损/放量突破）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "rule_type": {
                            "type": "string",
                            "enum": ["PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"],
                        },
                        "threshold": {"type": "number"},
                        "note": {"type": "string"},
                    },
                    "required": ["symbol", "rule_type", "threshold"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_risk_book_slot",
                "description": "生成一条待用户审批的风控分仓槽位计划提案（经人工确认后仅写入空闲未锁定槽位，受硬风控仓位上限约束）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "theme": {"type": "string"},
                        "strike_low": {"type": "number"},
                        "stop_price": {"type": "number"},
                        "target_price": {"type": "number"},
                        "planned_pct": {"type": "integer"},
                        "rationale": {"type": "string"},
                    },
                    "required": ["symbol", "rationale"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_strategy_evolution_shadow",
                "description": "基于历史归因与错题账本，生成一条仅限管理员审批后进入影子池跟测的策略参数优化提案（绝不直接修改线上生效策略）",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "strategy_id": {
                            "type": "string",
                            "description": "标准策略ID，如 r08_weak_to_strong / first_board_pullback",
                        },
                        "title": {"type": "string", "description": "简明纯中文优化标题"},
                        "rationale": {"type": "string", "description": "基于实盘/回测归因的参数调整依据"},
                        "proposed_params": {"type": "object", "description": "建议调整的参数键值对"},
                        "diff_items": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "field": {"type": "string"},
                                    "old": {"type": "string"},
                                    "new": {"type": "string"},
                                },
                            },
                        },
                    },
                    "required": ["strategy_id", "title", "rationale", "proposed_params"],
                },
            },
        },
    ]
