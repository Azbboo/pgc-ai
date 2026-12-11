"""Full-market volume breakout, first-board & first-board pullback scanners."""

from __future__ import annotations

from typing import Any

from app.domains.screener.snapshot_service import (
    ensure_screener_window,
)
from app.domains.sector.radar_service import get_sector_constituents
from app.engines.unified_selection import evaluate_unified_batch
from app.services.market_data_service import ensure_starter_directory, fmt_hhmm
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def _enrich_items_with_unified(
    db: DuckDBClient,
    items: list[dict[str, Any]],
    *,
    trade_date: str,
    default_score: float = 68.0,
) -> list[dict[str, Any]]:
    """Apply UnifiedSelectionEngine Layer-1/2 verdicts across scanner results and demote vetoed AVOID rows."""
    if not items:
        return items
    batch_in = [
        {"symbol": it["symbol"], "base_score": float(it.get("score") or default_score)}
        for it in items
    ]
    verdicts = evaluate_unified_batch(db, batch_in, trade_date=trade_date)
    passing: list[dict[str, Any]] = []
    vetoed: list[dict[str, Any]] = []
    for it in items:
        v = verdicts.get(str(it["symbol"]).upper())
        if v is None:
            passing.append(it)
            continue
        enriched = {
            **it,
            "unifiedGrade": v.final_grade,
            "gatePassed": v.gate_passed,
            "vetoReasons": v.veto_reasons,
            "themeFlowBonus": v.layer2.theme_flow_bonus,
            "lhbAuthBadge": v.layer2.lhb_auth_badge,
        }
        if v.gate_passed:
            passing.append(enriched)
        else:
            vetoed.append(enriched)
    return passing + vetoed


