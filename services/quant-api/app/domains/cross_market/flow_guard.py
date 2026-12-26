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


def flow_amounts(row):
    """Convert explicit yuan amounts once, preserving observed zeros and missing values."""

    def amount(size):
        net = row.get("net_" + size + "_amount")
        if net is not None:
            return observed(net)
        buy, sell = (observed(row.get(key + "_" + size + "_amount", 0)) for key in ("buy", "sell"))
        return buy - sell if buy is not None and sell is not None else None

    def yi(value):
        return round(value / 1e8, 4) if value is not None else None

    extra, large = yi(amount("elg")), yi(amount("lg"))
    main = next(
        (row[k] for k in ("main_net_amount", "net_mf_amount", "main_net") if row.get(k) not in (None, "")), None
    )
    if main is None and extra is not None and large is not None:
        return round(extra + large, 4), extra, large
    return yi(observed(main)), extra, large


def sanitize_flow_batch(db, day, merged):
    amounts = dict(
        db.fetchall_tuples(
            "SELECT symbol,amount_yi FROM screener_daily_snapshot WHERE trade_date=?",
            [day],
        )
    )
    for sym, row in merged.items():
        for field in ("main_net_yi", "super_large_net_yi", "large_net_yi"):
            if field in row:
                row[field] = sanitize_main_net_yi(row[field], amounts.get(sym))
        if row.get("main_net_yi") is None:
            row["main_net_pct"] = None
