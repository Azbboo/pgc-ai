"""Incremental settlement writes. Only an explicit rescan can replace a final execution."""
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
    if fresh.get("exit_trade_date") == exit_day:
        for key in LONG_FIELDS:
            if fresh.get(key) is not None:
                result[key] = fresh[key]
    return result


def visible_execution(retained: Row, fresh: Row, cutoff: str, buy_day: str) -> Row:
    """Keep durable fills separate from observations available at the simulation cutoff."""
    result = retained.copy()
    for key in ("next_trade_date", "next_open_pct", "next_high_pct", "next_close_pct", "t0_o2c_pct", *LONG_FIELDS):
        if fresh.get(key) is None:
            result[key] = None
    if not buy_day or buy_day > cutoff or (result.get("exit_trade_date") or "") > cutoff:
        result.update(outcome_status="PENDING", exit_trade_date=None, split_trail_ret_pct=None,
                      exit_reason=None, is_big_noodle=False)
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
