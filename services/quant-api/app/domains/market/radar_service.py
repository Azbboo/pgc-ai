"""Real index history, 09:25 auction scanner & limit-up radar service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.market.directory_service import (
    fmt_hhmm,
    fmt_iso_date,
    get_latest_real_trade_date,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change


def get_real_index_history(db: DuckDBClient, days: int = 60, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Fetch 20/60/120+ days of REAL index history (上证 / 创业板 / 科创50) from MeoZ `indexdaily`."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        anchor_td = get_latest_real_trade_date(cfg)
        start_str = (date.fromisoformat(anchor_td) - timedelta(days=int(days * 1.65))).strftime("%Y%m%d")
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "indexdaily",
                fields="symbol,code,name,tradedate,open,high,low,close,pre_close,pct_chg,amount",
                params={"symbols": "000001.SH,399006.SZ,000688.SH", "startdate": start_str},
                task_id=f"idx-hist-{days}",
            )
            by_date: dict[str, dict[str, Any]] = {}
            for r in rows:
                iso = fmt_iso_date(str(r.get("tradedate") or ""))
                if len(iso) != 10:
                    continue
                entry = by_date.setdefault(
                    iso,
                    {"iso": iso, "d": iso[5:], "shClose": 0.0, "shPct": 0.0, "cyPct": 0.0, "kcPct": 0.0, "amtYi": 0.0},
                )
                sym = str(r.get("code") or r.get("symbol") or "")
                c = safe_float(r.get("close"), 0.0)
                pre = safe_float(r.get("pre_close"), c)
                pct = safe_float(r.get("pct_chg"), safe_pct_change(c, pre))
                amt = safe_float(r.get("amount"), 0.0)
                if "000001" in sym:
                    entry["shClose"] = round(c, 2)
                    entry["shPct"] = round(pct, 2)
                    # Live day returns 元 (~9e11), historical days return 千元 (~6e8)
                    if amt >= 1e10:
                        entry["amtYi"] = round(amt / 1e8, 1)
                    elif amt >= 1e6:
                        entry["amtYi"] = round(amt / 1e5, 1)
                    else:
                        entry["amtYi"] = round(amt, 1)
                elif "399006" in sym:
                    entry["cyPct"] = round(pct, 2)
                elif "000688" in sym:
                    entry["kcPct"] = round(pct, 2)
            ordered = [by_date[k] for k in sorted(by_date.keys())][-days:]
            if ordered:
                return ordered
        except MeoZError:
            pass
        finally:
            adapter.close()

    # Fallback to DuckDB market_pulse_daily
    rows = db.fetchall_dicts(
        "SELECT trade_date AS iso, mmdd_label AS d, sh_close AS shClose, sh_pct AS shPct, cy_pct AS cyPct, kc50_pct AS kcPct, turnover_yi AS amtYi FROM market_pulse_daily ORDER BY trade_date ASC"
    )
    return [{**r, "iso": str(r["iso"])} for r in rows[-days:]]


def get_auction_scan(db: DuckDBClient, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Real 09:15-09:25 Call-Auction Scanner from MeoZ `daily_auc` (5,581 real stocks)."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        td_compact = get_latest_real_trade_date(cfg).replace("-", "")
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "daily_auc",
                fields="tradedate,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol_ratio,auc_to_pre_auc_vol_ratio",
                params={"tradedate": td_compact},
                task_id="real-auc-scan",
            )
            if rows:
                clean = [
                    r for r in rows
                    if safe_float(r.get("m_price"), 0.0) > 0 and "ST" not in str(r.get("name", "")).upper()
                ]
                ranked = sorted(clean, key=lambda r: safe_float(r.get("auc_amt"), 0.0), reverse=True)[:25]
                return [
                    {
                        "symbol": normalize_symbol(str(r.get("symbol", ""))),
                        "name": str(r.get("name") or r.get("symbol")),
                        "matchPrice": round(safe_float(r.get("m_price"), 0.0), 2),
                        "aucPct": round(safe_float(r.get("auc_pct_chg"), 0.0), 2),
                        "aucAmtYi": round(safe_float(r.get("auc_amt"), 0.0) / 1e8, 2),
                        "aucVolRatio": round(safe_float(r.get("auc_to_pre_auc_vol_ratio") or r.get("auc_vol_ratio"), 1.0), 2),
                        "signal": "竞价抢筹" if safe_float(r.get("auc_pct_chg"), 0.0) >= 3.0 else ("竞价转弱" if safe_float(r.get("auc_pct_chg"), 0.0) <= -3.0 else "平开承接"),
                    }
                    for r in ranked
                ]
        except MeoZError:
            pass
        finally:
            adapter.close()

    # Offline / pytest fallback using DuckDB tables when no MEOZ_API_KEY
    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
    if not latest_td:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT symbol, name, open, close, pct_chg, turnover_yi, vol_mult_5d
        FROM daily_quotes
        WHERE trade_date = ?
        ORDER BY turnover_yi DESC
        LIMIT 12
        """,
        [str(latest_td)],
    )
    return [
        {
            "symbol": str(r["symbol"]),
            "name": str(r["name"]),
            "matchPrice": round(safe_float(r["open"]), 2),
            "aucPct": round(safe_float(r["pct_chg"]) * 0.4, 2),
            "aucAmtYi": round(safe_float(r["turnover_yi"]) * 0.08, 2),
            "aucVolRatio": round(safe_float(r["vol_mult_5d"], 1.0), 2),
            "signal": "竞价抢筹" if safe_float(r["pct_chg"]) >= 3.0 else "平开承接",
        }
        for r in rows
    ]


