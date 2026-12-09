"""Hot-Money Stock & Trader Estimated Holdings Engine (Rolling Window + Exit Decay + MTM Calibration).

Strict OLTP/OLAP SQL separation:
- OLTP queries: `lhb_seat_aliases` (via `list_seat_aliases`).
- OLAP queries: `intel_lhb_seats`, `intel_lhb_summary`, `stock_directory`, `screener_daily_snapshot`, `kline_cache`, `daily_quotes`.
- Merging, deduplication, and mark-to-market simulation run strictly in Python memory.
"""

from __future__ import annotations

import math
from typing import Any

from app.config import Settings, get_settings
from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
from app.domains.review.seat_registry import (
    ensure_seed_seat_aliases,
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
)
from app.engines.seat_authenticity import TRADER_PROFILES, verify_seat_authenticity
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

_STATUS_LABELS: dict[str, str] = {
    "ACTIVE": "高置信在场",
    "WATCH": "持仓观察",
    "SUSPECTED_EXIT": "疑似已离场",
}


def _short_branch_label(seat_name: str, norm_seat: str) -> str:
    txt = norm_seat or seat_name
    for tok in ("中国", "股份有限公司", "有限责任公司", "证券营业部", "营业部", "证券", "分公司"):
        txt = txt.replace(tok, "")
    return txt.strip() or seat_name[:12]


def _load_price_series(
    db: DuckDBClient,
    symbols: list[str],
    min_td: str,
) -> tuple[dict[str, list[tuple[str, float, float, float]]], list[str]]:
    """Load daily (trade_date, close, pct_chg, amount_yi) for touched symbols from OLAP tables."""
    clean_syms = list(dict.fromkeys(normalize_symbol(s).upper() for s in symbols if s))
    if not clean_syms:
        return {}, []
    placeholders = ", ".join("?" for _ in clean_syms)
    series: dict[str, dict[str, tuple[float, float, float]]] = {}
    all_dates: set[str] = set()

    queries = (
        (
            f"SELECT UPPER(symbol) AS symbol, CAST(trade_date AS VARCHAR) AS td, "
            f"close, pct_chg, COALESCE(amount_yi, 0.0) AS amount_yi "
            f"FROM screener_daily_snapshot "
            f"WHERE UPPER(symbol) IN ({placeholders}) AND CAST(trade_date AS VARCHAR) >= ? "
            f"ORDER BY symbol ASC, trade_date ASC"
        ),
        (
            f"SELECT UPPER(symbol) AS symbol, CAST(trade_date AS VARCHAR) AS td, "
            f"close, pct_chg, COALESCE(amount_yi, 0.0) AS amount_yi "
            f"FROM kline_cache "
            f"WHERE period = 'day' AND UPPER(symbol) IN ({placeholders}) AND CAST(trade_date AS VARCHAR) >= ? "
            f"ORDER BY symbol ASC, trade_date ASC"
        ),
        (
            f"SELECT UPPER(symbol) AS symbol, CAST(trade_date AS VARCHAR) AS td, "
            f"close, pct_chg, COALESCE(turnover_yi, 0.0) AS amount_yi "
            f"FROM daily_quotes "
            f"WHERE UPPER(symbol) IN ({placeholders}) AND CAST(trade_date AS VARCHAR) >= ? "
            f"ORDER BY symbol ASC, trade_date ASC"
        ),
    )

    for sql in queries:
        rows = db.fetchall_dicts(sql, [*clean_syms, min_td[:10]])
        for r in rows:
            sym = normalize_symbol(str(r.get("symbol") or "")).upper()
            td = str(r.get("td") or "")[:10]
            cl = safe_float(r.get("close"), 0.0)
            pct = safe_float(r.get("pct_chg"), 0.0)
            amt = safe_float(r.get("amount_yi"), 0.0)
            if sym and td and cl > 0 and math.isfinite(cl):
                bucket = series.setdefault(sym, {})
                if td not in bucket:
                    bucket[td] = (cl, pct, max(0.0, amt))
                    all_dates.add(td)
        if len(series) >= len(clean_syms):
            break

    out: dict[str, list[tuple[str, float, float, float]]] = {}
    for sym, date_map in series.items():
        out[sym] = [(td, vals[0], vals[1], vals[2]) for td, vals in sorted(date_map.items())]
    return out, sorted(all_dates)


