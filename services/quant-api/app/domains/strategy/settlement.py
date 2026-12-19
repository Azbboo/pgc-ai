"""Separate fixed quote observations from the first executable sale, at the requested close."""
from typing import Any

from app.domains.strategy.repository import _parse_json
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    MarketHistoryBundle,
    compute_pick_outcome,
)
from app.engines.strategy_arena.outcomes import entry_day
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

Row = dict[str, Any]
_HORIZONS = [f"t{n}_{kind}_pct" for n in (3, 5, 10, 20) for kind in ("close", "max")]
_NEXT = ["next_trade_date", "next_open_pct", "next_high_pct", "next_close_pct", "is_big_noodle"]


def prepare_pick(row: Row, version: Row, bundle: MarketHistoryBundle | None) -> None:
    """Refresh a dated query from truncated quotes. Never copy future execution metadata."""
    sid, sym = version["strategy_id"], row["symbol"]
    factors = _parse_json(row.get("factors_json"), {})
    if not isinstance(factors, dict):
        factors = {}
    mode = (version.get("params") or {}).get("entry_mode") or factors.get("entry_mode") or (
        "AUCTION_OPEN" if sid in AUCTION_STRATEGY_IDS else "CLOSE"
    )
    row["entry_mode"] = mode
    day = row["trade_date"] = str(row["trade_date"])[:10]
    row["next_trade_date"] = str(row["next_trade_date"])[:10] if row.get("next_trade_date") else None
    opening = mode in ("NEXT_OPEN", "AUCTION_OPEN")
    if bundle is None:
        row["exit_trade_date"] = factors.get("exit_trade_date")
        entry = safe_float(factors.get("entry_price") or row.get("entry_close"))
        close = safe_float(factors.get("close_price"))
        if opening and entry > 0 and close > 0:
            row["t0_o2c_pct"] = round(safe_pct_change(close, entry), 2)
    else:
        row.update(dict.fromkeys([*_HORIZONS, "max_dd_20d_pct", "split_trail_ret_pct", "exit_trade_date",
                                  "exit_reason", "t0_o2c_pct"]))
        row["outcome_status"] = "PENDING"
        nxt = row["next_trade_date"]
        quotes = bundle.bars_by_sym.get(sym, {})
        # Older archives without bars may establish a dated settlement only. A later
        # quote must never reopen it or imply that another horizon is observable.
        archived = not opening and nxt and day < nxt <= bundle.dates[-1] and not any(
            day < d <= nxt and safe_float(b.get("close")) > 0 for d, b in quotes.items()
        )
        if archived and row.get("next_close_pct") is not None:
            row.update(outcome_status="COMPLETE", exit_trade_date=nxt)
            row["split_trail_ret_pct"] = round(row["next_close_pct"] - .20, 2)
        else:
            row.update(dict.fromkeys(_NEXT))
            buy = entry_day(bundle, day, mode)
            if buy and buy in quotes:
                out = compute_pick_outcome(
                    bundle, sym, day, 0, strategy_id=sid, entry_mode=mode, version_tag=version.get("version_tag"),
                )
                row.update(out)
                row["entry_close"] = out.get("canonical_entry_price")
                if not opening:
                    row["t0_o2c_pct"] = None
            elif mode == "NEXT_OPEN":
                row["entry_close"] = None
    row["primary_pct"] = row.get("split_trail_ret_pct")


def matches(row: Row, outcome: str) -> bool:
    value = row["primary_pct"]
    if outcome in ("WIN", "BIG_MEAT", "NOODLE"):
        if value is None:
            return False
        if outcome == "NOODLE":
            return value <= -4
        return value > 0 if outcome == "WIN" else value >= 3
    return True


def summarize(rows: list[Row], split: bool, auction: bool) -> Row:
    verified = [r for r in rows if r["primary_pct"] is not None]
    observations = [r["next_close_pct"] for r in verified if r["next_close_pct"] is not None]
    values = [r["primary_pct"] for r in verified]
    return {
        "total": len(rows), "verified": len(values),
        "win_rate": round(100 * safe_div(sum(v > 0 for v in values), len(values)), 1),
        "avg_close_pct": round(safe_div(sum(observations), len(observations)), 2),
        "avg_primary_pct": round(safe_div(sum(values), len(values)), 2),
        "noodles": sum(v <= -4 for v in values),
        "is_split_trail": split, "is_auction": auction,
    }
