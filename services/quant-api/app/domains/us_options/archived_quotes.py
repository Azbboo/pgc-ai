"""Read date-only observations without turning them into intraday quotes."""

from datetime import date

from app.connectors.us_market import UsBar, UsOptionChainSnapshot, UsOptionContract, UsQuoteSnapshot
from app.domains.market.pulse_fields import observed
from app.storage.us_duckdb_client import UsDuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change


def _load_quote_from_us_db(us_db: UsDuckDBClient | None, sym: str) -> UsQuoteSnapshot | None:
    if us_db is None:
        return None
    try:
        rows = us_db.fetchall_dicts(
            "SELECT trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT 2",
            [sym],
        )
        if not rows:
            return None
        r = rows[0]
        close_px = safe_float(r.get("close"), 0.0)
        if close_px <= 0:
            return None
        prev_px = safe_float(r.get("prev_close"), 0.0)
        chg = round(close_px - prev_px, 4) if prev_px > 0 else 0.0
        pct = safe_pct_change(close_px, prev_px, 0.0) if prev_px > 0 else 0.0
        return UsQuoteSnapshot(
            symbol=sym,
            price=close_px,
            prev_close=prev_px,
            change=chg,
            pct_chg=pct,
            volume=int(safe_float(r.get("volume"), 0)),
            timestamp_et=str(r["trade_date"])[:10],
            historical=True,
            updated_ts_ms=0,
            is_delayed=True,
            delay_minutes=15,
            source_mode="historical",
            session="closed",
        )
    except Exception:
        return None


def _aggregate_us_daily_to_weekly(daily_bars: list[UsBar], limit: int) -> list[UsBar]:
    buckets: dict[tuple[int, int], list[UsBar]] = {}
    for b in daily_bars:
        try:
            d_obj = date.fromisoformat(str(b.timestamp)[:10])
        except ValueError:
            continue
        iso = d_obj.isocalendar()
        buckets.setdefault((int(iso.year), int(iso.week)), []).append(b)
    out: list[UsBar] = []
    for key in sorted(buckets.keys()):
        grp = buckets[key]
        out.append(
            UsBar(
                timestamp=str(grp[-1].timestamp)[:10],
                open=grp[0].open,
                high=max(x.high for x in grp),
                low=min(x.low for x in grp),
                close=grp[-1].close,
                volume=sum(x.volume for x in grp),
                vwap=grp[-1].vwap,
                transactions=sum(x.transactions for x in grp),
            )
        )
    return out[-limit:]


def _bar_valid(r: dict) -> bool:
    opened, high, low, close = (observed(r.get(k), positive=True) for k in ("open", "high", "low", "close"))
    return bool(opened and high and low and close and low <= min(opened, close) <= max(opened, close) <= high)


def _load_bars_from_us_db(us_db: UsDuckDBClient | None, sym: str, period: str, limit: int) -> list[UsBar]:
    if us_db is None:
        return []
    p_norm = period.strip().lower()
    try:
        if p_norm in ("intraday", "5m"):
            rows = us_db.fetchall_dicts(
                "SELECT bar_ts, open, high, low, close, volume, vwap "
                "FROM us_underlying_intraday WHERE symbol = ? ORDER BY bar_ts DESC LIMIT ?",
                [sym, limit],
            )
            return [
                UsBar(
                    timestamp=str(r["bar_ts"]).replace("T", " ")[:19],
                    open=safe_float(r.get("open"), 0.0),
                    high=safe_float(r.get("high"), 0.0),
                    low=safe_float(r.get("low"), 0.0),
                    close=safe_float(r.get("close"), 0.0),
                    volume=int(safe_float(r.get("volume"), 0)),
                    vwap=safe_float(r.get("vwap"), 0.0) or None,
                )
                for r in reversed(rows)
                if _bar_valid(r)
            ]

        fetch_lim = limit * 6 if p_norm in ("week", "weekly", "1w") else limit
        rows = us_db.fetchall_dicts(
            "SELECT trade_date, open, high, low, close, volume, vwap, transactions "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT ?",
            [sym, fetch_lim],
        )
        bars = [
            UsBar(
                timestamp=str(r["trade_date"])[:10],
                open=safe_float(r.get("open"), 0.0),
                high=safe_float(r.get("high"), 0.0),
                low=safe_float(r.get("low"), 0.0),
                close=safe_float(r.get("close"), 0.0),
                volume=int(safe_float(r.get("volume"), 0)),
                vwap=safe_float(r.get("vwap"), 0.0) or None,
                transactions=int(safe_float(r.get("transactions"), 0)),
            )
            for r in reversed(rows)
            if _bar_valid(r)
        ]
        if p_norm in ("week", "weekly", "1w"):
            return _aggregate_us_daily_to_weekly(bars, limit)
        return bars
    except Exception:
        return []


def _load_chain_from_us_db(
    us_db: UsDuckDBClient | None, sym: str, expiration: str
) -> UsOptionChainSnapshot | None:
    if us_db is None:
        return None
    try:
        rows = us_db.fetchall_dicts(
            "SELECT trade_date,occ_symbol, underlying, expiration, contract_type, strike, bid, ask, mid, last, "
            "volume, open_interest, implied_volatility, delta, gamma, theta, vega, spot_price, is_delayed "
            "FROM us_option_chain_eod WHERE underlying = ? AND CAST(expiration AS VARCHAR) = ? "
            "AND trade_date = (SELECT MAX(trade_date) FROM us_option_chain_eod WHERE underlying = ?) "
            "ORDER BY strike ASC",
            [sym, expiration, sym],
        )
        if not rows:
            return None
        calls: list[UsOptionContract] = []
        puts: list[UsOptionContract] = []
        spot = safe_float(rows[0].get("spot_price"), 0.0)
        for r in rows:
            ctype = str(r.get("contract_type") or "").lower()
            if ctype not in ("call", "put"):
                continue
            c = UsOptionContract(
                occ_symbol=str(r["occ_symbol"]),
                underlying=sym,
                expiration=str(r["expiration"])[:10],
                contract_type=ctype,
                strike=safe_float(r.get("strike"), 0.0),
                bid=safe_float(r.get("bid"), 0.0),
                ask=safe_float(r.get("ask"), 0.0),
                mid=safe_float(r.get("mid"), 0.0),
                last=safe_float(r.get("last"), 0.0),
                volume=int(safe_float(r.get("volume"), 0)),
                open_interest=int(safe_float(r.get("open_interest"), 0)),
                missing_fields=[k for k in ("volume", "open_interest") if observed(r.get(k)) is None],
                implied_volatility=observed(r.get("implied_volatility")),
                delta=observed(r.get("delta")),
                gamma=observed(r.get("gamma")),
                theta=observed(r.get("theta")),
                vega=observed(r.get("vega")),
                is_delayed=bool(r.get("is_delayed", True)),
                delay_minutes=15 if bool(r.get("is_delayed", True)) else 0,
            )
            (calls if ctype == "call" else puts).append(c)
        return UsOptionChainSnapshot(
            underlying=sym,
            expiration=expiration,
            spot_price=spot,
            trade_date=str(rows[0]["trade_date"])[:10],
            is_delayed=True,
            delay_minutes=15,
            source_mode="historical",
            calls=calls,
            puts=puts,
        )
    except Exception:
        return None
