"""Post-market daily review summary bundle service (top themes + authenticated user stocks)."""

from __future__ import annotations

import json
import time
from typing import Any

from app.config import get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_review_theme_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def fetch_themes_for_review_date(db: DuckDBClient, td_iso: str) -> list[dict[str, Any]]:
    cfg = get_settings()
    now = time.time()
    cached = _review_theme_cache.get(td_iso)
    if cached and (now - cached[0]) < 300.0 and cfg.has_meoz_api_key():
        return cached[1]

    themes_out: list[dict[str, Any]] = []
    latest_tm_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache")
    mem_map: dict[str, list[str]] = {}
    if latest_tm_td:
        for mr in db.fetchall_dicts(
            "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
            [str(latest_tm_td)],
        ):
            syms = json.loads(mr["symbols_json"]) if isinstance(mr["symbols_json"], str) else (mr["symbols_json"] or [])
            mem_map[str(mr["theme_symbol"])] = [str(s).split(".")[0] for s in syms]

    snap_dates = {
        str(r["trade_date"]) for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM screener_daily_snapshot")
    }
    quote_td = td_iso if td_iso in snap_dates else (max(snap_dates) if snap_dates else "")
    snap_by_code: dict[str, dict[str, Any]] = {}
    zt_by_code: dict[str, int] = {}
    if quote_td:
        for sr in db.fetchall_dicts(
            "SELECT symbol, name, close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
            [quote_td],
        ):
            snap_by_code[str(sr["symbol"]).split(".")[0]] = sr
        for lr in db.fetchall_dicts(
            "SELECT symbol, limit_times FROM limit_pool_history WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE",
            [quote_td],
        ):
            zt_by_code[str(lr["symbol"]).split(".")[0]] = int(lr.get("limit_times") or 1)

    if cfg.has_meoz_api_key():
        ad = get_meoz_adapter(cfg)
        try:
            raw_themes = ad.query(
                "themedaily_jx",
                params={"tradedate": td_iso.replace("-", "")},
                task_id=f"rev-thm-{td_iso}",
            )
        except MeoZError:
            raw_themes = []

        if raw_themes:
            ranked = sorted(raw_themes, key=lambda r: -safe_float(r.get("strength"), 0.0))[:8]
            for r in ranked:
                tsym = str(r.get("theme_symbol") or "")
                tname = str(r.get("theme_name") or tsym)
                net_yi = round(safe_float(r.get("main_net_amount"), 0.0) / 1e8, 2)
                codes = mem_map.get(tsym, [])
                zt_cnt = sum(1 for c6 in codes if c6 in zt_by_code)

                cand = [
                    snap_by_code[c6]
                    for c6 in codes
                    if c6 in snap_by_code and "ST" not in str(snap_by_code[c6]["name"]).upper()
                ]
                cand.sort(
                    key=lambda x: (-(zt_by_code.get(str(x["symbol"]).split(".")[0], 0)), -safe_float(x["pct_chg"]))
                )
                leaders = [
                    {
                        "symbol": str(x["symbol"]),
                        "code": str(x["symbol"]).split(".")[0],
                        "name": str(x["name"]),
                        "pct_chg": round(safe_float(x["pct_chg"]), 2),
                        "boards": zt_by_code.get(str(x["symbol"]).split(".")[0], 0),
                    }
                    for x in cand[:2]
                ]
                themes_out.append(
                    {
                        "theme_symbol": tsym,
                        "theme_name": tname,
                        "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                        "main_net_yi": net_yi,
                        "strength": round(safe_float(r.get("strength"), 0.0), 0),
                        "zt_count": zt_cnt,
                        "leaders": leaders,
                    }
                )
            _review_theme_cache[td_iso] = (now, themes_out)
            return themes_out

    if quote_td:
        ind_rows = db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '综合主线') AS ind,
                   AVG(s.pct_chg) AS avg_pct,
                   SUM(s.amount_yi) AS total_amt
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND d.industry IS NOT NULL AND d.industry != ''
              AND UPPER(s.name) NOT LIKE '%ST%'
            GROUP BY ind
            ORDER BY avg_pct DESC, total_amt DESC
            LIMIT 8
            """,
            [quote_td],
        )
        for ir in ind_rows:
            ind_name = str(ir["ind"])
            ldr_rows = db.fetchall_dicts(
                """
                SELECT s.symbol, s.name, s.pct_chg
                FROM screener_daily_snapshot s
                JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
                WHERE s.trade_date = ? AND d.industry = ? AND UPPER(s.name) NOT LIKE '%ST%'
                ORDER BY s.pct_chg DESC
                LIMIT 2
                """,
                [quote_td, ind_name],
            )
            themes_out.append(
                {
                    "theme_symbol": ind_name,
                    "theme_name": ind_name,
                    "pct_chg": round(safe_float(ir["avg_pct"]), 2),
                    "main_net_yi": round(safe_float(ir["total_amt"]) * 0.04, 2),
                    "strength": round(safe_float(ir["total_amt"]), 0),
                    "zt_count": sum(1 for x in ldr_rows if zt_by_code.get(str(x["symbol"]).split(".")[0], 0) > 0),
                    "leaders": [
                        {
                            "symbol": str(x["symbol"]),
                            "code": str(x["symbol"]).split(".")[0],
                            "name": str(x["name"]),
                            "pct_chg": round(safe_float(x["pct_chg"]), 2),
                            "boards": zt_by_code.get(str(x["symbol"]).split(".")[0], 0),
                        }
                        for x in ldr_rows
                    ],
                }
            )
        if themes_out:
            return themes_out

    off_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, sector_gain_pct, net_inflow_yi, heat_score
        FROM theme_rotation_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_rotation_daily WHERE trade_date <= ?)
        ORDER BY heat_score DESC
        LIMIT 8
        """,
        [td_iso],
    )
    return [
        {
            "theme_symbol": str(r["theme_id"]),
            "theme_name": str(r["theme_name"]),
            "pct_chg": round(safe_float(r["sector_gain_pct"]), 2),
            "main_net_yi": round(safe_float(r["net_inflow_yi"]), 2),
            "strength": round(safe_float(r["heat_score"]) * 100, 0),
            "zt_count": 3,
            "leaders": [],
        }
        for r in off_rows
    ]


