"""Reject implausible daily capital flows, without rescaling or rewriting history."""

from math import isfinite

from app.domains.market.pulse_fields import observed

CLEAN_MAIN_NET_SQL = """CASE WHEN isfinite(main_net_yi) AND isfinite(amount_yi)
    AND abs(main_net_yi) <= amount_yi AND abs(main_net_yi) <= 500.0 THEN main_net_yi END"""


def sanitize_main_net_yi(value, amount_yi):
    try:
        net, amount = float(value), float(amount_yi)
    except (TypeError, ValueError, OverflowError):
        return None
    if isfinite(net) and isfinite(amount) and abs(net) <= min(amount, 500.0):
        return net
    return None


def flow_amounts(row, amount_yi=500.0):
    """Validate unrounded yuan observations against the dated turnover before netting."""
    def checked(raw):
        return sanitize_main_net_yi(raw / 1e8, amount_yi) if raw is not None else None

    def pair(size):
        buy, sell = (observed(row.get(f"{side}_{size}_amount")) for side in ("buy", "sell"))
        if buy is None or sell is None or min(buy, sell) < 0 or checked(max(buy, sell)) is None:
            return None, None, None
        return buy, sell, checked(buy - sell)

    eb, es, extra = pair("elg")
    lb, ls, large = pair("lg")
    raw = observed(row.get("main_net_amount"))
    if raw is None and extra is not None and large is not None:
        # These are disjoint size buckets. Neither side can exceed total turnover.
        if max(eb + lb, es + ls) / 1e8 <= float(amount_yi):
            raw = (eb - es) + (lb - ls)
    return tuple(round(v, 4) if v is not None else None for v in (checked(raw), extra, large))


def flow_turnovers(db, day):
    return dict(db.fetchall_tuples(
        "SELECT symbol,amount_yi FROM screener_daily_snapshot WHERE trade_date=?", [day],
    ))


def sanitize_flow_batch(db, day, merged, *, amounts=None):
    if amounts is None:
        amounts = flow_turnovers(db, day)
    for sym, row in merged.items():
        for field in ("main_net_yi", "super_large_net_yi", "large_net_yi"):
            if field in row:
                row[field] = sanitize_main_net_yi(row[field], amounts.get(sym))
        if row.get("main_net_yi") is None:
            row["main_net_pct"] = None
