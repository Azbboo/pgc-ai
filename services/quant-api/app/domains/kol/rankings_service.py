"""KOL Hot Directions & Stocks Consensus Ranking Service (/api/v1/kol/rankings)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.domains.intel.clip_parser import accepts_stock_reference
from app.domains.kol.accounts import is_automated_kol_account
from app.domains.kol.rankings_olap import _load_olap_quote_map, _load_olap_theme_context
from app.domains.kol.repository import (
    get_latest_real_review_trade_date,
    get_scorecards_map,
    list_authors,
    list_real_reviews_in_window,
)
from app.domains.kol.review_risk import _review_risk_flags, direction_flags
from app.domains.kol.seed_authors import ensure_seed_kol_authors
from app.domains.market import completed
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

CN_TZ = ZoneInfo("Asia/Shanghai")

TIER_WEIGHT: dict[str, float] = {"S": 3.0, "A": 2.0, "B": 1.0}
STANCE_MULTIPLIER: dict[str, float] = {
    "BULL": 1.0,
    "PULLBACK": 0.85,
    "DIVERGE": 0.25,
    "BEAR": -0.8,
}

DIRECTION_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("AI算力", ("算力", "光模块", "CPO", "液冷", "GPU", "服务器", "东数西算", "AIDC")),
    ("人形机器人", ("机器人", "丝杠", "减速器", "灵巧手", "宇树", "人形")),
    ("低空经济", ("低空", "eVTOL", "无人机", "飞行汽车", "通航")),
    ("商业航天", ("商业航天", "卫星", "火箭", "星链", "航天")),
    ("AI应用", ("AI应用", "智能体", "Agent", "大模型", "多模态", "Sora", "语料")),
    ("半导体芯片", ("芯片", "半导体", "光刻机", "先进封装", "HBM", "存储", "晶圆")),
    ("固态电池", ("固态电池", "锂电", "电解质", "储能", "钠电")),
    ("华为鸿蒙", ("鸿蒙", "昇腾", "鲲鹏", "华为链", "海思", "智界", "问界")),
    ("军工", ("军工", "导弹", "航发", "军贸", "无人机防务")),
    ("创新药", ("创新药", "CXO", "减肥药", "医疗器械", "医药")),
    ("消费电子", ("消费电子", "折叠屏", "果链", "AI手机", "MR")),
    ("新能源", ("光伏", "风电", "特高压", "智能电网", "充电桩")),
    ("大消费", ("消费", "免税", "白酒", "食品", "旅游", "首发经济")),
    ("并购重组", ("并购", "重组", "借壳", "实控人变更", "股权转让")),
    ("金融科技", ("金融科技", "互金", "跨境支付", "券商", "数字货币")),
    ("有色金属", ("黄金", "稀土", "铜", "铝", "小金属", "有色")),
    ("化工涨价", ("化工", "涨价", "染料", "制冷剂", "维生素", "钛白粉")),
)


def _match_text_directions(text: str) -> list[str]:
    clean = str(text or "")
    hits: list[str] = []
    for direction, kws in DIRECTION_KEYWORDS:
        if any(kw.lower() in clean.lower() for kw in kws):
            hits.append(direction)
        if len(hits) >= 2:
            break
    return hits


def _compute_consensus_score(
    total_weight: float,
    net_bull_weight: float,
    unique_authors: int,
) -> float:
    base = max(0.0, total_weight * 0.55 + max(0.0, net_bull_weight) * 0.45)
    return round(base * (1.0 + 0.18 * min(max(0, unique_authors), 10)), 2)


def get_kol_hot_rankings(
    db: DuckDBClient,
    *,
    days: int = 3,
    hide_high_risk: bool = False,
    limit_stocks: int = 30,
    limit_themes: int = 20,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Aggregate real KOL/community discussions into ranked hot directions and stocks."""
    ensure_seed_kol_authors(db)
    clean_days = 1 if days <= 1 else (7 if days >= 7 else 3)
    anchor_date = get_latest_real_review_trade_date(db)
    if not anchor_date:
        now = datetime.now(CN_TZ)
        anchor_date = (completed.latest_intel_day(db, now) or now.date()).isoformat()
    try:
        anchor_dt = datetime.fromisoformat(anchor_date[:10]).date()
    except ValueError:
        anchor_dt = datetime.now(CN_TZ).date()
        anchor_date = anchor_dt.isoformat()
    since_date = (anchor_dt - timedelta(days=clean_days - 1)).isoformat()

    raw_reviews = list_real_reviews_in_window(db, since_trade_date=since_date, limit=1200)
    scorecards = get_scorecards_map(db)
    authors_list = list_authors(db, active_only=False)
    authors_by_id = {str(a["author_id"]): a for a in authors_list}

    clean_reviews: list[dict[str, Any]] = []
    symbols_seen: set[str] = set()
    for rv in raw_reviews:
        sym = normalize_symbol(str(rv.get("symbol") or "")).upper()
        if not sym or str(rv.get("trade_date") or "")[:10] > anchor_date:
            continue
        if is_automated_kol_account(rv.get("author_name"), rv.get("source_platform"), rv.get("author_id")):
            continue
        text = f"{rv.get('summary_text') or ''}\n{rv.get('raw_excerpt') or ''}"
        if not accepts_stock_reference(sym, rv.get("stock_name") or "", text):
            continue
        aid = str(rv.get("author_id") or "").strip()
        sc = scorecards.get(aid) or {}
        is_beacon = str(sc.get("reliability_tag") or "") == "反向明灯"
        rflags = _review_risk_flags(rv, is_beacon=is_beacon)
        rv_copy = dict(rv)
        rv_copy["symbol"] = sym
        rv_copy["_rflags"] = rflags
        rv_copy["_reliability_tag"] = str(sc.get("reliability_tag") or "")
        clean_reviews.append(rv_copy)
        symbols_seen.add(sym)

    quote_map = _load_olap_quote_map(db, sorted(symbols_seen), anchor_date)
    echelon_map, member_themes, theme_gain_map = _load_olap_theme_context(db, anchor_date)

    # Group clean reviews by stock
    by_stock: dict[str, list[dict[str, Any]]] = {}
    for rv in clean_reviews:
        by_stock.setdefault(rv["symbol"], []).append(rv)

    stock_items: list[dict[str, Any]] = []
    stock_directions_cache: dict[str, tuple[list[str], str]] = {}

    for sym, sym_reviews in by_stock.items():
        sym_reviews.sort(key=lambda r: (str(r.get("published_at") or ""), str(r.get("trade_date") or "")), reverse=True)
        q_info = quote_map.get(sym, {})
        stock_name = str(q_info.get("name") or sym_reviews[0].get("stock_name") or sym)
        latest_close = round(safe_float(q_info.get("close"), 0.0), 2)
        pct_chg = round(safe_float(q_info.get("pct_chg"), 0.0), 2)
        consec_boards = int(q_info.get("consec_boards") or 0)

        # Dual-source direction attribution per stock
        directions: list[str] = []
        dir_source = "个股聚合"
        for tn in echelon_map.get(sym, []):
            if tn not in directions:
                directions.append(tn)
            if len(directions) >= 2:
                break
        if len(directions) < 2:
            for tn, _heat, _gain in member_themes.get(sym, []):
                if tn not in directions:
                    directions.append(tn)
                if len(directions) >= 2:
                    break
        if directions:
            dir_source = "主线题材"
        else:
            ind = str(q_info.get("industry") or "").strip()
            if ind:
                directions.append(ind)
                dir_source = "所属行业"
            merged_txt = " ".join(
                f"{r.get('summary_text') or ''} {r.get('raw_excerpt') or ''}" for r in sym_reviews[:6]
            )
            txt_dirs = _match_text_directions(merged_txt)
            for td in txt_dirs:
                if td not in directions:
                    directions.append(td)
            if not ind and txt_dirs:
                dir_source = "正文热词"
        if not directions:
            directions = ["个股独立催化"]
        stock_directions_cache[sym] = (directions, dir_source)

        # Deduplicate per author on this stock
        author_buckets: dict[str, dict[str, Any]] = {}
        stance_counts = {"BULL": 0, "PULLBACK": 0, "DIVERGE": 0, "BEAR": 0}
        stock_rflags: list[str] = []

        for rv in sym_reviews:
            stance = str(rv.get("stance") or "DIVERGE").upper()
            if stance not in stance_counts:
                stance = "DIVERGE"
            stance_counts[stance] += 1
            for rf in rv.get("_rflags", []):
                if rf not in stock_rflags:
                    stock_rflags.append(rf)

            aid = str(rv.get("author_id") or "").strip()
            aname = str(rv.get("author_name") or "匿名").strip()
            akey = aid or f"anon:{aname}"
            tier = str(rv.get("author_tier") or "B").upper()
            if tier not in TIER_WEIGHT:
                tier = "B"
            weight = TIER_WEIGHT[tier]
            if akey not in author_buckets:
                a_meta = authors_by_id.get(aid) or {}
                author_buckets[akey] = {
                    "author_id": aid or None,
                    "author_name": aname,
                    "tier": tier,
                    "school_tag": str(a_meta.get("school_tag") or ""),
                    "reliability_tag": str(rv.get("_reliability_tag") or ""),
                    "stance": stance,  # sorted desc so index 0 is latest stance
                    "weight": weight,
                    "posts": 1,
                }
            else:
                author_buckets[akey]["posts"] += 1

        total_weight = 0.0
        net_bull_weight = 0.0
        sa_author_count = 0
        for ab in author_buckets.values():
            boost = 1.25 if ab["posts"] > 1 else 1.0
            eff_w = ab["weight"] * boost
            total_weight += eff_w
            net_bull_weight += eff_w * STANCE_MULTIPLIER.get(ab["stance"], 0.25)
            if ab["tier"] in ("S", "A"):
                sa_author_count += 1

        unique_authors = len(author_buckets)
        consensus_score = _compute_consensus_score(total_weight, net_bull_weight, unique_authors)
        top_authors = sorted(
            author_buckets.values(),
            key=lambda x: (-x["weight"], -x["posts"], x["author_name"]),
        )[:5]
        net_bull_count = stance_counts["BULL"] + stance_counts["PULLBACK"] - stance_counts["BEAR"]

        stock_items.append(
            {
                "rank": 0,
                "symbol": sym,
                "stock_name": stock_name,
                "primary_direction": directions[0],
                "directions": directions,
                "direction_source": dir_source,
                "latest_close": latest_close,
                "pct_chg": pct_chg,
                "consec_boards": consec_boards,
                "consensus_score": consensus_score,
                "mention_count": len(sym_reviews),
                "unique_authors": unique_authors,
                "sa_author_count": sa_author_count,
                "stance_counts": stance_counts,
                "net_bull_count": net_bull_count,
                "risk_flags": stock_rflags,
                "is_high_risk": len(stock_rflags) > 0,
                "top_authors": [
                    {
                        "author_id": a["author_id"],
                        "author_name": a["author_name"],
                        "tier": a["tier"],
                        "school_tag": a["school_tag"],
                        "reliability_tag": a["reliability_tag"],
                        "stance": a["stance"],
                    }
                    for a in top_authors
                ],
                "latest_published_at": str(sym_reviews[0].get("published_at") or ""),
                "reviews": [
                    {
                        "review_id": str(r.get("review_id") or ""),
                        "trade_date": str(r.get("trade_date") or ""),
                        "author_id": r.get("author_id"),
                        "author_name": str(r.get("author_name") or ""),
                        "author_tier": str(r.get("author_tier") or "B"),
                        "source_platform": str(r.get("source_platform") or ""),
                        "source_url": str(r.get("source_url") or ""),
                        "published_at": str(r.get("published_at") or ""),
                        "stance": str(r.get("stance") or "DIVERGE"),
                        "summary_text": str(r.get("summary_text") or ""),
                        "key_levels_text": str(r.get("key_levels_text") or ""),
                        "crosscheck_grade": str(r.get("crosscheck_grade") or ""),
                        "crosscheck_note": str(r.get("crosscheck_note") or ""),
                    }
                    for r in sym_reviews[:6]
                ],
            }
        )

    stock_items.sort(
        key=lambda item: (
            -safe_float(item["consensus_score"], 0.0),
            -int(item["unique_authors"]),
            -int(item["mention_count"]),
            item["symbol"],
        )
    )

    # Aggregate into directions
    # Decide group risk on the full window before removing any stocks from the response.
    direction_reviews: dict[str, list[dict[str, Any]]] = {}
    for sym, (directions, _) in stock_directions_cache.items():
        for name in directions:
            direction_reviews.setdefault(name, []).extend(by_stock[sym])
    if hide_high_risk:
        stock_items = [s for s in stock_items if not s["is_high_risk"]]
    for idx, item in enumerate(stock_items, start=1):
        item["rank"] = idx
    dir_agg: dict[str, dict[str, Any]] = {}
    for st in stock_items:
        sym = st["symbol"]
        sym_reviews = by_stock.get(sym, [])
        dirs, dsrc = stock_directions_cache.get(sym, ([st["primary_direction"]], st["direction_source"]))
        for dname in dirs:
            bucket = dir_agg.setdefault(
                dname,
                {
                    "direction_name": dname,
                    "direction_source": dsrc,
                    "sector_gain_pct": round(theme_gain_map.get(dname, 0.0), 2),
                    "mention_count": 0,
                    "author_stances": {},
                    "stance_counts": {"BULL": 0, "PULLBACK": 0, "DIVERGE": 0, "BEAR": 0},
                    "risk_flags": [],
                    "stocks": [],
                    "stock_symbols": [],
                },
            )
            bucket["stocks"].append(st)
            bucket["stock_symbols"].append(sym)
            bucket["mention_count"] += int(st["mention_count"])
            for k in ("BULL", "PULLBACK", "DIVERGE", "BEAR"):
                bucket["stance_counts"][k] += int(st["stance_counts"][k])
            for rv in sym_reviews:
                aid = str(rv.get("author_id") or "").strip()
                aname = str(rv.get("author_name") or "匿名").strip()
                akey = aid or f"anon:{aname}"
                tier = str(rv.get("author_tier") or "B").upper()
                weight = TIER_WEIGHT.get(tier, 1.0)
                stance = str(rv.get("stance") or "DIVERGE").upper()
                if akey not in bucket["author_stances"]:
                    bucket["author_stances"][akey] = {
                        "tier": tier,
                        "weight": weight,
                        "stance": stance,
                        "posts": 1,
                    }
                else:
                    bucket["author_stances"][akey]["posts"] += 1

    direction_items: list[dict[str, Any]] = []
    for dname, bucket in dir_agg.items():
        bucket["risk_flags"] = direction_flags(direction_reviews[dname])
        if hide_high_risk and bucket["risk_flags"]:
            continue
        tot_w = 0.0
        net_w = 0.0
        sa_cnt = 0
        for ab in bucket["author_stances"].values():
            boost = 1.25 if ab["posts"] > 1 else 1.0
            eff = ab["weight"] * boost
            tot_w += eff
            net_w += eff * STANCE_MULTIPLIER.get(ab["stance"], 0.25)
            if ab["tier"] in ("S", "A"):
                sa_cnt += 1
        u_authors = len(bucket["author_stances"])
        c_score = _compute_consensus_score(tot_w, net_w, u_authors)
        lead_stocks = sorted(
            bucket["stocks"],
            key=lambda x: (-safe_float(x["consensus_score"], 0.0), -int(x["unique_authors"])),
        )[:4]
        direction_items.append(
            {
                "rank": 0,
                "direction_name": dname,
                "direction_source": bucket["direction_source"],
                "sector_gain_pct": bucket["sector_gain_pct"],
                "consensus_score": c_score,
                "mention_count": bucket["mention_count"],
                "unique_authors": u_authors,
                "sa_author_count": sa_cnt,
                "stock_count": len(bucket["stocks"]),
                "stance_counts": bucket["stance_counts"],
                "risk_flags": bucket["risk_flags"],
                "is_high_risk": len(bucket["risk_flags"]) > 0,
                "leading_stocks": [
                    {
                        "symbol": ls["symbol"],
                        "stock_name": ls["stock_name"],
                        "pct_chg": ls["pct_chg"],
                        "consensus_score": ls["consensus_score"],
                        "unique_authors": ls["unique_authors"],
                    }
                    for ls in lead_stocks
                ],
                "stock_symbols": bucket["stock_symbols"],
            }
        )

    direction_items.sort(
        key=lambda item: (
            -safe_float(item["consensus_score"], 0.0),
            -int(item["unique_authors"]),
            -int(item["mention_count"]),
            item["direction_name"],
        )
    )
    for idx, item in enumerate(direction_items, start=1):
        item["rank"] = idx

    return {
        "days": clean_days,
        "anchor_date": anchor_date,
        "since_date": since_date,
        "hide_high_risk": hide_high_risk,
        "total_reviews": sum(s["mention_count"] for s in stock_items),
        "total_stocks": len(stock_items),
        "total_directions": len(direction_items),
        "directions": direction_items[: max(1, min(50, limit_themes))],
        "stocks": stock_items[: max(1, min(80, limit_stocks))],
    }
