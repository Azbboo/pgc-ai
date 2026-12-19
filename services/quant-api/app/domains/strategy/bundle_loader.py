"""ADR-007 QFQ Price Scaling & Dual-Engine Wide-Table Bundle Loaders.

Keeps `domains/strategy/repository.py` cleanly modularized while loading:
  - Dynamic Forward-Adjusted (QFQ) scaling on `bars_by_sym` / `bars_by_date`
  - Unified KPL<->JX name-bridged theme flow & member mappings
  - Benchmark indices, sector ETF flows, per-stock capital flow & fundamental risk
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from app.domains.market.emotion_service import strategy_inputs
from app.domains.market.industry_history import revisions
from app.domains.market.sessions import session_day
from app.domains.sector.super_sectors import normalize_theme_key
from app.engines.strategy_arena import MarketHistoryBundle
from app.engines.strategy_arena.as_of import Revisions
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _derive_step_split_ratio(
    prev_bar: dict[str, Any],
    cur_bar: dict[str, Any],
) -> float:
    """Compute exact single-step split/ex-dividend multiplier mapping `prev_bar` onto `cur_bar`'s scale.

    Uses exchange-published `cur_bar.prev_close / prev_bar.raw_close` first (which is immune to
    missing `stock_adj_factors`, default `1.0` placeholders, and BSE `920xxx` adj_factor cliffs).
    Falls back to `adj_factor` ratio only when `prev_close` is unavailable AND `adj_factor` is
    present on both bars and cross-checks cleanly against `cur_bar.pct_chg`.
    """
    prev_c = safe_float(prev_bar.get("raw_close"), safe_float(prev_bar.get("close"), 0.0))
    cur_c = safe_float(cur_bar.get("raw_close"), safe_float(cur_bar.get("close"), 0.0))
    cur_pc = safe_float(cur_bar.get("raw_prev_close"), safe_float(cur_bar.get("prev_close"), 0.0))
    cur_pct = safe_float(cur_bar.get("pct_chg"), 0.0)

    if prev_c > 0.0 and cur_pc > 0.0:
        ratio = cur_pc / prev_c
        if 0.05 <= ratio <= 5.0 and math.isfinite(ratio):
            # Cross-verify `cur_pc` is genuinely today's ex-rights reference price via `pct_chg`
            if cur_c > 0.0 and cur_pct != 0.0:
                implied_pct = ((cur_c - cur_pc) / cur_pc) * 100.0
                if abs(implied_pct - cur_pct) <= 2.5:
                    return 1.0 if abs(ratio - 1.0) <= 1e-4 else ratio
            elif abs(ratio - 1.0) <= 0.65:
                return 1.0 if abs(ratio - 1.0) <= 1e-4 else ratio

    # Fallback: use explicit `stock_adj_factors` only if both days have non-missing positive factors
    # and the resulting return matches `cur_bar.pct_chg` (rejects BSE 920xxx cliff resets).
    f_prev = safe_float(prev_bar.get("adj_factor"), 0.0)
    f_cur = safe_float(cur_bar.get("adj_factor"), 0.0)
    if f_prev > 0.0 and f_cur > 0.0 and prev_c > 0.0 and cur_c > 0.0:
        ratio = f_prev / f_cur
        if 0.05 <= ratio <= 5.0 and math.isfinite(ratio) and abs(ratio - 1.0) > 1e-4:
            implied_pct = ((cur_c - prev_c * ratio) / (prev_c * ratio)) * 100.0
            if abs(implied_pct - cur_pct) <= 2.5:
                return ratio

    return 1.0


def apply_dynamic_qfq_to_bars(
    bars_by_sym: dict[str, dict[str, dict[str, Any]]],
    dates: list[str],
) -> int:
    """Apply exact, cliff-proof forward-adjusted (QFQ) scaling in-place across loaded symbol bars.

    Chains exchange `prev_close_t / raw_close_{t-1}` backward from the latest bar so every bar
    shares the exact scale of the latest trading date while preserving `raw_close` and `qfq_ratio`.
    Immune to partial `stock_adj_factors` windows, SQL `1.0` defaults, and `920xxx` factor resets.
    """
    adjusted_syms = 0
    for _sym, td_map in bars_by_sym.items():
        ordered_tds = [td for td in dates if td in td_map]
        if not ordered_tds:
            continue

        for td in ordered_tds:
            bar = td_map[td]
            bar["raw_open"] = safe_float(bar.get("raw_open"), safe_float(bar.get("open"), 0.0))
            bar["raw_high"] = safe_float(bar.get("raw_high"), safe_float(bar.get("high"), 0.0))
            bar["raw_low"] = safe_float(bar.get("raw_low"), safe_float(bar.get("low"), 0.0))
            bar["raw_close"] = safe_float(bar.get("raw_close"), safe_float(bar.get("close"), 0.0))
            bar["raw_prev_close"] = safe_float(bar.get("raw_prev_close"), safe_float(bar.get("prev_close"), 0.0))
            bar["qfq_ratio"] = 1.0

        if len(ordered_tds) < 2:
            continue

        n = len(ordered_tds)
        qfq_mults = [1.0] * n
        for i in range(n - 2, -1, -1):
            step_r = _derive_step_split_ratio(td_map[ordered_tds[i]], td_map[ordered_tds[i + 1]])
            m = qfq_mults[i + 1] * step_r
            if not math.isfinite(m) or m <= 0.0:
                m = qfq_mults[i + 1]
            qfq_mults[i] = m

        if all(abs(m - 1.0) <= 1e-6 for m in qfq_mults):
            continue

        adjusted_syms += 1
        for td, ratio in zip(ordered_tds, qfq_mults, strict=False):
            bar = td_map[td]
            bar["qfq_ratio"] = round(ratio, 8)
            if abs(ratio - 1.0) <= 1e-6:
                continue
            for col, raw_col in (
                ("open", "raw_open"),
                ("high", "raw_high"),
                ("low", "raw_low"),
                ("close", "raw_close"),
                ("prev_close", "raw_prev_close"),
            ):
                v = safe_float(bar.get(raw_col), 0.0)
                if v > 0.0:
                    bar[col] = round(v * ratio, 4)
    return adjusted_syms


def _safe_fetchall(db: DuckDBClient, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    try:
        return db.fetchall_dicts(sql, params)
    except Exception:
        return []


def _safe_fetchall_tuples(db: DuckDBClient, sql: str, params: list[Any]) -> list[tuple[Any, ...]]:
    try:
        return db.fetchall_tuples(sql, params)
    except Exception:
        return []


def load_recent_trade_dates(db: DuckDBClient, max_days: int = 60, *, as_of: str | None = None) -> list[str]:
    """Return up to `max_days` sorted recent trade dates from DuckDB without loading wide-table rows."""
    if max_days <= 0:
        return []
    cutoff = as_of or "9999-12-31"
    rows = db.fetchall_tuples(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [cutoff, max_days],
    )
    snapshot_dates = {str(r[0])[:10] for r in rows if r and r[0]}

    rows = _safe_fetchall_tuples(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td FROM strategy_daily_picks WHERE trade_date <= ?
        UNION
        SELECT CAST(next_trade_date AS VARCHAR) AS td FROM strategy_pick_outcomes
        WHERE trade_date <= ? AND next_trade_date IS NOT NULL AND next_trade_date <= ?
        ORDER BY td DESC LIMIT ?
        """,
        [cutoff, cutoff, cutoff, max_days],
    )
    ledger_dates = {str(r[0])[:10] for r in rows if r and r[0]}
    all_dates = snapshot_dates | ledger_dates
    # Only reconstruct gaps when snapshots miss an observable entry or settlement.
    if len(all_dates) > 1 and (not snapshot_dates or not ledger_dates.issubset(snapshot_dates)):
        start = date.fromisoformat(min(all_dates))
        end = date.fromisoformat(max(all_dates))
        for offset in range(1, (end - start).days):
            day = start + timedelta(days=offset)
            if session_day(day):
                all_dates.add(day.isoformat())
    return sorted(all_dates)[-max_days:]


