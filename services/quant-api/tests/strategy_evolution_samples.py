"""Isolated OHLCV fixtures for proposal lifecycle tests. Demo quotes lack volume."""

from app.domains.screener.snapshot_service import ensure_offline_screener_baseline
from app.storage.duckdb_client import DuckDBClient


def seed_breakout_samples(db: DuckDBClient) -> None:
    """Exercise the real sample-size and holdout gates with both winners and losers."""
    ensure_offline_screener_baseline(db)
    days = db.fetchall_tuples("SELECT DISTINCT trade_date FROM screener_daily_snapshot ORDER BY trade_date")
    rows = []
    for i in range(16):
        symbol = f"6008{i:02}.SH"
        price = 10.
        for n, (day,) in enumerate(days):
            previous = price
            # One stock generates at most one setup, so later failures cannot affect its history.
            setup = 6 if i < 8 else 15
            winner = i % 4 != 3
            # The holdout has only four forward sessions. A pullback after the first
            # gain or loss triggers a trailing or hard stop before the sample ends.
            change = {setup: 3, setup + 1: 8 if winner else -5, setup + 2: -5.5}.get(n, 0)
            price = round(previous * (1 + change / 100), 2)
            high = round(max(price, previous) * (1.002 if change else 1.015), 2)
            low = round(min(price, previous) * .985, 2)
            amount = (5 if winner else 3.2) if n == setup else 2
            vol = 170 if n == setup else 100
            rows.append((day, symbol, "样本股份", previous, high, low, price, previous, change, vol, amount))
    db.executemany(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""", rows,
    )
