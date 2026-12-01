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

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.engines.seat_authenticity import (
    DEFAULT_HOT_PROFILE,
    TRADER_PROFILES,
    is_shared_quant_branch,
    verify_seat_authenticity,
)
from app.services.hotmoney_review_service import (
    _classify_seat,
    _load_hotmoney_seat_dict,
    _norm_seat_name,
)
from app.services.market_data_service import (
    STARTER_ASHARE_DIRECTORY,
    ensure_starter_directory,
    get_recent_real_trade_dates,
    get_universal_kline,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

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


def _fetch_lhb_day_rows(trade_date: str, cfg: Settings) -> list[dict[str, Any]]:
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
    ad = MeoZAdapter(settings=cfg)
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
        role_type, trader_label, _desc = _classify_seat(seat_name, hm_entries)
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


def _collect_recent_lhb_rows(
    db: DuckDBClient,
    cfg: Settings,
    days: int = 10,
    symbol_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Combine local DuckDB `intel_lhb_seats` with recent live MeoZ LHB days."""
    hm_entries = _load_hotmoney_seat_dict(cfg)
    combined: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    scanned_dates: set[str] = set()

    # 1. Local DuckDB rows first (always available offline & in unit tests)
    params: list[Any] = []
    where = ""
    if symbol_filter:
        where = "WHERE UPPER(s.symbol) = ?"
        params.append(symbol_filter.upper())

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
        LIMIT 800
        """,
        params,
    )
    for r in db_rows:
        td = str(r["trade_date"])[:10]
        sym = str(r["symbol"]).upper()
        seat_name = str(r.get("seat_name") or "").strip()
        side = str(r.get("side") or "BUY").upper()
        role_type, trader_label, _ = _classify_seat(seat_name, hm_entries)
        hm_tag = str(r.get("hot_money_tag") or "").strip()
        if hm_tag and role_type == "NORMAL":
            role_type = "HOT"
            trader_label = hm_tag
        elif hm_tag and trader_label in ("", "普通席位", "活跃游资"):
            trader_label = hm_tag
        buy_wan = round(safe_float(r.get("buy_yi"), 0.0) * 10000.0, 1)
        sell_wan = round(safe_float(r.get("sell_yi"), 0.0) * 10000.0, 1)
        net_wan = round(safe_float(r.get("net_yi"), 0.0) * 10000.0, 1)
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
        recent_dates = get_recent_real_trade_dates(days=days, settings=cfg)
        if recent_dates:
            with ThreadPoolExecutor(max_workers=min(5, len(recent_dates))) as pool:
                futures = [pool.submit(_fetch_lhb_day_rows, td, cfg) for td in recent_dates]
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


def get_stock_kline_markers(
    db: DuckDBClient,
    symbol: str,
    range_key: str = "1y",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Compute real K-line DNA markers (板/炸/真席买/游资出) aligned to daily candle dates."""
    cfg = settings or get_settings()
    sym = normalize_symbol(symbol)
    kline = get_universal_kline(db, sym, "day", range_key, settings=cfg)
    bars: list[dict[str, Any]] = kline.get("bars") or []
    name = str(kline.get("name") or sym)
    limit_pct = _board_limit_pct(sym, name)
    zt_thr = limit_pct - 0.35
    break_close_thr = limit_pct * 0.68

    bar_by_date: dict[str, dict[str, Any]] = {str(b["iso"]): b for b in bars if b.get("iso")}

    # 1. Official limit_pool_history records for this stock
    lp_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times
        FROM limit_pool_history
        WHERE UPPER(symbol) = ?
        ORDER BY trade_date ASC
        """,
        [sym],
    )
    lp_map: dict[str, dict[str, Any]] = {str(r["td"])[:10]: r for r in lp_rows}

    # 2. Historical Dragon-Tiger seats (DB + cached recent MeoZ days)
    lhb_rows, _ = _collect_recent_lhb_rows(db, cfg, days=10, symbol_filter=sym)
    lhb_by_date: dict[str, list[dict[str, Any]]] = {}
    for row in lhb_rows:
        lhb_by_date.setdefault(row["trade_date"], []).append(row)

    markers: list[dict[str, Any]] = []
    zt_count = 0
    zb_count = 0
    lhb_count = 0
    high_conf_lhb_count = 0

    for b in bars:
        td = str(b.get("iso") or "")
        if not td:
            continue
        prev = safe_float(b.get("prev"), 0.0)
        close = safe_float(b.get("c"), 0.0)
        high = safe_float(b.get("h"), 0.0)
        pct = safe_float(b.get("pctChg"), 0.0)
        amt_yi = safe_float(b.get("turnoverYi"), 0.0)
        high_pct = safe_pct_change(high, prev, 0.0) if prev > 0 else pct

        lp = lp_map.get(td)
        is_zt = False
        is_zb = False
        boards = 0

        if lp:
            if bool(lp.get("is_break")):
                is_zb = True
            elif str(lp.get("limit_type") or "") == "u":
                is_zt = True
                boards = int(lp.get("limit_times") or 1)
        else:
            if pct >= zt_thr and close > 0:
                is_zt = True
            elif high_pct >= zt_thr and pct <= break_close_thr and close > 0:
                is_zb = True

        if is_zt:
            zt_count += 1
        if is_zb:
            zb_count += 1

        day_seats = lhb_by_date.get(td, [])
        annotated_seats: list[dict[str, Any]] = []
        if day_seats:
            lhb_count += 1
            buy_seats = [s for s in day_seats if s["side"] == "BUY"]
            total_buy = sum(s["buy_wan"] for s in buy_seats)
            top_buy = max((s["buy_wan"] for s in buy_seats), default=0.0)
            lasa_cnt = sum(1 for s in buy_seats if s["role_type"] == "LASA")

            for s in day_seats:
                is_buy = s["side"] == "BUY"
                buy1_ratio = safe_div(s["buy_wan"], max(total_buy, 1e-6), 0.0) if is_buy else 0.0
                auth = verify_seat_authenticity(
                    role_type=s["role_type"],
                    trader_name=s["trader_name"],
                    norm_seat_name=s["norm_seat_name"],
                    buy_wan=s["buy_wan"],
                    sell_wan=s["sell_wan"],
                    net_wan=s["net_wan"],
                    is_buy_side=is_buy,
                    is_buy1_solo=(is_buy and s["buy_wan"] >= top_buy and buy1_ratio >= 0.45),
                    buy1_ratio=buy1_ratio,
                    lasa_buy_seat_count=lasa_cnt,
                    stock_amount_yi=amt_yi or s["stock_amount_yi"],
                    stock_pct_chg=pct,
                    stock_turnover_rate=s["stock_turnover_rate"],
                )
                annotated_seats.append(
                    {
                        "side": s["side"],
                        "seat_name": s["seat_name"],
                        "trader_name": s["trader_name"],
                        "role_type": s["role_type"],
                        "buy_wan": s["buy_wan"],
                        "sell_wan": s["sell_wan"],
                        "net_wan": s["net_wan"],
                        "auth_grade": auth["auth_grade"],
                        "auth_label": auth["auth_label"],
                        "auth_reason": auth["auth_reason"],
                    }
                )

            annotated_seats.sort(key=lambda x: -max(x["buy_wan"], x["sell_wan"]))
            net_total_wan = round(sum(x["net_wan"] for x in annotated_seats), 1)
            high_buys = [
                x for x in annotated_seats if x["side"] == "BUY" and x["auth_grade"] == "HIGH" and x["role_type"] in ("HOT", "INST")
            ]
            if high_buys:
                high_conf_lhb_count += 1
            lead = high_buys[0] if high_buys else annotated_seats[0]
            is_net_buy = net_total_wan >= 0

            kind = "lhb_buy" if is_net_buy else "lhb_sell"
            short_prefix = "板·" if is_zt else ("炸·" if is_zb else "")
            short_label = (
                f"{short_prefix}真席买"
                if (is_net_buy and high_buys)
                else (f"{short_prefix}榜买" if is_net_buy else f"{short_prefix}游资出")
            )
            title = (
                f"{lead['trader_name']} 领衔净买 {net_total_wan:+.0f}万"
                if is_net_buy
                else f"{lead['trader_name']} 等龙虎榜净出 {net_total_wan:+.0f}万"
            )
            detail = (
                f"{td} 收{close:.2f} ({pct:+.2f}%) · "
                f"{'涨停上榜' if is_zt else ('炸板上榜' if is_zb else '龙虎上榜')} · "
                f"头号席位 {lead['trader_name']}({lead['auth_label']})"
            )
            markers.append(
                {
                    "date": td,
                    "kind": kind,
                    "short_label": short_label,
                    "title": title,
                    "detail": detail,
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": lead["trader_name"],
                    "auth_label": lead["auth_label"],
                    "auth_grade": lead["auth_grade"],
                    "net_wan": net_total_wan,
                    "seats": annotated_seats[:8],
                }
            )
        elif is_zt:
            b_lbl = f"{boards}板" if boards >= 2 else "板"
            detail = f"{td} 封死涨停 {close:.2f} ({pct:+.2f}%) · 成交 {amt_yi:.1f}亿"
            if lp and lp.get("first_time"):
                detail += f" · 首封 {lp['first_time']}"
            markers.append(
                {
                    "date": td,
                    "kind": "zt",
                    "short_label": b_lbl,
                    "title": f"涨停基因（{b_lbl}）",
                    "detail": detail,
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": "",
                    "auth_label": "",
                    "auth_grade": "",
                    "net_wan": 0.0,
                    "seats": [],
                }
            )
        elif is_zb:
            markers.append(
                {
                    "date": td,
                    "kind": "zb",
                    "short_label": "炸",
                    "title": "盘中炸板回落",
                    "detail": f"{td} 触及涨停后炸板回落，收 {close:.2f} ({pct:+.2f}%) · 成交 {amt_yi:.1f}亿",
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": "",
                    "auth_label": "",
                    "auth_grade": "",
                    "net_wan": 0.0,
                    "seats": [],
                }
            )

    # Keep the most informative markers if extremely dense (cap to latest 45 markers so chart stays crisp)
    if len(markers) > 45:
        markers = markers[-45:]

    latest_dna = "暂无明显涨停/龙虎记忆"
    if high_conf_lhb_count > 0:
        latest_dna = f"近周期 {zt_count} 次涨停 · {high_conf_lhb_count} 次高可信真席留痕"
    elif zt_count >= 3:
        latest_dna = f"强股性活跃标的 · 近周期 {zt_count} 次涨停 / {zb_count} 次炸板"
    elif zt_count > 0:
        latest_dna = f"具备资金记忆 · 近周期 {zt_count} 次涨停 / {zb_count} 次炸板"
    elif zb_count > 0:
        latest_dna = f"谨防冲高抛压 · 近周期 {zb_count} 次触板回落"

    return {
        "symbol": sym,
        "name": name,
        "board_limit_pct": limit_pct,
        "summary": {
            "zt_count": zt_count,
            "zb_count": zb_count,
            "lhb_count": lhb_count,
            "high_conf_lhb_count": high_conf_lhb_count,
            "latest_dna_tag": latest_dna,
        },
        "markers": markers,
        "bar_count": len(bar_by_date),
    }


def _lookup_next_day_perf(
    db: DuckDBClient,
    symbol: str,
    trade_date: str,
    event_close: float,
    cfg: Settings,
    allow_remote: bool = True,
) -> tuple[float | None, float | None]:
    """Return real (next_open_pct, next_close_pct) for `symbol` on the trading day immediately after `trade_date`."""
    sym = normalize_symbol(symbol)
    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, open, close, prev_close
        FROM kline_cache
        WHERE UPPER(symbol) = ? AND period = 'day' AND CAST(trade_date AS VARCHAR) >= ?
        ORDER BY trade_date ASC
        LIMIT 3
        """,
        [sym, trade_date],
    )
    if len(rows) < 2 and allow_remote and cfg.has_meoz_api_key():
        try:
            kline = get_universal_kline(db, sym, "day", "6m", settings=cfg)
            bars = kline.get("bars") or []
            rows = [
                {
                    "td": str(b["iso"]),
                    "open": safe_float(b["o"]),
                    "close": safe_float(b["c"]),
                    "prev_close": safe_float(b["prev"]),
                }
                for b in bars
                if str(b.get("iso") or "") >= trade_date
            ][:3]
        except Exception:
            rows = []

    if not rows:
        return None, None

    # Find strictly next trading day after trade_date
    base_close = event_close
    nxt: dict[str, Any] | None = None
    for r in rows:
        r_td = str(r["td"])[:10]
        if r_td == trade_date and base_close <= 0:
            base_close = safe_float(r.get("close"), 0.0)
        elif r_td > trade_date:
            nxt = r
            break

    if not nxt:
        return None, None

    denom = base_close if base_close > 0 else safe_float(nxt.get("prev_close"), 0.0)
    if denom <= 0:
        return None, None

    next_open = safe_float(nxt.get("open"), 0.0)
    next_close = safe_float(nxt.get("close"), 0.0)
    open_pct = round(safe_pct_change(next_open, denom, 0.0), 2) if next_open > 0 else None
    close_pct = round(safe_pct_change(next_close, denom, 0.0), 2) if next_close > 0 else None
    return open_pct, close_pct


def get_seat_dossier(
    db: DuckDBClient,
    trader_name: str,
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build real multi-day Hot-Money Seat Dossier with next-day open/close premium & win rate."""
    cfg = settings or get_settings()
    ensure_starter_directory(db)
    target = trader_name.strip()
    if not target:
        target = "游资席位"

    all_rows, scanned_days = _collect_recent_lhb_rows(db, cfg, days=12)

    # Stock directory map for industry attribution
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, name, industry FROM stock_directory")
    dir_map = {str(r["symbol"]): r for r in dir_rows}

    # Match target trader (by exact trader_name, partial alias, or normalized seat name)
    target_norm = _norm_seat_name(target)
    matched: list[dict[str, Any]] = []
    for row in all_rows:
        t_lbl = str(row.get("trader_name") or "").strip()
        s_norm = str(row.get("norm_seat_name") or "")
        if (
            t_lbl == target
            or (len(target) >= 2 and target in t_lbl)
            or (len(target_norm) >= 4 and target_norm in s_norm)
        ):
            matched.append(row)

    # Deduplicate per (trade_date, symbol) keeping highest active ticket and summing buy/sell across branches of same trader
    by_event: dict[tuple[str, str], dict[str, Any]] = {}
    for r in matched:
        ev_key = (r["trade_date"], r["symbol"])
        if ev_key not in by_event:
            dm = dir_map.get(r["symbol"]) or {}
            by_event[ev_key] = {
                "trade_date": r["trade_date"],
                "symbol": r["symbol"],
                "code": r["code"],
                "name": str(r.get("name") or dm.get("name") or r["symbol"]),
                "industry": str(r.get("industry") or dm.get("industry") or "A股"),
                "role_type": r["role_type"],
                "trader_name": r["trader_name"],
                "seat_name": r["seat_name"],
                "norm_seat_name": r["norm_seat_name"],
                "buy_wan": r["buy_wan"],
                "sell_wan": r["sell_wan"],
                "net_wan": r["net_wan"],
                "stock_pct_chg": r["stock_pct_chg"],
                "stock_close": r["stock_close"],
                "stock_amount_yi": r["stock_amount_yi"],
                "stock_turnover_rate": r["stock_turnover_rate"],
                "reason": r["reason"],
            }
        else:
            ev = by_event[ev_key]
            ev["buy_wan"] = round(ev["buy_wan"] + r["buy_wan"], 1)
            ev["sell_wan"] = round(ev["sell_wan"] + r["sell_wan"], 1)
            ev["net_wan"] = round(ev["net_wan"] + r["net_wan"], 1)
            if r["buy_wan"] > ev["buy_wan"] * 0.5:
                ev["seat_name"] = r["seat_name"]

    events = sorted(
        by_event.values(),
        key=lambda x: (x["trade_date"], abs(x["net_wan"])),
        reverse=True,
    )

    # Authenticate each event & look up real next-day open/close performance
    enriched: list[dict[str, Any]] = []
    remote_budget = 8
    for ev in events[:24]:
        is_buy = ev["net_wan"] >= 0 or ev["buy_wan"] >= ev["sell_wan"]
        auth = verify_seat_authenticity(
            role_type=ev["role_type"],
            trader_name=target if ev["role_type"] == "HOT" else ev["trader_name"],
            norm_seat_name=ev["norm_seat_name"],
            buy_wan=ev["buy_wan"],
            sell_wan=ev["sell_wan"],
            net_wan=ev["net_wan"],
            is_buy_side=is_buy,
            is_buy1_solo=False,
            buy1_ratio=0.0,
            lasa_buy_seat_count=0,
            stock_amount_yi=ev["stock_amount_yi"],
            stock_pct_chg=ev["stock_pct_chg"],
            stock_turnover_rate=ev["stock_turnover_rate"],
        )

        next_open: float | None = None
        next_close: float | None = None
        if is_buy:
            allow_rem = remote_budget > 0
            next_open, next_close = _lookup_next_day_perf(
                db,
                ev["symbol"],
                ev["trade_date"],
                ev["stock_close"],
                cfg,
                allow_remote=allow_rem,
            )
            if allow_rem:
                remote_budget -= 1

        next_verdict = "待次日验证"
        if not is_buy:
            next_verdict = "逢高兑现卖出"
        elif next_close is not None:
            if next_close >= 4.0:
                next_verdict = "大肉溢价"
            elif next_close > 0:
                next_verdict = "温和正溢价"
            elif next_close <= -4.5:
                next_verdict = "次日大面核按钮"
            else:
                next_verdict = "次日分歧回落"

        enriched.append(
            {
                "trade_date": ev["trade_date"],
                "symbol": ev["symbol"],
                "code": ev["code"],
                "name": ev["name"],
                "industry": ev["industry"],
                "side": "BUY" if is_buy else "SELL",
                "buy_wan": ev["buy_wan"],
                "sell_wan": ev["sell_wan"],
                "net_wan": ev["net_wan"],
                "seat_name": ev["seat_name"],
                "auth_grade": auth["auth_grade"],
                "auth_label": auth["auth_label"],
                "auth_reason": auth["auth_reason"],
                "event_pct_chg": ev["stock_pct_chg"],
                "next_open_pct": next_open,
                "next_close_pct": next_close,
                "next_verdict": next_verdict,
            }
        )

    total_cnt = len(enriched)
    buy_events = [x for x in enriched if x["side"] == "BUY"]
    high_cnt = sum(1 for x in enriched if x["auth_grade"] == "HIGH")
    high_ratio = round(safe_div(high_cnt, total_cnt, 0.0) * 100.0, 1)
    avg_buy_wan = round(safe_div(sum(x["buy_wan"] for x in buy_events), len(buy_events), 0.0), 1)
    total_net_yi = round(sum(x["net_wan"] for x in enriched) / 10000.0, 2)

    tracked_open = [x["next_open_pct"] for x in buy_events if x["next_open_pct"] is not None]
    tracked_close = [x["next_close_pct"] for x in buy_events if x["next_close_pct"] is not None]
    next_open_avg = round(safe_div(sum(tracked_open), len(tracked_open), 0.0), 2) if tracked_open else None
    next_close_avg = round(safe_div(sum(tracked_close), len(tracked_close), 0.0), 2) if tracked_close else None
    win_cnt = sum(1 for v in tracked_close if v > 0)
    win_rate = round(safe_div(win_cnt, len(tracked_close), 0.0) * 100.0, 1) if tracked_close else None

    # Preferred industries
    ind_agg: dict[str, dict[str, Any]] = {}
    for x in enriched:
        ind = x["industry"] or "A股"
        slot = ind_agg.setdefault(ind, {"industry": ind, "count": 0, "net_wan": 0.0})
        slot["count"] += 1
        slot["net_wan"] = round(slot["net_wan"] + x["net_wan"], 1)
    preferred_industries = sorted(
        ind_agg.values(),
        key=lambda x: (-x["count"], -abs(x["net_wan"])),
    )[:5]

    profile = TRADER_PROFILES.get(target, DEFAULT_HOT_PROFILE)
    shared_risk = profile.shared_branch_risk or any(
        is_shared_quant_branch(_norm_seat_name(x["seat_name"])) for x in enriched
    )

    # Honest trader style diagnosis
    if "拉萨" in target:
        style_tag = "散户接盘集散席"
        style_tone = "down"
        style_verdict = "东财拉萨系多为中小散户集中席位，若高位集中登买榜需防范次日缺乏合力的踩踏风险。"
    elif total_cnt == 0:
        style_tag = "近期暂未高频现身"
        style_tone = "optic"
        style_verdict = f"近 {max(scanned_days, 1)} 个交易日龙虎榜暂未检索到「{target}」的活跃出手记录。"
    elif high_ratio < 45.0 and total_cnt >= 3:
        style_tag = "警惕混居/蹭席偏多"
        style_tone = "gold"
        style_verdict = (
            f"近 {scanned_days} 日共现身 {total_cnt} 次，但高可信真席占比仅 {high_ratio:.0f}%，"
            "营业部混居或小单蹭席较多，切忌盲目当成大佬本人重仓跟买。"
        )
    elif win_rate is not None and next_close_avg is not None:
        if win_rate >= 60.0 and next_close_avg >= 1.5:
            style_tag = "高溢价格局强席"
            style_tone = "up"
            style_verdict = (
                f"近 {scanned_days} 日买入后次日收盘胜率 {win_rate:.0f}%、平均收益 {next_close_avg:+.2f}%，"
                f"次日开盘平均溢价 {(next_open_avg or 0):+.2f}%，具备真实市场号召力与承接格局。"
            )
        elif (next_open_avg or 0) >= 1.5 and next_close_avg < 0:
            style_tag = "高开兑现一日游"
            style_tone = "gold"
            style_verdict = (
                f"次日开盘虽有 {(next_open_avg or 0):+.2f}% 溢价，但收盘均值回落至 {next_close_avg:+.2f}%，"
                "典型「早盘拉高砸盘兑现」节奏，次日绝不可无脑追高接盘！"
            )
        elif next_close_avg <= -1.5:
            style_tag = "近期胜率承压"
            style_tone = "down"
            style_verdict = (
                f"近期买入次日平均收盘 {next_close_avg:+.2f}%（胜率 {win_rate:.0f}%），"
                "当前阶段该席位溢价偏弱，宜观察承接而非盲从席位名气。"
            )
        else:
            style_tag = "活跃博弈短线席"
            style_tone = "optic"
            style_verdict = (
                f"近 {scanned_days} 日高可信真席占比 {high_ratio:.0f}%，次日收盘胜率 {win_rate:.0f}%，"
                "重在结合主线地位与次日 09:25 竞价强弱决定去留。"
            )
    else:
        style_tag = "活跃追踪席位"
        style_tone = "optic"
        style_verdict = (
            f"近 {scanned_days} 日共捕捉 {total_cnt} 次上榜（高可信真席 {high_cnt} 次），"
            f"典型单笔买入约 {avg_buy_wan:.0f} 万；{profile.style_hint}。"
        )

    return {
        "trader_name": target,
        "trade_date": trade_date or "",
        "scan_days": max(scanned_days, 1),
        "profile_hint": profile.style_hint,
        "shared_branch_risk": shared_risk,
        "style_tag": style_tag,
        "style_tone": style_tone,
        "style_verdict": style_verdict,
        "stats": {
            "total_appearances": total_cnt,
            "buy_appearances": len(buy_events),
            "high_conf_count": high_cnt,
            "high_conf_ratio_pct": high_ratio,
            "avg_buy_wan": avg_buy_wan,
            "total_net_yi": total_net_yi,
            "tracked_next_count": len(tracked_close),
            "next_open_avg_pct": next_open_avg,
            "next_close_avg_pct": next_close_avg,
            "next_win_rate_pct": win_rate,
        },
        "preferred_industries": preferred_industries,
        "recent_trades": enriched[:16],
    }


def get_drill_pack(
    db: DuckDBClient,
    symbol: str | None = None,
    mode: str = "random",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build a realistic A-share K-Line Time-Machine blind trading drill pack from real daily bars."""
    cfg = settings or get_settings()
    ensure_starter_directory(db)
    rng = random.SystemRandom()

    chosen_sym = normalize_symbol(symbol) if symbol and mode != "random" else ""
    if not chosen_sym:
        # Prefer genuine active / dragon stocks from limit_pool_history & kline_cache
        pool_rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym, COUNT(*) AS cnt
            FROM limit_pool_history
            WHERE limit_type = 'u' AND NOT is_break
            GROUP BY UPPER(symbol)
            HAVING COUNT(*) >= 2
            ORDER BY cnt DESC
            LIMIT 40
            """
        )
        candidates = [str(r["sym"]) for r in pool_rows if r.get("sym")]
        if len(candidates) < 8:
            kc_rows = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym, COUNT(*) AS cnt
                FROM kline_cache
                WHERE period = 'day'
                GROUP BY UPPER(symbol)
                HAVING COUNT(*) >= 90
                LIMIT 40
                """
            )
            candidates.extend(str(r["sym"]) for r in kc_rows if r.get("sym"))
        if not candidates:
            candidates = [row[0] for row in STARTER_ASHARE_DIRECTORY]
        # Avoid convertible bonds or indices
        candidates = [
            c
            for c in dict.fromkeys(candidates)
            if not c.split(".")[0].startswith(("11", "12", "88", "399"))
        ]
        chosen_sym = rng.choice(candidates) if candidates else "600410.SH"

    kline = get_universal_kline(db, chosen_sym, "day", "3y", settings=cfg)
    all_bars: list[dict[str, Any]] = kline.get("bars") or []
    stock_name = str(kline.get("name") or chosen_sym)
    industry = str(kline.get("industry") or "A股个股")
    limit_pct = _board_limit_pct(chosen_sym, stock_name)

    total = len(all_bars)
    if total < 25:
        # Graceful edge fallback if extremely new stock
        start_idx = max(5, total // 2)
        window = all_bars
    else:
        context_len = min(55, max(20, total // 2))
        drill_len = min(45, max(15, total - context_len))
        win_len = context_len + drill_len
        if total <= win_len:
            window = all_bars
            start_idx = max(10, len(window) - drill_len)
        else:
            # Scan candidate windows and prefer exciting windows (high volatility / real waves)
            scored_starts: list[tuple[float, int]] = []
            step = max(5, (total - win_len) // 18)
            for s_idx in range(0, total - win_len + 1, step):
                drill_slice = all_bars[s_idx + context_len : s_idx + win_len]
                closes = [safe_float(b["c"]) for b in drill_slice if safe_float(b["c"]) > 0]
                if len(closes) < 10:
                    continue
                hi = max(closes)
                lo = min(closes)
                swing = safe_div(hi - lo, lo, 0.0) * 100.0
                zt_hits = sum(1 for b in drill_slice if safe_float(b.get("pctChg")) >= limit_pct - 0.35)
                scored_starts.append((swing + zt_hits * 12.0, s_idx))

            scored_starts.sort(key=lambda x: -x[0])
            top_pool = scored_starts[: max(1, min(6, len(scored_starts)))]
            pick_start = rng.choice(top_pool)[1] if top_pool else max(0, total - win_len)
            window = all_bars[pick_start : pick_start + win_len]
            start_idx = context_len

    drill_slice = window[start_idx:]
    entry_px = safe_float(window[max(0, start_idx - 1)].get("c"), 1.0)
    exit_px = safe_float(drill_slice[-1].get("c"), entry_px) if drill_slice else entry_px
    buy_hold_pct = round(safe_pct_change(exit_px, entry_px, 0.0), 2)

    closes = [safe_float(b.get("c"), entry_px) for b in drill_slice] or [entry_px]
    max_runup_pct = round(safe_pct_change(max(closes), entry_px, 0.0), 2)
    peak = entry_px
    max_dd = 0.0
    for c in closes:
        if c > peak:
            peak = c
        dd = safe_div(peak - c, max(peak, 1e-6), 0.0) * 100.0
        if dd > max_dd:
            max_dd = dd
    max_dd = round(max_dd, 2)

    zt_in_drill = sum(1 for b in drill_slice if safe_float(b.get("pctChg")) >= limit_pct - 0.35)
    if zt_in_drill >= 3 and max_runup_pct >= 30:
        diff_tag = "主升妖股浪"
    elif buy_hold_pct <= -15 or max_dd >= 28:
        diff_tag = "退潮避雷试炼"
    elif max_runup_pct >= 18:
        diff_tag = "波段强震洗盘"
    else:
        diff_tag = "震荡节奏练盘"

    date_span = (
        f"{drill_slice[0]['iso']} ~ {drill_slice[-1]['iso']}"
        if drill_slice
        else ""
    )

    return {
        "symbol": chosen_sym,
        "code": chosen_sym.split(".")[0],
        "name": stock_name,
        "industry": industry,
        "board_limit_pct": limit_pct,
        "start_idx": start_idx,
        "total_bars": len(window),
        "drill_bars_count": len(drill_slice),
        "date_span": date_span,
        "difficulty_tag": diff_tag,
        "zt_in_drill": zt_in_drill,
        "actual_buy_hold_pct": buy_hold_pct,
        "max_runup_pct": max_runup_pct,
        "max_drawdown_pct": max_dd,
        "bars": window,
    }
