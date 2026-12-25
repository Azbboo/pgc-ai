"""A screen always ends in a typed, user-readable result, including empty searches."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.domains.trading_agent.collector_service import collect_multilayer_intel
from app.domains.trading_agent.funnel_engine import run_hybrid_funnel
from app.storage.duckdb_client import DuckDBClient

_PICKING_INTENT_KEYWORDS = (
    "选股",
    "找票",
    "好票",
    "推荐",
    "哪些股",
    "哪些票",
    "什么票",
    "什么股",
    "核心股",
    "前排股",
    "标的",
    "深挖",
    "受益",
    "筛出",
    "筛选",
    "主线",
    "催化",
    "算力",
    "液冷",
    "光模块",
    "固态",
    "机器人",
    "芯片",
    "半导体",
    "华为",
    "低空",
    "消费电子",
    "医药",
    "大消费",
    "消费",
    "百货",
    "零售",
    "商超",
    "食品",
    "白酒",
    "餐饮",
    "旅游",
    "免税",
    "水产",
    "渔业",
    "红利",
    "高股息",
)


def _has_stock_picking_intent(message: str) -> bool:
    txt = (message or "").strip()
    return any(k in txt for k in _PICKING_INTENT_KEYWORDS)


async def screen_for_chat(
    db: DuckDBClient,
    *,
    run_id: str,
    user_id: str,
    td_iso: str,
    message: str,
    style_mode: str,
    capital_tier: str,
    settings: Settings | None,
) -> tuple[dict[str, Any], int, int]:
    try:
        raw_items, _ = await collect_multilayer_intel(
            db,
            settings=settings,
            trade_date=td_iso,
            query=message,
            owner_user_id=user_id,
            include_public_feeds=True,
            include_web_search=False,
            include_personal_clips=False,
            offline_only=True,
        )
        funnel = await run_hybrid_funnel(
            db,
            run_id=run_id,
            trade_date=td_iso,
            live_only=True,
            raw_items=raw_items,
            style_mode=style_mode,
            query=message,
            capital_tier=capital_tier,
            max_picks=4,
            model_tier="fast",
            owner_user_id=user_id,
            settings=settings,
        )
        matched_catalysts = list(funnel.get("catalysts") or [])
        matched_picks = list(funnel.get("picks") or [])
        prompt = int(funnel.get("prompt_tokens") or 0)
        completion = int(funnel.get("completion_tokens") or 0)
        state = "matched" if matched_picks else "empty"
        picking_note = (
            f"已核验 {len(matched_picks)} 只候选股"
            if matched_picks
            else "暂时没有同时通过消息与量价核验的个股。可更换主题，或等行情补齐后再筛选。"
        )
        return (
            {"state": state, "note": picking_note, "catalysts": matched_catalysts, "picks": matched_picks},
            prompt,
            completion,
        )
    except Exception:
        # Do not forward provider errors or half-built candidates into the conversation.
        return (
            {
                "state": "unavailable",
                "note": "本次选股未能完成核验，请稍后重试。",
                "catalysts": [],
                "picks": [],
            },
            0,
            0,
        )