def _simulate_all_positions(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    settings: Settings | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Core simulator producing per-(holder, symbol) estimated holding positions."""
    win_days = max(5, min(60, int(days)))
    clean_scope = scope if scope in ("hotmoney", "hotmoney_inst", "all_active") else "hotmoney"
    clean_mode = mode if mode in ("calibrated", "raw_net") else "calibrated"
    cfg = settings or get_settings()

    # 1. Load OLTP seat aliases cleanly first
    ensure_seed_seat_aliases(db)
    alias_rows = list_seat_aliases(db, active_only=True)
    hm_entries = _load_hotmoney_seat_dict(cfg)

    # 2. Load OLAP date window
    date_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM intel_lhb_seats ORDER BY td DESC LIMIT ?",
        [win_days],
    )
    allowed_dates = sorted({str(r["td"])[:10] for r in date_rows if r.get("td")})
    if not allowed_dates:
        return [], {
            "days": win_days,
            "actual_days": 0,
            "latest_trade_date": "",
            "scope": clean_scope,
            "mode": clean_mode,
        }

    min_td = allowed_dates[0]
    latest_lhb_td = allowed_dates[-1]

    raw_rows = db.fetchall_dicts(
        """
        SELECT
            CAST(s.trade_date AS VARCHAR) AS trade_date,
            UPPER(s.symbol) AS symbol,
            COALESCE(m.name, d.name, s.symbol) AS stock_name,
            COALESCE(d.industry, 'A股') AS industry,
            UPPER(s.side) AS side,
            s.seat_name,
            s.buy_yi,
            s.sell_yi,
            s.net_yi,
            COALESCE(m.pct_chg, 0.0) AS stock_pct_chg,
            COALESCE(m.close, 0.0) AS stock_close
        FROM intel_lhb_seats s
        LEFT JOIN intel_lhb_summary m ON s.trade_date = m.trade_date AND UPPER(s.symbol) = UPPER(m.symbol)
        LEFT JOIN stock_directory d ON UPPER(s.symbol) = UPPER(d.symbol)
        WHERE CAST(s.trade_date AS VARCHAR) >= ?
        ORDER BY s.trade_date ASC
        """,
        [min_td],
    )
    if not raw_rows:
        return [], {
            "days": win_days,
            "actual_days": len(allowed_dates),
            "latest_trade_date": latest_lhb_td,
            "scope": clean_scope,
            "mode": clean_mode,
        }

    # 3. Same-day, same-seat deduplication across BUY and SELL sides
    dedup_events: dict[tuple[str, str, str], dict[str, Any]] = {}
    all_symbols: set[str] = set()
    for r in raw_rows:
        td = str(r.get("trade_date") or "")[:10]
        sym = normalize_symbol(str(r.get("symbol") or "")).upper()
        sname = str(r.get("seat_name") or "").strip()
        if not td or not sym or not sname:
            continue
        all_symbols.add(sym)
        norm_seat = normalize_seat_pattern(sname)
        dkey = (td, sym, norm_seat or sname)

        raw_buy = safe_float(r.get("buy_yi"), 0.0)
        raw_sell = safe_float(r.get("sell_yi"), 0.0)
        raw_net = safe_float(r.get("net_yi"), 0.0)
        buy_yi = round(raw_buy / 1e8, 4) if abs(raw_buy) > 500.0 else round(max(0.0, raw_buy), 4)
        sell_yi = round(raw_sell / 1e8, 4) if abs(raw_sell) > 500.0 else round(max(0.0, raw_sell), 4)
        # Fallback if a SELL-only row stored net_yi without sell_yi
        if r.get("side") == "SELL" and sell_yi <= 0 and raw_net < 0 and abs(raw_net) <= 500.0:
            sell_yi = round(abs(raw_net), 4)

        cur = dedup_events.get(dkey)
        if cur is None:
            dedup_events[dkey] = {
                "trade_date": td,
                "symbol": sym,
                "stock_name": str(r.get("stock_name") or sym).strip(),
                "industry": str(r.get("industry") or "A股").strip(),
                "seat_name": sname,
                "norm_seat": norm_seat,
                "buy_yi": buy_yi,
                "sell_yi": sell_yi,
                "stock_pct_chg": safe_float(r.get("stock_pct_chg"), 0.0),
                "stock_close": safe_float(r.get("stock_close"), 0.0),
                "has_buy_row": r.get("side") == "BUY",
            }
        else:
            cur["buy_yi"] = max(cur["buy_yi"], buy_yi)
            cur["sell_yi"] = max(cur["sell_yi"], sell_yi)
            cur["has_buy_row"] = cur["has_buy_row"] or (r.get("side") == "BUY")

    # 4. Resolve seats & group chronologically by (holder_key, symbol)
    positions_map: dict[tuple[str, str], dict[str, Any]] = {}
    for ev in dedup_events.values():
        sname = ev["seat_name"]
        role_type, trader_label, _desc, meta = resolve_seat_identity(
            sname, alias_rows=alias_rows, hm_entries=hm_entries
        )
        if role_type == "LASA":
            continue
        if clean_scope == "hotmoney" and role_type != "HOT":
            continue
        if clean_scope == "hotmoney_inst" and role_type not in ("HOT", "INST", "NORTH"):
            continue

        buy_yi = ev["buy_yi"]
        sell_yi = ev["sell_yi"]
        net_yi = round(buy_yi - sell_yi, 4)

        if clean_scope == "hotmoney" and net_yi > 0:
            auth = verify_seat_authenticity(
                role_type=role_type,
                trader_name=trader_label or sname,
                norm_seat_name=ev["norm_seat"],
                buy_wan=buy_yi * 10000.0,
                sell_wan=sell_yi * 10000.0,
                net_wan=net_yi * 10000.0,
                is_buy_side=True,
                is_buy1_solo=False,
                buy1_ratio=0.0,
                lasa_buy_seat_count=0,
                stock_amount_yi=0.0,
                stock_pct_chg=ev["stock_pct_chg"],
                stock_turnover_rate=0.0,
            )
            if auth.get("auth_grade") in ("LASA", "SPOOF_RISK", "MIXED_QUANT"):
                continue

        if role_type == "HOT":
            holder_key = trader_label or sname
            holder_name = trader_label or sname
            prof = TRADER_PROFILES.get(holder_name)
            tier = str((meta or {}).get("tier") or ("S" if prof and prof.typical_wan >= 3500 else "A"))
        elif role_type == "INST":
            holder_key = "机构专用"
            holder_name = "机构专用"
            tier = "A"
        elif role_type == "NORTH":
            holder_key = "北向席位"
            holder_name = "北向席位"
            tier = "A"
        else:
            short_nm = _short_branch_label(sname, ev["norm_seat"])
            holder_key = ev["norm_seat"] or sname
            holder_name = short_nm
            tier = "B"

        pkey = (holder_key, ev["symbol"])
        bucket = positions_map.get(pkey)
        if bucket is None:
            bucket = {
                "holder_key": holder_key,
                "holder_name": holder_name,
                "role_type": role_type,
                "tier": tier,
                "symbol": ev["symbol"],
                "stock_name": ev["stock_name"],
                "industry": ev["industry"],
                "events_by_date": {},
                "branches": set(),
            }
            positions_map[pkey] = bucket
        bucket["branches"].add(sname)

        day_ev = bucket["events_by_date"].get(ev["trade_date"])
        if day_ev is None:
            bucket["events_by_date"][ev["trade_date"]] = {
                "buy_yi": buy_yi,
                "sell_yi": sell_yi,
                "net_yi": net_yi,
                "stock_close": ev["stock_close"],
            }
        else:
            day_ev["buy_yi"] = round(day_ev["buy_yi"] + buy_yi, 4)
            day_ev["sell_yi"] = round(day_ev["sell_yi"] + sell_yi, 4)
            day_ev["net_yi"] = round(day_ev["net_yi"] + net_yi, 4)

    if not positions_map:
        return [], {
            "days": win_days,
            "actual_days": len(allowed_dates),
            "latest_trade_date": latest_lhb_td,
            "scope": clean_scope,
            "mode": clean_mode,
        }

    # 5. Batch-load market close & turnover series from OLAP
    price_series, market_dates = _load_price_series(db, list(all_symbols), min_td)
    global_latest_td = max([latest_lhb_td, *(market_dates or [latest_lhb_td])])
    global_td_idx = {td: idx for idx, td in enumerate(sorted(set(allowed_dates) | set(market_dates)))}
    latest_global_idx = global_td_idx.get(global_latest_td, len(global_td_idx) - 1)

    # 6. Simulate each (holder, symbol) position
    results: list[dict[str, Any]] = []
    for bucket in positions_map.values():
        sym = bucket["symbol"]
        ev_dates = bucket["events_by_date"]
        bars = price_series.get(sym, [])
        bar_map = {td: (cl, pct, amt) for td, cl, pct, amt in bars}

        sim_dates = sorted(set(ev_dates.keys()) | set(bar_map.keys()))
        first_buy_date = min((td for td, d in ev_dates.items() if d["net_yi"] > 0), default="")
        if not first_buy_date:
            # Never net-bought inside the window (only LHB selling prior holdings)
            continue

        est_val_yi = 0.0
        cost_basis_yi = 0.0
        raw_net_yi = 0.0
        total_buy_yi = 0.0
        total_sell_yi = 0.0
        last_buy_date = first_buy_date
        last_event_date = first_buy_date
        prev_close = 0.0
        lhb_events_count = 0

        for td in sim_dates:
            if td < first_buy_date:
                continue
            bar = bar_map.get(td)
            close_t = bar[0] if bar else safe_float((ev_dates.get(td) or {}).get("stock_close"), 0.0)
            if clean_mode == "calibrated" and est_val_yi > 0.0 and prev_close > 0.0 and close_t > 0.0:
                est_val_yi = est_val_yi * (close_t / prev_close)

            ev = ev_dates.get(td)
            if ev is not None:
                lhb_events_count += 1
                last_event_date = td
                total_buy_yi += ev["buy_yi"]
                total_sell_yi += ev["sell_yi"]
                net_t = ev["net_yi"]
                raw_net_yi = max(0.0, raw_net_yi + net_t)

                if net_t > 0:
                    est_val_yi += net_t
                    cost_basis_yi += net_t
                    last_buy_date = td
                elif net_t < 0:
                    sell_amt = abs(net_t)
                    if est_val_yi <= sell_amt + 0.005:
                        est_val_yi = 0.0
                        cost_basis_yi = 0.0
                    else:
                        remain_ratio = safe_div(est_val_yi - sell_amt, est_val_yi, 0.0)
                        est_val_yi -= sell_amt
                        cost_basis_yi = max(0.0, cost_basis_yi * remain_ratio)

            if close_t > 0.0:
                prev_close = close_t

        holding_yi = round(est_val_yi if clean_mode == "calibrated" else raw_net_yi, 4)
        if holding_yi < 0.01:
            continue

        unrealized_pct = (
            round(safe_pct_change(est_val_yi, cost_basis_yi, 0.0), 2)
            if cost_basis_yi > 0.001
            else 0.0
        )

        # Trading-day gap since last net buy
        if bar_map:
            sym_tds = sorted(td for td in bar_map.keys() if td <= global_latest_td)
            if last_buy_date in sym_tds:
                days_since_buy = (len(sym_tds) - 1) - sym_tds.index(last_buy_date)
            else:
                later = [td for td in sym_tds if td > last_buy_date]
                days_since_buy = len(later)
        else:
            days_since_buy = max(0, latest_global_idx - global_td_idx.get(last_buy_date, latest_global_idx))

        post_buy_amount_yi = sum(amt for td, _cl, _pct, amt in bars if td > last_buy_date)
        cum_amount_ratio = safe_div(post_buy_amount_yi, max(0.02, holding_yi), 0.0)

        exit_reason = ""
        if days_since_buy > 7:
            status = "SUSPECTED_EXIT"
            exit_reason = f"连续 {days_since_buy} 个交易日未再上榜"
        elif unrealized_pct <= -10.0:
            status = "SUSPECTED_EXIT"
            exit_reason = f"估算回撤 {unrealized_pct:.1f}% 触发止损离场阈值"
        elif days_since_buy >= 4 and cum_amount_ratio >= 20.0:
            status = "SUSPECTED_EXIT"
            exit_reason = f"建仓后区间换手充裕（累计成交 {post_buy_amount_yi:.1f}亿），可能已悄然派发"
        elif days_since_buy >= 4:
            status = "WATCH"
            exit_reason = f"{days_since_buy} 日未再上榜，持仓观察中"
        else:
            status = "ACTIVE"
            exit_reason = "近 3 日内仍有明确买入上榜"

        latest_bar = bars[-1] if bars else None
        latest_close = round(latest_bar[1], 2) if latest_bar else 0.0
        latest_pct_chg = round(latest_bar[2], 2) if latest_bar else 0.0

        results.append(
            {
                "holder_key": bucket["holder_key"],
                "holder_name": bucket["holder_name"],
                "role_type": bucket["role_type"],
                "tier": bucket["tier"],
                "symbol": sym,
                "stock_name": bucket["stock_name"],
                "industry": bucket["industry"],
                "est_holding_yi": holding_yi,
                "est_holding_wan": round(holding_yi * 10000.0, 1),
                "cost_basis_yi": round(cost_basis_yi, 4),
                "raw_net_yi": round(raw_net_yi, 4),
                "total_buy_yi": round(total_buy_yi, 4),
                "total_sell_yi": round(total_sell_yi, 4),
                "unrealized_pct": unrealized_pct,
                "first_buy_date": first_buy_date,
                "last_buy_date": last_buy_date,
                "last_event_date": last_event_date,
                "days_since_buy": int(days_since_buy),
                "events_count": lhb_events_count,
                "branches_count": len(bucket["branches"]),
                "status": status,
                "status_label": _STATUS_LABELS[status],
                "exit_reason": exit_reason,
                "latest_close": latest_close,
                "latest_pct_chg": latest_pct_chg,
            }
        )

    return results, {
        "days": win_days,
        "actual_days": len(allowed_dates),
        "latest_trade_date": global_latest_td,
        "scope": clean_scope,
        "mode": clean_mode,
    }


def _weighted_unrealized_pct(rows: list[dict[str, Any]]) -> float:
    total_w = sum(max(0.0, float(r["est_holding_yi"])) for r in rows)
    if total_w <= 1e-6:
        return 0.0
    return round(
        sum(float(r["est_holding_yi"]) * float(r["unrealized_pct"]) for r in rows) / total_w,
        2,
    )


def get_stock_hotmoney_holdings_ranking(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = False,
    search: str = "",
    limit: int = 60,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rank stocks by total estimated active hot-money holding amount."""
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings
    )
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for pos in all_positions:
        by_sym.setdefault(pos["symbol"], []).append(pos)

    q = search.strip().lower()
    items: list[dict[str, Any]] = []
    for sym, pos_list in by_sym.items():
        pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
        visible_pos = (
            pos_list
            if include_suspected_exit
            else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
        )
        if not visible_pos:
            continue

        sample = pos_list[0]
        if q and not (
            q in sym.lower()
            or q in sample["stock_name"].lower()
            or q in sample["industry"].lower()
            or any(q in p["holder_name"].lower() for p in visible_pos)
        ):
            continue

        active_cnt = sum(1 for p in pos_list if p["status"] == "ACTIVE")
        watch_cnt = sum(1 for p in pos_list if p["status"] == "WATCH")
        exit_cnt = sum(1 for p in pos_list if p["status"] == "SUSPECTED_EXIT")
        overall_status = (
            "ACTIVE"
            if active_cnt > 0
            else ("WATCH" if watch_cnt > 0 else "SUSPECTED_EXIT")
        )
        total_holding_yi = round(sum(p["est_holding_yi"] for p in visible_pos), 4)
        active_holding_yi = round(
            sum(p["est_holding_yi"] for p in pos_list if p["status"] != "SUSPECTED_EXIT"), 4
        )
        items.append(
            {
                "symbol": sym,
                "stock_name": sample["stock_name"],
                "industry": sample["industry"],
                "latest_close": sample["latest_close"],
                "latest_pct_chg": sample["latest_pct_chg"],
                "est_holding_yi": total_holding_yi,
                "est_holding_wan": round(total_holding_yi * 10000.0, 1),
                "active_holding_yi": active_holding_yi,
                "total_buy_yi": round(sum(p["total_buy_yi"] for p in visible_pos), 4),
                "total_sell_yi": round(sum(p["total_sell_yi"] for p in visible_pos), 4),
                "holder_count": len(visible_pos),
                "active_holder_count": active_cnt,
                "watch_holder_count": watch_cnt,
                "suspected_exit_count": exit_cnt,
                "weighted_unrealized_pct": _weighted_unrealized_pct(visible_pos),
                "latest_buy_date": max(p["last_buy_date"] for p in visible_pos),
                "overall_status": overall_status,
                "overall_status_label": _STATUS_LABELS[overall_status],
                "holders": visible_pos,
            }
        )

    items.sort(
        key=lambda x: (x["active_holding_yi"], x["est_holding_yi"], x["holder_count"]),
        reverse=True,
    )
    return {
        **meta,
        "include_suspected_exit": include_suspected_exit,
        "items": items[: max(1, min(120, limit))],
        "total": len(items),
    }


