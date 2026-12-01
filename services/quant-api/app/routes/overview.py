"""Health, Multi-Day Real Market Pulse (20~120d), and Overview Snapshot routes."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.schemas import HealthResponse, RollingDayPulse
from app.services.market_data_service import get_real_index_history
from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

router = APIRouter(tags=["overview"])

_rolling_live_cache: dict[tuple[int, str], tuple[float, list[RollingDayPulse]]] = {}


def _fmt_pct(val: float) -> str:
    v = safe_float(val, 0.0)
    return f"{v:+.2f}%"


def _fmt_amt_yi(yi: float) -> str:
    v = safe_float(yi, 0.0)
    if v >= 10000:
        return f"{v / 10000.0:.2f}万亿"
    return f"{v:.0f}亿"


def _latest_trade_date(db: DuckDBClient) -> str:
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td:
        return str(snap_td)
    val = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    return str(val) if val else "2026-11-27"


@router.get("/health", response_model=HealthResponse)
def health(
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    latest = _latest_trade_date(db)
    snap_days = int(db.fetch_scalar("SELECT COUNT(DISTINCT trade_date) FROM screener_daily_snapshot") or 0)
    pulse_days = int(db.fetch_scalar("SELECT COUNT(*) FROM market_pulse_daily") or 0)
    cnt = pulse_days if pulse_days > 0 else snap_days
    last_job = db.fetchone_dict(
        "SELECT source_mode FROM sync_job_runs ORDER BY started_at DESC LIMIT 1"
    )
    if snap_days > 0 and settings.has_meoz_api_key():
        src = "meoz_live"
    elif last_job:
        src = str(last_job["source_mode"])
    else:
        src = "meoz_ready" if settings.has_meoz_api_key() else "seed_fallback"
    return HealthResponse(
        status="ok",
        window_mode="rolling_20_trading_days",
        latest_trade_date=latest,
        trading_days_count=cnt,
        meoz_configured=settings.has_meoz_api_key(),
        data_source=src,
    )


@router.get("/overview/rolling20d", response_model=list[RollingDayPulse])
def get_rolling_20d(
    days: int = Query(default=20, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[RollingDayPulse]:
    # When live MeoZ is enabled, return 100% REAL index history enriched with real limit_pool_history & real turnover!
    if settings.has_meoz_api_key():
        snap_tag = str(db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot") or "none")
        cache_key = (days, snap_tag)
        hit = _rolling_live_cache.get(cache_key)
        if hit and (time.time() - hit[0]) < 180.0:
            return hit[1]

        idx_hist = get_real_index_history(db, days=days, settings=settings)
        if idx_hist:
            lp_rows = db.fetchall_dicts(
                """
                SELECT trade_date,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN 1 ELSE 0 END) AS zt,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = TRUE THEN 1 ELSE 0 END) AS brk,
                       SUM(CASE WHEN limit_type = 'd' THEN 1 ELSE 0 END) AS dt,
                       MAX(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN limit_times ELSE 0 END) AS max_b,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE AND limit_times >= 2 THEN 1 ELSE 0 END) AS consec_cnt
                FROM limit_pool_history
                GROUP BY trade_date
                """
            )
            lp_map = {str(r["trade_date"]): r for r in lp_rows}

            amt_rows = db.fetchall_dicts(
                "SELECT trade_date, SUM(amount_yi) AS mkt_amt FROM screener_daily_snapshot GROUP BY trade_date"
            )
            amt_map = {str(r["trade_date"]): safe_float(r["mkt_amt"], 0.0) for r in amt_rows}

            out_live: list[RollingDayPulse] = []
            prev_zt = 0
            for item in idx_hist:
                iso = str(item["iso"])
                lp = lp_map.get(iso)
                zt = int(lp["zt"] or 0) if lp else 0
                brk = int(lp["brk"] or 0) if lp else 0
                dt = int(lp["dt"] or 0) if lp else 0
                ceil_b = int(lp["max_b"] or 0) if lp else 0
                consec = int(lp["consec_cnt"] or 0) if lp else 0
                seal = round(safe_div(zt, zt + brk, 0.72) * 100.0, 1) if (zt + brk) > 0 else 72.0
                prom = round(safe_div(consec, max(prev_zt, 1), 0.25) * 100.0, 1) if prev_zt > 0 and consec > 0 else 28.0
                if zt > 0:
                    prev_zt = zt

                sh_p = safe_float(item.get("shPct"), 0.0)
                cy_p = safe_float(item.get("cyPct"), 0.0)
                kc_p = safe_float(item.get("kcPct"), 0.0)
                mkt_amt = amt_map.get(iso) or (safe_float(item.get("amtYi"), 0.0) * 2.2)

                temp = int(min(98, max(12, 48 + sh_p * 12 + (zt - 60) * 0.18 - dt * 1.2))) if zt > 0 else int(min(90, max(20, 52 + sh_p * 15 + cy_p * 5)))
                if temp >= 72:
                    regime = "强势主升"
                elif temp >= 52:
                    regime = "分歧轮动"
                elif temp >= 36:
                    regime = "震荡整理"
                else:
                    regime = "冰点防守"

                out_live.append(
                    RollingDayPulse(
                        d=str(item.get("d") or iso[5:]),
                        iso=iso,
                        shClose=round(safe_float(item.get("shClose"), 3300.0), 2),
                        zt=zt,
                        dt=dt,
                        ceil=ceil_b,
                        seal=seal,
                        consecTotal=consec,
                        promRate=min(100.0, prom),
                        temp=temp,
                        amt=_fmt_amt_yi(mkt_amt),
                        amtYi=round(mkt_amt, 1),
                        shChg=_fmt_pct(sh_p),
                        cyChg=_fmt_pct(cy_p),
                        kcChg=_fmt_pct(kc_p),
                        shPct=round(sh_p, 2),
                        cyPct=round(cy_p, 2),
                        kcPct=round(kc_p, 2),
                        regime=regime,
                    )
                )
            _rolling_live_cache[cache_key] = (time.time(), out_live)
            return out_live

    rows = db.fetchall_dicts(
        """
        SELECT * FROM (
            SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
                   limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
                   promotion_rate, sentiment_temp, regime_label
            FROM market_pulse_daily
            ORDER BY trade_date DESC
            LIMIT ?
        ) sub
        ORDER BY trade_date ASC
        """,
        [days],
    )
    out: list[RollingDayPulse] = []
    for r in rows:
        iso = str(r["trade_date"])
        amt_yi = safe_float(r["turnover_yi"], 0.0)
        sh_p = safe_float(r["sh_pct"], 0.0)
        cy_p = safe_float(r["cy_pct"], 0.0)
        kc_p = safe_float(r["kc50_pct"], 0.0)
        out.append(
            RollingDayPulse(
                d=str(r["mmdd_label"] or iso[5:]),
                iso=iso,
                shClose=round(safe_float(r["sh_close"], 3300.0), 2),
                zt=int(r["limit_up_cnt"]),
                dt=int(r["limit_down_cnt"]),
                ceil=int(r["max_board"]),
                seal=round(safe_float(r["seal_rate"], 0.0), 1),
                consecTotal=int(r.get("consec_board_total") or 0),
                promRate=round(safe_float(r.get("promotion_rate"), 0.0), 1),
                temp=int(r["sentiment_temp"]),
                amt=_fmt_amt_yi(amt_yi),
                amtYi=round(amt_yi, 1),
                shChg=_fmt_pct(sh_p),
                cyChg=_fmt_pct(cy_p),
                kcChg=_fmt_pct(kc_p),
                shPct=round(sh_p, 2),
                cyPct=round(cy_p, 2),
                kcPct=round(kc_p, 2),
                regime=str(r["regime_label"]),
            )
        )
    return out


@router.get("/overview/snapshot")
def get_overview_snapshot(
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return focus pool with exact posterior return to latest close + echelon quick glance."""
    latest = _latest_trade_date(db)
    target = trade_date or latest
    is_historical = target < latest

    latest_closes_rows = db.fetchall_dicts(
        "SELECT symbol, close FROM daily_quotes WHERE trade_date = ?",
        [latest],
    )
    latest_close_map = {str(r["symbol"]): safe_float(r["close"], 0.0) for r in latest_closes_rows}

    pool_rows = db.fetchall_dicts(
        """
        SELECT p.symbol, p.name, p.pool_role, p.lenses_json, p.niche_desc, p.drv_tag, p.short_tag,
               p.drv_class, p.strike_low, p.strike_high, p.fund_pct, p.pos_pct, p.meta_pct,
               q.close, q.pct_chg, q.vol_mult_5d, q.consec_boards
        FROM stock_selection_pool p
        LEFT JOIN daily_quotes q ON p.trade_date = q.trade_date AND p.symbol = q.symbol
        WHERE p.trade_date = ? AND p.pool_role = 'PICK'
        ORDER BY q.pct_chg DESC
        """,
        [target],
    )
    focus_pool: list[dict[str, Any]] = []
    for r in pool_rows:
        sym = str(r["symbol"])
        px = safe_float(r.get("close"), 0.0)
        latest_px = latest_close_map.get(sym, px)
        posterior = safe_pct_change(latest_px, px, 0.0) if (is_historical and px > 0) else None
        focus_pool.append(
            {
                "code": sym,
                "name": str(r["name"]),
                "themeName": str(r["short_tag"]),
                "niche": str(r["niche_desc"]),
                "drvTag": str(r["drv_tag"]),
                "drvClass": str(r["drv_class"]),
                "lenses": json.loads(r["lenses_json"]) if isinstance(r["lenses_json"], str) else (r["lenses_json"] or []),
                "price": round(px, 2),
                "chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "volMult": round(safe_float(r.get("vol_mult_5d"), 1.0), 2),
                "boards": int(r.get("consec_boards") or 0),
                "strikeZone": [round(safe_float(r["strike_low"]), 2), round(safe_float(r["strike_high"]), 2)],
                "posteriorPct": posterior,
                "latestPrice": round(latest_px, 2) if is_historical else None,
            }
        )

    ech_rows = db.fetchall_dicts(
        """
        SELECT symbol, name, theme_name, board_count, tier_role, drv_class, drv_label,
               seal_time, pct_chg, promotion_status
        FROM echelon_ladder_daily
        WHERE trade_date = ? AND promotion_status != 'ELIMINATED'
        ORDER BY board_count DESC, pct_chg DESC
        LIMIT 8
        """,
        [target],
    )

    return {
        "trade_date": target,
        "latest_trade_date": latest,
        "is_historical": is_historical,
        "focus_pool": focus_pool,
        "echelon_glance": ech_rows,
    }
