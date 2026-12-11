"""Theme anomalies & 20x6 rotation matrix domain service."""

from __future__ import annotations

import json
from typing import Any

from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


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


def _resolve_latest_theme_trade_date(db: DuckDBClient) -> str:
    for tbl in ("sector_anomalies", "theme_rotation_daily", "theme_intraday_bars"):
        val = db.fetch_scalar(f"SELECT MAX(trade_date) FROM {tbl}")
        if val is not None and str(val).strip():
            return str(val).strip()[:10]
    return ""


def get_theme_anomalies_payload(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    kind: str = "ALL",
) -> dict[str, Any]:
    resolved_td = (trade_date or "").strip() or _resolve_latest_theme_trade_date(db)
    bar_rows = db.fetchall_dicts(
        """
        SELECT minute_label, theme_id, theme_name, gain_pct, net_inflow_yi
        FROM theme_intraday_bars
        WHERE trade_date = ?
        ORDER BY minute_label ASC
        """,
        [resolved_td],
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

    # Prefer real four-dimensional sector resonance pulses when `screener_daily_snapshot` has real data
    live_snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    real_pulses: list[dict[str, Any]] = []
    if live_snap_td:
        target_pulse_td = (trade_date or "").strip() or str(live_snap_td)[:10]
        try:
            concept_board = get_dual_engine_sector_board(db, level="CONCEPT", trade_date=target_pulse_td, limit=12)
            combined: list[dict[str, Any]] = list(concept_board.get("sector_pulses") or [])
            seen_ids = {str(p.get("event_id") or "") for p in combined}
            if str(concept_board.get("level") or "").upper() != "INDUSTRY":
                ind_board = get_dual_engine_sector_board(db, level="INDUSTRY", trade_date=target_pulse_td, limit=8)
                for p in (ind_board.get("sector_pulses") or [])[:4]:
                    eid = str(p.get("event_id") or "")
                    if eid and eid not in seen_ids:
                        combined.append(p)
                        seen_ids.add(eid)
            if combined:
                real_pulses = combined
                resolved_td = str(concept_board.get("trade_date") or target_pulse_td)
        except Exception:
            real_pulses = []

    if real_pulses:
        kpi_counts: dict[str, int] = {}
        for p in real_pulses:
            k = str(p.get("anomaly_kind") or "ROTATION")
            kpi_counts[k] = kpi_counts.get(k, 0) + 1
        ev_rows = real_pulses if kind == "ALL" else [p for p in real_pulses if p.get("anomaly_kind") == kind]
    else:
        if kind == "ALL":
            ev_rows = db.fetchall_dicts(
                """
                SELECT event_id, event_time, theme_id, sector_name, anomaly_kind,
                       sector_gain_pct, zt_count, igniter_symbol, headline, detail_note, source_url
                FROM sector_anomalies
                WHERE trade_date = ?
                ORDER BY event_time DESC, event_id DESC
                """,
                [resolved_td],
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
                [resolved_td, kind],
            )

        all_ev_counts = db.fetchall_dicts(
            """
            SELECT anomaly_kind, COUNT(*) AS cnt
            FROM sector_anomalies
            WHERE trade_date = ?
            GROUP BY anomaly_kind
            """,
            [resolved_td],
        )
        kpi_counts = {str(r["anomaly_kind"]): int(r["cnt"]) for r in all_ev_counts}

    anatomy_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi,
               zt_count, catalyst_note, igniters_json, assists_json, laggards_json,
               dip_linkage_rule, source_url
        FROM theme_rotation_daily
        WHERE trade_date = ?
        ORDER BY heat_score DESC, net_inflow_yi DESC
        """,
        [resolved_td],
    )
    themes_anatomy = [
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
        for r in anatomy_rows
    ]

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
                    "days": [
                        entry["cells"].get(
                            d,
                            {"trade_date": d, "mmdd": d[5:], "heat": 0, "gain_pct": 0.0, "net_inflow_yi": 0.0, "catalyst": ""},
                        )
                        for d in dates_ordered
                    ],
                }
            )
    for tid, entry in by_theme.items():
        if tid not in theme_order:
            rotation_20d.append(
                {
                    "theme_id": tid,
                    "theme_name": entry["theme_name"],
                    "days": [
                        entry["cells"].get(
                            d,
                            {"trade_date": d, "mmdd": d[5:], "heat": 0, "gain_pct": 0.0, "net_inflow_yi": 0.0, "catalyst": ""},
                        )
                        for d in dates_ordered
                    ],
                }
            )

    top_inflow = max(themes_anatomy, key=lambda x: x["net_inflow_yi"]) if themes_anatomy else None
    fallback_top_theme = str(real_pulses[0]["sector_name"]) if real_pulses else "市场轮动"
    return {
        "trade_date": resolved_td,
        "summary_kpis": {
            "ignite_count": kpi_counts.get("IGNITE", 0),
            "bleed_count": kpi_counts.get("BLEED", 0),
            "laggard_count": kpi_counts.get("LAGGARD", 0),
            "top_inflow_theme": top_inflow["theme_name"] if top_inflow else fallback_top_theme,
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