def load_industry_revisions(
    db: DuckDBClient, start: str, end: str, symbols: set[str] | None = None,
) -> Revisions[str]:
    result = Revisions[str]()
    for day, sym, industry in revisions(db, start, end):
        if symbols is None or sym in symbols:
            result.record(sym, day, industry or "A股")
    return result


def load_performance_bundle(
    db: DuckDBClient,
    *,
    dates: list[str],
    symbols: set[str],
) -> MarketHistoryBundle:
    """Build a minimal MarketHistoryBundle for performance/equity simulation (~10MB vs ~1.3GB full bundle).

    Loads `pulse_by_date` across `dates`, plus QFQ daily bars, limit flags, and industry labels
    strictly scoped to `symbols` required by multi-day (`split_trail`) exit simulation.
    """
    if not dates:
        return MarketHistoryBundle([], {}, {}, {}, {}, {}, {}, {}, {})

    str_pool: dict[str, str] = {}

    def intern(val: str) -> str:
        return str_pool.setdefault(val, val)
    clean_dates = [intern(str(d)[:10]) for d in dates]
    min_td = clean_dates[0]
    date_to_idx = {d: i for i, d in enumerate(clean_dates)}

    pulse_by_date, emotion_by_date = strategy_inputs(db, clean_dates)

    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in clean_dates}
    bars_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}

    auction_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    clean_syms = sorted({str(s).strip().upper() for s in symbols if str(s).strip()})
    industry_map = load_industry_revisions(db, clean_dates[0], clean_dates[-1], set(clean_syms))
    chunk_size = 400
    for idx in range(0, len(clean_syms), chunk_size):
        chunk = clean_syms[idx : idx + chunk_size]
        ph = ",".join(["?"] * len(chunk))

        for td, sym, price, pct in db.fetchall_tuples(
            f"SELECT CAST(trade_date AS VARCHAR), UPPER(symbol), m_price, auc_pct_chg FROM daily_auction "
            f"WHERE trade_date BETWEEN ? AND ? AND UPPER(symbol) IN ({ph})",
            [min_td, clean_dates[-1], *chunk],
        ):
            auction_by_date.setdefault(str(td)[:10], {})[sym] = {"m_price": price, "auc_pct_chg": pct}
        bar_rows = db.fetchall_tuples(
            f"""
            SELECT CAST(s.trade_date AS VARCHAR) AS td, UPPER(s.symbol) AS symbol, s.name,
                   s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.vol, s.amount_yi,
                   COALESCE(
                       NULLIF(a.adj_factor, 0),
                       CASE WHEN s.adj_factor IS NOT NULL AND s.adj_factor > 0 AND ABS(s.adj_factor - 1.0) > 1e-6
                            THEN s.adj_factor ELSE NULL END
                   ) AS adj_factor
            FROM screener_daily_snapshot s
            LEFT JOIN stock_adj_factors a ON a.trade_date = s.trade_date AND UPPER(a.symbol) = UPPER(s.symbol)
            WHERE s.trade_date BETWEEN ? AND ? AND UPPER(s.symbol) IN ({ph})
            ORDER BY s.trade_date ASC
            """,
            [min_td, clean_dates[-1], *chunk],
        )
        for td_raw, sym_raw, name_raw, o_v, h_v, l_v, c_v, pc_v, pct_v, vol_v, amt_v, adj_v in bar_rows:
            td = intern(str(td_raw)[:10])
            if td not in date_to_idx:
                continue
            sym = intern(str(sym_raw).upper())
            c_raw = safe_float(c_v)
            item = {
                "trade_date": td,
                "symbol": sym,
                "name": intern(str(name_raw)),
                "open": safe_float(o_v),
                "high": safe_float(h_v),
                "low": safe_float(l_v),
                "close": c_raw,
                "raw_close": c_raw,
                "prev_close": safe_float(pc_v),
                "pct_chg": safe_float(pct_v),
                "vol": safe_float(vol_v),
                "amount_yi": safe_float(amt_v),
                "adj_factor": safe_float(adj_v, 0.0),
            }
            bars_by_date[td].append(item)
            bars_by_sym.setdefault(sym, {})[td] = item
        del bar_rows

        lim_rows = db.fetchall_tuples(
            f"""
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
                   limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi
            FROM limit_pool_history
            WHERE trade_date BETWEEN ? AND ? AND UPPER(symbol) IN ({ph})
            """,
            [min_td, clean_dates[-1], *chunk],
        )
        for td_raw, sym_raw, name_raw, lt_raw, brk_raw, ltimes_raw, fd_raw, ft_raw, ot_raw, c_v, pct_v, amt_v in lim_rows:
            td = intern(str(td_raw)[:10])
            sym = intern(str(sym_raw).upper())
            limits_by_date.setdefault(td, {})[sym] = {
                "symbol": sym,
                "name": intern(str(name_raw)),
                "limit_type": intern(str(lt_raw or "u")),
                "is_break": bool(brk_raw),
                "limit_times": int(ltimes_raw or 1),
                "fd_amount_yi": safe_float(fd_raw),
                "first_time": intern(str(ft_raw or "15:00")),
                "open_times": int(ot_raw or 0),
                "close": safe_float(c_v),
                "pct_chg": safe_float(pct_v),
                "amount_yi": safe_float(amt_v),
            }
        del lim_rows

    if bars_by_sym:
        apply_dynamic_qfq_to_bars(bars_by_sym, clean_dates)

    return MarketHistoryBundle(
        dates=clean_dates,
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map=industry_map,
        pulse_by_date=pulse_by_date,
        emotion_by_date=emotion_by_date,
        auction_by_date=auction_by_date,
        lhb_by_date={},
        hot_by_date={},
    )


