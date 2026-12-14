"""US Market EOD Archiver: real daily OHLC, option chains, 252d IV history & GEX history."""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from worker.config import WorkerSettings, ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.connectors.us_market import (  # noqa: E402
    UsBar,
    USMarketAdapter,
    UsOptionChainSnapshot,
    UsQuoteSnapshot,
)
from app.engines.us_options.gex_engine import compute_gex_structure  # noqa: E402
from app.storage.us_duckdb_client import UsDuckDBClient  # noqa: E402
from app.utils.math_safe import safe_div, safe_float  # noqa: E402

logger = logging.getLogger("pgc.worker.us.archive")

US_UNDERLYING_DAILY_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "prev_close",
    "pct_chg",
    "volume",
    "vwap",
    "transactions",
)

US_OPTION_CHAIN_EOD_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "underlying",
    "expiration",
    "occ_symbol",
    "contract_type",
    "strike",
    "bid",
    "ask",
    "mid",
    "last",
    "volume",
    "open_interest",
    "implied_volatility",
    "delta",
    "gamma",
    "theta",
    "vega",
    "spot_price",
    "is_delayed",
)

US_IV_HISTORY_DAILY_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "underlying",
    "atm_iv_30d",
    "iv_rank_252d",
    "iv_percentile_252d",
    "hv_20d",
    "spot_close",
)

US_GEX_HISTORY_DAILY_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "underlying",
    "spot_close",
    "total_net_gex",
    "zero_gamma_flip",
    "call_wall",
    "put_wall",
    "max_pain",
    "total_call_oi",
    "total_put_oi",
)


def _compute_hv_20d(bars: list[UsBar]) -> float | None:
    """Compute annualized 20-day realized log-return volatility from daily bars."""
    closes = [safe_float(b.close, 0.0) for b in bars if safe_float(b.close, 0.0) > 0]
    if len(closes) < 5:
        return None
    recent = closes[-21:]
    log_rets: list[float] = []
    for i in range(1, len(recent)):
        prev_c, cur_c = recent[i - 1], recent[i]
        if prev_c > 0 and cur_c > 0:
            log_rets.append(math.log(cur_c / prev_c))
    if len(log_rets) < 4:
        return None
    mean_r = sum(log_rets) / len(log_rets)
    var = sum((r - mean_r) ** 2 for r in log_rets) / max(1, len(log_rets) - 1)
    hv = math.sqrt(max(0.0, var) * 252.0)
    return round(hv, 6) if math.isfinite(hv) else None


def _extract_atm_iv(chain: UsOptionChainSnapshot) -> float | None:
    """Estimate near-ATM implied volatility from valid call/put contracts around spot."""
    spot = safe_float(chain.spot_price, 0.0)
    contracts = [*chain.calls, *chain.puts]
    valid = [
        c
        for c in contracts
        if c.implied_volatility is not None
        and 0.02 <= safe_float(c.implied_volatility, -1.0) <= 5.0
        and safe_float(c.strike, 0.0) > 0
    ]
    if not valid:
        return None
    if spot <= 0:
        return None
    if spot > 0:
        valid.sort(key=lambda c: abs(safe_float(c.strike, 0.0) - spot))
    top_k = valid[:4]
    avg_iv = sum(safe_float(c.implied_volatility, 0.0) for c in top_k) / len(top_k)
    return round(avg_iv, 6) if math.isfinite(avg_iv) else None


