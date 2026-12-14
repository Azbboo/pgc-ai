"""Hot-Money Seat Analytics: Win-Rate Leaderboard, Emerging Seat Discovery & Forward Return Mapping."""

from __future__ import annotations

import math
from typing import Any

from app.config import Settings, get_settings
from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
from app.domains.review.seat_history_sync import (
    backfill_lhb_seat_history,
    repair_and_retag_local_lhb_seats,
)
from app.domains.review.seat_registry import (
    DEFAULT_NEWGEN_SEAT_ALIASES,
    ensure_seed_seat_aliases,
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
)
from app.engines.seat_authenticity import TRADER_PROFILES, verify_seat_authenticity
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

__all__ = [
    "_build_forward_perf_map",
    "backfill_lhb_seat_history",
    "get_cached_trader_winrate_map",
    "get_emerging_untagged_seats",
    "get_seat_leaderboard",
    "repair_and_retag_local_lhb_seats",
]


def _build_forward_perf_map(
    db: DuckDBClient,
    symbols: list[str],
    min_date: str,
) -> dict[tuple[str, str], tuple[float | None, float | None, float | None]]:
    """Batch-compute (t1_open_pct, t1_close_pct, t3_close_pct) per (symbol, trade_date) cleanly."""
    clean_syms = list(dict.fromkeys(normalize_symbol(s) for s in symbols if s))
    if not clean_syms:
        return {}
    placeholders = ", ".join("?" for _ in clean_syms)
    series: dict[str, list[tuple[str, float, float]]] = {}

    for tbl, extra in (("screener_daily_snapshot", ""), ("daily_quotes", ""), ("kline_cache", " AND period = 'day'")):
        rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS symbol, CAST(trade_date AS VARCHAR) AS td, open, close
            FROM {tbl}
            WHERE UPPER(symbol) IN ({placeholders}) AND CAST(trade_date AS VARCHAR) >= ?{extra}
            ORDER BY symbol ASC, trade_date ASC
            """,
            [*clean_syms, min_date[:10]],
        )
        for r in rows:
            sym = str(r["symbol"]).upper()
            td = str(r["td"])[:10]
            op = safe_float(r.get("open"), 0.0)
            cl = safe_float(r.get("close"), 0.0)
            if cl > 0 and math.isfinite(cl):
                bucket = series.setdefault(sym, [])
                if not bucket or bucket[-1][0] != td:
                    bucket.append((td, op, cl))
        if len(series) >= len(clean_syms):
            break

    out: dict[tuple[str, str], tuple[float | None, float | None, float | None]] = {}
    for sym, bars in series.items():
        bars.sort(key=lambda x: x[0])
        for i, (td, _op, base_cl) in enumerate(bars):
            if base_cl <= 0:
                continue
            t1_open: float | None = None
            t1_close: float | None = None
            t3_close: float | None = None
            if i + 1 < len(bars):
                nxt_op, nxt_cl = bars[i + 1][1], bars[i + 1][2]
                if nxt_op > 0:
                    t1_open = round(safe_pct_change(nxt_op, base_cl, 0.0), 2)
                t1_close = round(safe_pct_change(nxt_cl, base_cl, 0.0), 2)
            if i + 3 < len(bars):
                t3_close = round(safe_pct_change(bars[i + 3][2], base_cl, 0.0), 2)
            out[(sym, td)] = (t1_open, t1_close, t3_close)
    return out


def _load_window_lhb_rows(
    db: DuckDBClient,
    *,
    days: int,
    settings: Settings | None = None,
    initialize_aliases: bool = True,
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    if initialize_aliases:
        ensure_seed_seat_aliases(db)
        alias_rows = list_seat_aliases(db, active_only=True)
    else:
        # A strategy read can run before the first import. Mirror the seed in memory
        # while respecting both administrator overrides and explicitly disabled seats.
        configured = list_seat_aliases(db)
        existing = {row["normalized_pattern"] for row in configured}
        alias_rows = [row for row in configured if row["is_active"]]
        for item in DEFAULT_NEWGEN_SEAT_ALIASES:
            pattern = normalize_seat_pattern(item["seat_pattern"])
            if pattern not in existing:
                alias_rows.append({**item, "normalized_pattern": pattern, "source": "BUILTIN", "is_active": True})
        alias_rows.sort(key=lambda row: (
            row["source"] != "ADMIN", {"S": 1, "A": 2}.get(row["tier"], 3), -len(row["normalized_pattern"]),
        ))
    cfg = settings or get_settings()
    hm_entries = _load_hotmoney_seat_dict(cfg)

    date_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM intel_lhb_seats ORDER BY td DESC LIMIT ?",
        [max(1, min(90, days))],
    )
    allowed_dates = [str(x["td"])[:10] for x in date_rows if x.get("td")]
    if not allowed_dates:
        return [], 0, alias_rows
    min_td = min(allowed_dates)

    raw_rows = db.fetchall_dicts(
        """
        SELECT
            CAST(s.trade_date AS VARCHAR) AS trade_date,
            UPPER(s.symbol) AS symbol,
            COALESCE(m.name, d.name, s.symbol) AS name,
            COALESCE(d.industry, 'A股') AS industry,
            s.side,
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
        ORDER BY s.trade_date DESC
        """,
        [min_td],
    )
    for r in raw_rows:
        r["trade_date"] = str(r["trade_date"])[:10]
        sname = str(r.get("seat_name") or "").strip()
        role_type, trader_label, _desc, meta = resolve_seat_identity(
            sname, alias_rows=alias_rows, hm_entries=hm_entries
        )
        r["role_type"] = role_type
        r["trader_name"] = trader_label
        r["alias_meta"] = meta
        buy = safe_float(r.get("buy_yi"), 0.0)
        sell = safe_float(r.get("sell_yi"), 0.0)
        net = safe_float(r.get("net_yi"), 0.0)
        r["buy_yi"] = round(buy / 1e8, 4) if abs(buy) > 500.0 else buy
        r["sell_yi"] = round(sell / 1e8, 4) if abs(sell) > 500.0 else sell
        r["net_yi"] = round(r["buy_yi"] - r["sell_yi"], 4) if abs(net) > 500.0 else net
    return raw_rows, len(allowed_dates), alias_rows


def get_seat_leaderboard(
    db: DuckDBClient,
    *,
    days: int = 30,
    group_by: str = "trader",
    verified_only: bool = True,
    sort_by: str = "win_rate",
    min_appearances: int = 1,
    search: str = "",
    limit: int = 60,
    settings: Settings | None = None,
    initialize_aliases: bool = True,
) -> dict[str, Any]:
    """Compute ranked Hot-Money Seat Leaderboard with T+1 open/close, T+3 & noodle rate."""
    rows, actual_days, alias_rows = _load_window_lhb_rows(
        db, days=days, settings=settings, initialize_aliases=initialize_aliases,
    )
    if not rows:
        return {
            "days": days,
            "actual_days": 0,
            "group_by": group_by,
            "verified_only": verified_only,
            "items": [],
            "total": 0,
        }

    min_td = min(r["trade_date"] for r in rows)
    perf_map = _build_forward_perf_map(db, [r["symbol"] for r in rows], min_td)

    groups: dict[str, dict[str, Any]] = {}
    for r in rows:
        role = r["role_type"]
        if role in ("INST", "NORTH", "LASA"):
            continue
        sname = str(r.get("seat_name") or "").strip()
        trader_lbl = str(r.get("trader_name") or "").strip()
        if group_by == "branch":
            gkey = sname
            disp = sname
        else:
            if role != "HOT" or not trader_lbl:
                continue
            gkey = trader_lbl
            disp = trader_lbl

        if search and (search.lower() not in disp.lower() and search.lower() not in sname.lower()):
            continue

        buy_wan = round(r["buy_yi"] * 10000.0, 1)
        sell_wan = round(r["sell_yi"] * 10000.0, 1)
        net_wan = round(r["net_yi"] * 10000.0, 1)
        is_buy = str(r.get("side") or "").upper() == "BUY" or net_wan > 0

        auth = verify_seat_authenticity(
            role_type=role,
            trader_name=trader_lbl or sname,
            norm_seat_name=normalize_seat_pattern(sname),
            buy_wan=buy_wan,
            sell_wan=sell_wan,
            net_wan=net_wan,
            is_buy_side=is_buy,
            is_buy1_solo=False,
            buy1_ratio=0.0,
            lasa_buy_seat_count=0,
            stock_amount_yi=0.0,
            stock_pct_chg=safe_float(r.get("stock_pct_chg"), 0.0),
            stock_turnover_rate=0.0,
        )
        is_verified = auth["auth_grade"] == "HIGH"
        if verified_only and is_buy and not is_verified and role != "NORMAL":
            continue

        meta = r.get("alias_meta") or {}
        prof = TRADER_PROFILES.get(disp)
        tier = str(meta.get("tier") or ("S" if prof and prof.typical_wan >= 3500 else "A" if role == "HOT" else "B"))
        style_tag = str(meta.get("style_tag") or (prof.style_hint[:24] if prof else "活跃实战席位"))

        g = groups.setdefault(
            gkey,
            {
                "key": gkey,
                "display_name": disp,
                "role_type": role,
                "tier": tier,
                "style_tag": style_tag,
                "branches": {},
                "appearances": 0,
                "buy_count": 0,
                "verified_buy_count": 0,
                "total_buy_yi": 0.0,
                "total_net_yi": 0.0,
                "t1_opens": [],
                "t1_closes": [],
                "t3_closes": [],
                "industries": {},
                "latest_trade_date": r["trade_date"],
                "latest_stock": str(r.get("name") or r["symbol"]),
                "latest_symbol": r["symbol"],
                "is_custom_alias": meta.get("source") == "ADMIN",
            },
        )
        g["appearances"] += 1
        g["total_buy_yi"] += r["buy_yi"]
        g["total_net_yi"] += r["net_yi"]
        ind = str(r.get("industry") or "A股")
        g["industries"][ind] = g["industries"].get(ind, 0) + 1
        br = g["branches"].setdefault(sname, {"seat_name": sname, "count": 0, "buy_yi": 0.0})
        br["count"] += 1
        br["buy_yi"] = round(br["buy_yi"] + r["buy_yi"], 3)
        if r["trade_date"] >= g["latest_trade_date"]:
            g["latest_trade_date"] = r["trade_date"]
            g["latest_stock"] = str(r.get("name") or r["symbol"])
            g["latest_symbol"] = r["symbol"]

        if is_buy:
            g["buy_count"] += 1
            if is_verified:
                g["verified_buy_count"] += 1
            perf = perf_map.get((r["symbol"], r["trade_date"]))
            if perf:
                if perf[0] is not None:
                    g["t1_opens"].append(perf[0])
                if perf[1] is not None:
                    g["t1_closes"].append(perf[1])
                if perf[2] is not None:
                    g["t3_closes"].append(perf[2])

    items: list[dict[str, Any]] = []
    for g in groups.values():
        if g["appearances"] < min_appearances:
            continue
        t1_c = g["t1_closes"]
        t1_o = g["t1_opens"]
        t3_c = g["t3_closes"]
        win_cnt = sum(1 for x in t1_c if x > 0)
        noodle_cnt = sum(1 for x in t1_c if x <= -4.0)
        top_inds = [k for k, _v in sorted(g["industries"].items(), key=lambda kv: -kv[1])[:3]]
        branches_list = sorted(g["branches"].values(), key=lambda x: -x["buy_yi"])[:6]
        items.append(
            {
                "key": g["key"],
                "display_name": g["display_name"],
                "role_type": g["role_type"],
                "tier": g["tier"],
                "style_tag": g["style_tag"],
                "branches": branches_list,
                "appearances": g["appearances"],
                "buy_count": g["buy_count"],
                "verified_buy_count": g["verified_buy_count"],
                "total_buy_yi": round(g["total_buy_yi"], 2),
                "total_net_yi": round(g["total_net_yi"], 2),
                "avg_buy_wan": round(safe_div(g["total_buy_yi"] * 10000.0, g["buy_count"], 0.0), 0),
                "t1_open_avg_pct": round(safe_div(sum(t1_o), len(t1_o), 0.0), 2) if t1_o else None,
                "t1_close_avg_pct": round(safe_div(sum(t1_c), len(t1_c), 0.0), 2) if t1_c else None,
                "t1_win_rate": round(safe_div(win_cnt, len(t1_c), 0.0) * 100.0, 1) if t1_c else None,
                "t3_close_avg_pct": round(safe_div(sum(t3_c), len(t3_c), 0.0), 2) if t3_c else None,
                "noodle_rate": round(safe_div(noodle_cnt, len(t1_c), 0.0) * 100.0, 1) if t1_c else None,
                "tracked_calls": len(t1_c),
                "top_industries": top_inds,
                "latest_trade_date": g["latest_trade_date"],
                "latest_stock": g["latest_stock"],
                "latest_symbol": g["latest_symbol"],
                "is_custom_alias": g["is_custom_alias"],
            }
        )

    if sort_by == "buy_yi":
        items.sort(key=lambda x: (-x["total_buy_yi"], -x["appearances"]))
    elif sort_by == "appearances":
        items.sort(key=lambda x: (-x["appearances"], -x["total_buy_yi"]))
    elif sort_by == "avg_pct":
        items.sort(
            key=lambda x: (
                x["t1_close_avg_pct"] is None,
                -(x["t1_close_avg_pct"] if x["t1_close_avg_pct"] is not None else -999.0),
                -x["total_buy_yi"],
            )
        )
    else:
        items.sort(
            key=lambda x: (
                x["t1_win_rate"] is None,
                -(x["t1_win_rate"] if x["t1_win_rate"] is not None else -1.0),
                -x["tracked_calls"],
                -x["total_buy_yi"],
            )
        )

    return {
        "days": days,
        "actual_days": actual_days,
        "group_by": group_by,
        "verified_only": verified_only,
        "alias_count": len(alias_rows),
        "items": items[: max(1, min(120, limit))],
        "total": len(items),
    }


def get_cached_trader_winrate_map(
    db: DuckDBClient,
    *,
    days: int = 30,
    settings: Settings | None = None,
) -> dict[str, dict[str, Any]]:
    """Return Redis-cached {trader_name: leaderboard_metrics} for verified hot-money feedback."""
    cfg = settings or get_settings()

    def _load() -> dict[str, dict[str, Any]]:
        lb = get_seat_leaderboard(
            db,
            days=days,
            group_by="trader",
            verified_only=True,
            sort_by="win_rate",
            min_appearances=1,
            limit=120,
            settings=cfg,
            initialize_aliases=False,
        )
        out: dict[str, dict[str, Any]] = {}
        for item in lb.get("items") or []:
            name = str(item.get("display_name") or "").strip()
            if name:
                out[name] = {
                    "tier": str(item.get("tier") or "B"),
                    "t1_win_rate": item.get("t1_win_rate"),
                    "t3_close_avg_pct": item.get("t3_close_avg_pct"),
                    "noodle_rate": item.get("noodle_rate"),
                    "tracked_calls": int(item.get("tracked_calls") or 0),
                    "verified_buy_count": int(item.get("verified_buy_count") or 0),
                }
        return out

    key = f"pgc:lhb:seat_winrate:{int(days)}d"
    res = get_redis_runtime(cfg).single_flight(key, _load, ttl_seconds=1800.0, cache_predicate=bool)
    return res if isinstance(res, dict) else {}


def get_emerging_untagged_seats(
    db: DuckDBClient,
    *,
    days: int = 30,
    limit: int = 30,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Surface active high-amount brokerage branches not yet mapped in alias registry."""
    rows, actual_days, _aliases = _load_window_lhb_rows(db, days=days, settings=settings)
    if not rows:
        return {"days": days, "actual_days": 0, "items": [], "total": 0}

    min_td = min(r["trade_date"] for r in rows)
    perf_map = _build_forward_perf_map(db, [r["symbol"] for r in rows], min_td)

    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["role_type"] != "NORMAL":
            continue
        sname = str(r.get("seat_name") or "").strip()
        if not sname or "分公司" in sname and "拉萨" in sname:
            continue
        is_buy = str(r.get("side") or "").upper() == "BUY" or r["net_yi"] > 0
        b = buckets.setdefault(
            sname,
            {
                "seat_name": sname,
                "normalized_pattern": normalize_seat_pattern(sname),
                "appearances": 0,
                "buy_count": 0,
                "total_buy_yi": 0.0,
                "total_net_yi": 0.0,
                "t1_opens": [],
                "t1_closes": [],
                "t3_closes": [],
                "stocks": [],
                "latest_trade_date": r["trade_date"],
            },
        )
        b["appearances"] += 1
        b["total_buy_yi"] += r["buy_yi"]
        b["total_net_yi"] += r["net_yi"]
        stk_nm = str(r.get("name") or r["symbol"])
        if stk_nm not in b["stocks"]:
            b["stocks"].append(stk_nm)
        if r["trade_date"] >= b["latest_trade_date"]:
            b["latest_trade_date"] = r["trade_date"]
        if is_buy:
            b["buy_count"] += 1
            perf = perf_map.get((r["symbol"], r["trade_date"]))
            if perf:
                if perf[0] is not None:
                    b["t1_opens"].append(perf[0])
                if perf[1] is not None:
                    b["t1_closes"].append(perf[1])
                if perf[2] is not None:
                    b["t3_closes"].append(perf[2])

    out: list[dict[str, Any]] = []
    for b in buckets.values():
        if b["appearances"] < 2 and b["total_buy_yi"] < 0.3:
            continue
        t1_c = b["t1_closes"]
        t1_o = b["t1_opens"]
        t3_c = b["t3_closes"]
        win_cnt = sum(1 for x in t1_c if x > 0)
        out.append(
            {
                "seat_name": b["seat_name"],
                "normalized_pattern": b["normalized_pattern"],
                "appearances": b["appearances"],
                "buy_count": b["buy_count"],
                "total_buy_yi": round(b["total_buy_yi"], 2),
                "total_net_yi": round(b["total_net_yi"], 2),
                "t1_win_rate": round(safe_div(win_cnt, len(t1_c), 0.0) * 100.0, 1) if t1_c else None,
                "t1_open_avg_pct": round(safe_div(sum(t1_o), len(t1_o), 0.0), 2) if t1_o else None,
                "t1_close_avg_pct": round(safe_div(sum(t1_c), len(t1_c), 0.0), 2) if t1_c else None,
                "t3_close_avg_pct": round(safe_div(sum(t3_c), len(t3_c), 0.0), 2) if t3_c else None,
                "top_stocks": b["stocks"][:4],
                "latest_trade_date": b["latest_trade_date"],
            }
        )

    out.sort(key=lambda x: (-x["total_buy_yi"], -x["appearances"]))
    return {"days": days, "actual_days": actual_days, "items": out[: max(1, min(60, limit))], "total": len(out)}
