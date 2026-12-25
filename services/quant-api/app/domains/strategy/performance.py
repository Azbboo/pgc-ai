"""Strategy arena, dual-track performance & historical outcome query service."""

from __future__ import annotations

import json
from typing import Any

from app.domains.strategy.activation import at_close
from app.domains.strategy.bundle_loader import load_performance_bundle, load_recent_trade_dates
from app.domains.strategy.portfolio_read import portfolio_summary
from app.domains.strategy.repository import (
    list_strategy_versions,
)
from app.domains.strategy.settlement import matches, needs_execution, prepare_pick, summarize
from app.domains.strategy.verification_service import _ensure_arena_bootstrapped
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    STRATEGY_BY_ID,
    get_exit_profile,
    get_strategy_track,
    is_retired_strategy,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.benchmark import build_benchmark_curve
from app.infra.snapshot_cache import snapshot_cache
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _risk_bundle(db: DuckDBClient, dates: list[str], symbols: set[str]):
    """Warm up legacy picks without changing the requested signal or reporting window."""
    # A fixed number of market sessions can leave suspended stocks short of 14 ranges.
    prior = db.fetchall_tuples(
        """SELECT DISTINCT CAST(trade_date AS VARCHAR) FROM (
               SELECT trade_date FROM screener_daily_snapshot
               WHERE trade_date < ? AND upper(symbol) IN (SELECT unnest(?::VARCHAR[]))
                 AND high >= low AND low > 0 AND prev_close > 0 AND isfinite(high) AND isfinite(prev_close)
               QUALIFY row_number() OVER (PARTITION BY upper(symbol) ORDER BY trade_date DESC) <= 14
           ) ORDER BY 1""",
        [dates[0], sorted({s.upper() for s in symbols})],
    )
    return load_performance_bundle(db, dates=[d for d, in prior] + dates, symbols=symbols)