def _compute_iv_rank_and_percentile(
    target_db: UsDuckDBClient,
    underlying: str,
    trade_date: str,
    atm_iv: float,
) -> tuple[float | None, float | None]:
    """Compute 252-day IV Rank and IV Percentile using prior history + today's observation."""
    try:
        rows = target_db.fetchall_dicts(
            """
            SELECT atm_iv_30d
            FROM us_iv_history_daily
            WHERE underlying = ? AND trade_date < ? AND atm_iv_30d IS NOT NULL
            ORDER BY trade_date DESC
            LIMIT 251
            """,
            [underlying, trade_date],
        )
    except Exception:
        rows = []
    hist_ivs = [safe_float(r.get("atm_iv_30d"), -1.0) for r in rows]
    hist_ivs = [v for v in hist_ivs if v > 0]
    series = [*hist_ivs, atm_iv]
    if len(series) < 2:
        return None, None
    iv_low = min(series)
    iv_high = max(series)
    if iv_high <= iv_low:
        return None, None
    ivr = 100.0 * safe_div(atm_iv - iv_low, iv_high - iv_low, 0.5)
    below_cnt = sum(1 for v in series if v <= atm_iv)
    ivp = 100.0 * safe_div(below_cnt, len(series), 0.5)
    return round(max(0.0, min(100.0, ivr)), 2), round(max(0.0, min(100.0, ivp)), 2)


