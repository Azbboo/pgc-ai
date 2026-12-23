"""Incremental settlement writes. Only an explicit rescan can replace a final execution."""
import json
from datetime import date, datetime
from typing import Any

from app.engines.strategy_arena.outcomes import is_big_loss
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Key = tuple[str, str]
LONG_FIELDS = [f"t{n}_{k}_pct" for n in (3, 5, 10, 20) for k in ("max", "close")] + ["max_dd_20d_pct"]
FIELDS = ["next_trade_date", "next_open_pct", "next_high_pct", "next_close_pct", *LONG_FIELDS,
          "split_trail_ret_pct", "exit_reason", "is_big_noodle", "outcome_status"]


def previous_outcomes(db: DuckDBClient, bounds: list) -> dict[Key, Row]:
    rows = db.fetchall_dicts(
        """SELECT trade_date, symbol, next_trade_date, next_open_pct, next_high_pct, next_close_pct,
                  t3_max_pct, t3_close_pct, t5_max_pct, t5_close_pct, t10_max_pct, t10_close_pct,
                  t20_max_pct, t20_close_pct, max_dd_20d_pct, split_trail_ret_pct, exit_reason,
                  is_big_noodle, outcome_status
           FROM strategy_pick_outcomes WHERE version_id = ? AND trade_date BETWEEN ? AND ?""",
        bounds,
    )
    result = {}
    for row in rows:
        key = (str(row.pop("trade_date"))[:10], row.pop("symbol"))
        if row["next_trade_date"]:
            row["next_trade_date"] = str(row["next_trade_date"])[:10]
        result[key] = row
    return result


def refresh_latest(db: DuckDBClient, bounds: list, force: bool, previous: dict[Key, Row], picks: list) -> list:
    vid, _, last = bounds
    if force:
        for table in ("strategy_daily_picks", "strategy_pick_outcomes"):
            db.execute(f"DELETE FROM {table} WHERE version_id = ? AND trade_date BETWEEN ? AND ?", bounds)
        return picks

    # A shorter rerun may end on a previously verified signal day. Leave those picks intact.
    keep = {sym for (d, sym), old in previous.items() if d == last and (
        old["outcome_status"] == "UNBUYABLE"
        or (old["outcome_status"] == "COMPLETE" and old["split_trail_ret_pct"] is not None)
    )}
    retained = keep | {p[3] for p in picks if str(p[0]) == last}
    for table, symbols in (("strategy_daily_picks", keep), ("strategy_pick_outcomes", retained)):
        args = [vid, last, *sorted(symbols)]
        condition = " AND symbol NOT IN (" + ",".join("?" for _ in symbols) + ")" if symbols else ""
        db.execute(f"DELETE FROM {table} WHERE version_id = ? AND trade_date = ?{condition}", args)
    return [p for p in picks if str(p[0]) != last or p[3] not in keep]


def preserve_execution(old: Row | None, factors: Row, fresh: Row) -> Row | None:
    if old is None:
        return None
    if old["outcome_status"] == "UNBUYABLE":
        return {**old, "is_big_noodle": False}
    exit_day = factors.get("exit_trade_date")
    if old["outcome_status"] != "COMPLETE" or old["split_trail_ret_pct"] is None or not exit_day:
        return None
    result = {**old, "exit_trade_date": exit_day, "t0_o2c_pct": factors.get("t0_o2c_pct"),
              "is_big_noodle": is_big_loss(old["split_trail_ret_pct"])}
    result.update({key: fresh[key] for key in LONG_FIELDS if fresh.get(key) is not None})
    return result


def visible_execution(retained: Row, fresh: Row, cutoff: str, buy_day: str, factors: Row) -> Row:
    """The durable fill survives quote repairs. Observations belong only to the current window."""
    result = {**retained, **{key: fresh.get(key) for key in LONG_FIELDS}}
    metadata = factors.copy()
    future_buy = not buy_day or buy_day > cutoff
    if future_buy:
        result.update(entry_close=None, canonical_entry_price=None, t0_o2c_pct=None)
        metadata.update(entry_price=None, close_price=None, t0_o2c_pct=None)
        for key in ("entry_close", "canonical_entry_price", "entry_trade_date"):
            metadata.pop(key, None)
    if future_buy or not result.get("next_trade_date") or result["next_trade_date"] > cutoff:
        result.update(next_trade_date=None, next_open_pct=None, next_high_pct=None, next_close_pct=None)
        for key in ("next_trade_date", "next_open_pct", "next_high_pct", "next_close_pct"):
            metadata.pop(key, None)
    if future_buy or (result.get("exit_trade_date") or "") > cutoff:
        result.update(outcome_status="PENDING", exit_trade_date=None, split_trail_ret_pct=None,
                      exit_reason=None, holding_days=None, is_big_noodle=False)
        metadata.update(exit_trade_date=None)
        for key in ("exit_reason", "holding_days", "split_trail_ret_pct"):
            metadata.pop(key, None)
    result["factors_json"] = json.dumps(metadata, ensure_ascii=False)
    return result


def queue_outcome(batch: list, identity: tuple, old: Row | None, result: Row, now: datetime) -> None:
    data = {k: result.get(k) for k in FIELDS}
    if data["exit_reason"] is None and (not old or old["exit_reason"] == ""):
        data["exit_reason"] = ""
    data["is_big_noodle"] = bool(data["is_big_noodle"])
    if old is not None and all(data[k] == old[k] for k in FIELDS):
        return
    if data["next_trade_date"]:
        data["next_trade_date"] = date.fromisoformat(data["next_trade_date"])
    batch.append((*identity, *data.values(), now))
