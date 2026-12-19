"""DuckDB LHB 60-Day History Backfill & Unit/Tag Repair Service."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.config import Settings, get_settings
from app.connectors.intel_sources import MeoZIntelFetcher
from app.domains.market.sessions import now_cn
from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
from app.domains.review.seat_registry import (
    aliases_for_day,
    ensure_seed_seat_aliases,
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
)
from app.engines.intel_crosscheck import summarize_lhb_profile
from app.services.market_data_service import get_recent_real_trade_dates
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_CAT_FROM_ROLE = {
    "INST": "INSTITUTION",
    "NORTH": "NORTHBOUND",
    "LASA": "RETAIL_QUANT",
    "QUANT": "RETAIL_QUANT",
    "HOT": "HOT_MONEY",
}


def repair_and_retag_local_lhb_seats(
    db: DuckDBClient,
    settings: Settings | None = None,
) -> dict[str, int]:
    """Fix corrupted >500-yi amounts in DuckDB and re-tag seats with 4-layer registry."""
    if getattr(db, "read_only", False):
        return {"repaired_amounts": 0, "retagged_rows": 0}
    cfg = settings or get_settings()
    ensure_seed_seat_aliases(db)
    alias_rows = list_seat_aliases(db)
    today = now_cn().date().isoformat()

    rows = db.fetchall_dicts(
        "SELECT CAST(trade_date AS VARCHAR) AS td, symbol, side, seat_idx, seat_name, "
        "hot_money_tag, seat_category, buy_yi, sell_yi, net_yi FROM intel_lhb_seats"
    )
    hm_entries = _load_hotmoney_seat_dict(cfg) if any(r["td"] == today for r in rows) else []
    by_day = {td: aliases_for_day(alias_rows, td) for td in {r["td"] for r in rows}}
    repaired_amt = 0
    retagged = 0
    updates: list[tuple[Any, ...]] = []
    for r in rows:
        buy = safe_float(r.get("buy_yi"), 0.0)
        sell = safe_float(r.get("sell_yi"), 0.0)
        net = safe_float(r.get("net_yi"), 0.0)
        fixed_buy = round(buy / 1e8, 4) if abs(buy) > 500.0 else buy
        fixed_sell = round(sell / 1e8, 4) if abs(sell) > 500.0 else sell
        amt_changed = (fixed_buy != buy) or (fixed_sell != sell) or abs(net) > 500.0
        fixed_net = round(fixed_buy - fixed_sell, 4) if amt_changed else net

        sname = str(r.get("seat_name") or "").strip()
        old_tag = str(r.get("hot_money_tag") or "")
        archive = [(normalize_seat_pattern(sname), old_tag, "")] if old_tag else []
        role_type, trader_label, _desc, _meta = resolve_seat_identity(
            sname, alias_rows=by_day[r["td"]], hm_entries=hm_entries if r["td"] == today else archive
        )
        new_cat = _CAT_FROM_ROLE.get(role_type, "NORMAL")
        new_tag = trader_label if role_type != "NORMAL" else ""

        old_cat = str(r.get("seat_category") or "NORMAL")
        if amt_changed or new_cat != old_cat or new_tag != old_tag:
            if amt_changed:
                repaired_amt += 1
            if new_cat != old_cat or new_tag != old_tag:
                retagged += 1
            updates.append(
                (
                    new_tag[:64],
                    new_cat,
                    fixed_buy,
                    fixed_sell,
                    fixed_net,
                    str(r["td"])[:10],
                    r["symbol"],
                    r["side"],
                    int(r["seat_idx"]),
                )
            )

    if updates:
        db.executemany(
            """
            UPDATE intel_lhb_seats
            SET hot_money_tag = ?, seat_category = ?, buy_yi = ?, sell_yi = ?, net_yi = ?
            WHERE trade_date = ? AND symbol = ? AND side = ? AND seat_idx = ?
            """,
            updates,
        )
    return {"repaired_amounts": repaired_amt, "retagged_rows": retagged}


def backfill_lhb_seat_history(
    db: DuckDBClient,
    settings: Settings | None = None,
    *,
    target_days: int = 60,
    max_fetch_per_run: int = 30,
    refill_missing_sell_dates: bool = True,
) -> dict[str, Any]:
    """Backfill missing recent trading days (or dates lacking SELL-side rows) of real LHB data."""
    if getattr(db, "read_only", False):
        return {"skipped": True, "reason": "read_only_olap", "fetched_days": 0}
    cfg = settings or get_settings()
    repair_stats = repair_and_retag_local_lhb_seats(db, cfg)
    if not cfg.has_meoz_api_key():
        return {**repair_stats, "fetched_days": 0, "saved_seats": 0, "reason": "no_meoz_key"}

    alias_rows = list_seat_aliases(db)
    today = now_cn().date().isoformat()
    candidate_dates = get_recent_real_trade_dates(days=max(10, target_days), settings=cfg)
    if not candidate_dates:
        rows = db.fetchall_dicts(
            "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM screener_daily_snapshot ORDER BY td DESC LIMIT ?",
            [max(10, target_days)],
        )
        candidate_dates = [str(r["td"])[:10] for r in rows if r.get("td")]

    existing_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td,
               SUM(CASE WHEN UPPER(side) = 'SELL' THEN 1 ELSE 0 END) AS sell_cnt
        FROM intel_lhb_seats
        GROUP BY trade_date
        """
    )
    if refill_missing_sell_dates:
        existing_set = {
            str(r["td"])[:10]
            for r in existing_rows
            if r.get("td") and int(r.get("sell_cnt") or 0) > 0
        }
    else:
        existing_set = {str(r["td"])[:10] for r in existing_rows if r.get("td")}
    missing = [td for td in sorted(set(candidate_dates), reverse=True) if td not in existing_set]
    to_fetch = missing[: max(1, max_fetch_per_run)]

    fetcher = MeoZIntelFetcher(settings=cfg)
    fetched_days = 0
    saved_seats = 0
    for td_iso in to_fetch:
        summary_rows, seat_rows = fetcher.fetch_lhb_bundle(td_iso, alias_rows=alias_rows)
        if not summary_rows and not seat_rows:
            continue
        td_obj = date.fromisoformat(td_iso[:10])
        seats_by_sym: dict[str, list[dict[str, Any]]] = {}
        retagged_seats: list[tuple[Any, ...]] = []
        dated_aliases = aliases_for_day(alias_rows, td_iso)
        hm_entries = _load_hotmoney_seat_dict(cfg) if td_iso == today else []
        for s in seat_rows:
            role_type, tlabel, _d, _m = resolve_seat_identity(
                s["seat_name"], alias_rows=dated_aliases, hm_entries=hm_entries
            )
            cat = _CAT_FROM_ROLE.get(role_type, "NORMAL")
            tag = tlabel if role_type != "NORMAL" else (s.get("hot_money_tag") or "")
            seat_rec = {**s, "seat_category": cat, "hot_money_tag": tag[:64]}
            seats_by_sym.setdefault(s["symbol"], []).append(seat_rec)
            retagged_seats.append(
                (
                    td_obj,
                    s["symbol"],
                    s["side"],
                    int(s["seat_idx"]),
                    s["seat_name"],
                    tag[:64],
                    cat,
                    float(s["buy_yi"]),
                    float(s["sell_yi"]),
                    float(s["net_yi"]),
                )
            )
        if retagged_seats:
            db.executemany(
                """
                INSERT OR REPLACE INTO intel_lhb_seats
                (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                retagged_seats,
            )
            saved_seats += len(retagged_seats)
        if summary_rows:
            sum_batch: list[tuple[Any, ...]] = []
            for item in summary_rows:
                v = summarize_lhb_profile(seats_by_sym.get(item["symbol"], []), float(item["net_yi"]))
                sum_batch.append(
                    (
                        td_obj,
                        item["symbol"],
                        item["name"],
                        item["reason"],
                        float(item["close"]),
                        float(item["pct_chg"]),
                        float(item["buy_yi"]),
                        float(item["sell_yi"]),
                        float(item["net_yi"]),
                        v.seat_profile,
                        v.profile_note,
                    )
                )
            db.executemany(
                """
                INSERT OR REPLACE INTO intel_lhb_summary
                (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sum_batch,
            )
        fetched_days += 1

    return {
        **repair_stats,
        "fetched_days": fetched_days,
        "saved_seats": saved_seats,
        "remaining_missing": max(0, len(missing) - len(to_fetch)),
    }
