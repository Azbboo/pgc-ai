"""Strategy arena, dual-track performance & historical outcome query service."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data
from app.domains.strategy.repository import (
    list_strategy_versions,
)
from app.domains.strategy.verification_service import _ensure_arena_ready
from app.engines.strategy_arena import (
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    derive_emotion_stage_from_pulse,
    evaluate_strategy_on_date,
    simulate_dual_track_metrics,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def get_strategy_arena_payload(
    db: DuckDBClient,
    strategy_id: str = "r08_weak_to_strong",
    trade_date: str | None = None,
    override_params: dict[str, Any] | None = None,
    *,
    refresh: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return today's 11-strategy selector metadata, live quadrant picks, emotion recommendation & quick stats."""
    bundle = _ensure_arena_ready(db)
    if strategy_id not in STRATEGY_BY_ID:
        strategy_id = "r08_weak_to_strong"

    eff_bundle, live_status, broken_alerts = overlay_live_intraday_data(
        bundle,
        settings=settings,
        force_refresh=refresh,
        target_trade_date=trade_date,
    )

    active_versions = {v["strategy_id"]: v for v in list_strategy_versions(db, status_filter="ACTIVE")}
    latest_td = (
        trade_date
        if (trade_date and trade_date in eff_bundle.date_to_idx)
        else (eff_bundle.dates[-1] if eff_bundle.dates else "")
    )
    d_idx = eff_bundle.date_to_idx.get(latest_td, 0) if latest_td else 0
    pulse = eff_bundle.pulse_by_date.get(latest_td) if latest_td else None
    prev_pulse = eff_bundle.pulse_by_date.get(eff_bundle.dates[d_idx - 1]) if (latest_td and d_idx > 0) else None
    stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)
    stage_label = EMOTION_LABEL_MAP.get(stage_key, "启动")
    pos_cap = EMOTION_CAP_MAP.get(stage_key, 50)

    # Build overview cards for all 6 strategies with stage suitability & quick metrics
    strategies_summary: list[dict[str, Any]] = []
    for spec in STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        ver = active_versions.get(sid)
        summary = (ver or {}).get("summary") or {}
        stage_mat = summary.get("stage_matrix") or []
        stage_row = next((s for s in stage_mat if s.get("stage_key") == stage_key), None)
        blocked = set(((ver or {}).get("params") or {}).get("blocked_stages") or [])

        if stage_key == "ebb" or stage_key in blocked:
            suitability = "建议空仓"
            suit_tone = "down"
        elif stage_row and stage_row.get("count", 0) >= 2:
            if stage_row["avg_close_pct"] >= 1.0 and stage_row["win_rate"] >= 52:
                suitability = "今日主推"
                suit_tone = "up"
            elif stage_row["noodle_rate"] >= 28 or stage_row["avg_close_pct"] <= -1.0:
                suitability = "慎出手"
                suit_tone = "down"
            else:
                suitability = "适度参与"
                suit_tone = "gold"
        elif stage_key in spec["best_stages"]:
            suitability = "今日主推"
            suit_tone = "up"
        else:
            suitability = "轻仓观察"
            suit_tone = "optic"

        strategies_summary.append(
            {
                "strategy_id": sid,
                "name": spec["name"],
                "short_name": spec["short_name"],
                "tagline": spec["tagline"],
                "version_id": (ver or {}).get("version_id", f"{sid}@v1.0"),
                "version_tag": (ver or {}).get("version_tag", "v1.0"),
                "suitability": suitability,
                "suit_tone": suit_tone,
                "win_rate": safe_float(summary.get("win_rate"), 0.0),
                "meat_rate": safe_float(summary.get("meat_rate"), 0.0),
                "avg_close_pct": safe_float(summary.get("avg_close_pct"), 0.0),
                "big_noodle_rate": safe_float(summary.get("big_noodle_rate"), 0.0),
                "portfolio_return_pct": safe_float(summary.get("portfolio_return_pct"), 0.0),
                "is_observation_demoted": bool(spec.get("is_observation_demoted", False)),
                "observation_warning": str(spec.get("observation_warning") or ""),
                "verified_picks": int(summary.get("verified_picks") or 0),
                "stage_win_rate": safe_float((stage_row or {}).get("win_rate"), safe_float(summary.get("win_rate"), 0.0)),
                "stage_avg_pct": safe_float((stage_row or {}).get("avg_close_pct"), safe_float(summary.get("avg_close_pct"), 0.0)),
            }
        )

    # Pick today's recommended top strategy (or cash-out advice in ebb/ice)
    ranked_for_today = sorted(
        strategies_summary,
        key=lambda x: (
            1 if x["suitability"] == "今日主推" else (0 if x["suitability"] == "适度参与" else -1),
            x["stage_avg_pct"],
            x["win_rate"],
        ),
        reverse=True,
    )
    if stage_key == "ebb":
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」防守期，建议总仓位 ≤ {pos_cap}%（空仓避险，防补跌吃面），仅做盘后复盘观察。"
    elif stage_key == "ice":
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」冰点区，建议总仓位 ≤ {pos_cap}%，优先留意「{ranked_for_today[0]['name']}」轻仓试错活口。"
    else:
        top_names = " / ".join(x["name"] for x in ranked_for_today[:2] if x["suitability"] != "建议空仓")
        today_banner = f"当前大盘处于「{stage_label}({temp}°)」周期，建议仓位上限 ≤ {pos_cap}%，今日优先聚焦：{top_names or ranked_for_today[0]['name']}。"

    # Evaluate selected strategy on latest_td (allowing optional interactive parameter tweaks)
    sel_ver = active_versions.get(strategy_id)
    eff_params = dict((sel_ver or {}).get("params") or STRATEGY_BY_ID[strategy_id]["default_params"])
    if override_params:
        eff_params.update({k: v for k, v in override_params.items() if v is not None})

    # If emotion stage is blocked or break tide triggers in live radar, still show penalized candidates with explicit warning
    scan_params = dict(eff_params)
    stage_blocked = stage_key in set(eff_params.get("blocked_stages") or [])
    scan_params["blocked_stages"] = []
    scan_params["max_market_break_rate"] = 100.0
    picks = evaluate_strategy_on_date(eff_bundle, strategy_id, scan_params, latest_td, limit=48) if latest_td else []

    pending_proposals = int(
        db.fetch_scalar("SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status = 'PROPOSED'") or 0
    )

    return {
        "trade_date": latest_td,
        "history_days": len(eff_bundle.dates),
        "total_scanned": len(eff_bundle.bars_by_date.get(latest_td, [])) if latest_td else 0,
        "emotion": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "temp": temp,
            "position_cap_pct": pos_cap,
            "today_banner": today_banner,
            "stage_blocked": stage_blocked,
        },
        "live_status": live_status,
        "broken_alerts": broken_alerts,
        "pending_proposals": pending_proposals,
        "selected_strategy": STRATEGY_BY_ID[strategy_id],
        "active_params": eff_params,
        "strategies": strategies_summary,
        "items": picks,
    }


