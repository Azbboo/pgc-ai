"""Same-session observations for the review, market pulse and strategy filters."""

from __future__ import annotations

from typing import Any

from app.domains.market.emotion_cycle import EMOTION_LABEL_MAP
from app.domains.market.pulse_fields import local_pulses, observed
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def count(raw: object) -> int | None:
    n = observed(raw)
    return int(n) if n is not None and n >= 0 and n.is_integer() else None


def percent(num: float | None, den: float | None) -> float | None:
    if num is None or not den or den < 0:
        return None
    return round(num / den * 100, 1)


def rate(raw: object) -> float | None:
    number = observed(raw)
    return round(number, 1) if number is not None and 0 <= number <= 100 else None


def published(row: Row) -> tuple[str, int] | None:
    key = str(row.get("emotion_stage") or "")
    score = count(row.get("emotion_score"))
    if key not in EMOTION_LABEL_MAP or score is None or score > 100:
        return None
    # Older files defaulted to an unobserved 50 / ferment. A bare default
    # from a partially inserted row must never open the short-term gate.
    if key == "ferment" and score == 50 and not row.get("stage_label"):
        return None
    if row.get("source_mode") not in {"emoindic_daily", "snapshot_st_filtered"}:
        return None
    return key, score


def wide_rows(db: DuckDBClient, target: str, size: int) -> dict[str, Row]:
    rows = db.fetchall_dicts(
        "SELECT * FROM market_emotion_daily WHERE trade_date<=? ORDER BY trade_date DESC LIMIT ?",
        [target, size],
    )
    return {str(row["trade_date"]): row for row in rows}


