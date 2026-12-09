"""Default curated A-share KOL / notable trader whitelist seeds (editable by Admin)."""

from __future__ import annotations

import hashlib
from typing import Any

from app.domains.kol.repository import count_authors, upsert_author

SYSTEM_AGGREGATOR_AUTHORS: frozenset[str] = frozenset(
    {
        "淘股吧人气热榜",
        "股吧高赞帖",
        "淘股吧精华作者",
        "社区精华",
        "公社研选",
    }
)

DEFAULT_SEED_KOL_AUTHORS: tuple[dict[str, Any], ...] = (
    {
        "author_id": "kol-seed-yangjia",
        "display_name": "炒股养家",
        "tier": "S",
        "school_tag": "情绪周期派",
        "platform_handles": {"淘股吧": "炒股养家"},
        "bio": "经典情绪周期宗师，重买在分歧、卖在一致，主升聚焦与退潮空仓纪律极严。",
    },
    {
        "author_id": "kol-seed-chenxiaoqun",
        "display_name": "陈小群",
        "tier": "S",
        "school_tag": "龙头接力与复利派",
        "platform_handles": {"淘股吧": "陈小群", "雪球": "陈小群"},
        "bio": "新生代主线核心选手，聚焦板块最高辨识度载体与容量龙头顺势主升。",
    },
    {
        "author_id": "kol-seed-xinyi",
        "display_name": "作手新一",
        "tier": "S",
        "school_tag": "龙头接力与复利派",
        "platform_handles": {"淘股吧": "作手新一"},
        "bio": "主线核心打板与次日强弱分辨代表，重板块梯队带动效应与果断止损。",
    },
    {
        "author_id": "kol-seed-beichao",
        "display_name": "北京炒家",
        "tier": "S",
        "school_tag": "龙头接力与复利派",
        "platform_handles": {"淘股吧": "北京炒家"},
        "bio": "分仓滚动复利派代表，强调4~8只分仓控回撤与次日不及预期机械兑现。",
    },
    {
        "author_id": "kol-seed-xiaoxianpai",
        "display_name": "消闲派",
        "tier": "S",
        "school_tag": "龙头接力与复利派",
        "platform_handles": {"淘股吧": "消闲派"},
        "bio": "主线核心二波与首阴分歧接力高手，严控回撤且不恋战弱势杂毛。",
    },
    {
        "author_id": "kol-seed-tuixue",
        "display_name": "退学炒股",
        "tier": "A",
        "school_tag": "情绪周期派",
        "platform_handles": {"淘股吧": "退学炒股"},
        "bio": "深耕情绪节点与预期差转强，混沌退潮期严守控仓与试错边界。",
    },
    {
        "author_id": "kol-seed-qiaobangzhu",
        "display_name": "乔帮主",
        "tier": "A",
        "school_tag": "分歧低吸与反核派",
        "platform_handles": {"淘股吧": "乔帮主"},
        "bio": "强分歧低吸先驱，后期强调右侧放量承接确认，坚决不做无承接左侧接飞刀。",
    },
    {
        "author_id": "kol-seed-xiaoeyu",
        "display_name": "小鳄鱼",
        "tier": "A",
        "school_tag": "分歧低吸与反核派",
        "platform_handles": {"淘股吧": "小鳄鱼"},
        "bio": "情绪冰点节点反核与大成交强承接代表，顺势切核心，逆势重防守。",
    },
    {
        "author_id": "kol-seed-hujialou",
        "display_name": "呼家楼",
        "tier": "A",
        "school_tag": "容量中军趋势派",
        "platform_handles": {"韭研公社": "呼家楼", "东财股吧": "呼家楼"},
        "bio": "百亿大容量趋势中军主力风格，看重产业逻辑深度与机构游资流动性共振。",
    },
    {
        "author_id": "kol-seed-liuyizhonglu",
        "display_name": "六一中路",
        "tier": "A",
        "school_tag": "容量中军趋势派",
        "platform_handles": {"韭研公社": "六一中路", "淘股吧": "六一中路"},
        "bio": "百亿容量核心格局选手，聚焦大成交主线中军趋势延续与分歧低吸承接。",
    },
)


LEGACY_SEED_AUTHOR_IDS: frozenset[str] = frozenset(
    str(item["author_id"]) for item in DEFAULT_SEED_KOL_AUTHORS
)


def is_system_aggregator_author(author_name: str) -> bool:
    """Return True for non-human system ranking / fallback aggregator names."""
    clean = str(author_name or "").strip()
    if not clean:
        return True
    if clean in SYSTEM_AGGREGATOR_AUTHORS:
        return True
    return any(tok in clean for tok in ("人气热榜", "高赞帖", "AI推演"))


def make_live_author_id(author_name: str) -> str:
    """Build deterministic author_id for auto-enrolled live forum bloggers."""
    clean = str(author_name or "").strip()
    digest = hashlib.sha1(clean.encode("utf-8")).hexdigest()[:12]
    return f"kol-live-{digest}"


def ensure_seed_kol_authors(db: Any) -> int:
    """Populate initial S/A KOL roster idempotently when kol_authors table is empty."""
    try:
        if count_authors(db, active_only=False) > 0:
            return 0
    except Exception:
        return 0
    inserted = 0
    for item in DEFAULT_SEED_KOL_AUTHORS:
        upsert_author(
            db,
            author_id=item["author_id"],
            display_name=item["display_name"],
            tier=item["tier"],
            school_tag=item["school_tag"],
            platform_handles=item["platform_handles"],
            bio=item["bio"],
            is_active=True,
        )
        inserted += 1
    return inserted