def get_trader_hotmoney_holdings_ranking(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = False,
    search: str = "",
    limit: int = 60,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rank hot-money traders/seats by total estimated active equity portfolio size."""
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings
    )
    by_holder: dict[str, list[dict[str, Any]]] = {}
    for pos in all_positions:
        by_holder.setdefault(pos["holder_key"], []).append(pos)

    q = search.strip().lower()
    items: list[dict[str, Any]] = []
    for hkey, pos_list in by_holder.items():
        pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
        visible_pos = (
            pos_list
            if include_suspected_exit
            else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
        )
        if not visible_pos:
            continue

        sample = pos_list[0]
        if q and not (
            q in sample["holder_name"].lower()
            or q in hkey.lower()
            or any(
                q in p["stock_name"].lower() or q in p["symbol"].lower()
                for p in visible_pos
            )
        ):
            continue

        active_cnt = sum(1 for p in pos_list if p["status"] == "ACTIVE")
        exit_cnt = sum(1 for p in pos_list if p["status"] == "SUSPECTED_EXIT")
        total_holding_yi = round(sum(p["est_holding_yi"] for p in visible_pos), 4)
        active_holding_yi = round(
            sum(p["est_holding_yi"] for p in pos_list if p["status"] != "SUSPECTED_EXIT"), 4
        )
        items.append(
            {
                "holder_key": hkey,
                "holder_name": sample["holder_name"],
                "role_type": sample["role_type"],
                "tier": sample["tier"],
                "est_holding_yi": total_holding_yi,
                "est_holding_wan": round(total_holding_yi * 10000.0, 1),
                "active_holding_yi": active_holding_yi,
                "stock_count": len(visible_pos),
                "active_stock_count": active_cnt,
                "suspected_exit_count": exit_cnt,
                "weighted_unrealized_pct": _weighted_unrealized_pct(visible_pos),
                "latest_buy_date": max(p["last_buy_date"] for p in visible_pos),
                "positions": visible_pos,
            }
        )

    items.sort(
        key=lambda x: (x["active_holding_yi"], x["est_holding_yi"], x["stock_count"]),
        reverse=True,
    )
    return {
        **meta,
        "include_suspected_exit": include_suspected_exit,
        "items": items[: max(1, min(120, limit))],
        "total": len(items),
    }


def get_single_stock_hotmoney_holdings(
    db: DuckDBClient,
    *,
    symbol: str,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return estimated hot-money/seat holdings breakdown for a single stock."""
    clean_sym = normalize_symbol(symbol).upper()
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings
    )
    pos_list = [p for p in all_positions if p["symbol"] == clean_sym]
    pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
    visible = (
        pos_list
        if include_suspected_exit
        else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
    )
    active_cnt = sum(1 for p in visible if p["status"] != "SUSPECTED_EXIT")
    total_yi = round(sum(p["est_holding_yi"] for p in visible), 4)
    active_yi = round(
        sum(p["est_holding_yi"] for p in visible if p["status"] != "SUSPECTED_EXIT"), 4
    )
    return {
        "symbol": clean_sym,
        "days": meta["days"],
        "actual_days": meta["actual_days"],
        "latest_trade_date": meta["latest_trade_date"],
        "scope": meta["scope"],
        "mode": meta["mode"],
        "est_holding_yi": total_yi,
        "active_holding_yi": active_yi,
        "holder_count": len(visible),
        "active_holder_count": active_cnt,
        "weighted_unrealized_pct": _weighted_unrealized_pct(visible),
        "positions": visible,
    }


