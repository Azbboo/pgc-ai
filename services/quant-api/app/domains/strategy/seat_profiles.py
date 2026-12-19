"""Dated seat evidence for the arena. Keep OLTP aliases separate from market rows."""

from collections import defaultdict
from typing import Any

from duckdb import CatalogException

from app.domains.review.panoramic.lhb_loader import (
    _amounts_yi,
    _archive_side,
    local_tags,
    ranked_side,
    unique_seats,
)
from app.domains.review.seat_registry import (
    aliases_for_day,
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
    review_day_cutoff,
)
from app.engines.seat_authenticity import verify_seat_authenticity
from app.engines.strategy_arena.models import MarketHistoryBundle
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

Row = dict[str, Any]


def _profile(sym: str, rows: list[Row], aliases: list[Row], bar: Row, val: Row, summary: Row) -> Row:
    sides: dict[str, list[Row]] = {"BUY": [], "SELL": []}
    for r in rows:
        name = r["seat_name"]
        role, trader, _, _ = resolve_seat_identity(name, alias_rows=aliases, hm_entries=local_tags([r]))
        buy, sell, net = _amounts_yi(r)
        sides[r["side"]].append(dict(
            seat_name=name, role_type=role, trader_name=trader, seat_idx=r["seat_idx"], reason=None,
            buy_wan=buy * 1e4, sell_wan=sell * 1e4, net_wan=net * 1e4, buy=buy * 1e8, sell=sell * 1e8,
        ))
    for side, group in sides.items():
        amount = side.lower()
        cap = safe_float(summary.get(amount + "_yi")) * 1e8
        sides[side] = ranked_side(_archive_side(group, amount, cap), amount + "_wan")[:5]
    buys = sides["BUY"]
    lasa = sum(s["role_type"] == "LASA" for s in buys)
    total = sum(s["buy_wan"] for s in buys)
    ratio = safe_div(buys[0]["buy_wan"], total) if buys else 0
    solo = ratio >= 0.5
    inst = hot = quant = 0.0
    hot_count = 0
    fake = False
    for i, seat in enumerate(unique_seats(sym, buys, sides["SELL"])):
        role, net = seat["role_type"], seat["net_wan"]
        auth = verify_seat_authenticity(
            role_type=role, trader_name=seat["trader_name"], norm_seat_name=normalize_seat_pattern(seat["seat_name"]),
            buy_wan=seat["buy_wan"], sell_wan=seat["sell_wan"], net_wan=net,
            is_buy_side=i < len(buys), is_buy1_solo=solo and i == 0, buy1_ratio=ratio,
            lasa_buy_seat_count=lasa, stock_amount_yi=safe_float(bar.get("amount_yi")),
            stock_pct_chg=safe_float(bar.get("pct_chg")), stock_turnover_rate=safe_float(val.get("turnover_rate")),
        )
        grade = auth["auth_grade"]
        if grade == "MIXED_QUANT":
            fake |= role == "INST"
            if i < len(buys):
                quant += seat["buy_wan"]
        if grade == "HIGH" and role == "INST":
            inst += net
        if grade == "HIGH" and role == "HOT":
            hot += net
            hot_count += net > 0
    return dict(high_inst_net_yi=round(inst / 1e4, 5), high_hot_net_yi=round(hot / 1e4, 5),
                high_hot_cnt=hot_count, has_fake_inst=fake, has_lasa_crowd=lasa >= 2,
                has_quant_dominant=total > 0 and quant >= total * 0.4, is_buy1_solo=solo)


def load_seat_profiles(db: DuckDBClient, bundle: MarketHistoryBundle) -> dict[str, dict[str, Row]]:
    if not bundle.dates:
        return {}
    try:
        rows = db.fetchall_dicts(
            """SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, UPPER(side) AS side,
                      seat_idx, seat_name, hot_money_tag, buy_yi, sell_yi, net_yi
               FROM intel_lhb_seats WHERE trade_date BETWEEN ? AND ?
               ORDER BY trade_date, symbol, side, seat_idx""", [bundle.dates[0], bundle.dates[-1]],
        )
        if not rows:
            return {}
        aliases = list_seat_aliases(db, as_of=bundle.dates[-1])
    except CatalogException:
        return {}  # An old archive without a registry cannot authenticate a named tag.
    by_day: dict[str, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["side"] in {"BUY", "SELL"} and r["seat_name"]:
            by_day[r["td"]][r["symbol"]].append(r)
    profiles: dict[str, dict[str, Row]] = {}
    for i, day in enumerate(bundle.dates):
        # A current tombstone must not suppress an older archived tag. Skip all
        # later revisions, never reconstruct an earlier identity from the edited row.
        cutoff = str(review_day_cutoff(day))
        known = [r for r in aliases_for_day(aliases, day)
                 if not r.get("updated_at") or str(r["updated_at"]).replace("T", " ") < cutoff]
        for sym, seats in by_day.get(day, {}).items():
            p = _profile(sym, seats, known, bundle.bars_by_sym.get(sym, {}).get(day, {}),
                         bundle.valuation_by_date.get(day, {}).get(sym, {}), bundle.lhb_by_date.get(day, {}).get(sym, {}))
            profiles.setdefault(day, {})[sym] = p
            values = [profiles.get(d, {}).get(sym, {}).get("high_inst_net_yi", 0)
                      for d in bundle.dates[max(0, i - 2):i + 1]]
            streak = 0
            for value in reversed(values):
                if value <= 0:
                    break
                streak += 1
            p.update(inst_3d_net_yi=round(sum(values), 5), inst_3d_days=streak)
    return profiles
