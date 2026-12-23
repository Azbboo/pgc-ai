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
Changes = tuple[float | None, float | None, float | None, float | None]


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
        f"""SELECT symbol,trade_date,name,open,high,low,close,prev_close FROM screener_daily_snapshot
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


def market_changes(
    ref: float, base: Row, bars: list[Row], *, allow_unanchored: bool = False,
) -> Changes:
    """Chain the entry-day move with each session's exchange-adjusted move, rounding only at checkpoints."""
    if not bars or ref <= 0:
        return None, None, None, None
    first = bars[0]
    d0, previous = safe_float(base.get("close")), safe_float(first.get("prev_close"))
    if d0 > 0 and previous > 0:
        initial = d0 / ref
    elif allow_unanchored and not base:
        initial, previous = 1.0, ref
    else:
        return None, None, None, None
    op, high, close = (safe_float(first.get(k)) for k in ("open", "high", "close"))
    opening, top, factor = (initial * (price / previous) for price in (op, high, close))
    end = _change(factor)
    third = None
    if len(bars) == 3 and end is not None:
        for bar in bars[1:]:
            prev = safe_float(bar.get("prev_close"))
            price = safe_float(bar.get("close"))
            if price <= 0 or prev <= 0:
                break
            factor *= price / prev
        else:
            third = _change(factor)
    return _change(opening), _change(top), end, third


def return_mismatch(stored: Any, expected: float | None) -> bool:
    """Missing checkpoints cannot establish an error. Compare observed percentage points."""
    return stored is not None and expected is not None and abs(safe_float(stored, float("inf")) - expected) > .5 + 1e-9


def _unrestricted(bar: Row) -> bool:
    return str(bar.get("name") or "").strip().upper().startswith(("N", "C"))


def _verified_leg(bar: Row, bound: float) -> bool:
    prev, close = safe_float(bar.get("prev_close")), safe_float(bar.get("close"))
    return prev > 0 and close > 0 and (_unrestricted(bar) or abs(close / prev - 1) * 100 <= bound)


def validate_returns(
    ref: float, base: Row, bars: list[Row], symbol: str, stored_end: Any = None, stored_third: Any = None,
) -> Changes:
    """Apply the same evidence and fallback bounds during settlement and historical repair."""
    first = bars[0] if bars else {}
    previous = safe_float(first.get("prev_close"))
    limit = board_limit_pct(symbol)
    bound = limit + 2.0
    if ref <= 0 or outside_reference_range(ref, base) or (
        not base and previous > 0 and abs(ref / previous - 1) > (limit + 5) / 100 + 1e-12
    ):
        raise InvalidReference("参考价与当日成交区间不符，已剔除计分")
    values = market_changes(ref, base, bars, allow_unanchored=not base)
    _, _, end, third = values
    anchored = bool(base) or abs(previous - ref) < .005
    if anchored and return_mismatch(stored_end, end):
        raise InvalidReference("次日收益与实际行情不符，已剔除计分")
    if base or (anchored and third is not None and all(_verified_leg(b, bound) for b in bars)):
        if return_mismatch(stored_third, third):
            raise InvalidReference("三日收益与实际行情不符，已剔除计分")
    elif max(abs(safe_float(stored_third)), abs(third or 0)) > 80:
        raise InvalidReference("三日涨跌幅异常，已剔除计分")
    if not base and not _unrestricted(first):
        for value in (end, stored_end):
            if value is not None and abs(value) > bound and not exchange_move_matches(first, value, bound):
                raise InvalidReference("次日涨跌幅与实际行情不符，已剔除计分")
    if end is None or _unrestricted(first):
        return values
    # The daily bound applies only to exchange-day prices, never to a compounded return.
    anchor = previous if base else ref
    daily = [abs(price / anchor - 1) * 100 for key in ("open", "high", "low")
             if (price := safe_float(first.get(key))) > 0]
    close_move = abs(safe_float(first.get("close")) / anchor - 1) * 100
    if max(daily, default=0) > limit + 5.0 + 1e-9 and close_move <= limit + 5.0:
        raise InvalidReference("次日涨跌幅与实际行情不符，已剔除计分")
    return values


def _returns(
    ref: float, base: Row, bars: list[Row], symbol: str, stored_end: float | None = None,
) -> tuple[float, float, float, float | None] | None:
    opening, top, end, third = validate_returns(ref, base, bars, symbol, stored_end)
    if opening is None or top is None or end is None or top < max(opening, end):
        return None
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
            """SELECT decision_id,trade_date,symbol,action_verdict,ref_price,audit_status,t1_close_pct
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
            base = observations.get((sym, sd), {})
            bars = [observations.get((sym, d), {}) for d in dates]
            try:
                result = _returns(safe_float(row["ref_price"]), base, bars, sym,
                                  row["t1_close_pct"] if status == "T1_DONE" else None)
            except InvalidReference as exc:
                with db.oltp_transaction() as tx:
                    invalidated = tx.execute_returning_dicts(
                        """UPDATE agent_decision_ledger SET audit_status='INVALID_REF', verdict_outcome='INVALID',
                           t1_open_pct=NULL, t1_high_pct=NULL, t1_close_pct=NULL, t3_close_pct=NULL,
                           audit_note=?, audited_at=? WHERE decision_id=? AND audit_status=? RETURNING decision_id""",
                        [str(exc), now, row["decision_id"], status],
                    )
                    if invalidated:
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
