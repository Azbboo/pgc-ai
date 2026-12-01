"""3-Dimensional Rally Driver Attribution Engine (docs/03 §4 & AGENTS.md Redline #4).

Outputs normalized percentage triple (fund_pct, pos_pct, meta_pct) summing to 100.
CRITICAL REDLINE #4:
  Exchange board prefixes (`688` STAR Market, `300` ChiNext, `600`/`000`/`002`/`83`/`87`/`92`)
  MUST NEVER be counted as code-number metaphysics!
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.utils.math_safe import safe_float

# Lineage characters (字辈)
LINEAGE_KEYWORDS = ("东方", "华", "金", "龙", "凤", "祥", "中字头")

# Zodiac / homophone & mahjong-direction keywords (生肖拼音同音谐音 / 麻将方位)
ZODIAC_HOMOPHONES: dict[str, tuple[str, ...]] = {
    "yang(羊/阳/洋谐音)": ("羊", "阳", "洋", "扬", "杨"),
    "ma(马/码/玛谐音)": ("马", "码", "玛"),
    "she(蛇/川/川字谐音)": ("蛇",),
    "mahjong(麻将方位)": ("东南", "西北", "发财", "红中", "白板", "万筒"),
}

# Internet meme / abstract hot-slang patterns
INTERNET_MEMES: dict[str, tuple[str, ...]] = {
    "哈基米豆浆/萌宠热梗": ("九阳", "哈基米", "豆浆"),
    "日出东方/字辈情绪": ("日出东方", "东方精工", "东方集团", "东方智造"),
    "名称玄学/跨年热梗": ("海洋王", "天鹅", "玄学", "锦鲤"),
}

EXCHANGE_PREFIX_PATTERN = re.compile(r"^(688|689|300|301|600|601|603|605|000|001|002|003|83|87|92)")


@dataclass
class DriverAttribution:
    fund_pct: int
    pos_pct: int
    meta_pct: int
    meta_note: str
    drv_class: str  # hard | pos | meta | reject
    drv_tag: str


def strip_exchange_prefix(symbol: str) -> str:
    """Explicitly strip exchange board prefixes so 688/300 can NEVER influence metaphysics."""
    clean = symbol.split(".")[0].strip()
    return EXCHANGE_PREFIX_PATTERN.sub("", clean)


def attribute_stock_drivers(
    *,
    symbol: str,
    name: str,
    inst_net_buy_yi: float = 0.0,
    northbound_net_buy_yi: float = 0.0,
    has_hard_tech_orders: bool = False,
    earnings_beat: bool = False,
    consec_boards: int = 0,
    is_ice_breaker_leader: bool = False,
    is_low_price_elastic: bool = False,
    has_rebound_memory: bool = False,
    clarification_no_revenue: bool = False,
    extra_meme_text: str = "",
) -> DriverAttribution:
    """Compute normalized (fund_pct, pos_pct, meta_pct) with zero 688/300 false positives."""
    # NOTE: Intentionally NEVER inspect numeric symbol prefixes (688/300) for meta score!
    _ = strip_exchange_prefix(symbol)

    text_target = f"{name} {extra_meme_text}".strip()

    # 1. Fundamental score
    fund_raw = 10.0
    if has_hard_tech_orders:
        fund_raw += 42.0
    if earnings_beat:
        fund_raw += 22.0
    inst_nb = safe_float(inst_net_buy_yi) + safe_float(northbound_net_buy_yi)
    if inst_nb >= 3.0:
        fund_raw += 36.0
    elif inst_nb >= 1.0:
        fund_raw += 22.0
    elif inst_nb > 0.2:
        fund_raw += 10.0
    if clarification_no_revenue:
        fund_raw = min(fund_raw, 15.0)

    # 2. Position / Chip-game score
    pos_raw = 10.0
    if consec_boards >= 5:
        pos_raw += 55.0
    elif consec_boards >= 3:
        pos_raw += 38.0
    elif consec_boards >= 1:
        pos_raw += 20.0
    if is_ice_breaker_leader:
        pos_raw += 28.0
    if is_low_price_elastic:
        pos_raw += 18.0
    if has_rebound_memory:
        pos_raw += 15.0

    # 3. Metaphysics / Meme score (strictly name/lineage/zodiac-homophone/meme ONLY)
    meta_raw = 0.0
    meta_hits: list[str] = []

    for meme_label, keys in INTERNET_MEMES.items():
        if any(k in text_target for k in keys):
            meta_raw += 58.0
            meta_hits.append(meme_label)

    # Lineage hit only adds heavy weight if not strongly fundamental-backed or exact lineage match
    for kw in LINEAGE_KEYWORDS:
        if kw in name:
            # e.g., "东方" carries strong lineage weight; single char "华" is mild unless paired
            weight = 35.0 if len(kw) >= 2 else (12.0 if not has_hard_tech_orders else 0.0)
            if weight > 0:
                meta_raw += weight
                meta_hits.append(f"字辈「{kw}」")

    for label, chars in ZODIAC_HOMOPHONES.items():
        if any(ch in name for ch in chars):
            weight = 32.0 if not has_hard_tech_orders else 6.0
            meta_raw += weight
            meta_hits.append(label)

    if clarification_no_revenue and meta_hits:
        meta_raw += 25.0

    total = fund_raw + pos_raw + meta_raw
    if total <= 1e-6:
        fund_pct, pos_pct, meta_pct = 50, 50, 0
    else:
        fund_pct = int(round((fund_raw / total) * 100))
        meta_pct = int(round((meta_raw / total) * 100))
        pos_pct = max(0, 100 - fund_pct - meta_pct)
        # Ensure exact sum == 100
        diff = 100 - (fund_pct + pos_pct + meta_pct)
        fund_pct += diff

    if meta_pct >= 45:
        drv_class = "meta"
        drv_tag = "玄学热梗警示"
    elif fund_pct >= 50:
        drv_class = "hard"
        drv_tag = "硬逻辑主线"
    else:
        drv_class = "pos"
        drv_tag = "身位筹码博弈"

    if meta_hits:
        dedup_hits = list(dict.fromkeys(meta_hits))
        meta_note = f"命中{' + '.join(dedup_hits)}（已排除 688/300 代码前缀干扰）"
    else:
        meta_note = "无字辈/生肖谐音/热梗玄学水分（688/300 属交易所规则不计玄学）"

    return DriverAttribution(
        fund_pct=fund_pct,
        pos_pct=pos_pct,
        meta_pct=meta_pct,
        meta_note=meta_note,
        drv_class=drv_class,
        drv_tag=drv_tag,
    )