def scan_volume_breakout(
    db: DuckDBClient,
    *,
    min_vol_mult: float = 1.5,
    max_vol_mult: float = 3.5,
    min_pct: float = 2.0,
    max_pct: float = 20.5,
    min_amount_yi: float = 2.0,
    bullish_only: bool = True,
    sector_code: str = "",
    sector_level: str = "SUPER",
    limit: int = 60,
) -> dict[str, Any]:
    """Screen full A-share market for mild-volume breakout stocks (真实全市场温和放量启动)."""
    ensure_starter_directory(db)
    ensure_screener_window(db, days=8)

    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if not latest_td:
        return {"trade_date": "", "total_scanned": 0, "matched": 0, "items": []}
    latest_str = str(latest_td)

    total_scanned = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'",
            [latest_str],
        )
        or 0
    )

    bull_cond = "AND t.close > t.open" if bullish_only else ""
    rows = db.fetchall_dicts(
        f"""
        WITH ranked AS (
            SELECT s.trade_date, s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.vol, s.amount_yi,
                   ROW_NUMBER() OVER (PARTITION BY s.symbol ORDER BY s.trade_date DESC) AS rn,
                   LEAD(s.prev_close) OVER (PARTITION BY s.symbol ORDER BY s.trade_date ASC) AS next_prev_close
            FROM screener_daily_snapshot s
        ),
        step_ratios AS (
            SELECT *,
                   CASE
                       WHEN next_prev_close > 0 AND close > 0
                            AND (next_prev_close / close) BETWEEN 0.05 AND 5.0
                            AND ABS((next_prev_close / close) - 1.0) > 0.0005
                       THEN next_prev_close / close
                       ELSE 1.0
                   END AS step_r
            FROM ranked
        ),
        qfq_bars AS (
            SELECT *,
                   EXP(SUM(LN(step_r)) OVER (
                       PARTITION BY symbol ORDER BY trade_date DESC
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                   )) AS qfq_mult
            FROM step_ratios
        ),
        today_bar AS (
            SELECT * FROM qfq_bars WHERE rn = 1 AND trade_date = ?
        ),
        prev5 AS (
            SELECT r.symbol,
                   AVG(r.vol) AS avg_vol5,
                   AVG(r.close * r.qfq_mult) AS ma5_prev,
                   AVG(CASE WHEN r.rn <= 10 THEN r.close * r.qfq_mult END) AS ma10_prev
            FROM qfq_bars r
            JOIN today_bar t ON t.symbol = r.symbol
            WHERE r.rn BETWEEN 2 AND 6
            GROUP BY r.symbol
            HAVING COUNT(*) >= 3 AND AVG(r.vol) > 0
        )
        SELECT t.symbol, t.name, t.open, t.high, t.low, t.close, t.pct_chg, t.amount_yi,
               ROUND(t.vol / p.avg_vol5, 2) AS vol_mult_5d,
               ROUND((t.close + p.ma5_prev * 4.0) / 5.0, 2) AS ma5,
               COALESCE(d.industry, 'A股') AS industry,
               COALESCE(lp.limit_times, 0) AS boards,
               lp.first_time,
               COALESCE(v.circ_mv_yi, 0.0) AS circ_mv_yi,
               COALESCE(v.turnover_rate_f, v.turnover_rate, 0.0) AS turnover_rate,
               COALESCE(v.pe_ttm, 0.0) AS pe_ttm,
               COALESCE(v.pb, 0.0) AS pb,
               COALESCE(v.dv_ratio, 0.0) AS dv_ratio
        FROM today_bar t
        JOIN prev5 p ON t.symbol = p.symbol
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(t.symbol)
        LEFT JOIN daily_valuation v ON v.trade_date = t.trade_date AND UPPER(v.symbol) = UPPER(t.symbol)
        LEFT JOIN limit_pool_history lp ON lp.symbol = t.symbol AND lp.trade_date = t.trade_date AND lp.limit_type = 'u' AND lp.is_break = FALSE
        WHERE UPPER(t.name) NOT LIKE '%ST%'
          AND t.name NOT LIKE '%退%'
          AND (t.vol / p.avg_vol5) BETWEEN ? AND ?
          AND t.pct_chg BETWEEN ? AND ?
          AND t.amount_yi >= ?
          AND t.close >= ((t.close + p.ma5_prev * 4.0) / 5.0) * 0.99
          {bull_cond}
        ORDER BY t.amount_yi DESC, (t.vol / p.avg_vol5) DESC
        LIMIT ?
        """,
        [latest_str, min_vol_mult, max_vol_mult, min_pct, max_pct, min_amount_yi, limit],
    )

    items = []
    for r in rows:
        vm = safe_float(r["vol_mult_5d"], 1.0)
        pct = safe_float(r["pct_chg"], 0.0)
        boards = int(r.get("boards") or 0)
        tag = (
            f"放量{vm:.1f}倍·首板启动"
            if boards == 1
            else (f"放量{vm:.1f}倍·{boards}连板" if boards >= 2 else (f"温和放量{vm:.1f}倍·中大阳" if pct >= 5.0 else f"温和放量{vm:.1f}倍·阳线启动"))
        )
        items.append(
            {
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": str(r["industry"]),
                "price": round(safe_float(r["close"]), 2),
                "pctChg": round(pct, 2),
                "volMult": round(vm, 2),
                "amountYi": round(safe_float(r["amount_yi"]), 2),
                "ma5": round(safe_float(r["ma5"]), 2),
                "circMvYi": round(safe_float(r.get("circ_mv_yi")), 2),
                "turnoverRate": round(safe_float(r.get("turnover_rate")), 2),
                "peTtm": round(safe_float(r.get("pe_ttm")), 2),
                "pb": round(safe_float(r.get("pb")), 2),
                "dvRatio": round(safe_float(r.get("dv_ratio")), 2),
                "boards": boards,
                "firstTime": str(r.get("first_time") or ""),
                "signalTag": tag,
                "reasonBrief": f"今日成交 {safe_float(r['amount_yi']):.1f} 亿，量能为近 5 日均量的 {vm:.2f} 倍（落在温和放量健康区间），站稳 5 日线 {safe_float(r['ma5']):.2f}。",
            }
        )

    items = _enrich_items_with_unified(db, items, trade_date=latest_str, default_score=68.0)
    clean_sec = str(sector_code or "").strip()
    if clean_sec:
        sec_info = get_sector_constituents(db, clean_sec, level=sector_level, trade_date=latest_str, limit=100)
        allowed_syms = {str(x["symbol"]).upper() for x in (sec_info.get("items") or [])}
        if allowed_syms:
            items = [it for it in items if str(it.get("symbol") or "").upper() in allowed_syms]
    return {
        "trade_date": latest_str,
        "total_scanned": total_scanned,
        "matched": len(items),
        "sector_code": clean_sec,
        "items": items,
    }


