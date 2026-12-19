"""Unified 4-Layer Dragon-Tiger Seat Identity Registry & Alias OLTP Store.

Resolution Priority:
  1. INST / NORTH / LASA deterministic brokerage categories
  2. `lhb_seat_aliases` OLTP table (ADMIN overrides first, then BUILTIN patches like 彩田路 / 国泰海通合并)
  3. Shared Quant / Multi-Desk branches (`is_shared_quant_branch`)
  4. Official 522-entry MeoZ hot-money dictionary (with merger-normalized keys)
  5. NORMAL (eligible for Emerging Seat Discovery)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.review.seat_revisions import alias_change, append_change
from app.engines.seat_authenticity import is_shared_quant_branch

_NORTH_KEYWORDS = ("深股通", "沪股通", "港股通", "陆股通")
_LASA_KEYWORDS = ("拉萨", "山南香曲东路", "昌都两江大道", "林芝")
_QUANT_KEYWORDS = ("量化", "瑞银证券上海", "高盛", "摩根大通")


def normalize_seat_pattern(raw: str) -> str:
    """Normalize brokerage branch string & harmonize broker merger names (国泰海通/国泰君安/海通)."""
    s = str(raw or "").strip()
    for tok in (
        "股份有限公司",
        "有限责任公司",
        "证券营业部",
        "营业部",
        "证券",
        "有限",
        "股份",
    ):
        s = s.replace(tok, "")
    # Strip district noise like 长宁区/浦东新区 only for comparison robustness when needed?
    # Keep concise canonical broker name + location
    s = s.replace("长宁区江苏路", "上海江苏路")
    return s.strip()


def _canonical_variants(norm_seat: str) -> tuple[str, ...]:
    variants = [norm_seat]
    if "国泰海通" in norm_seat:
        variants.append(norm_seat.replace("国泰海通", "国泰君安"))
        variants.append(norm_seat.replace("国泰海通", "海通"))
    if "国泰君安" in norm_seat:
        variants.append(norm_seat.replace("国泰君安", "国泰海通"))
    if "上海江苏路" in norm_seat:
        variants.append(norm_seat.replace("上海江苏路", "长宁区江苏路"))
    return tuple(dict.fromkeys(v for v in variants if v))


DEFAULT_NEWGEN_SEAT_ALIASES: tuple[dict[str, Any], ...] = (
    {
        "alias_id": "seat-builtin-caitianlu",
        "seat_pattern": "华泰证券深圳彩田路",
        "trader_name": "彩田路",
        "tier": "S",
        "style_tag": "新生代大资金主攻",
        "min_wan": 2000.0,
        "typical_wan": 5000.0,
        "shared_branch_risk": False,
        "note": "新生代深圳一线大资金活跃席位，擅长主线容量核心强进攻。",
    },
    {
        "alias_id": "seat-builtin-zmm-gtht",
        "seat_pattern": "国泰海通上海长宁区江苏路",
        "trader_name": "章盟主",
        "tier": "S",
        "style_tag": "百亿核心主升",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海江苏路合并更名席位，顶级大资金主战通道。",
    },
    {
        "alias_id": "seat-builtin-zmm-gtht2",
        "seat_pattern": "国泰海通上海江苏路",
        "trader_name": "章盟主",
        "tier": "S",
        "style_tag": "百亿核心主升",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海江苏路简写变体。",
    },
    {
        "alias_id": "seat-builtin-zsd-gtht",
        "seat_pattern": "国泰海通上海中山东路",
        "trader_name": "中山东路",
        "tier": "S",
        "style_tag": "核心主线主攻",
        "min_wan": 2000.0,
        "typical_wan": 4500.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海中山东路合并更名席位。",
    },
    {
        "alias_id": "seat-builtin-zsxy-gtht",
        "seat_pattern": "国泰海通南京太平南路",
        "trader_name": "作手新一",
        "tier": "S",
        "style_tag": "人气辨识度接力",
        "min_wan": 1000.0,
        "typical_wan": 2200.0,
        "shared_branch_risk": True,
        "note": "原国泰君安南京太平南路合并更名席位。",
    },
    {
        "alias_id": "seat-builtin-xxp-gtht",
        "seat_pattern": "国泰海通宜昌沿江大道",
        "trader_name": "消闲派",
        "tier": "S",
        "style_tag": "高频首板与20cm先锋",
        "min_wan": 1500.0,
        "typical_wan": 3000.0,
        "shared_branch_risk": False,
        "note": "原国泰君安宜昌珍珠路/沿江大道主战席位。",
    },
    {
        "alias_id": "seat-builtin-cxq",
        "seat_pattern": "中国银河大连黄河路",
        "trader_name": "陈小群",
        "tier": "S",
        "style_tag": "龙头接力与分歧卡位",
        "min_wan": 1800.0,
        "typical_wan": 3800.0,
        "shared_branch_risk": True,
        "note": "新生代主线核心龙头接力代表。",
    },
    {
        "alias_id": "seat-builtin-hujialou",
        "seat_pattern": "中信建投北京呼家楼",
        "trader_name": "呼家楼",
        "tier": "S",
        "style_tag": "大容量主线中军",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "百亿容量主线核心主力。",
    },
    {
        "alias_id": "seat-builtin-liuyizhonglu",
        "seat_pattern": "招商深圳福华一路",
        "trader_name": "六一中路",
        "tier": "S",
        "style_tag": "格局锁仓接力",
        "min_wan": 2000.0,
        "typical_wan": 4500.0,
        "shared_branch_risk": True,
        "note": "深圳福华一路典型格局席位。",
    },
    {
        "alias_id": "seat-builtin-fangxinxia",
        "seat_pattern": "中信西安朱雀大街",
        "trader_name": "方新侠",
        "tier": "S",
        "style_tag": "大成交趋势与强反包",
        "min_wan": 2500.0,
        "typical_wan": 5000.0,
        "shared_branch_risk": True,
        "note": "西北一线大资金主攻通道。",
    },
    {
        "alias_id": "seat-builtin-kaiyuan-xidajie",
        "seat_pattern": "开源西安西大街",
        "trader_name": "开源西大街",
        "tier": "A",
        "style_tag": "新生代活跃连板",
        "min_wan": 1200.0,
        "typical_wan": 3000.0,
        "shared_branch_risk": True,
        "note": "近期高频上榜的西北新锐活跃游资聚集营业部。",
    },
    {
        "alias_id": "seat-builtin-guoxin-zj",
        "seat_pattern": "国信浙江互联网分公司",
        "trader_name": "浙江互联网",
        "tier": "A",
        "style_tag": "多路江浙活跃资金",
        "min_wan": 1000.0,
        "typical_wan": 2400.0,
        "shared_branch_risk": True,
        "note": "江浙多路短线大资金共用互联网通道。",
    },
    {
        "alias_id": "seat-builtin-guoxin-bj",
        "seat_pattern": "国新北京分公司",
        "trader_name": "国新北京",
        "tier": "A",
        "style_tag": "北方高频题材主攻",
        "min_wan": 1200.0,
        "typical_wan": 2800.0,
        "shared_branch_risk": False,
        "note": "近期高频上榜的新锐大资金席位。",
    },
    {
        "alias_id": "seat-builtin-suntianlu",
        "seat_pattern": "国盛宁波桑田路",
        "trader_name": "宁波桑田路",
        "tier": "A",
        "style_tag": "连板接力先锋",
        "min_wan": 1200.0,
        "typical_wan": 2500.0,
        "shared_branch_risk": False,
        "note": "华东活跃连板接力代表。",
    },
)


def review_day_cutoff(day: str) -> datetime:
    """Exclusive end of a Shanghai trading day, in the stores' naive UTC convention."""
    tomorrow = datetime.fromisoformat(day[:10]) + timedelta(days=1)
    return tomorrow.replace(tzinfo=ZoneInfo("Asia/Shanghai")).astimezone(UTC).replace(tzinfo=None)


