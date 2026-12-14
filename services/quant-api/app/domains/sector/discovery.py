"""Read-only projections of one cross-sectional run, before board pagination."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

TRACKS = ("all", "short", "trend", "emerging", "confirmed", "rotation", "crowded")
HISTORY_FIELDS = ("trade_date", "lifecycle_stage", "rank_today", "red_ratio_pct", "resonance_score")
STAGE_TRACK = {"EMERGING": "emerging", "FERMENTING": "confirmed", "CROWDED": "crowded"}


def _tracks(row: dict[str, Any], samples: int) -> list[str]:
    result = []
    if row["zt_cnt"] > 0:
        result.append("short")
    # The resonance engine falls back to shorter periods during warm-up.
    # A 20-day relative return requires the base observation AND 20 sessions.
    if samples < 21:
        return result
    if row["rs_5d_pct"] > 0 and row["rs_20d_pct"] > 0 and row["above_ma20"]:
        result.append("trend")
    stage = row["lifecycle_stage"]
    if stage in STAGE_TRACK:
        result.append(STAGE_TRACK[stage])
    elif stage == "NEUTRAL" and row["rank_delta_3d"] > 0 and row["rs_1d_pct"] > 0:
        result.append("rotation")
    return result


def discover_sectors(
    ranked: list[dict[str, Any]],
    series: list[dict[str, Any]],
    *,
    track: str,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Preserve cross-sectional ranks. A single-sector recomputation cannot recover them."""
    by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for day in series:
        by_code[day["sector_code"]].append(day)
    counts = dict.fromkeys(TRACKS, 0)
    counts["all"] = len(ranked)
    rows = []
    for row in ranked:
        history = by_code[row["sector_code"]]
        tracks = row.get("tracks") if row.get("archived") else None
        if tracks is None:
            tracks = _tracks(row, row.get("consecutive_days", len(history)))
        for key in tracks:
            counts[key] += 1
        if track == "all" or track in tracks:
            rows.append((row, tracks, history))

    sectors = []
    for row, tracks, history in rows[offset : offset + limit]:
        # Show up to ten qualified observations. Never fill gaps with invented stages.
        stages = [{**{k: day[k] for k in HISTORY_FIELDS}, "phase": day.get("phase"), "archived": bool(day.get("archived"))}
                  for i, day in enumerate(history) if day.get("consecutive_days", i+1) >= 21][-10:]
        sectors.append({**row, "discovery_tracks": tracks, "history_count": row.get("consecutive_days", len(history)), "stage_history": stages})
    return {"discovery_counts": counts, "offset": offset, "has_more": offset + len(sectors) < len(rows), "sectors": sectors}