def get_single_trader_hotmoney_holdings(
    db: DuckDBClient,
    *,
    trader_name: str,
    days: int = 20,
    mode: str = "calibrated",
    include_suspected_exit: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return estimated current held stocks for a named hot-money trader or branch seat."""
    target = str(trader_name or "").strip()
    norm_target = normalize_seat_pattern(target)
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope="all_active", mode=mode, settings=settings
    )
    matched = [
        p
        for p in all_positions
        if p["holder_key"] == target
        or p["holder_name"] == target
        or (norm_target and normalize_seat_pattern(p["holder_key"]) == norm_target)
    ]
    if not include_suspected_exit:
        matched = [p for p in matched if p["status"] != "SUSPECTED_EXIT"]
    matched.sort(key=lambda x: x["est_holding_yi"], reverse=True)
    active_cnt = sum(1 for p in matched if p["status"] != "SUSPECTED_EXIT")
    total_yi = round(sum(p["est_holding_yi"] for p in matched), 4)
    active_yi = round(
        sum(p["est_holding_yi"] for p in matched if p["status"] != "SUSPECTED_EXIT"), 4
    )
    return {
        **meta,
        "trader_name": target,
        "est_holding_yi": total_yi,
        "active_holding_yi": active_yi,
        "stock_count": len(matched),
        "active_stock_count": active_cnt,
        "weighted_unrealized_pct": _weighted_unrealized_pct(matched),
        "positions": matched,
    }