def aliases_for_day(rows: list[dict[str, Any]], day: str) -> list[dict[str, Any]]:
    """Use one OLTP snapshot for multiple earlier leaderboard sessions."""
    cutoff = str(review_day_cutoff(day))

    def before(value: Any) -> bool:
        return str(value).replace("T", " ") < cutoff

    return [
        r for r in rows if r.get("created_at") and before(r["created_at"])
        and (not r.get("is_active", True) or not r.get("updated_at") or before(r["updated_at"]))
    ]


def list_seat_aliases(db: Any, *, active_only: bool = False, as_of: str | None = None) -> list[dict[str, Any]]:
    """Pure OLTP read of configured brokerage seat aliases."""
    sql = (
        "SELECT alias_id, seat_pattern, normalized_pattern, trader_name, tier, style_tag, "
        "min_wan, typical_wan, shared_branch_risk, is_active, source, note, created_at, updated_at "
        "FROM lhb_seat_aliases"
    )
    filters = ["is_active = TRUE"] if active_only else []
    if as_of:
        cutoff = review_day_cutoff(as_of)
        # A later edit cannot establish a historical match. A deactivation
        # must still suppress the tag that was archived before the edit.
        filters.extend(["created_at < ?", "(is_active = FALSE OR updated_at IS NULL OR updated_at < ?)"])
    if filters:
        sql += " WHERE " + " AND ".join(filters)
    sql += (
        " ORDER BY CASE source WHEN 'ADMIN' THEN 1 ELSE 2 END ASC, "
        "CASE tier WHEN 'S' THEN 1 WHEN 'A' THEN 2 ELSE 3 END ASC, LENGTH(normalized_pattern) DESC, alias_id"
    )
    rows = db.fetchall_dicts(sql, [cutoff, cutoff]) if as_of else db.fetchall_dicts(sql)
    for r in rows:
        r["shared_branch_risk"] = bool(r.get("shared_branch_risk", False))
        r["is_active"] = bool(r.get("is_active", True))
        r["created_at"] = str(r.get("created_at") or "")[:19]
        r["updated_at"] = str(r.get("updated_at") or "")[:19]
    return rows


