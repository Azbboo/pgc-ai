"""Normalize dated local and remote Dragon-Tiger rows before seat attribution."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from app.domains.market.industry_history import industries_at
from app.domains.market.pulse_fields import observed
from app.domains.review.lhb_reports import (
    complete_reports,
    reconciled_reports,
    report_key,
)
from app.domains.review.lhb_reports import (
    ranked_side as ranked_side,
)
from app.domains.review.lhb_reports import (
    unique_seats as unique_seats,
)
from app.domains.review.panoramic.helpers import _iso_from_compact
from app.domains.review.seat_registry import (
    list_seat_aliases,
    normalize_seat_pattern,
    review_day_cutoff,
)
from app.domains.review.seat_revisions import identities_at, read_revisions
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_div, safe_float

Row = dict[str, Any]


def eligible(symbol: str, name: str) -> bool:
    code = symbol.split(".")[0]
    return (
        len(code) == 6
        and code.isdigit()
        and not code.startswith(("11", "12"))
        and "ST" not in name.upper()
        and "退" not in name
    )


def selected(rows: list[Row], day: str) -> list[Row]:
    return [r for r in rows if _iso_from_compact(r.get("tradedate") or r.get("trade_date") or day) == day]


def alias_window(db: DuckDBClient, days: list[str], until=None) -> dict[str, list[Row]]:
    """Resolve each session from the same OLTP evidence, before filtering inactive rows."""
    configured = list_seat_aliases(db)
    revisions = read_revisions(db) or []
    # Only panoramic reviews suppress archived tags for disabled pre-journal
    # aliases. Strategy replay must still ignore changes made after the cutoff.
    return {
        day: identities_at(
            configured,
            revisions,
            str(min(review_day_cutoff(day), until) if until else review_day_cutoff(day)),
            keep_legacy_disabled=True,
        )
        for day in days
    }


def aliases(db: DuckDBClient, as_of: str, *, active_only: bool = True) -> list[Row]:
    rows = alias_window(db, [as_of])[as_of]
    return [r for r in rows if not active_only or r.get("is_active", True)]


def directory_at(db: DuckDBClient, day: str) -> tuple[dict[str, Row], dict[str, str]]:
    """A directory refresh is not historical evidence of a stock's industry."""
    industries = industries_at(db, day)
    names = db.fetchall_dicts(
        "SELECT upper(symbol) AS sym, name FROM stock_directory WHERE updated_at <= ?", [day + " 07:00:00"]
    )
    directory = {r["sym"]: r for r in names}
    for sym, industry in industries.items():
        directory.setdefault(sym, {"sym": sym})["industry"] = industry
    return directory, industries


def _amounts_yi(row: Row) -> tuple[float, float, float]:
    """Mirror seat_history_sync's legacy yuan repair without writing during replay."""
    buy, sell = safe_float(row["buy_yi"]), safe_float(row["sell_yi"])
    net = safe_float(row["net_yi"], buy - sell)
    if max(abs(buy), abs(sell), abs(net)) > 500:
        buy = round(buy / 1e8, 4) if abs(buy) > 500 else buy
        sell = round(sell / 1e8, 4) if abs(sell) > 500 else sell
        net = round(buy - sell, 4)
    return buy, sell, net


