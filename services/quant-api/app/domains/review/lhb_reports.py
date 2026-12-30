"""Validate the source's report boundaries before any rank or amount deduplication."""

from collections import Counter, defaultdict
from math import isfinite
from typing import Any

from app.domains.review.seat_registry import is_exchange_summary, resolve_seat_identity

Row = dict[str, Any]

_TOP_FIVE = frozenset(range(1, 6))


def report_key(row, day=""):
    date = row.get("tradedate") or row.get("trade_date") or day
    source = row.get("source") or row.get("source_name") or row.get("provider")
    reason = next(
        (
            row[k]
            for k in ("report_reason", "reason", "reason_id", "on_reason", "list_reason")
            if row.get(k) not in (None, "")
        ),
        "",
    )
    return str(date)[:10].replace("-", ""), str(source or "").strip(), str(reason).strip()


def complete_reports(summary_keys, rows, *, archived=False):
    """One issuer, one day, one origin. An archived side can contain merged ranks > 5."""
    reports = defaultdict(lambda: {"BUY": {}, "SELL": {}})
    for row in rows:
        if is_exchange_summary(row["seat_name"]):
            continue
        rank = row["seat_idx"]
        side = row["side"]
        if type(rank) is not int or rank < 1 or side not in {"BUY", "SELL"} or (not archived and rank > 5):
            return False
        slots = reports[row["report_key"]][side]
        signature = (row["seat_name"], row["amounts"])
        if slots.setdefault(rank, signature) != signature:
            return False
    if not reports or len({(d, s) for d, s, _ in reports}) != 1:
        return False
    for day, source, reason in summary_keys:
        if not any(
            (not day or day == d) and (not source or source == s) and (not reason or reason == r)
            for d, s, r in reports
        ):
            return False
    return all(_TOP_FIVE <= side.keys() for sides in reports.values() for side in sides.values())


def ranked_side(rows: list[Row], amount: str) -> list[Row]:
    """Multiple reasons can repeat a whole list. Keep the largest independent
    set of ranks per generic seat + amount pair across those source reports.
    """
    named = {}
    generic = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        name = r["seat_name"]
        if r["role_type"] in ("INST", "NORTH"):
            generic[name, r["buy_wan"], r["sell_wan"]][r["reason"]][r["seat_idx"]] = r
        elif name not in named or r[amount] > named[name][amount]:
            named[name] = r
    result = list(named.values())
    for sources in generic.values():
        result.extend(max(sources.values(), key=len).values())
    return sorted(result, key=lambda r: -r[amount])


def unique_seats(symbol: str, buys: list[Row], sells: list[Row]) -> list[Row]:
    """Multiset union. Never replace the buy-side authenticity of a matched row."""

    def identity(r: Row) -> tuple:
        return symbol, r["seat_name"], round(r["buy_wan"], 1), round(r["sell_wan"], 1)

    matched = Counter(map(identity, buys))
    result = buys.copy()
    for seat in sells:
        key = identity(seat)
        if matched[key]:
            matched[key] -= 1
        else:
            result.append(seat)
    return result


def _consistent(row):
    b, s, n = (row.get(k) for k in ("buy_yi", "sell_yi", "net_yi"))
    return (
        row.get("amounts_complete", True)
        and all(type(x) in (int, float) and isfinite(x) for x in (b, s, n))
        and min(b, s) >= 0
        and abs(b - s - n) <= 0.00015001
    )


def _balanced(summary, sides):
    buys = ranked_side(sides["BUY"], "buy_wan")
    sells = ranked_side(sides["SELL"], "sell_wan")
    if min(len(buys), len(sells)) < 5:
        return False
    combined = unique_seats(summary["symbol"], buys, sells)
    # Each value (including net) and its headline are independently rounded to one wan.
    tolerance = (1 + len(combined)) * 0.5 + 0.001
    return all(
        abs(sum(x[key + "_wan"] for x in combined) - summary[key + "_yi"] * 10000) <= tolerance
        for key in ("buy", "sell", "net")
    )


def reconciled_reports(summary, rows):
    """Call after complete_reports. Both adapters reject disagreeing summaries
    for a symbol, so EVERY reason must independently match the same three totals.
    """
    if not _consistent(summary):
        return False
    reports = defaultdict(lambda: {"BUY": [], "SELL": []})
    named = {}
    for r in rows:
        name = (r.get("seat_name") or "").strip()
        if is_exchange_summary(name):
            continue
        if not name or name == "未知营业部" or not _consistent(r) or r["symbol"] != summary["symbol"]:
            return False
        role = resolve_seat_identity(name, alias_rows=[], hm_entries=[])[0]
        if r.get("seat_category") in {"INSTITUTION", "NORTHBOUND"}:
            role = "INST"
        key, side = r["report_key"], r["side"]
        if role not in ("INST", "NORTH"):
            # After archival the individual reasons can no longer be reconstructed.
            # Never use a side-wise maximum to hide conflicting named-seat amounts.
            signature = r["buy_yi"], r["sell_yi"], r["net_yi"]
            if named.setdefault((key, side, name), signature) != signature:
                return False
        reports[key][side].append(
            dict(
                seat_name=name,
                seat_idx=r["seat_idx"],
                reason=key[2],
                role_type=role,
                buy_wan=round(r["buy_yi"] * 10000, 1),
                sell_wan=round(r["sell_yi"] * 10000, 1),
                net_wan=round(r["net_yi"] * 10000, 1),
            )
        )
    if not reports or not all(_balanced(summary, sides) for sides in reports.values()):
        return False
    if len(reports) == 1:
        return True
    merged = {side: [r for sides in reports.values() for r in sides[side]] for side in ("BUY", "SELL")}
    return _balanced(summary, merged)