def get_strategy_performance_payload(
    db: DuckDBClient,
    *,
    window_days: int = 45,
    strategy_id: str | None = None,
) -> dict[str, Any]:
    """Dual-track equity race (100万 disciplined portfolio vs unconstrained vs SH/CY) + 6x6 Emotion-Strategy heatmap."""
    bundle = _ensure_arena_ready(db)
    if not bundle.dates:
        return {"window_days": 0, "dates": [], "leaderboard": [], "equity_series": [], "heatmap": []}

    win_dates = bundle.dates[-min(len(bundle.dates), max(10, window_days)) :]
    min_td = win_dates[0]

    versions = [v for v in list_strategy_versions(db) if v["status"] in ("ACTIVE", "SHADOW")]
    leaderboard: list[dict[str, Any]] = []
    equity_series: list[dict[str, Any]] = []
    heatmap_rows: list[dict[str, Any]] = []
    benchmark_curve: list[dict[str, Any]] = []

    for v in versions:
        vid = v["version_id"]
        sid = v["strategy_id"]
        if strategy_id and sid != strategy_id and v["status"] != "ACTIVE":
            continue
        rows = db.fetchall_dicts(
            """
            SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.symbol, p.name, p.rank_idx,
                   p.score, p.grade, p.emotion_stage, p.emotion_temp, p.amount_yi, p.sector_zt_count,
                   o.next_open_pct, o.next_high_pct, o.next_close_pct,
                   o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct, o.is_big_noodle
            FROM strategy_daily_picks p
            LEFT JOIN strategy_pick_outcomes o
              ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
            WHERE p.version_id = ? AND p.trade_date >= ?
            ORDER BY p.trade_date ASC, p.rank_idx ASC
            """,
            [vid, min_td],
        )
        for r in rows:
            r["trade_date"] = str(r["trade_date"])[:10]

        metrics = simulate_dual_track_metrics(
            bundle,
            rows,
            max_daily_picks=int((v.get("params") or {}).get("max_daily_picks", 3)),
        )
        spec = STRATEGY_BY_ID.get(sid, {"name": v["strategy_name"], "short_name": v["strategy_name"]})
        is_shadow = v["status"] == "SHADOW"

        leaderboard.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "strategy_name": f"{spec['name']}（影子{v['version_tag']}）" if is_shadow else spec["name"],
                "short_name": f"{spec['short_name']}·影" if is_shadow else spec["short_name"],
                "version_tag": v["version_tag"],
                "status": v["status"],
                "verified_picks": metrics["verified_picks"],
                "win_rate": metrics["win_rate"],
                "meat_rate": metrics["meat_rate"],
                "avg_open_pct": metrics["avg_open_pct"],
                "avg_high_pct": metrics["avg_high_pct"],
                "avg_close_pct": metrics["avg_close_pct"],
                "avg_t3_pct": metrics["avg_t3_pct"],
                "avg_t5_pct": metrics["avg_t5_pct"],
                "profit_loss_ratio": metrics["profit_loss_ratio"],
                "big_noodle_rate": metrics["big_noodle_rate"],
                "portfolio_return_pct": metrics["portfolio_return_pct"],
                "portfolio_final_wan": metrics["portfolio_final_wan"],
                "portfolio_max_dd_pct": metrics["portfolio_max_dd_pct"],
                "unconstrained_return_pct": metrics["unconstrained_return_pct"],
                "saved_dd_pct": metrics["saved_dd_pct"],
            }
        )
        equity_series.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "label": f"{spec['short_name']}({v['version_tag']}{'·影' if is_shadow else ''})",
                "status": v["status"],
                "points": metrics["equity_curve"],
            }
        )
        if not is_shadow:
            heatmap_rows.append(
                {
                    "strategy_id": sid,
                    "strategy_name": spec["short_name"],
                    "version_tag": v["version_tag"],
                    "cells": metrics["stage_matrix"],
                }
            )
        if len(metrics["equity_curve"]) > len(benchmark_curve):
            benchmark_curve = metrics["equity_curve"]

    leaderboard.sort(key=lambda x: (0 if x["status"] == "ACTIVE" else 1, -x["portfolio_return_pct"], -x["avg_close_pct"]))

    return {
        "window_days": len(win_dates),
        "start_date": win_dates[0],
        "end_date": win_dates[-1],
        "emotion_stages": EMOTION_STAGES,
        "leaderboard": leaderboard,
        "equity_series": equity_series,
        "benchmark_curve": benchmark_curve,
        "heatmap": heatmap_rows,
    }


