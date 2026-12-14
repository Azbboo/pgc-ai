"""Domain service for A-share 10-day anomaly safety space matrix & interactive simulation."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.domains.echelon.safety_inputs import load_inputs, pool_symbols, target_day
from app.domains.market import completed, sessions
from app.engines.anomaly_space_engine import SafetyMode, compute_safety_space
from app.engines.cn_schedule import simulation_dates
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

POOL_LABELS: dict[str, str] = {
    "all_danger": "全市场高危异动预警",
    "limit_10": "10%涨停池",
    "limit_20": "20%双创池",
    "limit_30": "30%北交所",
    "ladder_2plus": "连板高标池",
    "hot_10d": "近十日或三十日强势股",
    "watchlist": "我的自选/作战池",
}
URGENCY_RANK = {"CRITICAL_SEVERE": 0, "IMMINENT_3D": 1, "WATCH_CONTROL": 2, "SAFE": 3}


def _severe(row: dict[str, Any]) -> bool:
    return row["severe_triggers_on_limit_up"] or row["urgency_level"] == "CRITICAL_SEVERE"


def _near(row: dict[str, Any]) -> bool:
    return row["urgency_level"] != "SAFE" or row["risk_level"] in ("DANGER", "WATCH")


def _scenario_info(td: str) -> dict:
    expected = completed.expected(sessions.now_cn())
    return {
        "is_latest_close": bool(expected and td == str(expected)),
        "future_dates": simulation_dates(td) if td else [],
    }


def build_safety_space_matrix(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    pool: str = "all_danger",
    mode: SafetyMode = "EXACT",
    assumed_index_pct: float = 0.0,
    sort_by: str = "danger_first",
    filter_mode: str = "all",
    extra_symbols: str = "",
    limit: int = 30,
    user_id: str = "",
) -> dict[str, Any]:
    """Build full future-10-day safety space matrix payload."""
    clean_pool = pool if pool in POOL_LABELS else "all_danger"
    clean_mode: SafetyMode = "SIMPLE" if str(mode).upper() == "SIMPLE" else "EXACT"
    target_td = target_day(db, trade_date)
    requires_login = clean_pool == "watchlist" and (not user_id or user_id == "user-demo-trader")
    pool_syms = pool_symbols(db, target_td, clean_pool, user_id)
    pinned_list: list[str] = []
    if extra_symbols:
        for raw in extra_symbols.split(","):
            tok = raw.strip()
            if not tok:
                continue
            ns = normalize_symbol(tok)
            if len(ns) == 9 and ns[:6].isdigit() and ns == normalize_symbol(ns[:6]) and ns not in pinned_list:
                pinned_list.append(ns)
        pinned_list = pinned_list[:15]

    pinned_set = set(pinned_list)
    all_syms = list(dict.fromkeys([*pinned_list, *pool_syms]))
    if requires_login or not target_td:
        all_syms = []
    inputs, missing = load_inputs(db, all_syms, target_td, use_index=clean_mode == "EXACT")
    computed: list[dict[str, Any]] = []
    for sym, (bars, meta) in inputs.items():
        sim = compute_safety_space(
            symbol=sym,
            name=meta["name"],
            history_bars=bars,
            mode=clean_mode,
            assumed_index_pct=assumed_index_pct,
        )
        row = {
            **sim,
            **meta,
            "is_pinned": sym in pinned_set,
        }
        computed.append(row)

    # Filter while preserving explicitly pinned comparison stocks
    match = {
        "t1_limit_up": lambda r: r["t1_status"] == "LIMIT_UP",
        "severe_tomorrow": _severe,
        "ord_3d_imminent": lambda r: r["ord_triggers_on_limit_up"],
        "near_redline": _near,
    }.get(filter_mode)
    filtered = [r for r in computed if r["is_pinned"] or not match or match(r)]

    if sort_by == "t1_pct":
        filtered.sort(
            key=lambda r: (not r["is_pinned"], -r["t1_max_safe_pct"], -r["cum_10d_pct"], -r["boards"])
        )
    elif sort_by == "consec_limit":
        filtered.sort(
            key=lambda r: (not r["is_pinned"], -r["consec_safe_limit_days"], -r["cum_10d_pct"], -r["boards"])
        )
    elif sort_by == "boards":
        filtered.sort(
            key=lambda r: (
                not r["is_pinned"],
                -r["boards"],
                -r["cum_10d_pct"],
                -(r["pct_chg"] if r["pct_chg"] is not None else -100),
            )
        )
    elif sort_by == "danger_first":
        filtered.sort(
            key=lambda r: (
                not r["is_pinned"], URGENCY_RANK[r["urgency_level"]], r["effective_trigger_pct"],
                r["room_to_trigger_pct"], -r["dev_10d_pct"], -r["dev_2d_pct"], -r["boards"],
            )
        )
    else:
        filtered.sort(
            key=lambda r: (not r["is_pinned"], -r["cum_10d_pct"], -r["consec_safe_limit_days"], -r["boards"])
        )

    cap = max(5, min(65, int(limit or 30)))
    pinned_rows = [r for r in filtered if r["is_pinned"]]
    pool_rows = [r for r in filtered if not r["is_pinned"]][:cap]
    final_rows = [*pinned_rows, *pool_rows]

    t1_lu_cnt = sum(1 for r in final_rows if r["t1_status"] == "LIMIT_UP")
    near_cnt = sum(_near(r) for r in final_rows)
    avg_cum = round(sum(r["cum_10d_pct"] for r in final_rows) / len(final_rows), 2) if final_rows else None

    return {
        "trade_date": target_td,
        "pool": clean_pool,
        "pool_label": POOL_LABELS[clean_pool],
        "mode": clean_mode,
        "assumed_index_pct": round(safe_float(assumed_index_pct, 0.0), 2),
        "requires_login": requires_login,
        **_scenario_info(target_td),
        "missing": missing,
        "summary": {
            "total_count": len(final_rows),
            "t1_limit_up_count": t1_lu_cnt,
            "near_redline_count": near_cnt,
            "severe_tomorrow_count": sum(_severe(r) for r in final_rows),
            "ord_3d_imminent_count": sum(r["ord_triggers_on_limit_up"] for r in final_rows),
            "avg_cum_10d_pct": avg_cum,
        },
        "rows": final_rows,
    }


def compute_single_stock_safety(
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str | None = None,
    mode: SafetyMode = "EXACT",
    assumed_index_pct: float = 0.0,
    custom_overrides: dict[int, float] | None = None,
) -> dict[str, Any]:
    """Compute baseline + custom-override 10-day safety space simulation for a single stock."""
    sym = normalize_symbol(symbol)
    target_td = target_day(db, trade_date)
    clean_mode: SafetyMode = "SIMPLE" if str(mode).upper() == "SIMPLE" else "EXACT"
    inputs, missing = load_inputs(db, [sym], target_td, use_index=clean_mode == "EXACT")
    if sym not in inputs:
        reason = (
            "所选日期的参考指数待补，可改用纯涨幅推演"
            if missing["index"]
            else "需连续三十一个开市日的收盘价与昨收"
        )
        raise HTTPException(status_code=422, detail=reason)
    bars, meta = inputs[sym]
    baseline = compute_safety_space(
        symbol=sym,
        name=meta["name"],
        history_bars=bars,
        mode=clean_mode,
        assumed_index_pct=assumed_index_pct,
        custom_overrides=None,
    )
    if custom_overrides:
        simulated = compute_safety_space(
            symbol=sym,
            name=meta["name"],
            history_bars=bars,
            mode=clean_mode,
            assumed_index_pct=assumed_index_pct,
            custom_overrides=custom_overrides,
        )
    else:
        simulated = baseline

    return {
        "trade_date": target_td,
        "mode": clean_mode,
        "assumed_index_pct": round(safe_float(assumed_index_pct, 0.0), 2),
        "baseline_cum_10d_pct": baseline["cum_10d_pct"],
        "baseline_consec_limit_days": baseline["consec_safe_limit_days"],
        "delta_cum_10d_pct": round(simulated["cum_10d_pct"] - baseline["cum_10d_pct"], 2),
        "row": {**simulated, **meta, "is_pinned": False},
    }