def get_strategy_performance_payload(
    db: DuckDBClient,
    *,
    window_days: int = 45,
    strategy_id: str | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Score active and shadow strategies using only outcomes observable through as_of."""
    versions = at_close(list_strategy_versions(db), as_of, db)
    signature = tuple(
        (v["strategy_id"], v["version_id"], v["status"], v["version_tag"], str(v.get("created_at")),
         json.dumps(v["params"], sort_keys=True),
         json.dumps(v.get("summary", {}).get("activation_windows"), sort_keys=True))
        for v in versions
    )
    # Rehydrate the many small points from an immutable representation instead
    # of walking the full equity graph in Python on every cache hit.
    encoded = snapshot_cache(
        db, "performance", (window_days, strategy_id, as_of, signature),
        lambda: json.dumps(_scorecard(db, versions, window_days, strategy_id, as_of), allow_nan=False),
        trade_date=as_of, swr=True,
    )
    return json.loads(encoded)


def _scorecard(
    db: DuckDBClient, versions: list[dict[str, Any]], window_days: int, strategy_id: str | None, as_of: str | None,
) -> dict[str, Any]:
    dates = load_recent_trade_dates(db, max_days=max(60, window_days), as_of=as_of)
    if not dates:
        return {
            "window_days": 0, "dates": [], "leaderboard": [], "equity_series": [], "heatmap": [],
            "benchmark_curve": [], "history_notice": "暂无历史行情与验真记录",
        }

    win_dates = dates[-min(len(dates), max(10, window_days)) :]
    min_td = win_dates[0]

    selected = [v for v in versions if not strategy_id or v["strategy_id"] == strategy_id or v["status"] == "ACTIVE"]
    by_version: dict[str, list[dict[str, Any]]] = {v["version_id"]: [] for v in selected}
    needed_symbols: set[str] = set()
    if selected:
        # All versions share one bounded ledger join, including the global portfolio.
        for row in db.fetchall_dicts(
            """
            SELECT p.version_id, CAST(p.trade_date AS VARCHAR) AS trade_date, p.symbol, p.name, p.industry, p.rank_idx,
                   p.score, p.grade, p.entry_close, p.emotion_stage, p.emotion_temp, p.amount_yi, p.sector_zt_count,
                   p.factors_json, CAST(o.next_trade_date AS VARCHAR) AS next_trade_date,
                   o.next_open_pct, o.next_high_pct, o.next_close_pct,
                   o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
                   o.t10_max_pct, o.t10_close_pct, o.t20_max_pct, o.t20_close_pct,
                   o.max_dd_20d_pct, o.split_trail_ret_pct, o.is_big_noodle, o.outcome_status
            FROM strategy_daily_picks p
            LEFT JOIN strategy_pick_outcomes o
              ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
              AND (o.outcome_status = 'UNBUYABLE' OR o.next_trade_date IS NULL OR o.next_trade_date <= ?)
            WHERE p.version_id IN (SELECT unnest(?::VARCHAR[])) AND p.trade_date BETWEEN ? AND ?
            ORDER BY p.trade_date ASC, p.rank_idx ASC
            """,
            [dates[-1], list(by_version), min_td, dates[-1]],
        ):
            by_version[row.pop("version_id")].append(row)
            if row["symbol"]:
                needed_symbols.add(row["symbol"].upper())
    eligible_versions = [(v, by_version[v["version_id"]]) for v in selected]

    if not any(rows for _, rows in eligible_versions):
        return {
            "window_days": len(win_dates), "start_date": win_dates[0], "end_date": win_dates[-1],
            "emotion_stages": EMOTION_STAGES, "leaderboard": [], "equity_series": [],
            "benchmark_curve": [], "heatmap": [], "history_notice": "所选时段暂无历史验真记录",
        }

    bundle = _risk_bundle(db, dates, needed_symbols)
    leaderboard: list[dict[str, Any]] = []
    equity_series: list[dict[str, Any]] = []
    heatmap_rows: list[dict[str, Any]] = []

    for v, rows in eligible_versions:
        vid = v["version_id"]
        sid = v["strategy_id"]
        for row in rows:
            prepare_pick(row, v, bundle if as_of or needs_execution(row) else None)
        metrics = simulate_dual_track_metrics(
            bundle,
            rows,
            max_daily_picks=int((v.get("params") or {}).get("max_daily_picks", 3)),
            strategy_id=sid, version_tag=version_exit(v),
        )
        spec = STRATEGY_BY_ID.get(sid, {"name": v["strategy_name"], "short_name": v["strategy_name"]})
        is_shadow = v["status"] == "SHADOW"

        leaderboard.append(
            {
                "version_id": vid,
                "strategy_id": sid,
                "strategy_track": get_strategy_track(sid),
                "eval_horizon": metrics.get("eval_horizon", "T1_T3"),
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
                "avg_t1_close_pct": metrics.get("avg_t1_close_pct", metrics["avg_close_pct"]),
                "avg_t0_o2c_pct": metrics.get("avg_t0_o2c_pct", 0.0),
                "is_auction_strategy": bool(metrics.get("is_auction_strategy", sid in AUCTION_STRATEGY_IDS)),
                "primary_metric_label": str(metrics.get("primary_metric_label") or "次日收盘均益"),
                "primary_win_label": str(metrics.get("primary_win_label") or "次日收盘胜率"),
                "avg_t3_pct": metrics["avg_t3_pct"],
                "avg_t5_pct": metrics["avg_t5_pct"],
                "avg_t10_pct": metrics.get("avg_t10_pct", 0.0),
                "avg_t20_pct": metrics.get("avg_t20_pct", 0.0),
                "avg_max_dd_20d_pct": metrics.get("avg_max_dd_20d_pct", 0.0),
                "sharpe_proxy": metrics.get("sharpe_proxy", 0.0),
                "profit_loss_ratio": metrics["profit_loss_ratio"],
                "big_noodle_rate": metrics["big_noodle_rate"],
                "portfolio_return_pct": metrics["portfolio_return_pct"],
                "exit_mode": metrics.get("exit_mode", "t1_close"),
                "exit_mode_label": metrics.get("exit_mode_label", "次日收盘兑现"),
                "avg_hold_days": metrics.get("avg_hold_days", 1.0),
                "tp1_hit_rate": metrics.get("tp1_hit_rate", 0.0),
                "escape_3d_rate": metrics.get("escape_3d_rate", metrics["meat_rate"]),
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
                    "exit_mode": metrics.get("exit_mode", "t1_close"),
                    "primary_metric_label": str(metrics.get("primary_metric_label") or "次日收盘均益"),
                    "cells": metrics["stage_matrix"],
                }
            )

    leaderboard.sort(key=lambda x: (0 if x["status"] == "ACTIVE" else 1, -x["portfolio_return_pct"], -x["avg_close_pct"]))

    return {
        "window_days": len(win_dates),
        "start_date": win_dates[0],
        "end_date": win_dates[-1],
        "emotion_stages": EMOTION_STAGES,
        "history_notice": "" if any(row["verified_picks"] for row in leaderboard) else "暂未取得验真结果",
        "leaderboard": leaderboard,
        "equity_series": equity_series,
        "benchmark_curve": build_benchmark_curve(bundle, equity_series),
        "heatmap": heatmap_rows,
        **portfolio_summary(db, bundle, win_dates, eligible_versions),
    }


def _official_release(version: dict[str, Any]) -> bool:
    """Monitoring windows on retired trials are not evidence of production activation."""
    status = version["status"]
    if status == "ACTIVE":
        return True
    if status not in ("ARCHIVED", "RETIRED"):
        return False
    summary = version.get("summary") or {}
    if summary.get("retired_from") == "SHADOW":
        return False
    if summary.get("retired_from") == "ACTIVE" or version.get("promoted_at"):
        return True
    # Legacy releases may lack promoted_at. Never infer activation from a trial's creation.
    tag = version["version_tag"].lower()
    trial = "@shadow-" in version["version_id"].lower() or tag.startswith("shadow") or tag.endswith("-影")
    return not trial and bool(summary.get("activation_windows") or (
        not version.get("parent_version_id") and not summary.get("retired_at")
    ))


def get_strategy_history_payload(
    db: DuckDBClient,
    *,
    strategy_id: str | None = None,
    stage_key: str | None = None,
    outcome_filter: str = "ALL",
    days: int = 25,
    limit: int = 120,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Return daily pick records joined with T+1 / T+3 / T+5 real outcomes."""
    dates = (load_recent_trade_dates(db, max_days=max(60, days), as_of=as_of) if as_of
             else _ensure_arena_bootstrapped(db, max_days=max(60, days)))
    if not dates:
        return {"total": 0, "items": [], "history_notice": "暂无历史验真记录"}

    min_td = dates[-min(len(dates), max(5, days))]
    history = list_strategy_versions(db)
    if not as_of and strategy_id and is_retired_strategy(strategy_id):
        # Explicit ledger access is read-only, including records across old releases.
        active = [v for v in history if v["strategy_id"] == strategy_id and _official_release(v)]
    else:
        active = [v for v in at_close(history, as_of, db) if v["status"] == "ACTIVE"]
    active_ids = [v["version_id"] for v in active]
    version_tag = next((version_exit(v) for v in active if v["strategy_id"] == strategy_id), None)
    if not active_ids:
        return {"total": 0, "items": [], "history_notice": "暂无历史验真记录"}

    placeholders = ",".join(["?"] * len(active_ids))
    conds = [f"p.version_id IN ({placeholders})", "p.trade_date BETWEEN ? AND ?"]
    params: list[Any] = [*active_ids, min_td, dates[-1]]

    if strategy_id and strategy_id != "ALL":
        conds.append("p.strategy_id = ?")
        params.append(strategy_id)
    if stage_key and stage_key != "ALL":
        conds.append("p.emotion_stage = ?")
        params.append(stage_key)
    where_sql = " AND ".join(conds)
    is_focused_split = bool(strategy_id and strategy_id != "ALL" and get_exit_profile(strategy_id, version_tag).mode == "split_trail")
    is_focused_auction = strategy_id in AUCTION_STRATEGY_IDS or any(
        v["strategy_id"] == strategy_id and (v.get("params") or {}).get("entry_mode") == "AUCTION_OPEN" for v in active
    )
    rows = db.fetchall_dicts(
        f"""
        SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.version_id, p.strategy_id,
               p.symbol, p.name, p.industry, p.rank_idx, p.score, p.grade,
               p.entry_close, p.pct_chg, p.amount_yi, p.emotion_stage, p.emotion_temp,
               p.sector_zt_count, p.factors_json, p.reason_brief,
               CAST(o.next_trade_date AS VARCHAR) AS next_trade_date,
               o.next_open_pct, o.next_high_pct, o.next_close_pct,
               o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
               o.t10_max_pct, o.t10_close_pct, o.t20_max_pct, o.t20_close_pct, o.max_dd_20d_pct,
               o.split_trail_ret_pct, o.exit_reason,
               o.is_big_noodle, COALESCE(o.outcome_status, 'PENDING') AS outcome_status
        FROM strategy_daily_picks p
        LEFT JOIN strategy_pick_outcomes o
          ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
        WHERE {where_sql}
        ORDER BY p.trade_date DESC, p.rank_idx ASC, p.score DESC
        """,
        params,
    )
    versions = {v["version_id"]: v for v in active}
    missing = {r["symbol"] for r in rows if as_of or needs_execution(r)}
    bundle = _risk_bundle(db, dates, missing) if missing else None
    for row in rows:
        prepare_pick(row, versions[row["version_id"]], bundle if as_of or needs_execution(row) else None)
    filtered = [r for r in rows if matches(r, outcome_filter)]
    summary = summarize(filtered, is_focused_split, is_focused_auction)
    items = []
    for r in filtered[:limit]:
        sid = str(r["strategy_id"])
        spec = STRATEGY_BY_ID.get(sid, {"short_name": sid})
        sk = str(r.get("emotion_stage") or "start")
        items.append(
            {
                "trade_date": str(r["trade_date"])[:10],
                "version_id": r["version_id"],
                "strategy_id": sid,
                "strategy_name": spec["short_name"],
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "industry": str(r.get("industry") or "A股"),
                "rank_idx": int(r.get("rank_idx") or 1),
                "score": round(safe_float(r.get("score")), 1),
                "grade": str(r.get("grade") or "A"),
                "entry_close": round(r["entry_close"], 4) if r.get("entry_close") else None,
                "entry_mode": r["entry_mode"],
                "is_auction": r["entry_mode"] == "AUCTION_OPEN",
                "t0_o2c_pct": r.get("t0_o2c_pct"),
                "exit_trade_date": r.get("exit_trade_date"),
                "primary_pct": r["primary_pct"],
                "t10_close_pct": r.get("t10_close_pct"), "t10_max_pct": r.get("t10_max_pct"),
                "t20_close_pct": r.get("t20_close_pct"), "t20_max_pct": r.get("t20_max_pct"),
                "max_dd_20d_pct": r.get("max_dd_20d_pct"),
                "pct_chg": round(safe_float(r.get("pct_chg")), 2),
                "amount_yi": round(safe_float(r.get("amount_yi")), 2),
                "emotion_stage": sk,
                "emotion_label": EMOTION_LABEL_MAP.get(sk, "启动"),
                "emotion_temp": int(r["emotion_temp"]) if r.get("emotion_temp") is not None else None,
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
                "split_trail_ret_pct": r.get("split_trail_ret_pct"),
                "exit_reason": str(r.get("exit_reason") or ""),
                "is_big_noodle": bool(r.get("is_big_noodle")),
                "outcome_status": str(r.get("outcome_status") or "PENDING"),
            }
        )
    return {
        "total": summary["total"], "summary": summary, "items": items,
        "history_notice": "" if summary["verified"] else "当前条件下暂无已验真记录",
    }