def local_lhb(
    db: DuckDBClient,
    day: str,
    *,
    industries: dict[str, str] | None = None,
) -> tuple[list[Row], list[Row]]:
    if industries is None:
        industries = industries_at(db, day)
    summaries = db.fetchall_dicts(
        """SELECT l.symbol, l.name, l.reason, l.buy_yi, l.sell_yi, l.net_yi,
                  coalesce(s.close, q.close, l.close) AS close,
                  coalesce(s.pct_chg, q.pct_chg, l.pct_chg) AS pct_chg,
                  coalesce(s.amount_yi, q.turnover_yi) AS amount_yi, q.turnover_rate,
                  d.name AS directory_name, s.name AS snapshot_name
           FROM intel_lhb_summary l
           LEFT JOIN screener_daily_snapshot s USING (trade_date, symbol)
           LEFT JOIN daily_quotes q USING (trade_date, symbol)
           LEFT JOIN stock_directory d ON d.symbol=l.symbol AND d.updated_at <= ?
           WHERE l.trade_date = ? ORDER BY l.symbol""",
        [day + " 07:00:00", day],
    )
    seats = db.fetchall_dicts(
        """SELECT symbol, side, seat_idx, seat_name, buy_yi, sell_yi, net_yi, hot_money_tag
           FROM intel_lhb_seats WHERE trade_date = ? ORDER BY symbol, side, seat_idx""",
        [day],
    )
    stocks = {}
    rejected = set()
    for r in summaries:
        sym = normalize_symbol(r["symbol"])
        name = r["snapshot_name"] or r["name"] or r["directory_name"] or sym
        if not eligible(sym, name) or not eligible(sym, r["name"] or ""):
            rejected.add(sym)
            continue
        buy, sell, net = _amounts_yi(r)
        amount = safe_float(r["amount_yi"])
        stocks[sym] = dict(
            symbol=sym,
            name=name,
            reason=r["reason"],
            industry=industries.get(sym, "A股"),
            close=safe_float(r["close"]),
            pct_chg=observed(r["pct_chg"]),
            turnover_rate=safe_float(r["turnover_rate"]),
            amount=amount * 1e8,
            lhb_buy=buy * 1e8,
            lhb_sell=sell * 1e8,
            net_amount=net * 1e8,
            lhb_amount=(buy + sell) * 1e8,
            amount_rate=safe_div((buy + sell) * 100, amount),
        )
    sides = defaultdict(list)
    for r in seats:
        sym = normalize_symbol(r["symbol"])
        if sym in rejected or not eligible(sym, ""):
            continue
        buy, sell, net = _amounts_yi(r)
        side = int(r["side"] == "SELL")
        sides[sym, side].append(
            dict(
                symbol=sym,
                name=stocks.get(sym, {}).get("name"),
                seat_idx=r["seat_idx"],
                seat_name=r["seat_name"],
                side=side,
                hot_money_tag=r["hot_money_tag"],
                buy=buy * 1e8,
                sell=sell * 1e8,
                net_buy=net * 1e8,
            )
        )
    reconciled = []
    for (sym, side), rows in sides.items():
        amount = "sell" if side else "buy"
        cap = stocks.get(sym, {}).get("lhb_" + amount, 0)
        reconciled.extend(_archive_side(rows, amount, cap))
    return list(stocks.values()), reconciled


