"""Read a dated snapshot for the whole list without mixing transaction and quote storage."""

from datetime import date, datetime

from app.domains.market import completed, sessions
from app.domains.market.freshness import eligible_batch, in_session
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


def intraday_elapsed_trading_fraction(
    trade_date: str,
    *,
    now_cn: datetime | None = None,
) -> float:
    """Return elapsed fraction of the 240-minute A-share continuous session (1.0 for closed/historical dates)."""
    cn = (
        now_cn.astimezone(sessions.CN)
        if (now_cn is not None and now_cn.tzinfo is not None)
        else (now_cn.replace(tzinfo=sessions.CN) if now_cn is not None else datetime.now(sessions.CN))
    )
    if str(trade_date)[:10] != cn.date().isoformat() or not sessions.session_day(cn.date()):
        return 1.0
    hhmm = cn.hour * 60 + cn.minute
    if hhmm < 9 * 60 + 30 or hhmm >= 15 * 60:
        return 1.0
    if hhmm < 11 * 60 + 30:
        elapsed = max(1, hhmm - (9 * 60 + 30))
        return elapsed / 240.0
    if hhmm < 13 * 60:
        return 120.0 / 240.0
    elapsed = 120 + (hhmm - 13 * 60)
    return min(240, max(1, elapsed)) / 240.0


def _volume_bases(db: DuckDBClient, day: date, symbols: list[str]) -> dict[str, float]:
    previous = []
    anchor = day.isoformat()
    for _ in range(5):
        previous_day = sessions.prior_session(anchor)
        if not previous_day:
            return {}
        previous.append(previous_day)
        anchor = previous_day
    ph = ",".join(["?"] * len(symbols))
    rows = db.fetchall_dicts(
        f"""SELECT UPPER(symbol) AS sym, AVG(vol) AS avg_vol
            FROM screener_daily_snapshot
            WHERE trade_date IN (?,?,?,?,?) AND UPPER(symbol) IN ({ph})
                AND vol>0 AND isfinite(vol)
            GROUP BY UPPER(symbol)
            HAVING COUNT(DISTINCT trade_date)=5 AND COUNT(*)=5""",
        [*previous, *symbols],
    )
    return {r["sym"]: r["avg_vol"] for r in rows if r["avg_vol"] > 0}


def closing_marks(db: DuckDBClient, symbols: list[str], *, now: datetime | None = None) -> dict[str, dict]:
    if not symbols:
        return {}
    day, full = completed.quote_source(db, now)
    if not day:
        return {}
    ph = ",".join(["?"] * len(symbols))
    params = [day, *symbols]
    if not full:
        rows = db.fetchall_dicts(
            f"""SELECT UPPER(symbol) AS sym, name, close, pct_chg, consec_boards
                FROM daily_quotes WHERE trade_date=? AND UPPER(symbol) IN ({ph})""",
            params,
        )
    else:
        rows = _session_rows(db, day, symbols)
        multiples = _volume_multiples(db, day, rows, None, closed=True)
        leaders = db.fetchall_dicts(
            f"""SELECT UPPER(symbol) AS sym,limit_times FROM limit_pool_history
                WHERE trade_date=? AND limit_type='u' AND is_break=FALSE AND UPPER(symbol) IN ({ph})""",
            params,
        )
        counts = {r["sym"]: r["limit_times"] for r in leaders}
        for r in rows:
            r["consec_boards"] = counts.get(r["sym"])
            r["vol_mult_5d"] = multiples.get(r["sym"])
    result = {}
    for r in rows:
        values = completed.close_fields(r, day)
        count = int(r.get("consec_boards") or 0) if values["quote_day"] else 0
        result[r["sym"]] = {"name": r.get("name"), "boards": max(0, count), **values}
    return result


def _volume_multiples(
    db: DuckDBClient, day: date, rows: list[dict], at: datetime | None, *, closed: bool = False
) -> dict[str, float]:
    if not rows or not sessions.session_day(day):
        return {}
    bases = _volume_bases(db, day, [r["sym"] for r in rows])
    fraction = 1.0 if closed else intraday_elapsed_trading_fraction(day.isoformat(), now_cn=at)
    result = {}
    for row in rows:
        sym = row["sym"]
        base = bases.get(sym)
        volume = safe_float(row["vol"])
        if base and volume > 0:
            multiple = round(safe_div(volume, base * fraction), 2)
            if multiple > 0:
                result[sym] = multiple
    return result


def _session_rows(db: DuckDBClient, day: date, symbols: list[str]) -> list[dict]:
    if not symbols:
        return []
    ph = ",".join(["?"] * len(symbols))
    return db.fetchall_dicts(
        f"""SELECT UPPER(symbol) AS sym, name, close, pct_chg, vol
            FROM screener_daily_snapshot WHERE trade_date=? AND UPPER(symbol) IN ({ph})""",
        [day, *symbols],
    )


def compute_snapshot_vol_mult_map(
    db: DuckDBClient, trade_date: str, symbols: list[str], *, now_cn: datetime | None = None
) -> dict[str, float]:
    """No amount proxy, missing-session substitution or old ratio for an active rule."""
    clean = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    try:
        day = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        return {}
    return _volume_multiples(db, day, _session_rows(db, day, clean), now_cn)


def verified_marks(db: DuckDBClient, symbols: list[str], at: datetime) -> dict[str, dict]:
    """A partial update supplies only its own verified instruments."""
    if not symbols or not in_session(at):
        return {}
    day = at.date().isoformat()
    meta = get_redis_runtime().get_json(f"pgc:screener:last_sync:{day}")
    verified, reason = eligible_batch(day, at, meta)
    if reason or not isinstance(meta, dict):
        return {}
    stamp = datetime.fromtimestamp(float(meta["ts"]), tz=sessions.CN)
    rows = _session_rows(db, at.date(), [s for s in symbols if s in verified])
    multiples = _volume_multiples(db, at.date(), rows, stamp)
    result = {}
    for r in rows:
        sym = r["sym"]
        values = completed.close_fields({**r, "vol_mult_5d": multiples.get(sym)}, at.date())
        if values["price"] is not None:
            result[sym] = {**values, "synced_at": stamp.isoformat(), "name": r.get("name")}
    return result


def display_marks(db: DuckDBClient, symbols: list[str]) -> dict[str, dict]:
    at = sessions.now_cn()
    fresh = verified_marks(db, symbols, at)
    return {**closing_marks(db, [s for s in symbols if s not in fresh], now=at), **fresh}