def scan_first_boards(
    db: DuckDBClient,
    *,
    before_time: str = "15:00",
    zero_break_only: bool = False,
    exclude_yizi: bool = True,
    min_fd_yi: float = 0.0,
    min_amount_yi: float = 1.0,
    limit: int = 80,
) -> dict[str, Any]:
    """Screen today's REAL buyable first-board limit-up stocks (今日首板精选)."""
    ensure_starter_directory(db)
    ensure_screener_window(db, days=8)

    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM limit_pool_history")
    if not latest_td:
        return {"trade_date": "", "total_first_boards": 0, "matched": 0, "items": []}
    latest_str = str(latest_td)

    total_fb = int(
        db.fetch_scalar(
            """
            SELECT COUNT(*) FROM limit_pool_history
            WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE AND limit_times = 1
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
            """,
            [latest_str],
        )
        or 0
    )

    total_fb_broken = int(
        db.fetch_scalar(
            """
            SELECT COUNT(*) FROM limit_pool_history
            WHERE trade_date = ? AND limit_type = 'u' AND is_break = TRUE AND limit_times <= 1
              AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
            """,
            [latest_str],
        )
        or 0
    )
    fb_brk_rate = round(safe_div(total_fb_broken, max(1, total_fb + total_fb_broken), 0.0) * 100.0, 1) if (total_fb + total_fb_broken) > 0 else 0.0

    # Industry limit-up & broken-board count maps for sector live-protection judgment
    ind_cnt_rows = db.fetchall_dicts(
        """
        SELECT COALESCE(d.industry, '其他') AS ind,
               SUM(CASE WHEN lp.is_break = FALSE THEN 1 ELSE 0 END) AS zt_cnt,
               SUM(CASE WHEN lp.is_break = TRUE THEN 1 ELSE 0 END) AS brk_cnt
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ? AND lp.limit_type = 'u'
        GROUP BY ind
        """,
        [latest_str],
    )
    ind_zt_map = {str(r["ind"]): int(r["zt_cnt"] or 0) for r in ind_cnt_rows}
    ind_brk_map = {str(r["ind"]): int(r["brk_cnt"] or 0) for r in ind_cnt_rows}

    brk_cond = "AND lp.open_times = 0" if zero_break_only else ""
    rows = db.fetchall_dicts(
        f"""
        SELECT lp.symbol, lp.name, lp.fd_amount_yi, lp.first_time, lp.open_times,
               lp.close, lp.pct_chg, lp.amount_yi,
               s.open AS bar_open, s.low AS bar_low, s.prev_close AS bar_prev_close,
               COALESCE(d.industry, 'A股') AS industry
        FROM limit_pool_history lp
        LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol) = UPPER(lp.symbol) AND s.trade_date = lp.trade_date
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ?
          AND lp.limit_type = 'u'
          AND lp.is_break = FALSE
          AND lp.limit_times = 1
          AND UPPER(lp.name) NOT LIKE '%ST%'
          AND lp.name NOT LIKE '%退%'
          AND lp.fd_amount_yi >= ?
          AND lp.amount_yi >= ?
          {brk_cond}
        ORDER BY lp.first_time ASC, lp.fd_amount_yi DESC
        LIMIT ?
        """,
        [latest_str, min_fd_yi, min_amount_yi, limit],
    )

    items = []
    for r in rows:
        ftime = fmt_hhmm(str(r.get("first_time") or "")) or "15:00"
        if before_time and ftime > before_time:
            continue
        ind = str(r["industry"])
        sec_zt = ind_zt_map.get(ind, 1)
        sec_brk = ind_brk_map.get(ind, 0)
        open_t = int(r.get("open_times") or 0)
        fd = safe_float(r.get("fd_amount_yi"), 0.0)
        amt_yi = safe_float(r.get("amount_yi"), 0.0)
        fd_ratio = safe_div(fd, max(amt_yi, 0.01), 0.0)
        fd_ratio_pct = round(fd_ratio * 100.0, 1)
        close_p = safe_float(r.get("close"), 0.0)
        bar_open = r.get("bar_open")
        bar_low = r.get("bar_low")
        bar_prev = safe_float(r.get("bar_prev_close"), 0.0)

        if exclude_yizi:
            if close_p > 0 and bar_low is not None and bar_open is not None:
                is_yizi = (safe_float(bar_low, close_p) >= close_p * 0.995) or (
                    safe_float(bar_open, close_p) >= close_p * 0.995 and ftime <= "09:26"
                )
            else:
                is_yizi = ftime <= "09:26" and open_t == 0
            if is_yizi:
                continue

        open_pct_txt = (
            f"高开 {safe_pct_change(safe_float(bar_open), bar_prev, 0.0):+.1f}%，"
            if (bar_open is not None and bar_prev > 0)
            else ""
        )

        if fd_ratio < 0.05:
            seal_status = "薄封防炸"
            break_risk = "高"
        elif open_t >= 2 or (sec_brk >= 2 and sec_brk >= sec_zt):
            seal_status = "换手回封"
            break_risk = "高"
        elif open_t > 0 and fd_ratio >= 0.10:
            seal_status = "回封强承接"
            break_risk = "中"
        elif fd_ratio >= 0.25:
            seal_status = "硬板封死"
            break_risk = "低"
        else:
            seal_status = "封板稳健"
            break_risk = "中" if fd_ratio < 0.10 else "低"

        if ftime <= "10:15" and open_t == 0 and sec_zt >= 3 and fd_ratio >= 0.10:
            quality = "S级早盘换手硬首板"
            brief = f"{ftime} 早盘先手真实换手封死（{open_pct_txt}0炸板），封成比 {fd_ratio_pct:.1f}%（{seal_status}），所属「{ind}」板块共 {sec_zt} 家涨停助攻。"
        elif ftime <= "11:30" and sec_zt >= 2:
            quality = "A级上午先手换手板"
            brief = f"上午 {ftime} 换手封板（{open_pct_txt}炸板 {open_t} 次），封成比 {fd_ratio_pct:.1f}%（{seal_status}），板块「{ind}」有 {sec_zt} 家涨停配合。"
        elif ftime >= "14:00":
            quality = "午后跟风需谨慎"
            brief = f"尾盘 {ftime} 才上板，封成比 {fd_ratio_pct:.1f}%（{seal_status}），情绪高潮期被动补涨特征偏重，切忌无脑追接力。"
        else:
            quality = "B级盘中换手板"
            brief = f"{ftime} 换手封板（{open_pct_txt}成交 {amt_yi:.1f} 亿，封成比 {fd_ratio_pct:.1f}% · {seal_status}），观察次日集合竞价承接再定强弱。"

        items.append(
            {
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": ind,
                "sectorZtCount": sec_zt,
                "sectorBreakCount": sec_brk,
                "price": round(safe_float(r["close"]), 2),
                "pctChg": round(safe_float(r["pct_chg"]), 2),
                "firstTime": ftime,
                "fdAmountYi": round(fd, 2),
                "fdRatioPct": fd_ratio_pct,
                "sealStatus": seal_status,
                "breakRisk": break_risk,
                "openTimes": open_t,
                "amountYi": round(amt_yi, 2),
                "signalTag": quality,
                "reasonBrief": brief,
            }
        )

    items = _enrich_items_with_unified(db, items, trade_date=latest_str, default_score=74.0)
    return {
        "trade_date": latest_str,
        "total_first_boards": total_fb,
        "broken_first_boards": total_fb_broken,
        "first_board_break_rate": fb_brk_rate,
        "matched": len(items),
        "items": items,
    }