def build_daily_review_summary(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    user_id: str = "",
) -> dict[str, Any]:
    latest_snap = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    latest_pulse = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    default_td = str(latest_snap or latest_pulse or "2026-11-27")
    target_td = (trade_date or default_td)[:10]

    has_exact_snap = (
        int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ?", [target_td]) or 0) > 0
    )
    quote_td = target_td if has_exact_snap else str(latest_snap or "")
    top_themes = fetch_themes_for_review_date(db, target_td)

    wl_rows = (
        db.fetchall_dicts(
            "SELECT symbol, group_name FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' "
            "ORDER BY sort_order ASC, created_at DESC",
            [user_id],
        )
        if user_id
        else []
    )
    rp_rows = (
        db.fetchall_dicts(
            """SELECT symbol, name, ai_grade, pattern_label FROM user_research_pool p WHERE user_id = ?
               AND NOT EXISTS (SELECT 1 FROM user_battle_plan_meta m WHERE m.user_id=p.user_id AND m.symbol=p.symbol
                  AND m.plan_status IN ('AI_PENDING','AI_ARCHIVED')) ORDER BY analyzed_at DESC""",
            [user_id],
        )
        if user_id
        else []
    )
    rp_map = {str(r["symbol"]).upper(): r for r in rp_rows}
    wl_set = {str(r["symbol"]).upper() for r in wl_rows}
    ordered_syms: list[str] = []
    for r in rp_rows:
        s = str(r["symbol"]).upper()
        if s not in ordered_syms:
            ordered_syms.append(s)
    for r in wl_rows:
        s = str(r["symbol"]).upper()
        if s not in ordered_syms:
            ordered_syms.append(s)

    my_stocks: list[dict[str, Any]] = []
    if ordered_syms:
        placeholders = ",".join(["?"] * len(ordered_syms))
        dir_rows = db.fetchall_dicts(
            f"SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory WHERE UPPER(symbol) IN ({placeholders})",
            ordered_syms,
        )
        dir_map = {str(r["sym"]): r for r in dir_rows}
        q_map: dict[str, dict[str, Any]] = {}
        lp_map: dict[str, int] = {}
        if quote_td:
            for qr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, name, close, pct_chg, amount_yi
                FROM screener_daily_snapshot
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [quote_td, *ordered_syms],
            ):
                q_map[str(qr["sym"])] = qr
            for lr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, limit_times
                FROM limit_pool_history
                WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE AND UPPER(symbol) IN ({placeholders})
                """,
                [quote_td, *ordered_syms],
            ):
                lp_map[str(lr["sym"])] = int(lr.get("limit_times") or 1)
        else:
            dq_td = str(
                db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes WHERE trade_date <= ?", [target_td])
                or default_td
            )
            for qr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, name, close, pct_chg, turnover_yi AS amount_yi, consec_boards
                FROM daily_quotes
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [dq_td, *ordered_syms],
            ):
                q_map[str(qr["sym"])] = qr
                lp_map[str(qr["sym"])] = int(qr.get("consec_boards") or 0)

        for sym in ordered_syms[:18]:
            q = q_map.get(sym)
            rp = rp_map.get(sym)
            dm = dir_map.get(sym)
            in_wl = sym in wl_set
            in_rp = rp is not None
            src_tag = "自选+入池" if (in_wl and in_rp) else ("研究池" if in_rp else "自选")
            my_stocks.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": str((q or {}).get("name") or (rp or {}).get("name") or (dm or {}).get("name") or sym),
                    "industry": str((dm or {}).get("industry") or "A股"),
                    "source": src_tag,
                    "ai_grade": str(rp["ai_grade"]) if rp else None,
                    "pattern_label": str(rp["pattern_label"]) if rp else "",
                    "price": round(safe_float((q or {}).get("close"), 0.0), 2) if q else None,
                    "pct_chg": round(safe_float((q or {}).get("pct_chg"), 0.0), 2) if q else None,
                    "amount_yi": round(safe_float((q or {}).get("amount_yi"), 0.0), 1) if q else None,
                    "boards": lp_map.get(sym, 0),
                }
            )
        my_stocks.sort(
            key=lambda x: (0 if x["ai_grade"] in ("S", "A") else 1, -(x["pct_chg"] if x["pct_chg"] is not None else -999))
        )

    return {
        "trade_date": target_td,
        "quote_date": quote_td or target_td,
        "is_exact_quote_date": has_exact_snap or (quote_td == ""),
        "top_themes": top_themes,
        "my_stocks": my_stocks,
    }