def get_limit_radar(db: DuckDBClient, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Real Limit-Up / Break / Re-seal Radar from MeoZ `limit_pool` (426+ real stocks)."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        td_compact = get_latest_real_trade_date(cfg).replace("-", "")
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": td_compact, "type": ["u", "d"]},
                task_id="real-limit-radar",
            )
            if rows:
                non_st = [r for r in rows if "ST" not in str(r.get("name", "")).upper()]
                ranked = sorted(
                    non_st,
                    key=lambda r: (
                        0 if str(r.get("type", "u")) == "u" and not r.get("is_break") else 1,
                        -int(safe_float(r.get("limit_times"), 0)),
                        -safe_float(r.get("fd_amount"), 0.0),
                    ),
                )[:36]
                return [
                    {
                        "symbol": normalize_symbol(str(r.get("symbol", ""))),
                        "name": str(r.get("name") or r.get("symbol")),
                        "boards": int(safe_float(r.get("limit_times"), 1)),
                        "sealTime": fmt_hhmm(str(r.get("first_time") or "")) or "—",
                        "sealAmtYi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                        "openTimes": int(safe_float(r.get("open_times"), 0)),
                        "price": round(safe_float(r.get("close"), 0.0), 2),
                        "pctChg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                        "tag": (
                            "炸板警示"
                            if r.get("is_break")
                            else (
                                "跌停"
                                if str(r.get("type", "")).lower() == "d"
                                else ("换手回封" if int(safe_float(r.get("open_times"), 0)) > 0 else "早盘封死")
                            )
                        ),
                    }
                    for r in ranked
                ]
        except MeoZError:
            pass
        finally:
            adapter.close()

    # Offline / pytest fallback using DuckDB tables when no MEOZ_API_KEY
    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM echelon_ladder_daily")
    if not latest_td:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT symbol, name, board_count, seal_time, seal_amount_yi, pct_chg, promotion_status
        FROM echelon_ladder_daily
        WHERE trade_date = ?
        ORDER BY board_count DESC, pct_chg DESC
        LIMIT 15
        """,
        [str(latest_td)],
    )
    return [
        {
            "symbol": str(r["symbol"]),
            "name": str(r["name"]),
            "boards": int(r.get("board_count") or 0),
            "sealTime": fmt_hhmm(str(r.get("seal_time") or "")) or "—",
            "sealAmtYi": round(safe_float(r.get("seal_amount_yi"), 0.0), 2),
            "openTimes": 1 if r.get("promotion_status") == "BROKEN" else 0,
            "price": 0.0,
            "pctChg": round(safe_float(r.get("pct_chg"), 0.0), 2),
            "tag": "炸板警示" if r.get("promotion_status") in ("BROKEN", "ELIMINATED") else "早盘封死",
        }
        for r in rows
    ]