def get_strategy_history_payload(
    db: DuckDBClient,
    *,
    strategy_id: str | None = None,
    stage_key: str | None = None,
    outcome_filter: str = "ALL",
    days: int = 25,
    limit: int = 120,
) -> dict[str, Any]:
    """Return daily pick records joined with T+1 / T+3 / T+5 real outcomes."""
    bundle = _ensure_arena_ready(db)
    if not bundle.dates:
        return {"total": 0, "items": []}

    min_td = bundle.dates[-min(len(bundle.dates), max(5, days))]
    active_ids = [v["version_id"] for v in list_strategy_versions(db, status_filter="ACTIVE")]
    if not active_ids:
        return {"total": 0, "items": []}

    placeholders = ",".join(["?"] * len(active_ids))
    conds = [f"p.version_id IN ({placeholders})", "p.trade_date >= ?"]
    params: list[Any] = [*active_ids, min_td]

    if strategy_id and strategy_id != "ALL":
        conds.append("p.strategy_id = ?")
        params.append(strategy_id)
    if stage_key and stage_key != "ALL":
        conds.append("p.emotion_stage = ?")
        params.append(stage_key)
    if outcome_filter == "WIN":
        conds.append("o.next_close_pct > 0")
    elif outcome_filter == "BIG_MEAT":
        conds.append("o.next_close_pct >= 3.0")
    elif outcome_filter == "NOODLE":
        conds.append("(o.is_big_noodle = TRUE OR o.next_close_pct <= -4.0)")

    params.append(limit)
    rows = db.fetchall_dicts(
        f"""
        SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.version_id, p.strategy_id,
               p.symbol, p.name, p.industry, p.rank_idx, p.score, p.grade,
               p.entry_close, p.pct_chg, p.amount_yi, p.emotion_stage, p.emotion_temp,
               p.sector_zt_count, p.reason_brief,
               CAST(o.next_trade_date AS VARCHAR) AS next_trade_date,
               o.next_open_pct, o.next_high_pct, o.next_close_pct,
               o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
               o.is_big_noodle, COALESCE(o.outcome_status, 'PENDING') AS outcome_status
        FROM strategy_daily_picks p
        LEFT JOIN strategy_pick_outcomes o
          ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
        WHERE {' AND '.join(conds)}
        ORDER BY p.trade_date DESC, p.rank_idx ASC, p.score DESC
        LIMIT ?
        """,
        params,
    )

    items = []
    for r in rows:
        sid = str(r["strategy_id"])
        spec = STRATEGY_BY_ID.get(sid, {"short_name": sid})
        sk = str(r.get("emotion_stage") or "start")
        items.append(
            {
                "trade_date": str(r["trade_date"])[:10],
                "strategy_id": sid,
                "strategy_name": spec["short_name"],
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": str(r.get("industry") or "A股"),
                "rank_idx": int(r.get("rank_idx") or 1),
                "score": round(safe_float(r.get("score")), 1),
                "grade": str(r.get("grade") or "A"),
                "entry_close": round(safe_float(r.get("entry_close")), 2),
                "pct_chg": round(safe_float(r.get("pct_chg")), 2),
                "amount_yi": round(safe_float(r.get("amount_yi")), 2),
                "emotion_stage": sk,
                "emotion_label": EMOTION_LABEL_MAP.get(sk, "启动"),
                "emotion_temp": int(r.get("emotion_temp") or 55),
                "sector_zt_count": int(r.get("sector_zt_count") or 0),
                "reason_brief": str(r.get("reason_brief") or ""),
                "next_trade_date": str(r["next_trade_date"])[:10] if r.get("next_trade_date") else None,
                "next_open_pct": r.get("next_open_pct"),
                "next_high_pct": r.get("next_high_pct"),
                "next_close_pct": r.get("next_close_pct"),
                "t3_max_pct": r.get("t3_max_pct"),
                "t3_close_pct": r.get("t3_close_pct"),
                "t5_max_pct": r.get("t5_max_pct"),
                "t5_close_pct": r.get("t5_close_pct"),
                "is_big_noodle": bool(r.get("is_big_noodle")),
                "outcome_status": str(r.get("outcome_status") or "PENDING"),
            }
        )
    return {"total": len(items), "items": items}


