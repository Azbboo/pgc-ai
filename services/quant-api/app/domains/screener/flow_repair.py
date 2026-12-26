"""Merge independent flow feeds without mistaking a failed fetch for a zero observation."""

from collections import defaultdict
from typing import Any

from app.domains.cross_market.flow_guard import sanitize_flow_batch
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def by_symbol(rows: list[Row]) -> dict[str, Row]:
    return {normalize_symbol(str(r.get("code") or r.get("symbol") or r.get("ts_code") or "")): r for r in rows}


def shares(row: Row) -> float | None:
    value = safe_float(row.get("fd_share") or row.get("total_share") or row.get("share"))
    return round(value / 1e4 if value > 1e7 else value, 2) if value > 0 else None


def reported_change(row: Row) -> float | None:
    for key in ("share_chg", "chg_share"):
        if row.get(key) not in (None, ""):
            value = safe_float(row[key])
            return round(value / 1e4 if abs(value) > 1e6 else value, 2)
    return None


def successor_changes(db, day: str, changed: dict[str, float], fetch) -> list[tuple] | None:
    """No stored source flag. Confirm the original share observation before changing a successor."""
    if not changed:
        return []
    by_day = defaultdict(list)
    for row in db.fetchall_dicts(
        """SELECT trade_date,etf_symbol,close,share_wan,share_chg_wan FROM etf_daily_flow
           WHERE trade_date > ? AND share_wan > 0
           QUALIFY row_number() OVER (PARTITION BY etf_symbol ORDER BY trade_date) = 1""", [day],
    ):
        sym = row["etf_symbol"]
        if sym in changed and row["share_chg_wan"] != round(row["share_wan"] - changed[sym], 2):
            by_day[str(row["trade_date"])].append(row)
    updates = []
    for next_day, rows in by_day.items():
        payload, ok = fetch(next_day)
        if not ok:
            # Retry the gap as a unit. Inserting it alone could double-count the recovery.
            return None
        upstream = by_symbol(payload)
        for row in rows:
            sym = row["etf_symbol"]
            original = upstream.get(sym, {})
            if reported_change(original) is not None or shares(original) != row["share_wan"]:
                continue
            delta = round(row["share_wan"] - changed[sym], 2)
            updates.append((delta, round(delta * row["close"] / 1e4, 4), next_day, sym))
    return updates


def retain_failed_flows(db, day: str, merged: dict[str, Row], statuses: dict[str, bool | None]) -> None:
    failed = {name for name, ok in statuses.items() if not ok}
    if not failed:
        return
    retained = {r["symbol"]: r for r in db.fetchall_dicts(
        "SELECT * FROM stock_capital_flow_daily WHERE trade_date=?", [day]
    ) if r["symbol"] in merged}
    sanitize_flow_batch(db, day, retained)
    for row in retained.values():
        slot = merged.get(row["symbol"])
        if not slot:
            continue
        flags = set((row["source_flags"] or "").split(","))
        for sources, fields in (
            ({"l2", "kp"}, ("main_net_yi", "super_large_net_yi", "large_net_yi", "main_net_pct")),
            ({"nb"}, ("northbound_hold_yi", "northbound_net_yi")),
            ({"margin"}, ("margin_balance_yi", "margin_net_buy_yi")),
        ):
            if not slot["flags"] & sources and (sources <= failed or flags & sources & failed):
                slot.update({key: row[key] for key in fields})
                slot["flags"].update(flags & sources)
