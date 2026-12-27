"""Shared read model for leaderboard, dossier and local chart markers."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NamedTuple

from app.config import Settings, get_settings
from app.domains.market.industry_history import industries_at
from app.domains.market.sessions import now_cn
from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
from app.domains.review.panoramic.lhb_loader import _amounts_yi
from app.domains.review.seat_registry import (
    DEFAULT_NEWGEN_SEAT_ALIASES,
    ensure_seed_seat_aliases,
    is_exchange_summary,
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
    review_branch,
    review_day_cutoff,
)
from app.domains.review.seat_revisions import identities_at, read_revisions
from app.engines.seat_authenticity import verify_seat_authenticity
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


class SeatWindow(NamedTuple):
    rows: list[dict[str, Any]]
    actual_days: int
    aliases: list[dict[str, Any]]
    replay_cutoff: str | None


def _load_window_lhb_rows(db: DuckDBClient, **kwargs: Any) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Compatibility view for consumers that don't need the forward price horizon."""
    return load_seat_window(db, **kwargs)[:3]


def load_seat_window(
    db: DuckDBClient,
    *,
    days: int,
    settings: Settings | None = None,
    initialize_aliases: bool = True,
    as_of_day: str | None = None,
    symbol_filter: str | None = None,
    target: str | None = None,
) -> SeatWindow:
    if initialize_aliases and not as_of_day:
        ensure_seed_seat_aliases(db)
    configured = list_seat_aliases(db)
    alias_rows = [r for r in configured if r["is_active"]]
    if not initialize_aliases:
        existing = {row["normalized_pattern"] for row in configured}
        for item in DEFAULT_NEWGEN_SEAT_ALIASES:
            pattern = normalize_seat_pattern(item["seat_pattern"])
            if pattern not in existing:
                alias_rows.append({**item, "normalized_pattern": pattern, "source": "BUILTIN", "is_active": True})
        alias_rows.sort(key=lambda row: (
            row["source"] != "ADMIN", {"S": 1, "A": 2}.get(row["tier"], 3), -len(row["normalized_pattern"]),
        ))
    cutoff = as_of_day or now_cn().date().isoformat()
    # A dated request for the latest session is also a live view. Check the
    # archive boundary in the same snapshot without loading any later seats.
    date_rows = db.fetchall_dicts(
        """SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td,
                  (SELECT max(trade_date) FROM intel_lhb_seats) > ? AS has_newer
           FROM intel_lhb_seats
           WHERE trade_date <= ? ORDER BY td DESC LIMIT ?""",
        [cutoff, cutoff, max(1, min(90, days))],
    )
    allowed_dates = [str(x["td"])[:10] for x in date_rows if x.get("td")]
    if not allowed_dates:
        return SeatWindow([], 0, alias_rows, as_of_day)
    historical = as_of_day is not None and date_rows[0]["has_newer"]
    # For the latest LHB window (even explicitly dated), use the same live
    # quote horizon as the leaderboard. Prices can arrive before newer seats.
    replay_cutoff = cutoff if historical else None
    hm_entries = [] if historical else _load_hotmoney_seat_dict(settings or get_settings())
    revisions = read_revisions(db) or []
    dated = {
        day: identities_at(configured, revisions, str(review_day_cutoff(day))) for day in allowed_dates
    }
    if as_of_day:
        alias_rows = [r for r in dated[allowed_dates[0]] if r.get("is_active", True)]
    identities = {}

    def identity(day: str, name: str, tag: str):
        key = (day, name, tag)
        if key not in identities:
            aliases = dated[day] if initialize_aliases else alias_rows
            entries = [(normalize_seat_pattern(name), tag, "")] if tag and initialize_aliases else hm_entries
            role, label, _, meta = resolve_seat_identity(name, alias_rows=aliases, hm_entries=entries)
            if role == "NORMAL" and initialize_aliases:
                branch = review_branch(name, allowed_dates[0])
                if branch:
                    role, label = branch
                    meta = {"style_tag": "活跃营业部" if role == "BRANCH" else "混居量化席"}
            identities[key] = role, label, meta
        return identities[key]

    params = list(allowed_dates)
    condition = f"s.trade_date IN ({','.join('?' for _ in allowed_dates)})"
    if symbol_filter:
        condition += " AND upper(s.symbol) = ?"
        params.append(symbol_filter.upper())
    if target:
        # Resolve distinct dated branch/tag pairs first. Only materialize the selected
        # branches' financial rows; later recheck the day-specific alias after the scan.
        candidates = db.fetchall_dicts(
            f"""SELECT DISTINCT cast(s.trade_date AS VARCHAR) AS day, s.seat_name, s.hot_money_tag
                FROM intel_lhb_seats s WHERE {condition}""", params,
        )
        norm = normalize_seat_pattern(target)
        names = set()
        for row in candidates:
            name = row["seat_name"]
            if not name or is_exchange_summary(name):
                continue
            label = identity(row["day"], name.strip(), (row["hot_money_tag"] or "").strip())[1]
            if target in name or target in label or (len(norm) >= 4 and norm in normalize_seat_pattern(name)):
                names.add(name)
        if not names:
            return SeatWindow([], len(allowed_dates), alias_rows, replay_cutoff)
        condition += f" AND s.seat_name IN ({','.join('?' for _ in names)})"
        params.extend(sorted(names))
    raw_rows = db.fetchall_dicts(
        f"""SELECT CAST(s.trade_date AS VARCHAR) AS trade_date, upper(s.symbol) AS symbol,
                   coalesce(m.name, d.name, s.symbol) AS name, coalesce(d.industry, 'A股') AS industry,
                   s.side, s.seat_name, s.hot_money_tag, s.buy_yi, s.sell_yi, s.net_yi,
                   coalesce(m.pct_chg, 0.0) AS stock_pct_chg, coalesce(m.close, 0.0) AS stock_close,
                   coalesce(m.reason, '龙虎榜上榜') AS reason
            FROM intel_lhb_seats s
            LEFT JOIN intel_lhb_summary m ON s.trade_date=m.trade_date AND upper(s.symbol)=upper(m.symbol)
            LEFT JOIN stock_directory d ON upper(s.symbol)=upper(d.symbol) AND d.updated_at <= ?
            WHERE {condition} ORDER BY s.trade_date DESC, s.symbol, s.side, s.seat_idx""",
        [cutoff + " 07:00:00", *params],
    )
    # Directory refreshes can postdate the requested close. Even an empty
    # historical map must not fall back to a later directory classification.
    industries = industries_at(db, cutoff) if as_of_day else None
    rows = []
    for r in raw_rows:
        day = r["trade_date"]
        sname = str(r.get("seat_name") or "").strip()
        if not sname or is_exchange_summary(sname):
            continue
        if industries is not None:
            r["industry"] = industries.get(r["symbol"], "A股")
        tag = str(r.get("hot_money_tag") or "").strip()
        r["role_type"], r["trader_name"], r["alias_meta"] = identity(day, sname, tag)
        r["buy_yi"], r["sell_yi"], r["net_yi"] = _amounts_yi(r)
        rows.append(r)
    if target:
        rows = _match_target(rows, target)
    return SeatWindow(rows, len(allowed_dates), alias_rows, replay_cutoff)


