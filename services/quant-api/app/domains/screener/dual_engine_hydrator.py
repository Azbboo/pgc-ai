"""ADR-007 Phase 1 Incremental 250-Day Wide-Table Hydrator.

Hydrates DuckDB OLAP tables with strict 403 entitlement downgrade protection:
  - `stock_adj_factors` + `screener_daily_snapshot.adj_factor` (exact QFQ factors)
  - `index_benchmark_daily` (SH / CY / KC50 / HS300 / CSI500 / CSI1000 + MA10/20/60)
  - `etf_daily_flow` (curated sector ETF OHLC + share-size net flow)
  - `stock_capital_flow_daily` (L2 main flow / KP flow + northbound + margin)
  - `stock_fundamental_risk` (ST / suspend / ROE / forecast / disclosure / holders / CNINFO risk)
  - `sector_member_map` (unified SUPER / INDUSTRY / CONCEPT mapping fixing KPL<->JX drift)
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError, MeoZForbiddenError
from app.domains.cross_market.flow_guard import flow_amounts, flow_turnovers, sanitize_flow_batch
from app.domains.market.directory_service import normalize_symbol
from app.domains.screener import flow_repair
from app.domains.screener.day_batches import fetch_days
from app.domains.screener.fundamental_sector_hydrator import (
    hydrate_sector_member_map,
    hydrate_stock_fundamental_risk,
)
from app.domains.sector.radar_service import refresh_sector_universe
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.domains.sector.super_sectors import CURATED_SECTOR_ETFS
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.dual_engine_hydrator")
_CAP_BLOCK_TTL = 6 * 3600.0

BENCHMARK_INDICES: tuple[tuple[str, str], ...] = (
    ("000001.SH", "上证指数"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"),
    ("000300.SH", "沪深300"),
    ("000905.SH", "中证500"),
    ("000852.SH", "中证1000"),
)


def _to_iso_date(raw: Any) -> str:
    txt = str(raw or "").replace("-", "").strip()[:8]
    if len(txt) == 8 and txt.isdigit():
        return f"{txt[:4]}-{txt[4:6]}-{txt[6:8]}"
    return ""


def _to_yi(raw: Any, *, already_wan: bool = False) -> float:
    v = safe_float(raw, 0.0)
    if not math.isfinite(v) or v == 0.0:
        return 0.0
    if already_wan:
        return round(v / 1e4, 4)
    return round(v / 1e8, 4)


def _cap_block_key(apiname: str) -> str:
    return f"pgc:meoz:cap:blocked:{apiname}"


def _safe_adapter_call(
    cfg: Settings,
    apiname: str,
    fn: Callable[[], list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], bool | None]:
    """Return None for a blocked endpoint, False for a transient failure, True for success."""
    rt = get_redis_runtime(cfg)
    if rt.get_json(_cap_block_key(apiname)):
        return [], None
    try:
        rows = fn()
        return (rows if isinstance(rows, list) else []), True
    except MeoZForbiddenError:
        rt.set_json(_cap_block_key(apiname), {"blocked": True}, ttl_seconds=_CAP_BLOCK_TTL)
        logger.info("MeoZ endpoint %s returned 403; cached 6h graceful downgrade.", apiname)
        return [], None
    except MeoZError as exc:
        if exc.status_code in (400, 422):
            warning_key = f"pgc:meoz:warning:{apiname}:{exc.status_code}"
            if rt.acquire_single_flight(warning_key, ttl_seconds=300):
                logger.warning("MeoZ query %s rejected (status %s)", apiname, exc.status_code)
        else:
            logger.debug("MeoZ dual-engine query %s failed (status %s)", apiname, exc.status_code)
        return [], False


def hydrate_adj_factors(
    db: DuckDBClient,
    adapter: MeoZAdapter,
    missing_dates: list[str],
    *,
    settings: Settings | None = None,
) -> int:
    """Hydrate `stock_adj_factors` and mirror `adj_factor` onto `screener_daily_snapshot`."""
    if getattr(db, "read_only", False) or not missing_dates:
        return 0
    cfg = settings or get_settings()

    def _fetch(td_iso: str) -> tuple[str, list[dict[str, Any]]]:
        rows, _ok = _safe_adapter_call(
            cfg,
            "adj_factor",
            lambda: adapter.fetch_adj_factor_daily(td_iso, task_id=f"wide-adj-{td_iso}"),
        )
        return td_iso, rows

    written = 0
    for td_iso, rows in fetch_days(_fetch, sorted(missing_dates)):
        if not rows:
            continue
        d_obj = date.fromisoformat(td_iso)
        batch: list[tuple[Any, ...]] = []
        upd_batch: list[tuple[Any, ...]] = []
        for r in rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or ""))
            f_val = safe_float(r.get("adj_factor") or r.get("factor"), 0.0)
            if sym and f_val > 0.0 and math.isfinite(f_val):
                f_rounded = round(f_val, 6)
                batch.append((d_obj, sym, f_rounded))
                upd_batch.append((f_rounded, d_obj, sym))
        if batch:
            db.executemany(
                "INSERT OR REPLACE INTO stock_adj_factors (trade_date, symbol, adj_factor) VALUES (?, ?, ?)",
                batch,
            )
            db.executemany(
                "UPDATE screener_daily_snapshot SET adj_factor = ? WHERE trade_date = ? AND symbol = ?",
                upd_batch,
            )
            written += len(batch)
    return written


def hydrate_index_benchmarks(
    db: DuckDBClient,
    adapter: MeoZAdapter | None,
    trade_dates: list[str],
    missing_dates: list[str],
    *,
    settings: Settings | None = None,
) -> int:
    """Hydrate 6 major A-share benchmark indices and compute rolling MA10/MA20/MA60."""
    if getattr(db, "read_only", False) or not trade_dates or not missing_dates or adapter is None:
        return 0
    cfg = settings or get_settings()
    ordered = sorted(set(trade_dates))
    start_compact = ordered[0].replace("-", "")
    end_compact = ordered[-1].replace("-", "")
    target_set = set(missing_dates)
    written = 0

    for idx_sym, idx_name in BENCHMARK_INDICES:
        rows, ok = _safe_adapter_call(
            cfg,
            "indexdaily",
            lambda s=idx_sym: adapter.query(
                "indexdaily",
                fields="tradedate,symbol,close,pct_chg,amount",
                params={"symbols": s, "startdate": start_compact, "enddate": end_compact},
                task_id=f"wide-bench-{s}",
            ),
        )
        if not ok or not rows:
            continue
        by_td: dict[str, dict[str, float]] = {}
        for r in rows:
            td = _to_iso_date(r.get("tradedate") or r.get("trade_date"))
            if td:
                by_td[td] = {
                    "close": safe_float(r.get("close"), 0.0),
                    "pct": round(safe_float(r.get("pct_chg"), 0.0), 3),
                    "amt_yi": _to_yi(r.get("amount")),
                }
        closes: list[float] = []
        batch: list[tuple[Any, ...]] = []
        for td in sorted(by_td.keys()):
            cur = by_td[td]
            c = cur["close"]
            if c <= 0.0:
                continue
            closes.append(c)
            ma10 = round(sum(closes[-10:]) / len(closes[-10:]), 3)
            ma20 = round(sum(closes[-20:]) / len(closes[-20:]), 3)
            ma60 = round(sum(closes[-60:]) / len(closes[-60:]), 3)
            if td in target_set:
                batch.append((date.fromisoformat(td), idx_sym, idx_name, round(c, 3), cur["pct"], cur["amt_yi"], ma10, ma20, ma60))
        existing = set(db.fetchall_tuples(
            """SELECT trade_date,symbol,name,close,pct_chg,amount_yi,ma10,ma20,ma60
               FROM index_benchmark_daily WHERE symbol=? AND trade_date BETWEEN ? AND ?""",
            [idx_sym, ordered[0], ordered[-1]],
        ))
        batch = [row for row in batch if row not in existing]
        if batch:
            db.executemany(
                """
                INSERT OR REPLACE INTO index_benchmark_daily
                (trade_date, symbol, name, close, pct_chg, amount_yi, ma10, ma20, ma60)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            written += len(batch)
    return written