def archive_us_eod_snapshot(
    us_db: UsDuckDBClient | None,
    trade_date: str,
    quotes: list[UsQuoteSnapshot],
    chains: list[UsOptionChainSnapshot],
    *,
    api_settings: Settings | None = None,
    adapter: USMarketAdapter | None = None,
) -> dict[str, int]:
    """Persist real daily OHLC, option chains, 252d IV history & GEX history to US DuckDB + Parquet."""
    daily_rows: list[tuple[Any, ...]] = []
    hv_by_symbol: dict[str, float | None] = {}

    for q in quotes:
        if q.price <= 0:
            continue
        sym = q.symbol.upper()
        matched_bar: UsBar | None = None
        if adapter is not None:
            try:
                bars = adapter.get_underlying_bars(sym, period="day", limit=25)
                if bars:
                    hv_by_symbol[sym] = _compute_hv_20d(bars)
                    for b in reversed(bars):
                        if str(b.timestamp)[:10] == trade_date:
                            matched_bar = b
                            break
            except Exception as exc:
                logger.debug("Daily candles unavailable for %s (%s)", sym, type(exc).__name__)

        old = bool(
            q.historical
            or q.source_mode == "historical"
            or (q.timestamp_et and q.timestamp_et[:10] != trade_date)
        )
        if (
            matched_bar is not None
            and all(
                math.isfinite(v) and v > 0
                for v in (matched_bar.open, matched_bar.high, matched_bar.low, matched_bar.close)
            )
            and matched_bar.low
            <= min(matched_bar.open, matched_bar.close)
            <= max(matched_bar.open, matched_bar.close)
            <= matched_bar.high
        ):
            open_px, high_px, low_px, close_px = (
                matched_bar.open,
                matched_bar.high,
                matched_bar.low,
                matched_bar.close,
            )
            vol = matched_bar.volume
            vwap_px = matched_bar.vwap if matched_bar.vwap and matched_bar.vwap > 0 else None
            tx_cnt = matched_bar.transactions
        elif not old:
            open_px = high_px = low_px = vwap_px = tx_cnt = None
            close_px = q.price
            vol = q.volume
        else:
            continue
        prev = q.prev_close if not old and q.prev_close > 0 else None
        change = round((close_px / prev - 1) * 100, 4) if prev else None
        daily_rows.append(
            (trade_date, q.symbol, open_px, high_px, low_px, close_px, prev, change, vol, vwap_px, tx_cnt)
        )

    chain_rows: list[tuple[Any, ...]] = []
    primary_chain_by_ul: dict[str, UsOptionChainSnapshot] = {}
    for ch in chains:
        day = ch.trade_date or ch.as_of[:10]
        if day and day != trade_date:
            continue
        ul = ch.underlying.upper()
        if ul not in primary_chain_by_ul:
            primary_chain_by_ul[ul] = ch
        for c in (*ch.calls, *ch.puts):
            chain_rows.append(
                (
                    trade_date,
                    ch.underlying,
                    c.expiration,
                    c.occ_symbol,
                    c.contract_type,
                    c.strike,
                    c.bid,
                    c.ask,
                    round((c.bid + c.ask) / 2, 4) if c.ask >= c.bid > 0 else None,
                    c.last,
                    c.volume if "volume" not in c.missing_fields else None,
                    c.open_interest if "open_interest" not in c.missing_fields else None,
                    c.implied_volatility,
                    c.delta,
                    c.gamma,
                    c.theta,
                    c.vega,
                    ch.spot_price,
                    c.is_delayed,
                )
            )

    owns_db = False
    target_db = us_db
    if target_db is None:
        if api_settings is None:
            raise ValueError("api_settings is required when us_db is None")
        target_db = UsDuckDBClient(
            db_path=api_settings.resolved_us_duckdb_path(),
            parquet_dir=api_settings.resolved_us_parquet_dir(),
            read_only=False,
        )
        owns_db = True

    try:
        if daily_rows:
            target_db.bulk_upsert_rows("us_underlying_daily", US_UNDERLYING_DAILY_COLUMNS, daily_rows)
        if chain_rows:
            target_db.bulk_upsert_rows("us_option_chain_eod", US_OPTION_CHAIN_EOD_COLUMNS, chain_rows)

        iv_rows: list[tuple[Any, ...]] = []
        gex_rows: list[tuple[Any, ...]] = []
        for ul, ch in primary_chain_by_ul.items():
            spot = ch.spot_price
            atm_iv = _extract_atm_iv(ch)
            if atm_iv is not None:
                ivr, ivp = _compute_iv_rank_and_percentile(target_db, ul, trade_date, atm_iv)
                iv_rows.append((trade_date, ul, atm_iv, ivr, ivp, hv_by_symbol.get(ul), spot))

            contracts = [*ch.calls, *ch.puts]
            if (
                spot > 0
                and contracts
                and all("open_interest" not in c.missing_fields for c in contracts)
                and all(
                    not c.open_interest
                    or (c.gamma is not None and c.gamma > 0)
                    or (c.implied_volatility and c.implied_volatility > 0 and c.expiration > trade_date)
                    for c in contracts
                )
            ):
                struct = compute_gex_structure(
                    spot,
                    contracts,
                    expiration_filter=ch.expiration,
                    as_of_date=date.fromisoformat(trade_date),
                )
                call_oi = sum(max(0, int(c.open_interest or 0)) for c in ch.calls)
                put_oi = sum(max(0, int(p.open_interest or 0)) for p in ch.puts)
                gex_rows.append(
                    (
                        trade_date,
                        ul,
                        spot,
                        float(struct.total_net_gex),
                        struct.zero_gamma_flip,
                        struct.call_wall,
                        struct.put_wall,
                        struct.max_pain,
                        call_oi,
                        put_oi,
                    )
                )

        if iv_rows:
            target_db.bulk_upsert_rows("us_iv_history_daily", US_IV_HISTORY_DAILY_COLUMNS, iv_rows)
        if gex_rows:
            target_db.bulk_upsert_rows("us_gex_history_daily", US_GEX_HISTORY_DAILY_COLUMNS, gex_rows)

        month_ym = trade_date[:7]
        if daily_rows:
            target_db.export_month_parquet("us_underlying_daily", month_ym)
        if chain_rows:
            target_db.export_month_parquet("us_option_chain_eod", month_ym)
        if iv_rows:
            target_db.export_month_parquet("us_iv_history_daily", month_ym)
        if gex_rows:
            target_db.export_month_parquet("us_gex_history_daily", month_ym)

        publish_path = WorkerSettings().us_duckdb_publish_path.strip()
        if publish_path:
            from app.storage.snapshot_publisher import publish_duckdb_snapshot

            publish_duckdb_snapshot(target_db, publish_path)

        return {"daily_rows": len(daily_rows), "chain_rows": len(chain_rows)}
    finally:
        if owns_db:
            target_db.close()
