"""Start a new observation without reusing a former position's defense or clock."""

import json
from datetime import datetime
from typing import Any

from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.engines.v3_buy_lifecycle import compute_v3_defense_levels
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def restart(db: DuckDBClient, owner: str, row: Row, summary: Row, mode: str, now: datetime) -> None:
    for key in ("v3_gate", "v3_action_hint", "tp1_hit", "hard_stop_price", "held_peak", "peak_day"):
        summary.pop(key, None)
    summary["watch_started_on"] = sessions.now_cn().date().isoformat()
    price = observed(summary.get("price"), positive=True)
    low = observed(row.get("strike_low"), positive=True)
    first = defense = 0.0
    if price and low and row.get("ai_grade") != "PENDING":
        levels = compute_v3_defense_levels(
            entry_price=price,
            struct_low=low,
            entry_mode=mode,
            ma5=summary.get("ma5"),
            ma10=summary.get("ma10"),
        )
        first, defense = levels["tp1_price"], levels["trailing_stop"]
        summary["hard_stop_price"] = levels["hard_stop_price"]
        summary["v3_action_hint"] = levels["defense_note"]
    # Legacy entries overwrote the original stop on confirmation. A reset must
    # not expose that old holding value in any fallback.
    original = observed(row.get("stop_price"), positive=True) or 0.0
    if row.get("entry_price") and (original == row.get("trailing_stop") or not defense):
        original = defense
    db.execute(
        """UPDATE user_battle_plan_meta SET plan_status='WATCH',updated_at=?
           WHERE user_id=? AND UPPER(symbol)=?""",
        [now, owner, row["symbol"].upper()],
    )
    db.execute(
        """UPDATE user_research_pool
           SET lifecycle_stage='WATCHING',entry_price=NULL,entry_date=NULL,
           watch_days=0,exit_reason='',stage_updated_at=?,stop_price=?,tp1_price=?,
           trailing_stop=?,ai_summary_json=?
           WHERE pool_id=? AND user_id=?""",
        [now, original, first, defense, json.dumps(summary, ensure_ascii=False), row["pool_id"], owner],
    )


def planned_allocation(row: Row, summary: Row, default: int | None = None) -> int | float | None:
    """An explicit allocation, including zero, supersedes a legacy slot fraction."""
    if row.get("planned_pct") is not None:
        return int(row["planned_pct"])
    inherited = summary.get("desk_planned_pct")
    if isinstance(inherited, (int, float)) and observed(inherited) is not None:
        return inherited
    return default


def retain_context(summary: Row, existing: Row | None, stage: str) -> None:
    if not existing:
        return
    raw = existing.get("ai_summary_json")
    saved = json.loads(raw) if isinstance(raw, str) else (raw or {})
    fields = (
        ("watch_started_on",)
        if stage != "HOLDING"
        else (
            "watch_started_on",
            "held_peak",
            "peak_day",
            "tp1_hit",
        )
    )
    for key in (*fields, "selection", "desk_note", "desk_sources", "desk_planned_pct", "desk_last_decision"):
        if key in saved:
            summary[key] = saved[key]