def _archive_side(rows: list[Row], amount: str, cap: float) -> list[Row]:
    """Recover repeated reports from old archives that renumbered ranks.
    A repeated amount alone is not evidence of duplication.
    """

    def signature(r: Row) -> tuple:
        return r["seat_name"], round(r["buy"] / 1e4, 1), round(r["sell"] / 1e4, 1)

    keys = list(map(signature, rows))
    # A repeated block with different seats is stronger evidence than a
    # single repeated generic row. Older five-row archives can end mid-block.
    for size in range(2, len(keys) // 2 + 1):
        block = keys[:size]
        if len({k[0] for k in block}) > 1 and all(k == block[i % size] for i, k in enumerate(keys)):
            rows = rows[:size]
            break
    if cap <= 0:
        return rows
    # Seats and the summary are independently rounded to 0.0001 yi (10,000 yuan).
    rounding_tol = (len(rows) + 1) * 5_000.0 + 100.0
    total = sum(r[amount] for r in rows)
    counts = Counter(map(signature, rows))
    kept = []
    for r in reversed(rows):
        key = signature(r)
        if (
            counts[key] > 1
            and r[amount] > 0
            and total > cap + rounding_tol
            and abs((total - r[amount]) - cap) < abs(total - cap)
        ):
            total -= r[amount]
            counts[key] -= 1
        else:
            kept.append(r)
    return kept[::-1]


def local_tags(rows: list[Row]) -> list[tuple[str, str, str]]:
    # A dated tag is evidence for this day's dictionary only.
    return [
        (normalize_seat_pattern(r["seat_name"]), r["hot_money_tag"], "")
        for r in rows
        if r.get("hot_money_tag") and normalize_seat_pattern(r["seat_name"])
    ]


def paired_seats(summary, rows):
    """Require independent rank and monetary reconciliation before collapsing report reasons."""
    slots = [
        dict(
            r,
            seat_name=r.get("seat_name"),
            seat_idx=r.get("seat_idx"),
            side=r.get("side"),
            report_key=r.get("report_key", report_key(r)),
            amounts=r.get("amounts", (r.get("buy_yi"), r.get("sell_yi"), r.get("net_yi"))),
        )
        for r in rows
    ]
    # Merged ranks no longer carry the individual source reason.
    grouped = (
        []
        if summary.get("reports_merged")
        else summary.get("report_keys", [summary.get("report_key", report_key(summary))])
    )
    return complete_reports(
        grouped, slots, archived=not any("report_key" in r or r.get("reason") for r in rows)
    ) and reconciled_reports(summary, slots)


def verified_symbols(summary, seats):
    by_symbol = defaultdict(list)
    for item in seats:
        by_symbol[item["symbol"]].append(item)
    counts = Counter(r["symbol"] for r in summary)
    return {
        r["symbol"] for r in summary if counts[r["symbol"]] == 1 and paired_seats(r, by_symbol[r["symbol"]])
    }


def paired_batch(summary, seats):
    expected = {r["symbol"] for r in summary}
    return bool(
        expected
        and len(expected) == len(summary)
        and expected == {r["symbol"] for r in seats}
        and len({r.get("updated_at") for r in summary}) == 1
        and verified_symbols(summary, seats) == expected
    )


def read_batch(db, day):
    return (
        db.fetchall_dicts(
            """SELECT trade_date,symbol,buy_yi,sell_yi,net_yi,updated_at FROM intel_lhb_summary
            WHERE trade_date=? ORDER BY symbol""",
            [day],
        ),
        db.fetchall_dicts(
            """SELECT trade_date,symbol,side,seat_idx,seat_name,seat_category,buy_yi,sell_yi,net_yi
            FROM intel_lhb_seats WHERE trade_date=? ORDER BY symbol,side,seat_idx""",
            [day],
        ),
    )


def verified_feed(stocks, seats, *, archived=False):
    def yi(r, b, s, n):
        def value(k):
            return r[k] / 1e8 if type(r.get(k)) in (int, float) else None

        return dict(
            symbol=normalize_symbol(r["symbol"]),
            buy_yi=value(b),
            sell_yi=value(s),
            net_yi=value(n),
            amounts=(r.get(b), r.get(s), r.get(n)),
            amounts_complete=r.get("amounts_complete", True),
            **({} if archived else dict(report_key=report_key(r))),
        )

    summaries = {}
    for stock in stocks:
        item = yi(stock, "lhb_buy", "lhb_sell", "net_amount")
        sym = item["symbol"]
        first = summaries.setdefault(sym, item)
        if not item["amounts_complete"] or first["amounts"] != item["amounts"]:
            first["amounts_complete"] = False
        if not archived:
            first.setdefault("report_keys", []).append(item["report_key"])
    return verified_symbols(
        list(summaries.values()),
        [
            dict(
                yi(r, "buy", "sell", "net_buy"),
                seat_name=r.get("seat_name"),
                side={0: "BUY", 1: "SELL"}.get(r.get("side")),
                seat_idx=r.get("seat_idx", r.get("rank")),
                reason=report_key(r)[2],
            )
            for r in seats
        ],
    )
