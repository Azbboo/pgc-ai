"""Seat 03 (选股) Funnel Pool, Dual-Chart OHLC+VWAP+VBP, Global Search & Odds Calculator routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.engines.pullback_validator import compute_odds_and_position
from app.schemas import (
    CuratedStock,
    DailyBar,
    DriverSplit,
    FunnelCounts,
    IntradayBarPoint,
    OddsCalcRequest,
    PullbackCheckItem,
    StockChartResponse,
    StockPoolResponse,
)
from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

router = APIRouter(prefix="/stocks", tags=["stocks"])


def _row_to_curated_stock(
    r: dict[str, Any],
    latest_close_map: dict[str, float],
    is_historical: bool,
) -> CuratedStock:
    sym = str(r["symbol"])
    px = safe_float(r.get("close"), 0.0)
    latest_px = latest_close_map.get(sym, px)
    posterior = safe_pct_change(latest_px, px, 0.0) if (is_historical and px > 0) else None
    lenses = json.loads(r["lenses_json"]) if isinstance(r["lenses_json"], str) else (r["lenses_json"] or [])
    raw_checks = json.loads(r["pb_checks_json"]) if isinstance(r["pb_checks_json"], str) else (r["pb_checks_json"] or [])
    checks = [PullbackCheckItem(ok=bool(c.get("ok")), txt=str(c.get("txt", ""))) for c in raw_checks if isinstance(c, dict)]
    d10 = int(round(safe_float(r.get("dev_10d_pct"), 0.0)))
    d30 = int(round(safe_float(r.get("dev_30d_pct"), 0.0)))
    dev_note = (
        f"10日偏离 {d10}% >= 70% 监管警戒线（禁重仓追接力）"
        if d10 >= 70
        else f"10日偏离 {d10}% / 30日 {d30}%（距100%红线余量 {max(0, 100 - d10)}%）"
    )
    return CuratedStock(
        code=sym,
        name=str(r["name"]),
        poolRole=str(r["pool_role"]),  # type: ignore[arg-type]
        lenses=[str(x) for x in lenses],
        themeName=str(r["short_tag"]),
        niche=str(r["niche_desc"]),
        drvTag=str(r["drv_tag"]),
        drvClass=str(r["drv_class"]),
        price=round(px, 2),
        chg=round(safe_float(r.get("pct_chg"), 0.0), 2),
        volMult=round(safe_float(r.get("vol_mult_5d"), 1.0), 2),
        turnoverRate=round(safe_float(r.get("turnover_rate"), 0.0), 2),
        trig=round(safe_float(r.get("trig_price"), px), 2),
        stop=round(safe_float(r.get("stop_price"), px * 0.94), 2),
        target=round(safe_float(r.get("target_price"), px * 1.18), 2),
        refCost=round(safe_float(r.get("ref_cost_price"), px * 0.96), 2),
        strikeZone=[round(safe_float(r.get("strike_low"), px * 0.96), 2), round(safe_float(r.get("strike_high"), px * 1.0), 2)],
        dev10d=d10,
        dev30d=d30,
        devNote=dev_note,
        pbChecks=checks,
        drvSplit=DriverSplit(
            fund=int(r.get("fund_pct") or 0),
            pos=int(r.get("pos_pct") or 0),
            meta=int(r.get("meta_pct") or 0),
            metaNote=str(r.get("meta_note") or ""),
        ),
        whyPick=str(r["why_pick"]),
        playNote=str(r["play_note"]),
        intradayNote=str(r.get("intraday_note") or ""),
        srcUrl=str(r.get("source_url") or ""),
        posteriorPct=posterior,
        latestPrice=round(latest_px, 2) if is_historical else None,
    )


@router.get("/pool", response_model=StockPoolResponse)
def get_stock_pool(
    trade_date: str = Query(..., description="ISO date YYYY-MM-DD"),
    lens: str = Query(default="ALL", pattern="^(ALL|PULLBACK|LEADER|REF)$"),
    db: DuckDBClient = Depends(get_db),
) -> StockPoolResponse:
    latest_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily") or trade_date)
    is_historical = trade_date < latest_td

    latest_rows = db.fetchall_dicts("SELECT symbol, close FROM daily_quotes WHERE trade_date = ?", [latest_td])
    latest_close_map = {str(r["symbol"]): safe_float(r["close"], 0.0) for r in latest_rows}

    rows = db.fetchall_dicts(
        """
        SELECT p.*, q.close, q.pct_chg, q.vol_mult_5d, q.turnover_rate, q.dev_10d_pct, q.dev_30d_pct
        FROM stock_selection_pool p
        LEFT JOIN daily_quotes q ON p.trade_date = q.trade_date AND p.symbol = q.symbol
        WHERE p.trade_date = ?
        ORDER BY CASE p.pool_role WHEN 'PICK' THEN 1 WHEN 'WATCH_META' THEN 2 ELSE 3 END, q.pct_chg DESC
        """,
        [trade_date],
    )
    all_items = [_row_to_curated_stock(r, latest_close_map, is_historical) for r in rows]
    picks = [x for x in all_items if x.poolRole == "PICK"]
    rejected_audit = [x for x in all_items if x.poolRole in ("REJECT", "WATCH_META")]

    if lens == "ALL":
        filtered = all_items
    elif lens == "PULLBACK":
        filtered = [x for x in all_items if "PULLBACK" in x.lenses and x.poolRole == "PICK"]
    elif lens == "LEADER":
        filtered = [x for x in all_items if "LEADER" in x.lenses and x.poolRole == "PICK"]
    else:  # REF
        filtered = [x for x in all_items if "REF" in x.lenses or x.poolRole in ("WATCH_META", "REJECT")]

    return StockPoolResponse(
        trade_date=trade_date,
        funnel_counts=FunnelCounts(
            total_ashare=5360,
            mild_vol_recall=305,
            mainline_protected=28,
            curated_cores=len(picks) or 7,
        ),
        stocks=filtered,
        rejected_audit=rejected_audit,
    )


@router.get("/search")
def search_stocks(
    q: str = Query(default="", max_length=64),
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    target = trade_date or str(db.fetch_scalar("SELECT MAX(trade_date) FROM stock_selection_pool") or "2026-11-27")
    kw = q.strip().lower()
    rows = db.fetchall_dicts(
        """
        SELECT p.symbol, p.name, p.pool_role, p.short_tag, p.drv_tag, p.drv_class, p.niche_desc,
               q.close, q.pct_chg
        FROM stock_selection_pool p
        LEFT JOIN daily_quotes q ON p.trade_date = q.trade_date AND p.symbol = q.symbol
        WHERE p.trade_date = ?
        ORDER BY CASE p.pool_role WHEN 'PICK' THEN 1 WHEN 'WATCH_META' THEN 2 ELSE 3 END, q.pct_chg DESC
        """,
        [target],
    )
    results = []
    for r in rows:
        blob = f"{r['symbol']} {r['name']} {r['short_tag']} {r['drv_tag']} {r['niche_desc']}".lower()
        if not kw or kw in blob:
            results.append(
                {
                    "code": str(r["symbol"]),
                    "name": str(r["name"]),
                    "poolRole": str(r["pool_role"]),
                    "themeName": str(r["short_tag"]),
                    "drvTag": str(r["drv_tag"]),
                    "drvClass": str(r["drv_class"]),
                    "niche": str(r["niche_desc"]),
                    "price": round(safe_float(r.get("close"), 0.0), 2),
                    "chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                }
            )
    return results


@router.get("/{symbol}/chart", response_model=StockChartResponse)
def get_stock_chart(
    symbol: str,
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> StockChartResponse:
    sym = symbol.strip().upper()
    q_rows = db.fetchall_dicts(
        """
        SELECT trade_date, symbol, name, open, high, low, close, prev_close, pct_chg,
               turnover_yi, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low,
               dev_10d_pct, dev_30d_pct, consec_boards
        FROM daily_quotes
        WHERE UPPER(symbol) = ?
        ORDER BY trade_date ASC
        """,
        [sym],
    )
    if not q_rows:
        raise HTTPException(status_code=404, detail=f"未找到标的 {sym} 的近 20 日行情数据")

    bars: list[DailyBar] = []
    for r in q_rows[-20:]:
        bars.append(
            DailyBar(
                iso=str(r["trade_date"]),
                o=round(safe_float(r["open"]), 2),
                h=round(safe_float(r["high"]), 2),
                l=round(safe_float(r["low"]), 2),
                c=round(safe_float(r["close"]), 2),
                prev=round(safe_float(r["prev_close"]), 2),
                pctChg=round(safe_float(r["pct_chg"]), 2),
                turnoverYi=round(safe_float(r["turnover_yi"]), 2),
                vMult=round(safe_float(r["vol_mult_5d"], 1.0), 2),
                ma5=round(safe_float(r["ma5"]), 2),
                ma10=round(safe_float(r["ma10"]), 2),
                ma20=round(safe_float(r["ma20"]), 2),
                bollU=round(safe_float(r["boll_up"]), 2),
                bollL=round(safe_float(r["boll_low"]), 2),
                dev10d=round(safe_float(r["dev_10d_pct"]), 1),
                dev30d=round(safe_float(r["dev_30d_pct"]), 1),
                consecBoards=int(r.get("consec_boards") or 0),
            )
        )

    target_td = trade_date or bars[-1].iso
    selected_bar = next((b for b in bars if b.iso == target_td), bars[-1])
    prev_close = selected_bar.prev if selected_bar.prev > 0 else selected_bar.o

    # Intraday VWAP bars (exact trade_date or latest available for symbol)
    v_rows = db.fetchall_dicts(
        """
        SELECT minute_label, price, vwap_price, vol_ratio
        FROM intraday_vwap_bars
        WHERE UPPER(symbol) = ? AND trade_date = ?
        ORDER BY minute_label ASC
        """,
        [sym, selected_bar.iso],
    )
    if not v_rows:
        fallback_td = db.fetch_scalar(
            "SELECT MAX(trade_date) FROM intraday_vwap_bars WHERE UPPER(symbol) = ?",
            [sym],
        )
        if fallback_td:
            v_rows = db.fetchall_dicts(
                """
                SELECT minute_label, price, vwap_price, vol_ratio
                FROM intraday_vwap_bars
                WHERE UPPER(symbol) = ? AND trade_date = ?
                ORDER BY minute_label ASC
                """,
                [sym, str(fallback_td)],
            )

    intraday_bars: list[IntradayBarPoint] = []
    for vr in v_rows:
        p = round(safe_float(vr["price"]), 2)
        vw = round(safe_float(vr["vwap_price"], p), 2)
        intraday_bars.append(
            IntradayBarPoint(
                time=str(vr["minute_label"]),
                price=p,
                vwap=vw,
                volRatio=round(safe_float(vr["vol_ratio"], 1.0), 2),
                pct=safe_pct_change(p, prev_close, 0.0),
            )
        )

    # Compute 14-bin Volume-by-Price (VBP) chip distribution profile safely
    low_all = min(b.l for b in bars)
    high_all = max(b.h for b in bars)
    span = max(0.01, high_all - low_all)
    n_bins = 14
    bins = [0.0] * n_bins
    for b in bars:
        typical = (b.h + b.l + b.c) / 3.0
        idx_bin = min(n_bins - 1, max(0, int(((typical - low_all) / span) * n_bins)))
        bins[idx_bin] += max(0.1, b.turnoverYi)
    max_bin = max(bins) if bins else 1.0
    vbp_bins = [
        {
            "price": round(low_all + (i + 0.5) * (span / n_bins), 2),
            "weight": round(safe_div(w, max_bin, 0.0), 3),
        }
        for i, w in enumerate(bins)
    ]

    note_row = db.fetchone_dict(
        "SELECT intraday_note FROM stock_selection_pool WHERE UPPER(symbol) = ? AND trade_date = ?",
        [sym, selected_bar.iso],
    )
    caption = str(note_row["intraday_note"]) if note_row and note_row.get("intraday_note") else "分时均价黄线（VWAP）实时承接监控中"

    return StockChartResponse(
        symbol=sym,
        name=str(q_rows[-1]["name"]),
        trade_date=selected_bar.iso,
        prev_close=round(prev_close, 2),
        daily_bars=bars,
        intraday_bars=intraday_bars,
        intraday_points=[pt.price for pt in intraday_bars],
        intraday_caption=caption,
        vbp_bins=vbp_bins,
    )


@router.post("/odds-calc")
def calc_odds_endpoint(body: OddsCalcRequest) -> dict[str, Any]:
    return compute_odds_and_position(
        current_price=body.current_price,
        trig_price=body.trig_price,
        stop_price=body.stop_price,
        target_price=body.target_price,
        risk_budget_pct=body.risk_budget_pct,
    )
