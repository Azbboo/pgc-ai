"""Offline / seeded fallback board ladder & capital flow builder."""

from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def empty_board_ladder(trade_date: str) -> dict[str, Any]:
    return {
        "trade_date": trade_date, "ladder_tiers": [], "evo_dates": [], "evo_matrix": [],
        "sankey": {"nodes": [], "links": []},
        "treemap": {"name": "暂无当日数据", "children": []},
    }


def build_fallback_board_ladder(db: DuckDBClient, trade_date: str) -> dict[str, Any]:
    if not get_settings().allow_market_demo_seed():
        return empty_board_ladder(trade_date)
    today_rows = db.fetchall_dicts(
        """
        SELECT symbol, name, theme_id, theme_name, board_count, tier_role,
               drv_class, drv_label, seal_time, seal_amount_yi, pct_chg,
               turnover_yi, promotion_status, note
        FROM echelon_ladder_daily
        WHERE trade_date = ?
        ORDER BY board_count DESC, pct_chg DESC
        """,
        [trade_date],
    )

    tiers_map: dict[str, list[dict[str, Any]]] = {}
    for r in today_rows:
        bc = int(r["board_count"])
        role = str(r["tier_role"])
        if role == "BROKEN" or r["promotion_status"] in ("BROKEN", "ELIMINATED"):
            bucket = "断板/退潮淘汰区"
        elif bc >= 5:
            bucket = f"{bc}板 · 空间高度标杆"
        elif bc >= 2:
            bucket = f"{bc}板 · 中位身位梯队"
        elif bc == 1:
            bucket = "1板 · 早盘先手首板"
        else:
            bucket = "趋势容量核心中军"
        tiers_map.setdefault(bucket, []).append(
            {
                "symbol": str(r["symbol"]),
                "name": str(r["name"]),
                "theme_id": str(r["theme_id"]),
                "theme_name": str(r["theme_name"]),
                "board_count": bc,
                "tier_role": role,
                "drv_class": str(r["drv_class"]),
                "drv_label": str(r["drv_label"]),
                "seal_time": str(r.get("seal_time") or "—"),
                "seal_amount_yi": round(safe_float(r.get("seal_amount_yi"), 0.0), 2),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "turnover_yi": round(safe_float(r.get("turnover_yi"), 0.0), 1),
                "promotion_status": str(r["promotion_status"]),
                "note": str(r.get("note") or ""),
            }
        )

    ladder_tiers = [{"tier_label": k, "stocks": v} for k, v in tiers_map.items()]
    dates_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT trade_date
        FROM echelon_ladder_daily
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 5
        """,
        [trade_date],
    )
    evo_dates = sorted(str(r["trade_date"]) for r in dates_rows)
    evo_matrix: list[dict[str, Any]] = []
    if evo_dates:
        placeholders = ",".join(["?"] * len(evo_dates))
        evo_rows = db.fetchall_dicts(
            f"""
            SELECT trade_date, symbol, name, theme_name, board_count, drv_class,
                   drv_label, promotion_status, pct_chg
            FROM echelon_ladder_daily
            WHERE trade_date IN ({placeholders})
            ORDER BY trade_date ASC
            """,
            evo_dates,
        )
        by_sym: dict[str, dict[str, Any]] = {}
        for r in evo_rows:
            sym = str(r["symbol"])
            if sym not in by_sym:
                by_sym[sym] = {
                    "symbol": sym,
                    "name": str(r["name"]),
                    "theme_name": str(r["theme_name"]),
                    "drv_class": str(r["drv_class"]),
                    "drv_label": str(r["drv_label"]),
                    "max_boards": 0,
                    "timeline": {},
                }
            bc = int(r["board_count"])
            by_sym[sym]["max_boards"] = max(by_sym[sym]["max_boards"], bc)
            by_sym[sym]["timeline"][str(r["trade_date"])] = {
                "board_count": bc,
                "status": str(r["promotion_status"]),
                "pct_chg": round(safe_float(r["pct_chg"]), 2),
            }
        for item in sorted(by_sym.values(), key=lambda x: (-x["max_boards"], x["drv_class"])):
            evo_matrix.append(
                {
                    "symbol": item["symbol"],
                    "name": item["name"],
                    "theme_name": item["theme_name"],
                    "drv_class": item["drv_class"],
                    "drv_label": item["drv_label"],
                    "days": [
                        item["timeline"].get(d, {"board_count": 0, "status": "NONE", "pct_chg": 0.0})
                        for d in evo_dates
                    ],
                }
            )

    sankey_nodes = [
        {"id": "src_meta", "label": "玄学抱团抽血出逃", "col": 0, "tone": "purple"},
        {"id": "src_inst", "label": "机构/北向增量回补", "col": 0, "tone": "optic"},
        {"id": "src_retail", "label": "活跃游资接力资金", "col": 0, "tone": "gold"},
        {"id": "thm_chip", "label": "芯片半导体 (+186亿)", "col": 1, "tone": "up"},
        {"id": "thm_huawei", "label": "华为智算 (+143亿)", "col": 1, "tone": "up"},
        {"id": "thm_cpo", "label": "光模块算力 (+129亿)", "col": 1, "tone": "up"},
        {"id": "thm_robot", "label": "人形机器人 (+96亿)", "col": 1, "tone": "gold"},
        {"id": "stk_688256", "label": "寒武纪 688256", "symbol": "688256.SH", "col": 2, "tone": "up"},
        {"id": "stk_688981", "label": "中芯国际 688981", "symbol": "688981.SH", "col": 2, "tone": "up"},
        {"id": "stk_600410", "label": "华胜天成 600410", "symbol": "600410.SH", "col": 2, "tone": "up"},
        {"id": "stk_300502", "label": "新易盛 300502", "symbol": "300502.SZ", "col": 2, "tone": "up"},
        {"id": "stk_603960", "label": "克来机电 603960", "symbol": "603960.SH", "col": 2, "tone": "gold"},
        {"id": "stk_002050", "label": "三花智控 002050", "symbol": "002050.SZ", "col": 2, "tone": "up"},
    ]
    sankey_links = [
        {"source": "src_meta", "target": "thm_huawei", "value": 46},
        {"source": "src_meta", "target": "thm_robot", "value": 38},
        {"source": "src_inst", "target": "thm_chip", "value": 135},
        {"source": "src_inst", "target": "thm_cpo", "value": 98},
        {"source": "src_inst", "target": "thm_robot", "value": 42},
        {"source": "src_retail", "target": "thm_chip", "value": 51},
        {"source": "src_retail", "target": "thm_huawei", "value": 97},
        {"source": "src_retail", "target": "thm_cpo", "value": 31},
        {"source": "src_retail", "target": "thm_robot", "value": 16},
        {"source": "thm_chip", "target": "stk_688256", "value": 96},
        {"source": "thm_chip", "target": "stk_688981", "value": 90},
        {"source": "thm_huawei", "target": "stk_600410", "value": 143},
        {"source": "thm_cpo", "target": "stk_300502", "value": 129},
        {"source": "thm_robot", "target": "stk_603960", "value": 38},
        {"source": "thm_robot", "target": "stk_002050", "value": 58},
    ]

    theme_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi
        FROM theme_rotation_daily
        WHERE trade_date = ?
        """,
        [trade_date],
    )
    by_theme_stocks: dict[str, list[dict[str, Any]]] = {}
    for r in today_rows:
        by_theme_stocks.setdefault(str(r["theme_id"]), []).append(
            {
                "name": str(r["name"]),
                "symbol": str(r["symbol"]),
                "value": max(8.0, round(safe_float(r.get("turnover_yi"), 12.0), 1)),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "drv_class": str(r["drv_class"]),
            }
        )

    treemap_children = []
    for tr in theme_rows:
        tid = str(tr["theme_id"])
        children = by_theme_stocks.get(tid, [])
        if not children:
            children = [
                {
                    "name": str(tr["theme_name"]),
                    "symbol": "",
                    "value": max(15.0, abs(safe_float(tr["net_inflow_yi"], 20.0))),
                    "pct_chg": round(safe_float(tr["sector_gain_pct"], 0.0), 2),
                    "drv_class": "meta" if tid == "META_EBB" else "hard",
                }
            ]
        treemap_children.append(
            {
                "name": str(tr["theme_name"]),
                "theme_id": tid,
                "gain_pct": round(safe_float(tr["sector_gain_pct"], 0.0), 2),
                "children": children,
            }
        )

    return {
        "trade_date": trade_date,
        "ladder_tiers": ladder_tiers,
        "evo_dates": [{"iso": d, "mmdd": d[5:]} for d in evo_dates],
        "evo_matrix": evo_matrix,
        "sankey": {"nodes": sankey_nodes, "links": sankey_links},
        "treemap": {"name": "全A核心主线成交版图", "children": treemap_children},
    }