def _match_target(all_rows: list[dict[str, Any]], target: str) -> list[dict[str, Any]]:
    # An exact branch or trader selection must not pull in similarly named seats.
    matched = [r for r in all_rows if r["seat_name"] == target]
    if not matched:
        matched = [r for r in all_rows if r["trader_name"] == target]
    if not matched:
        norm = normalize_seat_pattern(target)
        matched = [
            r for r in all_rows
            if (len(target) >= 2 and (target in r["trader_name"] or target in r["seat_name"]))
            or (len(norm) >= 4 and norm in normalize_seat_pattern(r["seat_name"]))
        ]
    return matched


@dataclass
class SeatAmounts:
    """Aggregate original yi amounts before converting or rounding for display."""
    net: Decimal = Decimal(0)
    active_buys: Decimal = Decimal(0)
    buy_count: int = 0

    def add(self, row: dict[str, Any], is_buy: bool) -> None:
        self.net += Decimal(str(row["net_yi"]))
        if is_buy:
            self.active_buys += Decimal(str(row["buy_yi"]))
            self.buy_count += 1

    @property
    def total_net_yi(self) -> float:
        return float(round(self.net, 2))

    @property
    def avg_buy_wan(self) -> float:
        return float(round(self.active_buys * 10000 / self.buy_count, 1)) if self.buy_count else 0.0


def seat_call(r: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """Same per-appearance direction, unit conversion and grade on both sides."""
    role = r["role_type"]
    sname = r["seat_name"]
    trader_lbl = r["trader_name"]
    buy_wan = round(r["buy_yi"] * 10000.0, 1)
    sell_wan = round(r["sell_yi"] * 10000.0, 1)
    net_wan = round(r["net_yi"] * 10000.0, 1)
    is_buy = str(r.get("side") or "").upper() == "BUY" or net_wan > 0

    auth = verify_seat_authenticity(
        role_type=role,
        trader_name=trader_lbl or sname,
        norm_seat_name=normalize_seat_pattern(sname),
        buy_wan=buy_wan,
        sell_wan=sell_wan,
        net_wan=net_wan,
        is_buy_side=is_buy,
        is_buy1_solo=False,
        buy1_ratio=0.0,
        lasa_buy_seat_count=0,
        stock_amount_yi=0.0,
        stock_pct_chg=safe_float(r.get("stock_pct_chg"), 0.0),
        stock_turnover_rate=0.0,
    )
    return is_buy, auth
