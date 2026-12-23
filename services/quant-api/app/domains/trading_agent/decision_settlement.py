"""Recheck dated A-share decisions without shifting observations around absent sessions."""

from datetime import UTC, date
from math import isfinite
from typing import Any

from app.domains.market import sessions
from app.engines.call_auction.seal_state_machine import board_limit_pct
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Row = dict[str, Any]
Key = tuple[str, date]


def _targets(day: date, end: date) -> list[date]:
    if not sessions.session_day(day):
        return []
    days = []
    for _ in range(3):
        following = sessions.domestic_day(day)
        if not following or following > end:
            break
        days.append(following)
        day = following
    return days


def _observations(db: DuckDBClient, keys: set[Key]) -> tuple[dict[Key, Row], set[Key]]:
    if not keys:
        return {}, set()
    # Only requested symbol/day pairs, in a separate analytics read.
    args = [value for key in sorted(keys) for value in key]
    pairs = ",".join("(?,?)" for _ in keys)
    terms = f"(symbol,trade_date) IN ({pairs})"
    bars = db.fetchall_dicts(
        f"""SELECT symbol,trade_date,open,high,low,close,prev_close FROM screener_daily_snapshot
            WHERE {terms}""",
        args,
    )
    limits = db.fetchall_dicts(
        f"""SELECT symbol,trade_date FROM limit_pool_history
            WHERE {terms} AND (is_break=TRUE OR limit_type='ub')""",
        args,
    )
    return (
        {(b["symbol"], b["trade_date"]): b for b in bars},
        {(b["symbol"], b["trade_date"]) for b in limits},
    )


def _change(factor: float) -> float | None:
    result = (factor - 1) * 100
    return round(result, 2) if factor > 0 and isfinite(result) else None


class InvalidReference(ValueError):
    """The evidence conflicts with the recorded price, as opposed to being incomplete."""


def outside_reference_range(ref: float, base: Row) -> bool:
    low, high = safe_float(base.get("low")), safe_float(base.get("high"))
    return low > 0 and high > 0 and not low * .97 <= ref <= high * 1.03


def exchange_move_matches(first: Row, end: float, threshold: float) -> bool:
    previous, close = safe_float(first.get("prev_close")), safe_float(first.get("close"))
    move = _change(close / previous) if close > 0 and previous > 0 else None
    return move is not None and abs(move) > threshold and abs(move - end) <= .01


def _returns(ref: float, base: Row, bars: list[Row], symbol: str) -> tuple[float, float, float, float | None] | None:
    first = bars[0]
    previous = safe_float(first.get("prev_close"))
    bound = board_limit_pct(symbol) + 5.0
    if ref <= 0 or outside_reference_range(ref, base) or (
        not base and previous > 0 and abs(ref / previous - 1) > bound / 100 + 1e-12
    ):
        raise InvalidReference("参考价与当日成交区间不符，已剔除计分")
    op, high, close = (safe_float(first.get(k)) for k in ("open", "high", "close"))
    if min(ref, op, close) <= 0 or high < max(op, close):
        return None
    # Use the exchange's previous close to chain across distributions when D0 is available.
    d0 = safe_float(base.get("close"))
    scale = (d0 / ref) / previous if d0 > 0 and previous > 0 else 1 / ref
    opening, top, end = (_change(price * scale) for price in (op, high, close))
    if opening is None or top is None or end is None:
        return None
    factor = close * scale
    third = None
    if len(bars) == 3:
        for bar in bars[1:]:
            prev = safe_float(bar.get("prev_close"))
            price = safe_float(bar.get("close"))
            if price <= 0 or prev <= 0:
                break
            factor *= price / prev
        else:
            third = _change(factor)
    if max(abs(opening), abs(top), abs(end)) > bound and not exchange_move_matches(first, end, bound):
        raise InvalidReference("次日涨跌幅与实际行情不符，已剔除计分")
    if third is not None and abs(third) > 125:
        raise InvalidReference("三日涨跌幅异常，已剔除计分")
    return opening, top, end, third