def hydrate_etf_daily_flow(
    db: DuckDBClient,
    adapter: MeoZAdapter,
    missing_dates: list[str],
    *,
    settings: Settings | None = None,
) -> int:
    """Hydrate curated sector ETF daily prices & share-size net inflow into `etf_daily_flow`."""
    if getattr(db, "read_only", False) or not missing_dates:
        return 0
    cfg = settings or get_settings()
    meta_by_sym = {sym: (name, super_id, sub) for sym, name, super_id, sub in CURATED_SECTOR_ETFS}
    etf_syms = list(meta_by_sym)

    def fetch_shares(day):
        return _safe_adapter_call(
            cfg, "etf_share_size", lambda: adapter.fetch_etf_share_size(day, symbols=etf_syms, task_id=f"wide-etfs-{day}")
        )

    written = 0
    for td_iso in sorted(missing_dates):
        daily_rows, ok_d = _safe_adapter_call(
            cfg, "etf_daily", lambda d=td_iso: adapter.fetch_etf_daily(d, symbols=etf_syms, task_id=f"wide-etfd-{d}")
        )
        if ok_d is None:
            break
        share_rows, ok_s = fetch_shares(td_iso)
        if ok_s is None:
            break
        if not ok_d and not share_rows:
            continue
        # A gap can be older than the latest stored quote. Never use future shares as a baseline.
        prev_shares = dict(db.fetchall_tuples(
            """SELECT etf_symbol, arg_max(share_wan, trade_date) FROM etf_daily_flow
               WHERE trade_date < ? AND share_wan > 0 GROUP BY etf_symbol""", [td_iso],
        ))
        share_map = flow_repair.by_symbol(share_rows)
        prices = flow_repair.by_symbol(daily_rows)
        old = {r["etf_symbol"]: r for r in db.fetchall_dicts(
            "SELECT * FROM etf_daily_flow WHERE trade_date=?", [td_iso],
        )}
        d_obj = date.fromisoformat(td_iso)
        batch: list[tuple[Any, ...]] = []
        changed = {}
        for sym in meta_by_sym:
            dr, sr, saved = prices.get(sym), share_map.get(sym, {}), old.get(sym, {})
            if not dr and not (saved and sr and not ok_d):
                continue
            if dr:
                close_p = round(safe_float(dr.get("close")), 4)
                pct, amt_yi = round(safe_float(dr.get("pct_chg")), 3), _to_yi(dr.get("amount"))
            else:
                close_p, pct, amt_yi = saved["close"], saved["pct_chg"], saved["amount_yi"]
            share = flow_repair.shares(sr)
            if not ok_s or share is None:
                share, delta, net = (saved.get(k) for k in ("share_wan", "share_chg_wan", "est_net_inflow_yi"))
            else:
                delta = flow_repair.reported_change(sr)
                if delta is None:
                    delta = round(share - prev_shares[sym], 2) if sym in prev_shares else 0.0
                net = round(delta * close_p / 1e4, 4) if close_p else None
                if share != saved.get("share_wan"):
                    changed[sym] = share
            batch.append((d_obj, sym, *meta_by_sym[sym], close_p, pct, amt_yi, share, delta, net))
        updates = flow_repair.successor_changes(db, td_iso, changed, fetch_shares)
        if updates is None:
            break
        fields = ("trade_date", "etf_symbol", "etf_name", "super_sector_id", "sub_sector_name",
                  "close", "pct_chg", "amount_yi", "share_wan", "share_chg_wan", "est_net_inflow_yi")
        batch = [r for r in batch if r[1] not in old or r != tuple(old[r[1]][k] for k in fields)]
        if not batch and not updates:
            continue
        with getattr(db, "olap", db).oltp_transaction() as tx:
            tx.executemany(
                """
                INSERT OR REPLACE INTO etf_daily_flow
                (trade_date, etf_symbol, etf_name, super_sector_id, sub_sector_name,
                 close, pct_chg, amount_yi, share_wan, share_chg_wan, est_net_inflow_yi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            if updates:
                tx.executemany(
                    "UPDATE etf_daily_flow SET share_chg_wan=?,est_net_inflow_yi=? WHERE trade_date=? AND etf_symbol=?",
                    updates,
                )
            written += len(batch)
    return written


def hydrate_stock_capital_flow(
    db: DuckDBClient,
    adapter: MeoZAdapter,
    missing_dates: list[str],
    *,
    settings: Settings | None = None,
) -> int:
    """Hydrate per-stock main/L2 capital flow + northbound holding + margin balance (403-safe)."""
    if getattr(db, "read_only", False) or not missing_dates:
        return 0
    cfg = settings or get_settings()
    written = 0
    for td_iso in sorted(missing_dates):
        l2_rows, ok_l2 = _safe_adapter_call(
            cfg, "level2_money_flow_history", lambda d=td_iso: adapter.fetch_level2_money_flow(d, task_id=f"wide-l2-{d}")
        )
        ok_kp = True  # No fallback request is necessary when the primary feed returned data.
        if not ok_l2 or not l2_rows:
            l2_rows, ok_kp = _safe_adapter_call(
                cfg, "fundflow_kp", lambda d=td_iso: adapter.fetch_fundflow_kp(d, task_id=f"wide-ffkp-{d}")
            )
            l2_tag = "kp" if (ok_kp and l2_rows) else ""
        else:
            l2_tag = "l2"

        nb_rows, ok_nb = _safe_adapter_call(
            cfg, "northbound_holding", lambda d=td_iso: adapter.fetch_northbound_holding(d, task_id=f"wide-nb-{d}")
        )
        mg_rows, ok_mg = _safe_adapter_call(
            cfg, "margin_detail", lambda d=td_iso: adapter.fetch_margin_detail(d, task_id=f"wide-mg-{d}")
        )
        if not l2_rows and not nb_rows and not mg_rows:
            continue

        merged: dict[str, dict[str, Any]] = {}
        amounts = flow_turnovers(db, td_iso)
        for r in l2_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or ""))
            if not sym:
                continue
            main_yi, elg_net, lg_net = flow_amounts(r, amounts.get(sym))
            merged.setdefault(sym, {"flags": set()}).update(
                {
                    "main_net_yi": main_yi,
                    "super_large_net_yi": elg_net,
                    "large_net_yi": lg_net,
                    "main_net_pct": round(safe_float(r.get("main_net_pct") or r.get("net_mf_ratio"), 0.0), 3),
                }
            )
            if l2_tag:
                merged[sym]["flags"].add(l2_tag)

        for r in nb_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or ""))
            if not sym:
                continue
            slot = merged.setdefault(sym, {"flags": set()})
            slot["northbound_hold_yi"] = _to_yi(r.get("hold_amount") or r.get("market_value") or r.get("vol_value"))
            slot["northbound_net_yi"] = _to_yi(r.get("net_buy_amount") or r.get("chg_amount") or r.get("net_amount"))
            if ok_nb:
                slot["flags"].add("nb")

        for r in mg_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or ""))
            if not sym:
                continue
            slot = merged.setdefault(sym, {"flags": set()})
            slot["margin_balance_yi"] = _to_yi(r.get("rzye") or r.get("margin_balance"))
            rzmre = safe_float(r.get("rzmre") or r.get("margin_buy"), 0.0)
            rzche = safe_float(r.get("rzche") or r.get("margin_repay"), 0.0)
            slot["margin_net_buy_yi"] = _to_yi(r.get("rzjmr") if r.get("rzjmr") is not None else (rzmre - rzche))
            if ok_mg:
                slot["flags"].add("margin")

        flow_repair.retain_failed_flows(
            db, td_iso, merged, {"l2": ok_l2, "kp": ok_kp, "nb": ok_nb, "margin": ok_mg}
        )
        sanitize_flow_batch(db, td_iso, merged, amounts=amounts)
        d_obj = date.fromisoformat(td_iso)
        batch = [
            (
                d_obj,
                sym,
                v.get("main_net_yi"),
                v.get("super_large_net_yi"),
                v.get("large_net_yi"),
                v.get("main_net_pct"),
                safe_float(v.get("northbound_hold_yi"), 0.0),
                safe_float(v.get("northbound_net_yi"), 0.0),
                safe_float(v.get("margin_balance_yi"), 0.0),
                safe_float(v.get("margin_net_buy_yi"), 0.0),
                ",".join(sorted(v["flags"]))[:64],
            )
            for sym, v in merged.items()
        ]
        if batch:
            db.executemany(
                """
                INSERT OR REPLACE INTO stock_capital_flow_daily
                (trade_date, symbol, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct,
                 northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            written += len(batch)
    return written


def hydrate_dual_engine_wide_tables(
    db: DuckDBClient,
    adapter: MeoZAdapter | None,
    trade_dates: list[str],
    *,
    latest_td: str,
    full_history: bool = False,
    force: bool = False,
    refresh_latest: bool = False,
    settings: Settings | None = None,
) -> dict[str, int]:
    """Orchestrate incremental hydration of all ADR-007 Phase 1 wide tables."""
    if getattr(db, "read_only", False) or not trade_dates or not latest_td:
        return {"adj": 0, "benchmarks": 0, "etf": 0, "capital_flow": 0, "fundamental": 0, "sector_map": 0}
    cfg = settings or get_settings()
    target_dates = sorted(set(trade_dates)) if full_history or force else sorted(set(trade_dates[-10:]))
    adj_dates = sorted(set(trade_dates))

    def needed(day: str, existing: set[str]) -> bool:
        return force or day not in existing or (refresh_latest and day == latest_td)

    existing_adj = {str(r["trade_date"])[:10] for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM stock_adj_factors")}
    missing_adj = [d for d in adj_dates if needed(d, existing_adj)]

    existing_bench = {str(r["trade_date"])[:10] for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM index_benchmark_daily")}
    missing_bench = [d for d in target_dates if needed(d, existing_bench)]
    if latest_td not in missing_bench:
        missing_bench.append(latest_td)

    existing_etf = {str(r["trade_date"])[:10] for r in db.fetchall_dicts(
        "SELECT trade_date FROM etf_daily_flow GROUP BY trade_date HAVING count(share_wan) = count(*)"
    )}
    missing_etf = [d for d in target_dates if needed(d, existing_etf)]

    existing_cf = {str(r["trade_date"])[:10] for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM stock_capital_flow_daily")}
    missing_cf = [d for d in (target_dates if full_history or force else target_dates[-5:]) if needed(d, existing_cf)]

    summary = {
        "adj": hydrate_adj_factors(db, adapter, missing_adj, settings=cfg) if adapter else 0,
        "benchmarks": hydrate_index_benchmarks(db, adapter, trade_dates, missing_bench, settings=cfg) if adapter else 0,
        "etf": hydrate_etf_daily_flow(db, adapter, missing_etf, settings=cfg) if adapter else 0,
        "capital_flow": hydrate_stock_capital_flow(db, adapter, missing_cf, settings=cfg) if adapter else 0,
        "fundamental": 0,
        "sector_map": 0,
    }

    has_fund = int(db.fetch_scalar(
        "SELECT COUNT(*) FROM stock_fundamental_risk WHERE as_of_date = ? AND roe_pct IS NOT NULL", [latest_td],
    ) or 0)
    if has_fund == 0 or force or refresh_latest:
        summary["fundamental"] = hydrate_stock_fundamental_risk(db, adapter, latest_td, settings=cfg)

    has_map = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM sector_member_map WHERE trade_date = ? AND level = 'CONCEPT'",
            [latest_td],
        )
        or 0
    )
    if has_map == 0 or force or refresh_latest:
        summary["sector_map"] = hydrate_sector_member_map(db, latest_td, adapter=adapter, settings=cfg)

    try:
        has_uni = int(db.fetch_scalar(
            f"SELECT COUNT(*) FROM sector_universe_daily WHERE trade_date = ? AND {CAUSAL_SECTOR_SQL}", [latest_td],
        ) or 0)
        if has_uni == 0 or full_history or force or refresh_latest:
            summary["sector_universe"] = refresh_sector_universe(
                db,
                days=len(trade_dates) if full_history else min(30, max(10, len(trade_dates))),
                end_trade_date=latest_td,
            )
    except Exception as exc:
        logger.debug("sector_universe refresh skipped: %s", exc)

    return summary
