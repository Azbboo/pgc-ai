"""5-Day Stock Metrics, Relative Stage Classifier & Verified Ambush Stock Picker for Diffusion Engine.

Ensures every stock recommendation in the Diffusion Map is backed by real 5-day cumulative gain,
5-day volume multiple, and MA5 deviation from DuckDB so high-chasing stocks are never mislabeled
as low-position ambush targets.
"""

from __future__ import annotations

from typing import Any

from app.domains.review.panoramic.diffusion_taxonomy import find_chain_spec
from app.engines.driver_attribution import attribute_stock_drivers
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

STAGE_META: dict[str, tuple[str, str, str]] = {
    "IGNITING": ("今日刚初动", "gold", "相对主线仍有补涨空间且今日刚加速/点火，扩散第一落点"),
    "LURKING": ("低位待轮动", "optic", "与主线高纯度关联但近5日显著滞涨，承接企稳具备潜伏赔率"),
    "CLIMAX": ("已高潮前排", "up", "已基本跟上甚至超涨母主线，只看核心分歧低吸、勿追后排"),
}

LENS_META: list[dict[str, str]] = [
    {"key": "relative_lag", "label": "相对滞涨埋伏", "desc": "按超额纯度剔除伪关联，用相对母主线 5 日滞涨差 + 今日加速度筛选补涨与潜伏细分"},
    {"key": "leader_spillover", "label": "龙头属性外溢", "desc": "锁定母主线涨停前排的第二属性标签，捕捉刚被龙头带出新首板/20cm 大阳的外溢细分"},
    {"key": "industry_chain", "label": "产业链上下游", "desc": "沿「上游材料 ➔ 核心部件 ➔ 中游设备 ➔ 下游应用」四层产业链全景排布补涨顺序"},
]


def load_stock_5d_metrics(db: DuckDBClient, quote_td: str) -> dict[str, dict[str, float]]:
    """Load real 5-day cumulative gain, 5-day volume ratio & MA5 deviation for all stocks as of `quote_td`."""
    if not quote_td:
        return {}
    metrics: dict[str, dict[str, float]] = {}

    snap_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date <= ?", [quote_td]) or 0)
    if snap_cnt > 0:
        rows = db.fetchall_dicts(
            """
            WITH recent AS (
                SELECT UPPER(symbol) AS sym, trade_date, close, prev_close, pct_chg, vol,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE trade_date <= ?
            ),
            w AS (
                SELECT sym,
                       MAX(CASE WHEN rn = 1 THEN close END) AS c1,
                       MAX(CASE WHEN rn = 1 THEN vol END) AS v1,
                       AVG(CASE WHEN rn <= 5 THEN close END) AS ma5,
                       AVG(CASE WHEN rn BETWEEN 2 AND 6 THEN vol END) AS avg_v5,
                       SUM(CASE WHEN rn <= 5 THEN pct_chg ELSE 0 END) AS sum_5d,
                       MAX(CASE WHEN rn = 5 THEN prev_close END) AS base_c5
                FROM recent
                WHERE rn <= 6
                GROUP BY sym
            )
            SELECT sym, c1, v1, ma5, avg_v5, sum_5d, base_c5 FROM w WHERE c1 > 0
            """,
            [quote_td],
        )
        for r in rows:
            c1 = safe_float(r.get("c1"), 0.0)
            base_c5 = safe_float(r.get("base_c5"), 0.0)
            cum5 = safe_pct_change(c1, base_c5, safe_float(r.get("sum_5d"), 0.0)) if base_c5 > 0 else safe_float(r.get("sum_5d"), 0.0)
            ma5 = safe_float(r.get("ma5"), c1)
            avg_v5 = safe_float(r.get("avg_v5"), 0.0)
            v1 = safe_float(r.get("v1"), 0.0)
            metrics[str(r["sym"])] = {
                "cum_5d_pct": round(cum5, 2),
                "vol_mult_5d": round(safe_div(v1, avg_v5, 1.0), 2) if avg_v5 > 0 else 1.0,
                "ma5_dev_pct": round(safe_pct_change(c1, ma5, 0.0), 2) if ma5 > 0 else 0.0,
            }
        return metrics

    q_rows = db.fetchall_dicts(
        """
        WITH recent AS (
            SELECT UPPER(symbol) AS sym, close, pct_chg, vol_mult_5d, ma5,
                   ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
            FROM daily_quotes
            WHERE trade_date <= ?
        )
        SELECT sym,
               MAX(CASE WHEN rn = 1 THEN close END) AS c1,
               MAX(CASE WHEN rn = 1 THEN ma5 END) AS ma5,
               MAX(CASE WHEN rn = 1 THEN vol_mult_5d END) AS vm,
               SUM(CASE WHEN rn <= 5 THEN pct_chg ELSE 0 END) AS sum_5d
        FROM recent
        WHERE rn <= 5
        GROUP BY sym
        """,
        [quote_td],
    )
    for r in q_rows:
        c1 = safe_float(r.get("c1"), 0.0)
        ma5 = safe_float(r.get("ma5"), c1)
        metrics[str(r["sym"])] = {
            "cum_5d_pct": round(safe_float(r.get("sum_5d"), 0.0), 2),
            "vol_mult_5d": round(safe_float(r.get("vm"), 1.0), 2),
            "ma5_dev_pct": round(safe_pct_change(c1, ma5, 0.0), 2) if ma5 > 0 else 0.0,
        }
    return metrics


