"""Separate fixed quote observations from the first executable sale, at the requested close."""
from typing import Any

from app.domains.strategy.outcome_store import visible_execution
from app.domains.strategy.repository import _parse_json
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    MarketHistoryBundle,
    compute_pick_outcome,
)
from app.engines.strategy_arena.exit_risk import risk_inputs
from app.engines.strategy_arena.outcomes import entry_day, execution_mode, is_big_loss
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

Row = dict[str, Any]
_HORIZONS = [f"t{n}_{kind}_pct" for n in (3, 5, 10, 20) for kind in ("close", "max")]
_NEXT = ["next_trade_date", "next_open_pct", "next_high_pct", "next_close_pct", "is_big_noodle"]


def needs_execution(row: Row) -> bool:
    if row.get("outcome_status") == "UNBUYABLE":
        return False
    factors = _parse_json(row.get("factors_json"), {})
    if not isinstance(factors, dict) or "exit_trade_date" not in factors:
        return True
    # An explicit null records a current, evaluated pending order. Respect its verification cutoff.
    return row.get("outcome_status") != "PENDING" and (
        row.get("split_trail_ret_pct") is None or not factors["exit_trade_date"]
    )


def prepare_pick(row: Row, version: Row, bundle: MarketHistoryBundle | None) -> None:
    """Refresh a dated query from truncated quotes. Never copy future execution metadata."""
    sid, sym = version["strategy_id"], row["symbol"]
    factors = _parse_json(row.get("factors_json"), {})
    if not isinstance(factors, dict):
        factors = {}
    mode = row.get("entry_mode") or factors.get("entry_mode") or (version.get("params") or {}).get("entry_mode") or (
        "AUCTION_OPEN" if sid in AUCTION_STRATEGY_IDS else "CLOSE"
    )
    mode = execution_mode(str(row["trade_date"])[:10], mode, factors)
    row["entry_mode"] = mode
    row["factors"] = risk_inputs(factors) | {
        k: factors[k] for k in ("risk_industry", "risk_themes", "tail_hard_block",
                                "insufficient_history", "published_through") if k in factors
    }
    if "insufficient_history" in factors:
        row["insufficient_history"] = factors["insufficient_history"]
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
        saved_status, saved_ret = row.get("outcome_status"), row.get("split_trail_ret_pct")
        saved_exit_day = str(factors.get("exit_trade_date") or row.get("exit_trade_date") or "")[:10]
        saved = {key: row.get(key) for key in (*_NEXT, "exit_reason", "holding_days")}
        saved.update(outcome_status=saved_status, split_trail_ret_pct=saved_ret, exit_trade_date=saved_exit_day)
        cutoff = bundle.dates[-1] if bundle.dates else ""
        buy = entry_day(bundle, day, mode)
        row.pop("_archived_settlement", None)
        row.update(dict.fromkeys([*_HORIZONS, "max_dd_20d_pct", "split_trail_ret_pct", "exit_trade_date",
                                  "exit_reason", "t0_o2c_pct"]))
        row["outcome_status"] = "PENDING"
        nxt = row["next_trade_date"]
        quotes = bundle.bars_by_sym.get(sym, {})
        # Only a legacy archive with no forward prices may supply a dated observation.
        archived = (
            not opening and not saved_exit_day and "exit_trade_date" not in factors and nxt and day < nxt <= cutoff
            and not any(d > day and safe_float(b.get("close")) > 0 for d, b in quotes.items())
        )
        # Hold only the archived observation for the historical performance series.
        # Without a sale, the ledger must never derive realized profit from a close.
        if saved_status == "UNBUYABLE" and buy and buy <= cutoff:
            row.update(dict.fromkeys(_NEXT))
            row["outcome_status"] = "UNBUYABLE"
        elif archived and row.get("next_close_pct") is not None:
            row["_archived_settlement"] = True
        else:
            row.update(dict.fromkeys(_NEXT))
            confirmed = saved_status == "COMPLETE" and saved_ret is not None and saved_exit_day > day
            if buy and buy in quotes and not (confirmed and buy >= saved_exit_day):
                out = compute_pick_outcome(
                    bundle, sym, day, 0, strategy_id=sid, entry_mode=mode, version_tag=version_exit(version),
                    factors=factors,
                )
                row.update(out)
                row["entry_close"] = out.get("canonical_entry_price")
                if not opening:
                    row["t0_o2c_pct"] = None
            elif mode == "NEXT_OPEN" and (not confirmed or saved_exit_day > cutoff):
                row["entry_close"] = None
            if confirmed:
                row.update(visible_execution(saved, row, cutoff, buy, factors))
    unresolved = row.get("outcome_status") in {"PENDING", "UNBUYABLE"}
    row["primary_pct"] = None if unresolved else row.get("split_trail_ret_pct")
    row["is_big_noodle"] = is_big_loss(row["primary_pct"])


def matches(row: Row, outcome: str) -> bool:
    value = row["primary_pct"]
    if outcome in ("WIN", "BIG_MEAT", "NOODLE"):
        if value is None:
            return False
        if outcome == "NOODLE":
            return is_big_loss(value)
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
        "noodles": sum(is_big_loss(v) for v in values),
        "is_split_trail": split, "is_auction": auction,
    }