def get_seat_alias(db: Any, alias_id: str) -> dict[str, Any] | None:
    row = db.fetchone_dict(
        "SELECT alias_id, seat_pattern, normalized_pattern, trader_name, tier, style_tag, "
        "min_wan, typical_wan, shared_branch_risk, is_active, source, note, created_at, updated_at "
        "FROM lhb_seat_aliases WHERE alias_id = ? LIMIT 1",
        [alias_id],
    )
    if not row:
        return None
    row["shared_branch_risk"] = bool(row.get("shared_branch_risk", False))
    row["is_active"] = bool(row.get("is_active", True))
    row["created_at"] = str(row.get("created_at") or "")[:19]
    row["updated_at"] = str(row.get("updated_at") or "")[:19]
    return row


def upsert_seat_alias(
    db: Any,
    *,
    alias_id: str | None = None,
    seat_pattern: str,
    trader_name: str,
    tier: str = "A",
    style_tag: str = "",
    min_wan: float = 1000.0,
    typical_wan: float = 2500.0,
    shared_branch_risk: bool = False,
    is_active: bool = True,
    source: str = "ADMIN",
    note: str = "",
) -> dict[str, Any]:
    clean_pat = str(seat_pattern or "").strip()[:128]
    norm_pat = normalize_seat_pattern(clean_pat)[:128]
    if len(norm_pat) < 3:
        raise ValueError("营业部匹配关键字至少需要 3 个有效字符。")
    with alias_change(db) as (db, revisions):
        existing_by_norm = db.fetchone_dict(
            "SELECT alias_id, created_at FROM lhb_seat_aliases WHERE normalized_pattern = ? LIMIT 1",
            [norm_pat],
        )
        aid = (alias_id or "").strip() or (
            str(existing_by_norm["alias_id"]) if existing_by_norm else f"seat-{uuid.uuid4().hex[:12]}"
        )
        existing = get_seat_alias(db, aid)
        now = datetime.now(UTC).replace(tzinfo=None)
        created_at = now
        if existing and existing.get("created_at"):
            try:
                created_at = datetime.fromisoformat(str(existing["created_at"]))
            except Exception:
                created_at = now
        clean_tier = tier.strip().upper()
        if clean_tier not in ("S", "A", "B"):
            clean_tier = "A"
        clean_source = str(source or "ADMIN").strip().upper()[:16]
        if existing:
            db.execute(
                """
                UPDATE lhb_seat_aliases
                SET seat_pattern = ?, normalized_pattern = ?, trader_name = ?, tier = ?,
                    style_tag = ?, min_wan = ?, typical_wan = ?, shared_branch_risk = ?,
                    is_active = ?, source = ?, note = ?, updated_at = ?
                WHERE alias_id = ?
                """,
                [
                    clean_pat,
                    norm_pat,
                    trader_name.strip()[:64],
                    clean_tier,
                    style_tag.strip()[:48],
                    float(max(100.0, min_wan)),
                    float(max(100.0, typical_wan)),
                    bool(shared_branch_risk),
                    bool(is_active),
                    clean_source,
                    note.strip()[:300],
                    now,
                    aid,
                ],
            )
        else:
            db.execute(
                """
                INSERT INTO lhb_seat_aliases (
                    alias_id, seat_pattern, normalized_pattern, trader_name, tier, style_tag,
                    min_wan, typical_wan, shared_branch_risk, is_active, source, note,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    aid,
                    clean_pat,
                    norm_pat,
                    trader_name.strip()[:64],
                    clean_tier,
                    style_tag.strip()[:48],
                    float(max(100.0, min_wan)),
                    float(max(100.0, typical_wan)),
                    bool(shared_branch_risk),
                    bool(is_active),
                    clean_source,
                    note.strip()[:300],
                    created_at,
                    now,
                ],
            )
        saved = get_seat_alias(db, aid)
        if not saved:
            raise ValueError("席位保存失败，请重试")
        append_change(db, revisions, existing, saved, now)
        return saved


def delete_seat_alias(db: Any, alias_id: str) -> bool:
    with alias_change(db) as (db, revisions):
        prior = get_seat_alias(db, alias_id)
        if not prior:
            return False
        append_change(db, revisions, prior, prior, datetime.now(UTC).replace(tzinfo=None), deleted=True)
        db.execute("DELETE FROM lhb_seat_aliases WHERE alias_id = ?", [alias_id])
        return True


def ensure_seed_seat_aliases(db: Any, *, existing_rows: list[dict[str, Any]] | None = None) -> int:
    """Idempotently ensure curated built-in seat aliases (including 彩田路 & 国泰海通) exist."""
    if db is None:
        return 0
    if existing_rows is None:
        try:
            existing_rows = list_seat_aliases(db, active_only=False)
        except Exception:
            return 0
    existing_norms = {str(r.get("normalized_pattern") or "") for r in existing_rows}
    inserted = 0
    for item in DEFAULT_NEWGEN_SEAT_ALIASES:
        norm = normalize_seat_pattern(item["seat_pattern"])
        if norm in existing_norms:
            continue
        upsert_seat_alias(
            db,
            alias_id=item["alias_id"],
            seat_pattern=item["seat_pattern"],
            trader_name=item["trader_name"],
            tier=item["tier"],
            style_tag=item["style_tag"],
            min_wan=item["min_wan"],
            typical_wan=item["typical_wan"],
            shared_branch_risk=item["shared_branch_risk"],
            is_active=True,
            source="BUILTIN",
            note=item["note"],
        )
        inserted += 1
    return inserted


def resolve_seat_identity(
    seat_name: str,
    *,
    alias_rows: list[dict[str, Any]] | None = None,
    hm_entries: list[tuple[str, str, str]] | None = None,
) -> tuple[str, str, str, dict[str, Any]]:
    """Resolve (role_type, trader_label, desc, meta) across 4 layers safely."""
    sn = str(seat_name or "").strip()
    if not sn:
        return "NORMAL", "", "", {}

    if "机构专用" in sn:
        return "INST", "机构专用", "机构席位调仓或趋势配置", {}
    if any(k in sn for k in _NORTH_KEYWORDS):
        return "NORTH", "北向席位", "沪深股通外资通道", {}
    if "东方财富" in sn and any(k in sn for k in _LASA_KEYWORDS):
        return "LASA", "拉萨天团", "东方财富拉萨散户席位，高位多现接盘承接", {}

    ns = normalize_seat_pattern(sn)
    variants = _canonical_variants(ns)

    # Layer 2: Curated & Admin seat aliases (priority over legacy MeoZ dict & shared quant defaults)
    source_aliases = alias_rows if alias_rows is not None else [
        {**x, "normalized_pattern": normalize_seat_pattern(x["seat_pattern"]), "source": "BUILTIN"}
        for x in DEFAULT_NEWGEN_SEAT_ALIASES
    ]
    for a in source_aliases:
        np = str(a.get("normalized_pattern") or "").strip()
        if not np:
            continue
        if any(np in v or (len(v) >= 5 and v in np) for v in variants):
            if not a.get("is_active", True):
                # A disabled mapping must not be resurrected by a cached tag.
                hm_entries = []
                continue
            tname = str(a.get("trader_name") or "").strip()
            desc = str(a.get("note") or a.get("style_tag") or "").strip()
            return "HOT", tname, desc, a

    # Layer 3: Known shared quant / multi-desk branches
    if any(k in sn for k in _QUANT_KEYWORDS) or is_shared_quant_branch(ns):
        return "QUANT", "混居量化席", "多路资金/量化高频混居大营业部", {"shared_branch_risk": True}

    # Layer 4: Official 522-entry MeoZ dictionary (with merger-normalized variants)
    if hm_entries:
        for key, hname, desc in hm_entries:
            if any(key in v or (len(v) >= 5 and v in key) for v in variants):
                if "拉萨" in hname or hname == "T王":
                    return "LASA", "拉萨天团" if "拉萨" in hname else "拉萨做T", desc, {}
                if "量化" in hname:
                    return "QUANT", hname, desc or "量化席位高频扫板或做T，次日竞价易兑现", {}
                return "HOT", hname, desc, {}

    return "NORMAL", "", "", {}
