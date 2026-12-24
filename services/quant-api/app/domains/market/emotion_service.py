"""Resolve exactly one dated short-term cycle. Never substitute a prior session."""

from __future__ import annotations

from typing import Any

from app.domains.market import sessions
from app.domains.market.emotion_cycle import reading
from app.domains.market.emotion_observations import local_days
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _snapshot(day: Row, previous: Row) -> Row:
    temp, key, label, _, change = reading(day, previous)
    rate = day["break_rate_pct"]
    return {
        "trade_date": day["iso"],
        "zt_cnt": day["zt_count"], "dt_cnt": day["dt_count"], "broken_cnt": day["break_count"],
        "up_cnt": day["up_count"], "down_cnt": day["down_count"],
        "seal_rate": round(100 - rate, 1) if rate is not None else None,
        "break_rate": rate, "promotion_rate": day["l2_up_rate"],
        "max_board": day["max_board"], "deep_retrace_cnt": day["big_noodle_count"],
        "market_amount_yi": day["turnover_yi"],
        "emotion_score": temp, "emotion_stage": key, "stage_label": label,
        "inflection_tag": change, "published": bool(day.get("published")),
        "index_regime": day["index_regime"] or "UNKNOWN",
        **day["indices"], "sh_pct": day["sh_pct"], "cy_pct": day["cy_pct"],
        "source_mode": day["source_mode"] if temp is not None else "unavailable",
    }


def get_rolling_market_emotion(
    db: DuckDBClient, *, days: int = 20, until: str | None = None,
) -> dict[str, Row]:
    """Read the preceding session too, so the visible window never changes day one's trend."""
    size = max(1, int(days))
    end = until[:10] if until else sessions.closed_through(sessions.now_cn()).isoformat()
    result: dict[str, Row] = {}
    previous: Row = {}
    for day in local_days(db, end, size + 1):
        row = _snapshot(day, previous)
        result[day["iso"]] = row
        previous = {"temp": row["emotion_score"], "zt_count": row["zt_cnt"], "dt_count": row["dt_cnt"]}
    if len(result) > size:
        del result[next(iter(result))]
    return result


def get_latest_market_emotion(db: DuckDBClient, trade_date: str | None = None) -> Row:
    records = get_rolling_market_emotion(db, days=1, until=trade_date)
    iso = trade_date[:10] if trade_date else next(iter(records), "")
    if iso in records:
        return records[iso]
    return {
        "trade_date": iso, "source_mode": "unavailable", "published": False,
        "emotion_stage": "unknown", "stage_label": "待补", "emotion_score": None,
        "index_regime": "UNKNOWN", "inflection_tag": "当日暂无收盘记录",
    }


def attach_cycle(pulse: Row, record: Row | None) -> Row:
    """Merge a market-wide reading without altering the observations stored in an old file."""
    if not record or record.get("emotion_score") is None:
        return pulse
    return {
        **pulse, "temp": record["emotion_score"], "regime": record["stage_label"],
        "zt": record["zt_cnt"], "dt": record["dt_cnt"], "ceil": record["max_board"],
        "seal": record["seal_rate"], "promRate": record["promotion_rate"],
        "amtYi": record["market_amount_yi"],
    }


def strategy_inputs(db: DuckDBClient, dates: list[str]) -> tuple[dict[str, Row], dict[str, Row]]:
    """The same date drives the scanner and both full and symbol-only backtests."""
    from datetime import date

    from app.domains.market.pulse_fields import PULSE_KEYS, local_pulses

    if not dates:
        return {}, {}
    first, last = min(dates), max(dates)
    size = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
    cycles = get_rolling_market_emotion(db, days=size, until=last)
    by_date = {r["iso"]: r for r in local_pulses(db, size, until=last)}
    pulses: dict[str, Row] = {}
    emotions: dict[str, Row] = {}
    for day in dates:
        record = cycles.get(day)
        if not record:
            continue
        row = attach_cycle(by_date.get(day, {}), record)
        emotions[day] = {**record, "td": day}
        pulses[day] = {
            "td": day, **{col: row.get(key) for key, col in PULSE_KEYS.items()},
            "emotion_stage": record["emotion_stage"], "sentiment_temp": record["emotion_score"],
            "regime_label": record["stage_label"], "seal_rate": record["seal_rate"],
            "promotion_rate": record["promotion_rate"],
        }
    return pulses, emotions


def get_market_regime(db: DuckDBClient, day: str, *, phase: str = "close") -> Row | None:
    from app.domains.market.regime_router import regime_series
    from app.engines.strategy_arena.models import STRATEGY_BY_ID
    from app.engines.strategy_arena.scoring import risk_track
    from app.infra.snapshot_cache import snapshot_cache

    if not day:
        return None
    cutoff = day
    if phase != "close":
        previous = db.fetch_scalar("SELECT max(trade_date) FROM screener_daily_snapshot WHERE trade_date < ?", [day])
        if not previous:
            return None
        cutoff = str(previous)[:10]
    return snapshot_cache(
        db, "market_regime", (day, phase, cutoff),
        lambda: {**regime_series(db, [cutoff])[cutoff], "strategy_tracks": {s: risk_track(s) for s in STRATEGY_BY_ID}},
        trade_date=cutoff,
    )