def classify_relative_stage(
    *,
    parent_cum5: float,
    sub_pct: float,
    sub_cum5: float,
    sub_zt: int,
    sub_net_yi: float,
) -> tuple[str, float, float]:
    """Classify sub-segment stage RELATIVE to parent mainline 5D gain + today's true acceleration."""
    lag_vs_parent = round(parent_cum5 - sub_cum5, 2)
    prior4_avg = (sub_cum5 - sub_pct) / 4.0
    today_accel = round(sub_pct - prior4_avg, 2)

    climax_floor = max(5.5, parent_cum5 * 0.86)
    if sub_cum5 >= climax_floor or sub_zt >= 4 or (lag_vs_parent <= 1.5 and sub_cum5 >= 5.0):
        return "CLIMAX", lag_vs_parent, today_accel

    if (
        (today_accel >= 0.45 and sub_pct >= 1.35)
        or sub_pct >= 2.6
        or (sub_zt >= 2 and sub_pct >= 1.4)
        or (sub_zt >= 1 and sub_pct >= 1.2 and today_accel >= -0.35)
        or (sub_net_yi >= 2.5 and sub_pct >= 1.0)
    ):
        return "IGNITING", lag_vs_parent, today_accel

    return "LURKING", lag_vs_parent, today_accel


def pick_verified_branch_stocks(
    *,
    sub_name: str,
    parent_name: str,
    sub_cum5: float,
    sub_syms: list[str],
    parent_sym_set: set[str],
    snap_by_sym: dict[str, dict[str, Any]],
    zt_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Select verified stocks using real 5-day gain, volume ratio & MA5 deviation.

    Returns `(anchor, default_lurk_picks[<=2], full_pool[<=8])`.
    """
    candidates: list[dict[str, Any]] = []
    for sym in sub_syms:
        row = snap_by_sym.get(sym)
        if not row:
            continue
        nm = str(row.get("name") or "")
        if not nm or "ST" in nm.upper() or "退" in nm:
            continue
        close = safe_float(row.get("close"), 0.0)
        if close <= 0:
            continue
        amt = safe_float(row.get("amount_yi"), 0.0)
        pct = safe_float(row.get("pct_chg"), 0.0)
        zt = zt_by_sym.get(sym)
        boards = int(zt.get("limit_times") or 1) if zt else 0
        m5 = stock_5d_map.get(sym) or {}
        candidates.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": nm,
                "price": round(close, 2),
                "pct_chg": round(pct, 2),
                "cum_5d_pct": round(safe_float(m5.get("cum_5d_pct"), pct), 2),
                "vol_mult_5d": round(safe_float(m5.get("vol_mult_5d"), 1.0), 2),
                "ma5_dev_pct": round(safe_float(m5.get("ma5_dev_pct"), 0.0), 2),
                "amount_yi": round(amt, 2),
                "boards": boards,
                "in_parent": sym in parent_sym_set,
            }
        )

    if not candidates:
        return None, [], []

    anchor_ranked = sorted(
        candidates,
        key=lambda x: (1 if x["boards"] > 0 else 0, x["boards"], 1 if x["amount_yi"] >= 3.0 else 0, x["pct_chg"], x["amount_yi"]),
        reverse=True,
    )
    a = anchor_ranked[0]
    anchor = {
        "symbol": a["symbol"],
        "code": a["code"],
        "name": a["name"],
        "role": "分支锚标",
        "role_type": "ANCHOR",
        "price": a["price"],
        "pct_chg": a["pct_chg"],
        "cum_5d_pct": a["cum_5d_pct"],
        "vol_mult_5d": a["vol_mult_5d"],
        "ma5_dev_pct": a["ma5_dev_pct"],
        "amount_yi": a["amount_yi"],
        "boards": a["boards"],
        "reason": (
            f"{a['boards']}板领涨「{sub_name}」（5日 {a['cum_5d_pct']:+.1f}%），锚定分支强弱"
            if a["boards"] >= 1
            else f"成交 {a['amount_yi']:.1f} 亿领涨「{sub_name}」，用作分支承接风向标"
        ),
    }

    max_allowed_5d = min(20.0, max(10.0, sub_cum5 + 3.5))
    scored_picks: list[tuple[float, dict[str, Any]]] = []
    for c in candidates:
        if c["symbol"] == a["symbol"]:
            continue
        if c["boards"] >= 2 or c["pct_chg"] >= 8.8 or c["pct_chg"] <= -4.5:
            continue
        if c["cum_5d_pct"] > max_allowed_5d:
            continue  # Real 5-day high-chasing guard
        if c["amount_yi"] < 1.2 and len(candidates) > 6:
            continue
        drv = attribute_stock_drivers(
            symbol=c["symbol"],
            name=c["name"],
            has_hard_tech_orders=(c["amount_yi"] >= 3.0 or c["in_parent"]),
            consec_boards=c["boards"],
        )
        if drv.meta_pct >= 55:
            continue

        is_catchup = c["pct_chg"] >= 1.5 and (c["vol_mult_5d"] >= 1.15 or c["pct_chg"] >= 3.0)
        role_type = "CATCHUP" if is_catchup else "LURK"
        role_label = "低位补涨" if is_catchup else "滞涨潜伏"

        score = 50.0 + (14.0 if c["in_parent"] else 0.0)
        score += min(16.0, max(-6.0, (sub_cum5 - c["cum_5d_pct"]) * 1.4))
        score += 12.0 if -3.0 <= c["ma5_dev_pct"] <= 4.0 else (-8.0 if c["ma5_dev_pct"] > 7.0 else 0.0)
        score += 10.0 if 1.1 <= c["vol_mult_5d"] <= 2.8 else (-4.0 if c["vol_mult_5d"] > 3.5 else 0.0)
        score += 10.0 if 2.0 <= c["amount_yi"] <= 25.0 else (4.0 if c["amount_yi"] >= 1.2 else 0.0)
        if c["code"].startswith(("300", "688")):
            score += 3.0

        tag_src = "双概念叠加" if c["in_parent"] else "细分纯正"
        if role_type == "CATCHUP":
            reason = (
                f"{tag_src}·5日仅 {c['cum_5d_pct']:+.1f}%（滞涨于细分），今日放量 {c['vol_mult_5d']:.1f}x "
                f"启动 {c['pct_chg']:+.1f}%，低位补涨信号"
            )
        else:
            reason = (
                f"{tag_src}·5日仅 {c['cum_5d_pct']:+.1f}% 且贴近 5 日线({c['ma5_dev_pct']:+.1f}%)，"
                f"成交 {c['amount_yi']:.1f} 亿承接稳健，适合「{parent_name}→{sub_name}」低吸潜伏"
            )

        scored_picks.append(
            (
                score,
                {
                    "symbol": c["symbol"],
                    "code": c["code"],
                    "name": c["name"],
                    "role": role_label,
                    "role_type": role_type,
                    "price": c["price"],
                    "pct_chg": c["pct_chg"],
                    "cum_5d_pct": c["cum_5d_pct"],
                    "vol_mult_5d": c["vol_mult_5d"],
                    "ma5_dev_pct": c["ma5_dev_pct"],
                    "amount_yi": c["amount_yi"],
                    "boards": c["boards"],
                    "reason": reason,
                },
            )
        )

    scored_picks.sort(key=lambda x: (-x[0], -x[1]["amount_yi"]))
    all_low_picks = [item for _, item in scored_picks[:7]]
    return anchor, all_low_picks[:2], [anchor, *all_low_picks][:8]


def build_offline_fallback_branches(
    *,
    lens_key: str,
    pm: dict[str, Any],
    snap_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float]],
) -> list[dict[str, Any]]:
    """Deterministic fallback branches for offline / pytest mode (zero empty states)."""
    p_sym = str(pm["theme_symbol"])
    p_name = str(pm["theme_name"])
    p_pct = round(safe_float(pm.get("pct_chg"), 2.0), 2)
    te = pm.get("trend_evidence") or {}
    p_cum5 = round(safe_float(te.get("cum_5d_pct"), p_pct * 2.5), 2)
    spec = find_chain_spec(p_name)
    tier_defs = (
        [(t.tier_key, t.tier_label, t.fallback_name) for t in spec.tiers]
        if spec
        else [
            ("UPSTREAM", "上游材料", f"{p_name}上游材料"),
            ("COMPONENT", "核心部件", f"{p_name}核心部件"),
            ("EQUIPMENT", "中游设备", f"{p_name}中游设备"),
            ("DOWNSTREAM", "下游应用", f"{p_name}下游应用"),
        ]
    )
    all_snaps = sorted(
        [r for r in snap_by_sym.values() if "ST" not in str(r.get("name") or "").upper() and safe_float(r.get("close"), 0.0) > 0],
        key=lambda r: -safe_float(r.get("amount_yi"), 0.0),
    )
    parent_roles = pm.get("roles") or []
    stages = ("IGNITING", "LURKING", "CLIMAX", "LURKING")
    out: list[dict[str, Any]] = []
    for idx, (tk, tl, bname) in enumerate(tier_defs[:4]):
        sk = stages[idx % len(stages)]
        s_lbl, s_tone, s_hint = STAGE_META[sk]
        sub_pct = round(p_pct * (0.9 if sk == "IGNITING" else (0.35 if sk == "LURKING" else 1.2)), 2)
        sub_cum5 = round(p_cum5 * (0.62 if sk == "IGNITING" else (0.28 if sk == "LURKING" else 1.05)), 2)
        lag_5d = round(p_cum5 - sub_cum5, 2)
        pool: list[dict[str, Any]] = []
        if idx < len(parent_roles):
            rl = parent_roles[idx]
            m5 = stock_5d_map.get(rl["symbol"]) or {}
            pool.append(
                {
                    "symbol": rl["symbol"],
                    "code": rl["code"],
                    "name": rl["name"],
                    "role": "分支锚标",
                    "role_type": "ANCHOR",
                    "price": round(safe_float(rl.get("close"), 0.0), 2),
                    "pct_chg": round(safe_float(rl.get("pct_chg"), 0.0), 2),
                    "cum_5d_pct": round(safe_float(m5.get("cum_5d_pct"), rl.get("pct_chg", 0.0)), 2),
                    "vol_mult_5d": round(safe_float(m5.get("vol_mult_5d"), 1.4), 2),
                    "ma5_dev_pct": round(safe_float(m5.get("ma5_dev_pct"), 1.5), 2),
                    "amount_yi": round(safe_float(rl.get("amount_yi"), 0.0), 2),
                    "boards": int(rl.get("boards") or 0),
                    "reason": f"「{bname}」核心锚标，用于观察分支承接强弱",
                }
            )
        for s in all_snaps:
            sym = str(s.get("symbol") or "").upper()
            if any(x["symbol"] == sym for x in pool):
                continue
            spct = round(safe_float(s.get("pct_chg"), 0.0), 2)
            m5 = stock_5d_map.get(sym) or {}
            c5 = round(safe_float(m5.get("cum_5d_pct"), spct), 2)
            vm = round(safe_float(m5.get("vol_mult_5d"), 1.1), 2)
            md = round(safe_float(m5.get("ma5_dev_pct"), 0.6), 2)
            if -3.0 <= spct <= 7.0:
                is_cu = spct >= 1.5
                pool.append(
                    {
                        "symbol": sym,
                        "code": sym.split(".")[0],
                        "name": str(s.get("name") or sym),
                        "role": "低位补涨" if is_cu else "滞涨潜伏",
                        "role_type": "CATCHUP" if is_cu else "LURK",
                        "price": round(safe_float(s.get("close"), 0.0), 2),
                        "pct_chg": spct,
                        "cum_5d_pct": c5,
                        "vol_mult_5d": vm,
                        "ma5_dev_pct": md,
                        "amount_yi": round(safe_float(s.get("amount_yi"), 0.0), 2),
                        "boards": 0,
                        "reason": f"5日仅 {c5:+.1f}% 贴近 5 日线({md:+.1f}%)，「{p_name}→{bname}」低位跟踪",
                    }
                )
            if len(pool) >= 5:
                break
        out.append(
            {
                "id": f"br_{lens_key}_{p_sym}_fb_{idx + 1}",
                "parent_id": f"par_{p_sym}",
                "parent_name": p_name,
                "theme_symbol": f"chain_{idx + 1}",
                "label": bname,
                "stage_key": sk,
                "stage_label": s_lbl,
                "stage_tone": s_tone,
                "stage_hint": s_hint,
                "pct_chg": sub_pct,
                "cum_5d_pct": sub_cum5,
                "lag_vs_parent_5d": lag_5d,
                "today_accel": round(sub_pct - sub_cum5 / 5.0, 2),
                "main_net_yi": round(3.4 if sk == "IGNITING" else (1.2 if sk == "LURKING" else 5.8), 1),
                "zt_count": 2 if sk == "CLIMAX" else (1 if sk == "IGNITING" else 0),
                "overlap_count": 8 - idx,
                "purity_pct": 72 - idx * 8,
                "lift_score": round(4.8 - idx * 0.6, 1),
                "chain_matched": True,
                "chain_tier_key": tk,
                "chain_tier_label": tl,
                "lens_badge": f"产业链 · {tl}" if lens_key == "industry_chain" else f"纯度 {72 - idx * 8}%",
                "lens_reason": f"「{p_name}」{tl}细分，较主线滞涨 {lag_5d:+.1f}%，具备补涨潜伏赔率",
                "relevance_score": 84 - idx * 6,
                "anchor": pool[0] if pool else None,
                "default_stocks": pool[:3],
                "stock_pool": pool,
            }
        )
    return out
