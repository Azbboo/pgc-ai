"""Test-only database seeding helpers for deterministic offline US & A-share unit tests."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from app.domains.us_options.baseline_fixtures import (
    build_baseline_bars,
    build_baseline_chain,
    build_baseline_expirations,
)
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient


def seed_test_us_symbol(us_db_path: Path, parquet_dir: Path, symbol: str = "NVDA") -> None:
    """Seed deterministic US bars and option chain snapshots into a test-local UsDuckDBClient."""
    sym = symbol.strip().upper()
    us_db = UsDuckDBClient(us_db_path, parquet_dir)
    try:
        daily_bars = build_baseline_bars(sym, period="day", limit=90)
        bar_rows: list[tuple[object, ...]] = []
        prev_c = daily_bars[0].open if daily_bars else 100.0
        for b in daily_bars:
            td = date.fromisoformat(str(b.timestamp)[:10])
            pct = round(((b.close - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0, 4)
            bar_rows.append(
                (
                    td,
                    sym,
                    b.open,
                    b.high,
                    b.low,
                    b.close,
                    prev_c,
                    pct,
                    b.volume,
                    b.vwap or b.close,
                    b.transactions,
                )
            )
            prev_c = b.close
        if bar_rows:
            us_db.executemany(
                """
                INSERT OR REPLACE INTO us_underlying_daily
                (trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                bar_rows,
            )

        exps = build_baseline_expirations(sym)
        snap_td = date.fromisoformat(str(daily_bars[-1].timestamp)[:10]) if daily_bars else date(2026, 12, 7)
        chain_rows: list[tuple[object, ...]] = []
        for exp in exps:
            chain = build_baseline_chain(sym, exp.expiration)
            exp_d = date.fromisoformat(exp.expiration)
            for c in [*chain.calls, *chain.puts]:
                chain_rows.append(
                    (
                        snap_td,
                        sym,
                        exp_d,
                        c.occ_symbol,
                        c.contract_type,
                        c.strike,
                        c.bid,
                        c.ask,
                        c.mid,
                        c.last,
                        c.volume,
                        c.open_interest,
                        c.implied_volatility,
                        c.delta,
                        c.gamma,
                        c.theta,
                        c.vega,
                        chain.spot_price,
                        True,
                    )
                )
        if chain_rows:
            us_db.executemany(
                """
                INSERT OR REPLACE INTO us_option_chain_eod
                (trade_date, underlying, expiration, occ_symbol, contract_type, strike,
                 bid, ask, mid, last, volume, open_interest, implied_volatility,
                 delta, gamma, theta, vega, spot_price, is_delayed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                chain_rows,
            )
    finally:
        us_db.close()


def seed_test_ashare_daily_history(
    db: DuckDBClient,
    symbol: str = "600519.SH",
    name: str = "贵州茅台",
    trading_days: int = 260,
    base_price: float = 1520.0,
) -> None:
    """Seed deterministic multi-month weekday daily bars into `kline_cache` without disturbing snapshot dates."""
    _ = name
    cur = date(2026, 11, 27)
    dates: list[date] = []
    while len(dates) < trading_days:
        if cur.weekday() < 5:
            dates.append(cur)
        cur -= timedelta(days=1)
    dates.reverse()

    rows: list[tuple[object, ...]] = []
    prev_c = base_price
    for i, d in enumerate(dates):
        pct = 0.35 if (i % 3 != 2) else -0.25
        close = round(prev_c * (1.0 + pct / 100.0), 2)
        open_px = round((prev_c + close) / 2.0, 2)
        high_px = round(max(open_px, close) * 1.008, 2)
        low_px = round(min(open_px, close) * 0.992, 2)
        rows.append((symbol, "day", d, open_px, high_px, low_px, close, prev_c, pct, 80000.0 + i * 100.0, 45.0))
        prev_c = close

    db.executemany(
        """
        INSERT OR REPLACE INTO kline_cache
        (symbol, period, trade_date, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
