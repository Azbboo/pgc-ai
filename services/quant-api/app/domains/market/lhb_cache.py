"""PGC-AI v6.0 Creative Pro-Trader Analytics Engine:

1. K-Line DNA & Hot-Money Footprint Markers (`get_stock_kline_markers`):
   Combines real multi-year daily K-lines, limit-up/broken-board history, and
   4-dimension authenticated Dragon-Tiger List seat records to stamp actionable
   DNA markers directly onto the candlestick chart.

2. Hot-Money Seat Dossier & Next-Day Premium Tracker (`get_seat_dossier`):
   Aggregates multi-day real Dragon-Tiger List appearances for a famous trader/seat,
   joins each event with real next-day open/close K-line returns, and computes
   authentic hit rate, next-day open premium, close win rate, and trader style.

3. K-Line Time-Machine Blind Trading Drill Pack (`get_drill_pack`):
   Extracts exciting real historical A-share windows (context + blind drill bars)
   for T+1 / limit-board realistic blind-box short-term trading practice.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.config import Settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.review.seat_registry import ensure_seed_seat_aliases, list_seat_aliases
from app.services.hotmoney_review_service import (
    _classify_seat,
    _load_hotmoney_seat_dict,
    _norm_seat_name,
)
from app.services.market_data_service import (
    get_recent_real_trade_dates,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_lhb_day_cache_lock = threading.Lock()
_lhb_day_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_LHB_CACHE_TTL = 1800.0  # 30 minutes


def _board_limit_pct(symbol: str, name: str = "") -> float:
    clean = symbol.split(".")[0].strip()
    if "ST" in name.upper():
        return 5.0
    if symbol.upper().endswith(".BJ") or clean.startswith(("8", "92", "43")):
        return 30.0
    if clean.startswith(("300", "301", "688", "689")):
        return 20.0
    return 10.0


def _fetch_lhb_day_rows(
    trade_date: str,
    cfg: Settings,
    *,
    alias_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and cache a single trading day's real MeoZ LHB seats (normalized)."""
    now = time.time()
    with _lhb_day_cache_lock:
        cached = _lhb_day_cache.get(trade_date)
        if cached and (now - cached[0]) < _LHB_CACHE_TTL:
            return cached[1]

    if not cfg.has_meoz_api_key():
        return []

    td_compact = trade_date.replace("-", "")
    hm_entries = _load_hotmoney_seat_dict(cfg)
    ad = get_meoz_adapter(cfg)
    try:
        raw_seats = ad.query(
            "longhubang_seat",
            params={"tradedate": td_compact},
            task_id=f"dossier-seat-{td_compact}",
            force_history=True,
        )
        raw_stocks = ad.query(
            "longhubang_stock",
            params={"tradedate": td_compact},
            task_id=f"dossier-stk-{td_compact}",
            force_history=True,
        )
    except MeoZError:
        raw_seats = []
        raw_stocks = []
    finally:
        ad.close()

    stock_meta: dict[str, dict[str, Any]] = {}
    for st in raw_stocks:
        code6 = str(st.get("symbol") or "").split(".")[0]
        if not code6:
            continue
        stock_meta[code6] = {
            "name": str(st.get("name") or ""),
            "pct_chg": round(safe_float(st.get("pct_chg"), 0.0), 2),
            "close": round(safe_float(st.get("close"), 0.0), 2),
            "amount_yi": round(safe_float(st.get("amount"), 0.0) / 1e8, 2),
            "turnover_rate": round(safe_float(st.get("turnover_rate"), 0.0), 1),
            "reason": str(st.get("reason") or "龙虎榜上榜"),
        }

    # Deduplicate per (code6, side, seat_name) keeping largest amount
    dedup: dict[tuple[str, int, str], dict[str, Any]] = {}
    for r in raw_seats:
        code6 = str(r.get("symbol") or "").split(".")[0]
        name = str(r.get("name") or stock_meta.get(code6, {}).get("name") or "")
        if not code6 or code6.startswith(("11", "12")) or "ST" in name.upper() or "退" in name:
            continue
        seat_name = str(r.get("seat_name") or "").strip()
        if not seat_name:
            continue
        side_int = int(r.get("side") or 0)
        buy_wan = round(safe_float(r.get("buy"), 0.0) / 1e4, 1)
        sell_wan = round(safe_float(r.get("sell"), 0.0) / 1e4, 1)
        net_wan = round(safe_float(r.get("net_buy"), (buy_wan - sell_wan) * 1e4) / 1e4, 1)
        role_type, trader_label, _desc = _classify_seat(seat_name, hm_entries, alias_rows=alias_rows)
        sm = stock_meta.get(code6) or {}

        key = (code6, side_int, seat_name)
        score = max(buy_wan, sell_wan)
        if key not in dedup or score > max(dedup[key]["buy_wan"], dedup[key]["sell_wan"]):
            dedup[key] = {
                "trade_date": trade_date,
                "symbol": normalize_symbol(code6),
                "code": code6,
                "name": name,
                "side": "BUY" if side_int == 0 else "SELL",
                "seat_name": seat_name,
                "norm_seat_name": _norm_seat_name(seat_name),
                "role_type": role_type,
                "trader_name": trader_label,
                "buy_wan": buy_wan,
                "sell_wan": sell_wan,
                "net_wan": net_wan,
                "stock_pct_chg": safe_float(sm.get("pct_chg"), 0.0),
                "stock_close": safe_float(sm.get("close"), 0.0),
                "stock_amount_yi": safe_float(sm.get("amount_yi"), 0.0),
                "stock_turnover_rate": safe_float(sm.get("turnover_rate"), 0.0),
                "reason": str(sm.get("reason") or r.get("reason") or "龙虎榜上榜"),
            }

    rows = list(dedup.values())
    with _lhb_day_cache_lock:
        _lhb_day_cache[trade_date] = (now, rows)
    return rows