def scan_first_board_pullback(
    db: DuckDBClient,
    *,
    lookback_days: int = 8,
    min_shrink_ratio: float = 0.0,
    max_shrink_ratio: float = 0.85,
    exclude_yizi_fb: bool = True,
    above_ma10_only: bool = True,
    limit: int = 60,
) -> dict[str, Any]:
    """Screen REAL stocks that hit a First Board in the last 2-8 trading days and are now pulling back smoothly (近期首板后缩量调整)."""
    ensure_starter_directory(db)
    ensure_screener_window(db, days=max(10, lookback_days + 2))

    dates = [
        str(r["trade_date"])
        for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM screener_daily_snapshot ORDER BY trade_date DESC LIMIT 12")
    ]
    if len(dates) < 3:
        return {"trade_date": "", "matched": 0, "items": []}

    latest_str = dates[0]
    window_dates = dates[1 : min(len(dates), lookback_days + 1)]
    date_rank_map = {d: idx for idx, d in enumerate(dates)}  # latest=0, yesterday=1, ...
    placeholders = ",".join(["?"] * len(window_dates))

    # Find stocks that had a first board in the lookback window (excluding today's limit-ups)
    fb_rows = db.fetchall_dicts(
        f"""
        WITH fb_candidates AS (
            SELECT symbol, name, MAX(trade_date) AS fb_date
            FROM limit_pool_history
            WHERE trade_date IN ({placeholders})
              AND limit_type = 'u'
              AND is_break = FALSE
              AND limit_times = 1
              AND UPPER(name) NOT LIKE '%ST%'
              AND name NOT LIKE '%退%'
            GROUP BY symbol, name
        ),
        today_zt AS (
            SELECT symbol FROM limit_pool_history
            WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE
        ),
        ma_stats AS (
            SELECT symbol,
                   AVG(CASE WHEN rn <= 5 THEN close END) AS ma5,
                   AVG(CASE WHEN rn <= 10 THEN close END) AS ma10
            FROM (
                SELECT symbol, close, ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
            ) s
            GROUP BY symbol
        )
        SELECT c.symbol, c.name, c.fb_date,
               fb.open AS fb_open, fb.low AS fb_low, fb.close AS fb_close, fb.vol AS fb_vol, fb.amount_yi AS fb_amt,
               td.open AS cur_open, td.low AS cur_low, td.close AS cur_close, td.pct_chg AS cur_pct, td.vol AS cur_vol, td.amount_yi AS cur_amt,
               m.ma5, m.ma10,
               COALESCE(d.industry, 'A股') AS industry
        FROM fb_candidates c
        LEFT JOIN today_zt tz ON tz.symbol = c.symbol
        JOIN screener_daily_snapshot fb ON fb.symbol = c.symbol AND fb.trade_date = c.fb_date
        JOIN screener_daily_snapshot td ON td.symbol = c.symbol AND td.trade_date = ?
        LEFT JOIN ma_stats m ON m.symbol = c.symbol
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(c.symbol)
        WHERE tz.symbol IS NULL
          AND fb.vol > 0
          AND td.amount_yi >= 1.2
        ORDER BY td.amount_yi DESC
        """,
        [*window_dates, latest_str, latest_str],
    )

    items = []
    for r in fb_rows:
        fb_iso = str(r["fb_date"])
        days_since = date_rank_map.get(fb_iso, 2)
        fb_open = safe_float(r["fb_open"])
        fb_close = safe_float(r["fb_close"])
        fb_low = safe_float(r.get("fb_low"), fb_close)
        if exclude_yizi_fb and fb_close > 0 and fb_low >= fb_close * 0.995:
            continue
        fb_half = round((fb_open + fb_close) / 2.0, 2)
        cur_close = safe_float(r["cur_close"])
        cur_open = safe_float(r.get("cur_open"), cur_close)
        cur_low = safe_float(r.get("cur_low"), cur_close)
        cur_amt = safe_float(r["cur_amt"])
        lower_sh = round(safe_pct_change(min(cur_open, cur_close), cur_low, 0.0), 2) if cur_low > 0 else 0.0
        ma5 = round(safe_float(r.get("ma5"), cur_close), 2)
        ma10 = round(safe_float(r.get("ma10"), cur_close), 2)
        shrink_ratio = round(safe_div(safe_float(r["cur_vol"]), safe_float(r["fb_vol"]), 1.0), 2)
        pullback_pct = safe_pct_change(cur_close, fb_close, 0.0)

        above_ma10 = cur_close >= ma10 * 0.99
        above_fb_open = cur_close >= fb_open * 0.99
        if shrink_ratio < min_shrink_ratio or shrink_ratio > max_shrink_ratio:
            continue
        if above_ma10_only and not (above_ma10 and above_fb_open):
            continue

        # Monotonic v2.0 pullback scoring (tight 35%~55% shrink + day 2~3 + liquidity + calm lower shadow)
        score = 52
        if 0.35 <= shrink_ratio <= 0.55:
            score += 18
        elif 0.30 <= shrink_ratio <= 0.65:
            score += 9
        else:
            score += 3
        if cur_amt >= 6.0:
            score += 10
        elif cur_amt >= 3.0:
            score += 4
        else:
            score += 2
        score += 8 if days_since in (2, 3) else 2
        if cur_close >= ma5 * 0.985:
            score += 8
        elif above_ma10:
            score += 3
        if cur_close >= fb_half:
            score += 6
        if lower_sh <= 1.2:
            score += 5

        support_txt = (
            "守稳5日线与首板实体半分位"
            if (cur_close >= ma5 * 0.985 and cur_close >= fb_half)
            else ("回踩10日线且未破首板起涨点" if above_ma10 else "临近破位边缘需谨慎")
        )
        vol_txt = (
            f"黄金缩量至首板日 {int(shrink_ratio * 100)}%"
            if 0.35 <= shrink_ratio <= 0.55
            else f"量能萎缩至首板日 {int(shrink_ratio * 100)}%"
        )

        items.append(
            {
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": str(r["industry"]),
                "price": round(cur_close, 2),
                "pctChg": round(safe_float(r["cur_pct"]), 2),
                "amountYi": round(safe_float(r["cur_amt"]), 2),
                "firstBoardDate": fb_iso,
                "daysSinceFirstBoard": days_since,
                "shrinkRatio": shrink_ratio,
                "pullbackPct": pullback_pct,
                "ma5": ma5,
                "ma10": ma10,
                "fbOpen": round(fb_open, 2),
                "fbHalfBody": fb_half,
                "score": score,
                "signalTag": f"{days_since}天前首板 · 缩量{int(shrink_ratio * 100)}%",
                "reasonBrief": f"{fb_iso} 走出首板后已调整 {days_since} 天，今日{vol_txt}，{support_txt}（首板起涨价 {fb_open:.2f} / 5日线 {ma5:.2f}）。",
            }
        )

    items.sort(key=lambda x: (-x["score"], -x["amountYi"]))
    top_items = _enrich_items_with_unified(db, items[:limit], trade_date=latest_str, default_score=68.0)
    return {
        "trade_date": latest_str,
        "matched": len(top_items),
        "items": top_items,
    }