def _verdict(action: str, top: float, close: float, broken: bool) -> tuple[str, str]:
    if action in ("HARD_VETO", "AUCTION_ABORT"):
        if broken or close <= -4.5:
            return "VETO_SAVED", "出现炸板" if broken else "收跌至少 4.5%"
        if close >= 5:
            return "VETO_MISSED", "收涨至少 5%"
        return "FLAT", "未触及风险或错失标准"
    if top >= 3 or close >= 1.5:
        return "WIN", "最高涨幅达到 3% 或收涨至少 1.5%"
    if close <= -3.5:
        return "LOSS", "收跌至少 3.5%"
    return "FLAT", "未触及涨跌标准"


def settle_pending_ledger_entries(db: DuckDBClient) -> dict[str, int]:
    """Only count newly completed checkpoints, even if the worker retries."""
    at = sessions.now_cn()
    until = sessions.closed_through(at)
    now = at.astimezone(UTC).replace(tzinfo=None)
    counts = {"checked": 0, "settled_t1": 0, "settled_t3": 0}
    cursor = ""
    while True:
        rows = db.fetchall_dicts(
            """SELECT decision_id,trade_date,symbol,action_verdict,ref_price,audit_status
               FROM agent_decision_ledger
               WHERE audit_status IN ('PENDING','T1_DONE') AND market='CN_A'
                 AND trade_date<? AND decision_id>?
               ORDER BY decision_id LIMIT 200""",
            [until, cursor],
        )
        if not rows:
            break
        counts["checked"] += len(rows)
        cursor = rows[-1]["decision_id"]
        schedules = {r["trade_date"]: _targets(r["trade_date"], until) for r in rows}
        keys = {(r["symbol"], day) for r in rows for day in [r["trade_date"], *schedules[r["trade_date"]]]}
        observations, broken = _observations(db, keys)
        for row in rows:
            sd = row["trade_date"]
            sym = row["symbol"]
            dates = schedules[sd]
            status = row["audit_status"]
            if not dates or (status == "T1_DONE" and len(dates) < 3):
                continue
            try:
                result = _returns(
                    safe_float(row["ref_price"]),
                    observations.get((sym, sd), {}),
                    [observations.get((sym, d), {}) for d in dates],
                    sym,
                )
            except InvalidReference as exc:
                with db.oltp_transaction() as tx:
                    invalidated = tx.execute_returning_dicts(
                        """UPDATE agent_decision_ledger SET audit_status='INVALID_REF', verdict_outcome='INVALID',
                           t1_open_pct=NULL, t1_high_pct=NULL, t1_close_pct=NULL, t3_close_pct=NULL,
                           audit_note=?, audited_at=? WHERE decision_id=? AND audit_status=? RETURNING decision_id""",
                        [str(exc), now, row["decision_id"], status],
                    )
                    if invalidated and status == "T1_DONE":
                        tx.execute(
                            "UPDATE agent_episodic_memories SET is_active=FALSE WHERE source_decision_id=? AND is_active",
                            [row["decision_id"]],
                        )
                continue
            if not result:
                continue
            opening, high, close, third = result
            if status == "T1_DONE" and third is None:
                continue
            was_broken = (sym, dates[0]) in broken
            outcome, note = _verdict(row["action_verdict"], high, close, was_broken)
            detail = f"{dates[0]} 最高 {high:+.2f}% · 收盘 {close:+.2f}% · {note}"
            updated = db.execute_returning_one(
                """UPDATE agent_decision_ledger SET audit_status=?,t1_open_pct=?,t1_high_pct=?,t1_close_pct=?,
                    t3_close_pct=?,was_broken_board=?,verdict_outcome=?,audit_note=?,audited_at=?
                    WHERE decision_id=? AND audit_status=? RETURNING decision_id""",
                [
                    "T1_DONE" if third is None else "T3_DONE",
                    opening,
                    high,
                    close,
                    third,
                    was_broken,
                    outcome,
                    detail,
                    now,
                    row["decision_id"],
                    status,
                ],
            )
            if updated:
                counts["settled_t1"] += int(status == "PENDING")
                counts["settled_t3"] += int(third is not None)
        if len(rows) < 200:
            break
    return counts