def _sanitize_yi(val: Any) -> float:
    num = safe_float(val, 0.0)
    if abs(num) > 500.0:
        return round(num / 1e8, 4)
    return num


def _collect_recent_lhb_rows(
    db: DuckDBClient,
    cfg: Settings,
    days: int = 10,
    symbol_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Combine local DuckDB `intel_lhb_seats` with recent live MeoZ LHB days."""
    ensure_seed_seat_aliases(db)
    try:
        alias_rows = list_seat_aliases(db, active_only=True)
    except Exception:
        alias_rows = None
    hm_entries = _load_hotmoney_seat_dict(cfg)
    combined: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    scanned_dates: set[str] = set()

    date_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM intel_lhb_seats ORDER BY td DESC LIMIT ?",
        [max(5, days)],
    )
    allowed_dates = [str(x["td"])[:10] for x in date_rows if x.get("td")]
    min_td = min(allowed_dates) if allowed_dates else ""

    # 1. Local DuckDB rows first (always available offline & in unit tests)
    params: list[Any] = []
    clauses: list[str] = []
    if symbol_filter:
        clauses.append("UPPER(s.symbol) = ?")
        params.append(symbol_filter.upper())
    if min_td:
        clauses.append("CAST(s.trade_date AS VARCHAR) >= ?")
        params.append(min_td)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    db_rows = db.fetchall_dicts(
        f"""
        SELECT
            CAST(s.trade_date AS VARCHAR) AS trade_date,
            UPPER(s.symbol) AS symbol,
            COALESCE(m.name, d.name, s.symbol) AS name,
            COALESCE(d.industry, 'A股') AS industry,
            s.side,
            s.seat_name,
            s.hot_money_tag,
            s.seat_category,
            s.buy_yi,
            s.sell_yi,
            s.net_yi,
            COALESCE(m.pct_chg, 0.0) AS stock_pct_chg,
            COALESCE(m.close, 0.0) AS stock_close,
            COALESCE(m.reason, '龙虎榜上榜') AS reason
        FROM intel_lhb_seats s
        LEFT JOIN intel_lhb_summary m ON s.trade_date = m.trade_date AND UPPER(s.symbol) = UPPER(m.symbol)
        LEFT JOIN stock_directory d ON UPPER(s.symbol) = UPPER(d.symbol)
        {where}
        ORDER BY s.trade_date DESC
        LIMIT 8000
        """,
        params,
    )
    for r in db_rows:
        td = str(r["trade_date"])[:10]
        sym = str(r["symbol"]).upper()
        seat_name = str(r.get("seat_name") or "").strip()
        side = str(r.get("side") or "BUY").upper()
        role_type, trader_label, _ = _classify_seat(seat_name, hm_entries, alias_rows=alias_rows)
        hm_tag = str(r.get("hot_money_tag") or "").strip()
        if hm_tag and role_type == "NORMAL":
            role_type = "HOT"
            trader_label = hm_tag
        elif hm_tag and trader_label in ("", "普通席位", "活跃游资"):
            trader_label = hm_tag
        buy_wan = round(_sanitize_yi(r.get("buy_yi")) * 10000.0, 1)
        sell_wan = round(_sanitize_yi(r.get("sell_yi")) * 10000.0, 1)
        net_wan = round(buy_wan - sell_wan, 1) if abs(safe_float(r.get("net_yi"), 0.0)) > 500.0 else round(
            _sanitize_yi(r.get("net_yi")) * 10000.0, 1
        )
        scanned_dates.add(td)
        key = (td, sym, side, seat_name)
        combined[key] = {
            "trade_date": td,
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(r.get("name") or sym),
            "industry": str(r.get("industry") or "A股"),
            "side": side,
            "seat_name": seat_name,
            "norm_seat_name": _norm_seat_name(seat_name),
            "role_type": role_type,
            "trader_name": trader_label or hm_tag or "普通席位",
            "buy_wan": buy_wan,
            "sell_wan": sell_wan,
            "net_wan": net_wan,
            "stock_pct_chg": round(safe_float(r.get("stock_pct_chg"), 0.0), 2),
            "stock_close": round(safe_float(r.get("stock_close"), 0.0), 2),
            "stock_amount_yi": 0.0,
            "stock_turnover_rate": 0.0,
            "reason": str(r.get("reason") or "龙虎榜上榜"),
        }

    # 2. Live MeoZ multi-day LHB enrichment (parallel + 30min cache)
    if cfg.has_meoz_api_key():
        recent_dates = get_recent_real_trade_dates(days=min(days, 20), settings=cfg)
        if recent_dates:
            with ThreadPoolExecutor(max_workers=min(5, len(recent_dates))) as pool:
                futures = [pool.submit(_fetch_lhb_day_rows, td, cfg, alias_rows=alias_rows) for td in recent_dates]
                for td, fut in zip(recent_dates, futures, strict=False):
                    try:
                        day_rows = fut.result()
                    except Exception:
                        day_rows = []
                    if day_rows:
                        scanned_dates.add(td)
                    for row in day_rows:
                        if symbol_filter and row["symbol"].upper() != symbol_filter.upper():
                            continue
                        key = (row["trade_date"], row["symbol"], row["side"], row["seat_name"])
                        combined[key] = row

    return list(combined.values()), len(scanned_dates)


