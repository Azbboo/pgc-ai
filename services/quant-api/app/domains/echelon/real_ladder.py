"""Real-data board ladder, 5-day evolution, capital Sankey & sector turnover heatmap builder."""

from __future__ import annotations

from typing import Any

from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.engines.driver_attribution import attribute_stock_drivers
from app.services.market_data_service import fmt_hhmm
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def build_real_board_ladder(
    db: DuckDBClient,
    req_date: str,
    *,
    sector_sort: str = "turnover",
) -> dict[str, Any]:
    """Build board ladder, 5-day evolution, capital flow & sector map from limit_pool_history + screener_daily_snapshot."""
    avail_dates = [
        str(r["trade_date"])
        for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM limit_pool_history ORDER BY trade_date DESC LIMIT 10")
    ]
    target_td = req_date if req_date in avail_dates else avail_dates[0]

    rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
               lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
               COALESCE(d.industry, '综合板块') AS industry
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ?
          AND lp.limit_type = 'u'
          AND UPPER(lp.name) NOT LIKE '%ST%'
          AND lp.name NOT LIKE '%退%'
        ORDER BY lp.is_break ASC, lp.limit_times DESC, lp.first_time ASC, lp.fd_amount_yi DESC
        """,
        [target_td],
    )

    tiers_map: dict[str, list[dict[str, Any]]] = {}
    first_board_early_cnt = 0
    broken_cnt = 0

    for r in rows:
        sym = str(r["symbol"])
        name = str(r["name"])
        ind = str(r["industry"])
        bc = int(r.get("limit_times") or 1)
        is_brk = bool(r.get("is_break"))
        ftime = fmt_hhmm(str(r.get("first_time") or "")) or "—"
        fd_yi = round(safe_float(r.get("fd_amount_yi"), 0.0), 2)
        amt_yi = round(safe_float(r.get("amount_yi"), 0.0), 1)
        pct = round(safe_float(r.get("pct_chg"), 0.0), 2)
        open_t = int(r.get("open_times") or 0)

        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(amt_yi >= 8.0), consec_boards=bc)
        if drv.meta_pct >= 50:
            drv_class, drv_label = "meta", "情绪/玄学偏重"
        elif drv.fund_pct >= 50:
            drv_class, drv_label = "hard", "主线景气驱动"
        else:
            drv_class, drv_label = "hybrid", "趋势+题材共振"

        if is_brk:
            if broken_cnt >= 10:
                continue
            broken_cnt += 1
            bucket = "炸板/分歧警示区"
            tier_role = "BROKEN"
            prom_status = "BROKEN"
            note = f"盘中曾封板但收盘未封住，成交 {amt_yi:.1f} 亿，次日谨防低开核按钮。"
        elif bc >= 5:
            bucket = f"{bc}板 · 空间高度标杆"
            tier_role = "HIGH_LEADER"
            prom_status = "PROMOTED"
            note = f"{ftime} 首封，封单 {fd_yi:.2f} 亿，炸板 {open_t} 次，全场连板高度风向标。"
        elif bc >= 2:
            bucket = f"{bc}板 · 连板身位梯队"
            tier_role = "MID_TIER"
            prom_status = "PROMOTED"
            note = f"{ftime} 上板，封单 {fd_yi:.2f} 亿，成交 {amt_yi:.1f} 亿，观察明日晋级承接。"
        else:
            if first_board_early_cnt >= 16:
                continue
            first_board_early_cnt += 1
            bucket = "1板 · 早盘先手首板"
            tier_role = "FIRST_BOARD"
            prom_status = "PROMOTED"
            note = f"{ftime} 封板，封单 {fd_yi:.2f} 亿，炸板 {open_t} 次，所属「{ind}」。"

        tiers_map.setdefault(bucket, []).append(
            {
                "symbol": sym,
                "name": name,
                "theme_id": ind,
                "theme_name": ind,
                "board_count": 0 if is_brk else bc,
                "tier_role": tier_role,
                "drv_class": drv_class,
                "drv_label": drv_label,
                "seal_time": ftime,
                "seal_amount_yi": fd_yi,
                "pct_chg": pct,
                "turnover_yi": amt_yi,
                "promotion_status": prom_status,
                "note": note,
            }
        )

    ladder_tiers = [{"tier_label": k, "stocks": v} for k, v in tiers_map.items()]
    evo_dates = sorted([d for d in avail_dates if d <= target_td])[-5:]
    evo_matrix = _build_real_evo_matrix(db, evo_dates)
    sankey, treemap_children = _build_real_flow_and_treemap(db, target_td, sector_sort=sector_sort)
    treemap_title = "全市场板块共振热力版图" if sector_sort == "resonance" else "全市场热门行业成交版图"

    return {
        "trade_date": target_td,
        "sector_sort": sector_sort,
        "ladder_tiers": ladder_tiers,
        "evo_dates": [{"iso": d, "mmdd": d[5:]} for d in evo_dates],
        "evo_matrix": evo_matrix,
        "sankey": sankey,
        "treemap": {"name": treemap_title, "children": treemap_children},
    }


def _build_real_evo_matrix(db: DuckDBClient, evo_dates: list[str]) -> list[dict[str, Any]]:
    if not evo_dates:
        return []
    placeholders = ",".join(["?"] * len(evo_dates))
    evo_rows = db.fetchall_dicts(
        f"""
        SELECT lp.trade_date, lp.symbol, lp.name, lp.is_break, lp.limit_times, lp.pct_chg,
               COALESCE(d.industry, '综合板块') AS industry
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date IN ({placeholders})
          AND lp.limit_type = 'u'
          AND UPPER(lp.name) NOT LIKE '%ST%'
        ORDER BY lp.trade_date ASC
        """,
        evo_dates,
    )
    by_sym: dict[str, dict[str, Any]] = {}
    for r in evo_rows:
        sym = str(r["symbol"])
        name = str(r["name"])
        ind = str(r["industry"])
        is_brk = bool(r.get("is_break"))
        bc = 0 if is_brk else int(r.get("limit_times") or 1)
        if sym not in by_sym:
            drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=True, consec_boards=bc)
            dc = "meta" if drv.meta_pct >= 50 else ("hard" if drv.fund_pct >= 50 else "hybrid")
            dl = "情绪/玄学偏重" if dc == "meta" else ("主线景气" if dc == "hard" else "趋势共振")
            by_sym[sym] = {
                "symbol": sym,
                "name": name,
                "theme_name": ind,
                "drv_class": dc,
                "drv_label": dl,
                "max_boards": 0,
                "timeline": {},
            }
        by_sym[sym]["max_boards"] = max(by_sym[sym]["max_boards"], bc)
        by_sym[sym]["timeline"][str(r["trade_date"])] = {
            "board_count": bc,
            "status": "BROKEN" if is_brk else "PROMOTED",
            "pct_chg": round(safe_float(r["pct_chg"]), 2),
        }

    top_evo = [x for x in by_sym.values() if x["max_boards"] >= 2]
    top_evo.sort(key=lambda x: (-x["max_boards"], -len(x["timeline"])))
    return [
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
        for item in top_evo[:16]
    ]


def _build_real_flow_and_treemap(
    db: DuckDBClient,
    target_td: str,
    *,
    sector_sort: str = "turnover",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ind_rows: list[dict[str, Any]] = []
    if sector_sort == "resonance":
        try:
            res_board = get_dual_engine_sector_board(db, level="INDUSTRY", trade_date=target_td, sort_by="resonance", limit=8)
            for s in res_board.get("sectors") or []:
                ind_rows.append(
                    {
                        "ind": str(s["sector_name"]),
                        "stock_cnt": int(s.get("member_count") or 0),
                        "total_amt": safe_float(s.get("amount_yi"), 10.0),
                        "avg_pct": safe_float(s.get("avg_pct"), 0.0),
                    }
                )
        except Exception:
            ind_rows = []
    if not ind_rows:
        ind_rows = db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '其他') AS ind,
                   COUNT(*) AS stock_cnt,
                   SUM(s.amount_yi) AS total_amt,
                   AVG(s.pct_chg) AS avg_pct
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ?
              AND d.industry IS NOT NULL AND d.industry != ''
              AND UPPER(s.name) NOT LIKE '%ST%'
            GROUP BY ind
            HAVING COUNT(*) >= 5
            ORDER BY total_amt DESC
            LIMIT 8
            """,
            [target_td],
        )

    zt_amt_by_ind = {
        str(r["ind"]): safe_float(r.get("zt_amt"), 0.0)
        for r in db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '其他') AS ind,
                   COALESCE(SUM(s.amount_yi), 0.0) AS zt_amt
            FROM screener_daily_snapshot s
            JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            JOIN limit_pool_history lp
              ON lp.trade_date = s.trade_date AND UPPER(lp.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND lp.limit_type = 'u' AND lp.is_break = FALSE
              AND UPPER(s.name) NOT LIKE '%ST%'
            GROUP BY ind
            """,
            [target_td],
        )
    }
    core_amt_by_ind = {
        str(r["ind"]): safe_float(r.get("core_amt"), 0.0)
        for r in db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '其他') AS ind,
                   COALESCE(SUM(s.amount_yi), 0.0) AS core_amt
            FROM screener_daily_snapshot s
            JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND s.amount_yi >= 8.0 AND s.pct_chg > 0
              AND UPPER(s.name) NOT LIKE '%ST%'
            GROUP BY ind
            """,
            [target_td],
        )
    }

    treemap_children: list[dict[str, Any]] = []
    sankey_nodes: list[dict[str, Any]] = [
        {"id": "src_main", "label": "大资金主线配置", "col": 0, "tone": "optic"},
        {"id": "src_hot", "label": "活跃游资连板合力", "col": 0, "tone": "gold"},
        {"id": "src_rot", "label": "场内轮动切换资金", "col": 0, "tone": "purple"},
    ]
    sankey_links: list[dict[str, Any]] = []

    for idx, ir in enumerate(ind_rows):
        ind_name = str(ir["ind"])
        total_amt = round(safe_float(ir["total_amt"], 10.0), 1)
        avg_pct = round(safe_float(ir["avg_pct"], 0.0), 2)

        top_stks = db.fetchall_dicts(
            """
            SELECT s.symbol, s.name, s.amount_yi, s.pct_chg
            FROM screener_daily_snapshot s
            JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND d.industry = ? AND UPPER(s.name) NOT LIKE '%ST%'
            ORDER BY s.amount_yi DESC
            LIMIT 5
            """,
            [target_td, ind_name],
        )
        children = [
            {
                "name": str(st["name"]),
                "symbol": str(st["symbol"]),
                "value": max(3.0, round(safe_float(st["amount_yi"], 5.0), 1)),
                "pct_chg": round(safe_float(st["pct_chg"], 0.0), 2),
                "drv_class": "hard" if safe_float(st["pct_chg"]) >= 0 else "meta",
            }
            for st in top_stks
        ]
        if children:
            treemap_children.append(
                {
                    "name": ind_name,
                    "theme_id": ind_name,
                    "gain_pct": avg_pct,
                    "children": children,
                }
            )

        if idx < 4 and top_stks:
            tid = f"thm_{idx}"
            sankey_nodes.append(
                {
                    "id": tid,
                    "label": f"{ind_name} ({total_amt:.0f}亿)",
                    "col": 1,
                    "tone": "up" if avg_pct >= 0 else "gold",
                }
            )
            hot_raw = min(total_amt, max(0.0, zt_amt_by_ind.get(ind_name, 0.0)))
            core_raw = max(0.0, core_amt_by_ind.get(ind_name, 0.0) - hot_raw * 0.5)
            main_raw = min(max(0.0, total_amt - hot_raw), core_raw)
            rot_raw = max(0.0, total_amt - hot_raw - main_raw)
            bucket_total = max(1, int(round(total_amt)))
            denom = main_raw + hot_raw + rot_raw
            if denom <= 0:
                main_v, hot_v, rot_v = bucket_total, 0, 0
            else:
                main_v = int(round(bucket_total * (main_raw / denom)))
                hot_v = int(round(bucket_total * (hot_raw / denom)))
                rot_v = max(0, bucket_total - main_v - hot_v)
                if main_v + hot_v > bucket_total:
                    overflow = main_v + hot_v - bucket_total
                    if main_v >= overflow:
                        main_v -= overflow
                    else:
                        hot_v = max(0, hot_v - (overflow - main_v))
                        main_v = 0
            for src_id, link_val in (("src_main", main_v), ("src_hot", hot_v), ("src_rot", rot_v)):
                if link_val > 0:
                    sankey_links.append({"source": src_id, "target": tid, "value": link_val})

            for st in top_stks[:2]:
                sid = f"stk_{str(st['symbol']).split('.')[0]}"
                if not any(n["id"] == sid for n in sankey_nodes):
                    sankey_nodes.append(
                        {
                            "id": sid,
                            "label": f"{st['name']} {str(st['symbol']).split('.')[0]}",
                            "symbol": str(st["symbol"]),
                            "col": 2,
                            "tone": "up" if safe_float(st["pct_chg"]) >= 0 else "gold",
                        }
                    )
                sankey_links.append(
                    {
                        "source": tid,
                        "target": sid,
                        "value": max(8, int(safe_float(st["amount_yi"], 10.0) * 4)),
                    }
                )

    return {"nodes": sankey_nodes, "links": sankey_links}, treemap_children
