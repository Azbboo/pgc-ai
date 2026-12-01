"""Seat 02 (题材) Sector Anomaly Radar, Intraday Seesaw & 20x6 Rotation Matrix routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_float

router = APIRouter(prefix="/themes", tags=["themes"])


def _safe_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


@router.get("/anomalies")
def get_theme_anomalies(
    trade_date: str = Query(..., description="ISO date YYYY-MM-DD"),
    kind: str = Query(default="ALL", pattern="^(ALL|IGNITE|BLEED|LAGGARD|ROTATION)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    # 1. Intraday 4-camp seesaw curves (09:25..15:00)
    bar_rows = db.fetchall_dicts(
        """
        SELECT minute_label, theme_id, theme_name, gain_pct, net_inflow_yi
        FROM theme_intraday_bars
        WHERE trade_date = ?
        ORDER BY minute_label ASC
        """,
        [trade_date],
    )
    if not bar_rows:
        latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_intraday_bars")
        if latest_td:
            bar_rows = db.fetchall_dicts(
                """
                SELECT minute_label, theme_id, theme_name, gain_pct, net_inflow_yi
                FROM theme_intraday_bars
                WHERE trade_date = ?
                ORDER BY minute_label ASC
                """,
                [str(latest_td)],
            )

    minutes: list[str] = []
    series_map: dict[str, dict[str, Any]] = {}
    for r in bar_rows:
        m = str(r["minute_label"])
        if m not in minutes:
            minutes.append(m)
        tid = str(r["theme_id"])
        if tid not in series_map:
            series_map[tid] = {"theme_id": tid, "theme_name": str(r["theme_name"]), "points": []}
        series_map[tid]["points"].append(round(safe_float(r["gain_pct"], 0.0), 2))

    # 2. Flash wire events
    if kind == "ALL":
        ev_rows = db.fetchall_dicts(
            """
            SELECT event_id, event_time, theme_id, sector_name, anomaly_kind,
                   sector_gain_pct, zt_count, igniter_symbol, headline, detail_note, source_url
            FROM sector_anomalies
            WHERE trade_date = ?
            ORDER BY event_time DESC, event_id DESC
            """,
            [trade_date],
        )
    else:
        ev_rows = db.fetchall_dicts(
            """
            SELECT event_id, event_time, theme_id, sector_name, anomaly_kind,
                   sector_gain_pct, zt_count, igniter_symbol, headline, detail_note, source_url
            FROM sector_anomalies
            WHERE trade_date = ? AND anomaly_kind = ?
            ORDER BY event_time DESC, event_id DESC
            """,
            [trade_date, kind],
        )

    # All events for summary KPI counters regardless of active filter
    all_ev_counts = db.fetchall_dicts(
        """
        SELECT anomaly_kind, COUNT(*) AS cnt
        FROM sector_anomalies
        WHERE trade_date = ?
        GROUP BY anomaly_kind
        """,
        [trade_date],
    )
    kpi_counts = {str(r["anomaly_kind"]): int(r["cnt"]) for r in all_ev_counts}

    # 3. Six themes anatomy at trade_date
    anatomy_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi,
               zt_count, catalyst_note, igniters_json, assists_json, laggards_json,
               dip_linkage_rule, source_url
        FROM theme_rotation_daily
        WHERE trade_date = ?
        ORDER BY heat_score DESC, net_inflow_yi DESC
        """,
        [trade_date],
    )
    themes_anatomy = []
    for r in anatomy_rows:
        themes_anatomy.append(
            {
                "theme_id": str(r["theme_id"]),
                "theme_name": str(r["theme_name"]),
                "heat_score": int(r["heat_score"]),
                "sector_gain_pct": round(safe_float(r["sector_gain_pct"], 0.0), 2),
                "net_inflow_yi": round(safe_float(r["net_inflow_yi"], 0.0), 1),
                "zt_count": str(r["zt_count"] or "0家涨停"),
                "catalyst_note": str(r["catalyst_note"] or ""),
                "igniters": _safe_json_list(r["igniters_json"]),
                "assists": _safe_json_list(r["assists_json"]),
                "laggards": _safe_json_list(r["laggards_json"]),
                "dip_linkage_rule": str(r["dip_linkage_rule"] or ""),
                "source_url": str(r["source_url"] or ""),
            }
        )

    # 4. 20 x 6 Rotation Heatmap Matrix
    rot_rows = db.fetchall_dicts(
        """
        SELECT trade_date, theme_id, theme_name, heat_score, sector_gain_pct,
               net_inflow_yi, catalyst_note
        FROM theme_rotation_daily
        ORDER BY trade_date ASC
        """
    )
    dates_ordered = sorted({str(r["trade_date"]) for r in rot_rows})[-20:]
    date_set = set(dates_ordered)
    by_theme: dict[str, dict[str, Any]] = {}
    for r in rot_rows:
        td = str(r["trade_date"])
        if td not in date_set:
            continue
        tid = str(r["theme_id"])
        if tid not in by_theme:
            by_theme[tid] = {"theme_id": tid, "theme_name": str(r["theme_name"]), "cells": {}}
        by_theme[tid]["cells"][td] = {
            "trade_date": td,
            "mmdd": td[5:],
            "heat": int(r["heat_score"]),
            "gain_pct": round(safe_float(r["sector_gain_pct"], 0.0), 2),
            "net_inflow_yi": round(safe_float(r["net_inflow_yi"], 0.0), 1),
            "catalyst": str(r["catalyst_note"] or ""),
        }

    theme_order = ["CHIP", "HUAWEI", "CPO", "ROBOT", "FINTECH", "META_EBB"]
    rotation_20d = []
    for tid in theme_order:
        if tid in by_theme:
            entry = by_theme[tid]
            rotation_20d.append(
                {
                    "theme_id": tid,
                    "theme_name": entry["theme_name"],
                    "days": [entry["cells"].get(d, {"trade_date": d, "mmdd": d[5:], "heat": 0, "gain_pct": 0.0, "net_inflow_yi": 0.0, "catalyst": ""}) for d in dates_ordered],
                }
            )
    for tid, entry in by_theme.items():
        if tid not in theme_order:
            rotation_20d.append(
                {
                    "theme_id": tid,
                    "theme_name": entry["theme_name"],
                    "days": [entry["cells"].get(d, {"trade_date": d, "mmdd": d[5:], "heat": 0, "gain_pct": 0.0, "net_inflow_yi": 0.0, "catalyst": ""}) for d in dates_ordered],
                }
            )

    top_inflow = max(themes_anatomy, key=lambda x: x["net_inflow_yi"]) if themes_anatomy else None
    return {
        "trade_date": trade_date,
        "summary_kpis": {
            "ignite_count": kpi_counts.get("IGNITE", 0),
            "bleed_count": kpi_counts.get("BLEED", 0),
            "laggard_count": kpi_counts.get("LAGGARD", 0),
            "top_inflow_theme": top_inflow["theme_name"] if top_inflow else "芯片半导体",
            "top_inflow_yi": top_inflow["net_inflow_yi"] if top_inflow else 0.0,
        },
        "intraday_series": {
            "minutes": minutes,
            "camps": list(series_map.values()),
        },
        "flash_events": ev_rows,
        "themes_anatomy": themes_anatomy,
        "rotation_dates": [{"iso": d, "mmdd": d[5:]} for d in dates_ordered],
        "rotation_20d": rotation_20d,
    }