def load_adr007_bundle_extras(
    db: DuckDBClient,
    min_td: str,
    max_td: str,
    *,
    intern: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Load ADR-007 wide tables (benchmarks, ETF flow, capital flow, fundamental risk, unified sectors)."""
    _intern = intern or (lambda s: s)
    benchmark_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               close, pct_chg, amount_yi, ma10, ma20, ma60
        FROM index_benchmark_daily
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        benchmark_by_date.setdefault(_intern(str(r["td"])[:10]), {})[_intern(str(r["symbol"]).upper())] = r

    etf_flow_by_date: dict[str, list[dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(etf_symbol) AS etf_symbol,
               etf_name, super_sector_id, sub_sector_name,
               close, pct_chg, amount_yi, share_wan, share_chg_wan, est_net_inflow_yi
        FROM etf_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        etf_flow_by_date.setdefault(_intern(str(r["td"])[:10]), []).append(r)

    capital_flow_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    cap_rows = _safe_fetchall_tuples(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               main_net_yi, super_large_net_yi, large_net_yi, main_net_pct,
               northbound_hold_yi, northbound_net_yi, margin_balance_yi,
               margin_net_buy_yi, source_flags
        FROM stock_capital_flow_daily
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    )
    for (
        td_raw,
        sym_raw,
        main_net_yi,
        super_large_net_yi,
        large_net_yi,
        main_net_pct,
        northbound_hold_yi,
        northbound_net_yi,
        margin_balance_yi,
        margin_net_buy_yi,
        source_flags,
    ) in cap_rows:
        td = _intern(str(td_raw)[:10])
        sym = _intern(str(sym_raw).upper())
        capital_flow_by_date.setdefault(td, {})[sym] = {
            "td": td,
            "symbol": sym,
            "main_net_yi": main_net_yi,
            "super_large_net_yi": super_large_net_yi,
            "large_net_yi": large_net_yi,
            "main_net_pct": main_net_pct,
            "northbound_hold_yi": northbound_hold_yi,
            "northbound_net_yi": northbound_net_yi,
            "margin_balance_yi": margin_balance_yi,
            "margin_net_buy_yi": margin_net_buy_yi,
            "source_flags": _intern(str(source_flags)) if source_flags is not None else None,
        }
    del cap_rows

    fundamental_risk_by_sym = Revisions[dict[str, Any]]()
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(as_of_date AS VARCHAR) AS as_of_date, UPPER(symbol) AS symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
               forecast_type, forecast_profit_min_pct, forecast_profit_max_pct,
               CAST(next_disclosure_date AS VARCHAR) AS next_disclosure_date,
               holder_num, holder_num_chg_pct, is_st_official, is_suspended,
               major_risk_flag, risk_tags_json
        FROM (
            SELECT *, LEAD(as_of_date) OVER (PARTITION BY UPPER(symbol) ORDER BY as_of_date) AS next_date
            FROM stock_fundamental_risk
            WHERE as_of_date <= ?
        ) t
        WHERE next_date IS NULL OR next_date > ?
        ORDER BY as_of_date
        """,
        [max_td, min_td],
    ):
        item = dict(r)
        try:
            tags = json.loads(str(item.get("risk_tags_json") or "[]"))
            item["risk_tags"] = tags if isinstance(tags, list) else []
        except Exception:
            item["risk_tags"] = []
        fundamental_risk_by_sym.record(_intern(r["symbol"]), _intern(r["as_of_date"]), item)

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
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        td = _intern(str(r["td"])[:10])
        bucket = sector_universe_by_date.setdefault(td, {})
        bucket[f"{r['level']}:{r['sector_code']}"] = r
        bucket.setdefault(_intern(str(r["sector_code"])), r)

    symbol_sectors_by_date: dict[str, dict[str, list[dict[str, Any]]]] = {}
    sec_rows = _safe_fetchall_tuples(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, level, sector_code, sector_name,
               parent_sector_id, UPPER(symbol) AS symbol, source
        FROM sector_member_map
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    )
    for td_raw, level_raw, sc_raw, sn_raw, ps_raw, sym_raw, src_raw in sec_rows:
        td = _intern(str(td_raw)[:10])
        sym = _intern(str(sym_raw).upper())
        symbol_sectors_by_date.setdefault(td, {}).setdefault(sym, []).append(
            {
                "td": td,
                "level": _intern(str(level_raw)),
                "sector_code": _intern(str(sc_raw)),
                "sector_name": _intern(str(sn_raw or "")),
                "parent_sector_id": _intern(str(ps_raw)) if ps_raw is not None else None,
                "symbol": sym,
                "source": _intern(str(src_raw)) if src_raw is not None else None,
            }
        )
    del sec_rows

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