def local_days(db: DuckDBClient, target: str, size: int = 16) -> list[Row]:
    records = wide_rows(db, target, size)
    pulses = {p["iso"]: p for p in local_pulses(db, size, until=target)}
    rows = db.fetchall_dicts(
        """
        WITH dates AS (
          SELECT trade_date FROM (
            SELECT trade_date FROM market_emotion_daily WHERE trade_date <= ?
            UNION SELECT trade_date FROM market_pulse_daily WHERE trade_date <= ?
            UNION SELECT trade_date FROM screener_daily_snapshot WHERE trade_date <= ?
            UNION SELECT trade_date FROM limit_pool_history WHERE trade_date <= ?
          ) ORDER BY trade_date DESC LIMIT ?
        ), breadth AS (
          SELECT trade_date, COUNT(*) FILTER (WHERE pct_chg>0) AS up_count,
                 COUNT(*) FILTER (WHERE pct_chg<0) AS down_count,
                 COUNT(*) FILTER (WHERE pct_chg=0) AS flat_count,
                 COUNT(*) FILTER (WHERE high >= 1.05 * prev_close AND close <= 0.94 * high
                                        AND amount_yi >= 1.5) AS big_noodle_count
          FROM screener_daily_snapshot JOIN dates USING (trade_date)
          WHERE upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                AND prev_close > 0 AND close > 0 AND isfinite(pct_chg)
          GROUP BY trade_date
        ), pools AS (
          SELECT trade_date, COUNT(*) FILTER (WHERE limit_type='u' AND is_break) AS broken,
                 COUNT(*) FILTER (WHERE limit_type='u' AND NOT is_break) AS sealed,
                 COUNT(*) FILTER (WHERE limit_type='d') AS fallen,
                 MAX(limit_times) FILTER (WHERE limit_type='u' AND NOT is_break) AS sealed_height
          FROM limit_pool_history JOIN dates USING (trade_date)
          WHERE upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%' GROUP BY trade_date
        )
        SELECT dates.trade_date, breadth.* EXCLUDE(trade_date), pools.* EXCLUDE(trade_date)
        FROM dates LEFT JOIN breadth USING (trade_date) LEFT JOIN pools USING (trade_date)
        ORDER BY dates.trade_date
        """, [target] * 4 + [size],
    )
    result: list[Row] = []
    for row in rows:
        iso = str(row["trade_date"])
        p = pulses.get(iso, {})
        zt, dt = count(p.get("zt")), count(p.get("dt"))
        seal = rate(p.get("seal"))
        # A legacy pool may contain only closes. The absence of any open boards
        # there does not establish a 0% break rate or zero failed limits.
        checked = p.get("checked") is True
        brk = row["broken"] or None
        broken_rate = None
        if seal is not None and (checked or 0 < seal < 100):
            broken_rate = round(100 - seal, 1)
            if seal == 100 and not brk and zt:
                brk = 0
        elif brk and row["sealed"] == zt:
            broken_rate = percent(brk, brk + zt)
        archived = records.get(iso, {})
        cycle = published(archived)
        # Some historical exports carry the literal, dated stage and score only.
        # Never infer it from generic regime text or from a masked value.
        raw_key = next((k for k, v in EMOTION_LABEL_MAP.items() if p.get("regime") == v), None)
        score = count(p.get("temp"))
        if not cycle and raw_key and score is not None and score <= 100 and zt is not None and dt is not None:
            cycle = (raw_key, score)
        # Wide fields are trustworthy only with explicit provenance. The legacy
        # schema populated unknown numeric columns with zero and MA flags with true.
        # The hydrator writes a checked mask even when only some columns exist.
        # A generic label on its own cannot prove that numeric defaults are real.
        trusted = (bool(published(archived) and archived.get("stage_label")) or checked
                   and archived.get("stage_label") == "待补齐") and archived.get("source_mode") in (
            "emoindic_daily", "snapshot_st_filtered",
        )
        info = archived if trusted else {}
        up, down = count(info.get("up_cnt")), count(info.get("down_cnt"))
        breadth = up is not None and down is not None and up + down > 0
        if not breadth:
            up, down = row["up_count"], row["down_count"]
        zt = count(observed(info.get("zt_cnt"), zt))
        dt = count(observed(info.get("dt_cnt"), dt))
        broken_rate = rate(observed(info.get("break_rate"), broken_rate))
        brk = count(observed(info.get("broken_cnt"), brk))
        turnover = observed(info.get("market_amount_yi"), p.get("amtYi"), positive=True)
        height = count(observed(info.get("max_board"), p.get("ceil")))
        if (row["sealed_height"] or 0) > (height or 0):
            height = row["sealed_height"]
        prev = result[-1]["turnover_yi"] if result else None
        result.append({
            "iso": iso,
            # Keep pool-only evidence separate from the inputs to historical strategy gates.
            "_verified": trusted or row["sealed"] is not None,
            "_pool_zt": row["sealed"], "_pool_dt": row["fallen"],
            "up_count": up, "down_count": down,
            "flat_count": row["flat_count"] if (up, down) == (row["up_count"], row["down_count"]) else None,
            "big_noodle_count": count(observed(info.get("deep_retrace_cnt"), row["big_noodle_count"])),
            "market_breadth": breadth and info.get("source_mode") == "emoindic_daily",
            "published": cycle, "indices": {k: info.get(k) for k in (
                "sh_above_ma10", "sh_above_ma20", "cy_above_ma10", "cy_above_ma20",
            )},
            "sh_pct": p.get("shPct"), "cy_pct": p.get("cyPct"),
            "index_regime": archived.get("index_regime") if cycle or trusted else None,
            "source_mode": (archived.get("source_mode") or "market_pulse_daily") if cycle else "snapshot_st_filtered",
            "zt_count": zt, "dt_count": dt, "break_count": brk, "break_rate_pct": broken_rate,
            "turnover_yi": turnover, "turnover_diff_yi": round(turnover - prev, 1) if turnover and prev else None,
            "max_board": height,
            "l2_up_rate": rate(observed(info.get("promotion_rate"), p.get("promRate") if checked else None)),
            "l1_to_2_rate": None,
            "one_word_count": None, "one_word_yi": None, "main_net_yi": None,
        })
    return result
