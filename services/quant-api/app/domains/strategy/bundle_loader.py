"""ADR-007 QFQ Price Scaling & Dual-Engine Wide-Table Bundle Loaders.

Keeps `domains/strategy/repository.py` cleanly modularized while loading:
  - Dynamic Forward-Adjusted (QFQ) scaling on `bars_by_sym` / `bars_by_date`
  - Unified KPL<->JX name-bridged theme flow & member mappings
  - Benchmark indices, sector ETF flows, per-stock capital flow & fundamental risk
"""

from __future__ import annotations

import json
import math
from typing import Any

from app.domains.sector.super_sectors import normalize_theme_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


def apply_dynamic_qfq_to_bars(
    bars_by_sym: dict[str, dict[str, dict[str, Any]]],
    dates: list[str],
) -> int:
    """Apply exact forward-adjusted (QFQ) scaling in-place across loaded symbol bars.

    Each bar keeps `raw_close` & `adj_factor`, while `open/high/low/close/prev_close`
    are scaled by `adj_t / adj_latest` so ex-dividend/split events never break MAs,
    pullback supports, or multi-day backtest returns.
    """
    adjusted_syms = 0
    for _sym, td_map in bars_by_sym.items():
        ordered_tds = [td for td in dates if td in td_map]
        if len(ordered_tds) < 2:
            continue
        factors: list[float] = []
        last_valid = 1.0
        for td in ordered_tds:
            f = safe_float(td_map[td].get("adj_factor"), 0.0)
            if f > 0.0 and math.isfinite(f):
                last_valid = f
            factors.append(last_valid)
        latest_f = factors[-1]
        if latest_f <= 0.0:
            continue
        if all(abs(f - latest_f) <= 1e-6 for f in factors):
            continue
        adjusted_syms += 1
        for td, f in zip(ordered_tds, factors, strict=False):
            ratio = safe_div(f, latest_f, 1.0)
            if ratio <= 0.0 or not math.isfinite(ratio):
                ratio = 1.0
            bar = td_map[td]
            bar["raw_close"] = safe_float(bar.get("raw_close"), safe_float(bar.get("close"), 0.0))
            if abs(ratio - 1.0) <= 1e-6:
                continue
            for col in ("open", "high", "low", "close", "prev_close"):
                v = safe_float(bar.get(col), 0.0)
                if v > 0.0:
                    bar[col] = round(v * ratio, 4)
    return adjusted_syms


def _safe_fetchall(db: DuckDBClient, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    try:
        return db.fetchall_dicts(sql, params)
    except Exception:
        return []


def load_adr007_bundle_extras(
    db: DuckDBClient,
    min_td: str,
    max_td: str,
) -> dict[str, Any]:
    """Load ADR-007 wide tables (benchmarks, ETF flow, capital flow, fundamental risk, unified sectors)."""
    benchmark_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               close, pct_chg, amount_yi, ma10, ma20, ma60
        FROM index_benchmark_daily
        WHERE trade_date >= ?
        """,
        [min_td],
    ):
        benchmark_by_date.setdefault(str(r["td"])[:10], {})[str(r["symbol"]).upper()] = r

    etf_flow_by_date: dict[str, list[dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(etf_symbol) AS etf_symbol,
               etf_name, super_sector_id, sub_sector_name,
               close, pct_chg, amount_yi, share_wan, share_chg_wan, est_net_inflow_yi
        FROM etf_daily_flow
        WHERE trade_date >= ?
        """,
        [min_td],
    ):
        etf_flow_by_date.setdefault(str(r["td"])[:10], []).append(r)

    capital_flow_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               main_net_yi, super_large_net_yi, large_net_yi, main_net_pct,
               northbound_hold_yi, northbound_net_yi, margin_balance_yi,
               margin_net_buy_yi, source_flags
        FROM stock_capital_flow_daily
        WHERE trade_date >= ?
        """,
        [min_td],
    ):
        capital_flow_by_date.setdefault(str(r["td"])[:10], {})[str(r["symbol"]).upper()] = r

    fundamental_risk_by_sym: dict[str, dict[str, Any]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT UPPER(symbol) AS symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
               forecast_type, forecast_profit_min_pct, forecast_profit_max_pct,
               CAST(next_disclosure_date AS VARCHAR) AS next_disclosure_date,
               holder_num, holder_num_chg_pct, is_st_official, is_suspended,
               major_risk_flag, risk_tags_json
        FROM (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY as_of_date DESC) AS rn
            FROM stock_fundamental_risk
            WHERE as_of_date <= ?
        ) t
        WHERE rn = 1
        """,
        [max_td],
    ):
        item = dict(r)
        try:
            tags = json.loads(str(item.get("risk_tags_json") or "[]"))
            item["risk_tags"] = tags if isinstance(tags, list) else []
        except Exception:
            item["risk_tags"] = []
        fundamental_risk_by_sym[str(r["symbol"]).upper()] = item

    sector_universe_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, level, sector_code, sector_name,
               parent_sector_id, member_count, adv_count, red_ratio_pct, avg_pct,
               median_pct, rs_1d_pct, rs_5d_pct, rs_20d_pct, amount_yi, vol_ratio_5d,
               mkt_amt_share_pct, mf_net_yi, mf_net_5d_yi, etf_net_5d_yi,
               zt_cnt, zt_sub_industries, catalyst_cnt_72h, close_idx,
               above_ma10, above_ma20, rank_today, rank_delta_3d,
               resonance_score, lifecycle_stage
        FROM sector_universe_daily
        WHERE trade_date >= ?
        """,
        [min_td],
    ):
        td = str(r["td"])[:10]
        bucket = sector_universe_by_date.setdefault(td, {})
        bucket[f"{r['level']}:{r['sector_code']}"] = r
        bucket.setdefault(str(r["sector_code"]), r)

    symbol_sectors_by_date: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, level, sector_code, sector_name,
               parent_sector_id, UPPER(symbol) AS symbol, source
        FROM sector_member_map
        WHERE trade_date >= ?
        """,
        [min_td],
    ):
        symbol_sectors_by_date.setdefault(str(r["td"])[:10], {}).setdefault(str(r["symbol"]).upper(), []).append(r)

    return {
        "benchmark_by_date": benchmark_by_date,
        "etf_flow_by_date": etf_flow_by_date,
        "capital_flow_by_date": capital_flow_by_date,
        "fundamental_risk_by_sym": fundamental_risk_by_sym,
        "sector_universe_by_date": sector_universe_by_date,
        "symbol_sectors_by_date": symbol_sectors_by_date,
    }


def index_theme_flow_with_name_aliases(
    tf_rows: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Index `theme_daily_flow` rows by both `theme_code` and `NAME:<normalized_name>` for KPL<->JX bridging."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for r in tf_rows:
        td = str(r["td"])[:10]
        bucket = out.setdefault(td, {})
        bucket[str(r["theme_code"])] = r
        nk = normalize_theme_key(str(r.get("theme_name") or ""))
        if nk:
            bucket.setdefault(f"NAME:{nk}", r)
    return out
