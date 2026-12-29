"""Validate the source's report boundaries before any rank or amount deduplication."""

from collections import defaultdict

from app.domains.review.seat_registry import is_exchange_summary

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
