"""5-Day Stock Metrics, Relative Stage Classifier & Verified Ambush Stock Picker for Diffusion Engine.

Ensures every stock recommendation in the Diffusion Map is backed by real 5-day cumulative gain,
5-day volume multiple, and MA5 deviation from DuckDB so high-chasing stocks are never mislabeled
as low-position ambush targets.
"""

from __future__ import annotations

from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

from .stock_windows import Metrics, load_stock_windows

STAGE_META: dict[str, tuple[str, str, str]] = {
    "IGNITING": ("今日刚初动", "gold", "当日涨幅或成交活跃度提高，待后续行情验证"),
    "LURKING": ("低位待轮动", "optic", "与主线的近五日表现存在差距，关注成交变化"),
    "CLIMAX": ("已高潮前排", "up", "相对涨幅较大，需核对成交与涨停家数"),
}

LENS_META: list[dict[str, str]] = [
    {
        "key": "relative_lag",
        "label": "相对滞涨埋伏",
        "desc": "按超额纯度剔除伪关联，用相对母主线 5 日滞涨差 + 今日加速度筛选补涨与潜伏细分",
    },
    {
        "key": "leader_spillover",
        "label": "龙头属性外溢",
        "desc": "锁定母主线涨停前排的第二属性标签，捕捉刚被龙头带出新首板/20cm 大阳的外溢细分",
    },
    {
        "key": "industry_chain",
        "label": "产业链上下游",
        "desc": "沿「上游材料 ➔ 核心部件 ➔ 中游设备 ➔ 下游应用」四层产业链全景排布补涨顺序",
    },
]


def load_stock_5d_metrics(db: DuckDBClient, quote_td: str) -> Metrics:
    return load_stock_windows(db, quote_td)


def classify_relative_stage(
    *,
    parent_cum5: float,
    sub_pct: float,
    sub_cum5: float,
    sub_zt: int,
    sub_net_yi: float | None,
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
        or (sub_net_yi is not None and sub_net_yi >= 2.5 and sub_pct >= 1.0)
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
    stock_5d_map: Metrics,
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
        if not all(m5.get(k) is not None for k in ("cum_5d_pct", "vol_mult_5d", "ma5_dev_pct")):
            continue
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
        key=lambda x: (
            1 if x["boards"] > 0 else 0,
            x["boards"],
            1 if x["amount_yi"] >= 3.0 else 0,
            x["pct_chg"],
            x["amount_yi"],
        ),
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
