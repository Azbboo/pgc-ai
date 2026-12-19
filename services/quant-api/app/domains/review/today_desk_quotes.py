"""Read the published market picture without initiating a fetch or writing to shared caches."""

from datetime import UTC, date, datetime, time

from fastapi import HTTPException

from app.config import get_settings
from app.domains.auction import hot_cache
from app.domains.market import freshness, marks, sessions
from app.engines.call_auction import evaluate_seal_state
from app.engines.call_auction.tail_guard import compute_tail_score_adjustment, format_tail_feature_row
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import has_match, value_of


def price(raw: object) -> float | None:
    n = value_of(raw)
    return n if n and n > 0 else None


def distance(current: float, base: float) -> float | None:
    pct = value_of((current / base - 1) * 100) if base else None
    return round(pct, 2) if pct is not None else None


def trigger(row: dict, *, auction_only: bool = False) -> dict:
    current = price(row.get("m_price" if auction_only else "cur_price"))
    low, high, stop, target = (price(row.get(k)) for k in ("low", "high", "stop", "target"))
    delta = None
    if not current:
        key, label = "waiting", "待出价"
    elif not any((low, high, stop, target)):
        key, label = "unpriced", "待设价位"
    elif stop and current <= stop:
        key, label, delta = "defense", "跌破防守", distance(current, stop)
    elif target and current >= target:
        key, label, delta = "target", "触及目标", distance(current, target)
    elif low and current < low:
        key, label, delta = "below", "低于买区", distance(current, low)
    elif high and current > high:
        key, label, delta = "above", "高于买区", distance(current, high)
    elif low or high:
        key, label, delta = "inside", "落入买区", 0.0
    else:
        key, label = "inside", "未触及防守或目标"
    return {"trigger_position": key, "trigger_label": label, "dist_to_trigger_pct": delta}


def target_day(db: DuckDBClient, at: datetime, day: date | None) -> date:
    today = at.date()
    if day and day > today:
        raise HTTPException(422, "请选择今天或此前的交易日")
    if day or sessions.session_day(today):
        return day or today
    previous = sessions.prior_session(today.isoformat())
    if previous:
        return date.fromisoformat(previous)
    observed = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_auction WHERE trade_date < ?", [today])
    if not observed:
        raise HTTPException(422, "暂无可核对的交易日")
    return observed


def phase_label(day: date, at: datetime) -> tuple[str, str]:
    if day != at.date():
        return "AFTER_MARKET", "历史回看"
    if not sessions.session_day(day):
        return "AFTER_MARKET", "当日开市状态待核"
    if at.time() < time(9, 15):
        return "PRE_0915", "盘前准备"
    if at.time() < time(9, 20):
        return "CANCELABLE_0915_0920", "竞价试盘"
    if at.time() < time(9, 25):
        return "PREVIEW_0920_0925", "竞价未定格"
    if at.time() < time(15, 5):
        return "FROZEN_0925", "09:25 竞价核对"
    return "AFTER_MARKET", "盘后核对"


def _auctions(db: DuckDBClient, td: str, symbols: list[str], at: datetime) -> dict[str, dict]:
    hot = hot_cache.load_hot_auction_matrix(get_settings(), td)
    matches = {}
    if hot and hot.get("trade_date") == td and hot_cache.visible_at(hot, at):
        for item in [*hot["candidates"], *hot["bellwethers"]]:
            sym = item["symbol"].upper()
            if (
                sym in symbols
                and price(item.get("m_price"))
                and value_of(item.get("auc_pct_chg")) is not None
            ):
                matches.setdefault(sym, item)
    missing = [s for s in symbols if s not in matches]
    if not missing:
        return matches
    ph = ",".join("?" for _ in missing)
    params = [td, *missing]

    def read(table: str) -> dict[str, dict]:
        rows = db.fetchall_dicts(
            f"SELECT * FROM {table} WHERE trade_date=? AND UPPER(symbol) IN ({ph})", params
        )
        return {r["symbol"].upper(): r for r in rows}

    seals = read("daily_auction_fd_frames")
    tails = read("daily_auction_tick_features")
    for sym, row in read("daily_auction").items():
        if not has_match(row):
            continue
        frame = seals.get(sym, {})
        seal = frame.get("seal_state")
        if frame and seal in ("none", None):
            a, b = (value_of(frame.get(k)) or 0 for k in ("ztwme_0920", "ztwme_0925"))
            if a > 0 or b > 0:
                seal = evaluate_seal_state(a, b)[0]
        tick = tails.get(sym, {})
        tail = format_tail_feature_row(tick) if (tick.get("tick_count") or 0) > 0 else {}
        matches[sym] = {
            **row,
            **tail,
            "seal_state": seal,
            "auc_amt_yi": round(row["auc_amt"] / 1e8, 4),
            "tail_hard_block": compute_tail_score_adjustment(tail)[1],
        }
    return matches


def _receipt_matches(db: DuckDBClient, td: str, meta: dict, accepted: int) -> bool:
    """The worker can announce a batch before the API receives the file containing it."""
    meta_rid = meta.get("receipt_id")
    if not isinstance(meta_rid, str) or not meta_rid.strip():
        meta_rid = None
    meta_ts = value_of(meta.get("ts"))
    if meta_rid is None and meta_ts is None:
        return False

    receipts = db.fetchall_tuples(
        """SELECT receipt_id, requested_at FROM market_feed_receipts
           WHERE trade_date=? AND is_close=TRUE AND accepted=?""",
        [td, accepted],
    )
    for rid, requested_at in receipts:
        if meta_rid is not None and rid != meta_rid:
            continue
        if meta_ts is None:
            return True  # The receipt ID alone uniquely identifies this batch.
        try:
            if isinstance(requested_at, str):
                requested_at = datetime.fromisoformat(requested_at)
            if not isinstance(requested_at, datetime):
                continue
            utc = requested_at.astimezone(UTC) if requested_at.tzinfo else requested_at.replace(tzinfo=UTC)
            if abs(utc.timestamp() - meta_ts) <= 1e-3:
                return True
        except (ValueError, OverflowError, OSError):
            continue
    return False


def _settled_symbols(db: DuckDBClient, td: str, symbols: list[str], at: datetime) -> list[str]:
    """Snapshot rows survive empty and partial batches, including overnight."""
    meta = marks.get_redis_runtime().get_json(f"pgc:screener:last_sync:{td}")
    if isinstance(meta, dict) and meta.get("trade_date") == td:
        verified = meta.get("verified_symbols")
        if meta.get("is_closed_final") is not True or not isinstance(verified, list):
            return []
        settled = {s.upper() for s in verified if isinstance(s, str) and s.strip()}
        if not settled or not _receipt_matches(db, td, meta, len(settled)):
            return []
        return [s for s in symbols if s in settled]
    if td >= at.date().isoformat():
        return []

    receipts = db.fetchall_tuples(
        "SELECT is_close, accepted FROM market_feed_receipts WHERE trade_date=?", [td]
    )
    if not receipts:  # Historical backfills predate batch receipts.
        return symbols
    largest_close = max((count for final, count in receipts if final), default=0)
    if largest_close <= 0:
        return []
    if any(not final and count > 0 for final, count in receipts):
        total = db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date=?", [td])
        if largest_close < total:
            return []
    return symbols


def _closing(db: DuckDBClient, td: str, symbols: list[str], at: datetime) -> dict[str, dict]:
    result = {}
    settled = _settled_symbols(db, td, symbols, at)
    for table, eligible in (("screener_daily_snapshot", settled), ("daily_quotes", symbols)):
        pending = [s for s in eligible if s not in result]
        if not pending:
            continue
        ph = ",".join("?" for _ in pending)
        for r in db.fetchall_dicts(
            f"SELECT symbol,close,pct_chg FROM {table} WHERE trade_date=? AND UPPER(symbol) IN ({ph})",
            [td, *pending],
        ):
            if price(r["close"]):
                result[r["symbol"].upper()] = {"price": r["close"], "chg": r["pct_chg"]}
    return result


def _usable_hot_quote(auc: dict, day: date, at: datetime, closed: bool) -> bool:
    if auc.get("trade_date", day.isoformat()) != day.isoformat():
        return False
    if closed:
        return auc.get("quote_status") == "CLOSED"
    if day != at.date() or auc.get("quote_status") != "SNAPSHOT" or not freshness.in_session(at):
        return False
    # The auction matrix freeze or AI revision is not an observation of the live price.
    raw = auc.get("synced_at") or auc.get("quote_time")
    if not isinstance(raw, str):
        return False
    try:
        stamp = (
            datetime.fromisoformat(raw) if "-" in raw[:10] else datetime.combine(day, time.fromisoformat(raw))
        )
        stamp = stamp.astimezone(sessions.CN) if stamp.tzinfo else stamp.replace(tzinfo=sessions.CN)
    except (ValueError, OverflowError):
        return False
    return (
        stamp.date() == day
        and freshness.in_session(stamp)
        and 0 <= (at - stamp).total_seconds() <= freshness.MAX_SYNC_AGE_SECONDS
    )


def hydrate(db: DuckDBClient, rows: dict[str, dict], day: date, at: datetime) -> None:
    if not rows:
        return
    symbols = list(rows)
    td = day.isoformat()
    matched = _auctions(db, td, symbols, at) if day <= sessions.opening_limit(at) else {}
    ph = ",".join("?" for _ in symbols)
    for stock in db.fetchall_dicts(
        f"SELECT symbol,name,industry FROM stock_directory WHERE UPPER(symbol) IN ({ph})", symbols
    ):
        row = rows[stock["symbol"].upper()]
        row.update(name=stock["name"] or row["name"], industry=stock["industry"] or "")
    closed = day <= sessions.closed_through(at)
    pre = day == at.date() and at.time() < time(9, 30)
    quotes = (
        _closing(db, td, symbols, at) if closed else ({} if pre else marks.verified_marks(db, symbols, at))
    )
    for sym, row in rows.items():
        auc = matched.get(sym, {})
        mp = price(auc.get("m_price"))
        q = quotes.get(sym, {})
        cp = price(q.get("price"))
        pct = value_of(q.get("chg"))
        status = "PRE_OPEN" if pre else ("CLOSED" if closed else "SNAPSHOT")
        after = None
        if not pre and not cp and price(auc.get("cur_price")) and _usable_hot_quote(auc, day, at, closed):
            cp = price(auc["cur_price"])
            pct = value_of(auc.get("cur_pct_chg"))
            status = auc.get("quote_status") or status
            after = value_of(auc.get("after_auc_pct"))
        row.update(
            m_price=mp,
            auc_pct_chg=value_of(auc.get("auc_pct_chg")),
            auc_amt_yi=value_of(auc.get("auc_amt_yi")),
            auc_vol_ratio=value_of(auc.get("auc_vol_ratio")),
            seal_state=auc.get("seal_state"),
            tail_pattern=auc.get("tail_pattern") or None,
            tail_label=auc.get("tail_label") or None,
            tail_summary=auc.get("tail_summary") or None,
            tail_hard_block=bool(auc.get("tail_hard_block")),
            auction_warning=bool(
                auc.get("tail_hard_block")
                or auc.get("chg_risk_flag")
                or auc.get("kp_nuke_flag")
                or auc.get("tail_pattern") in ("MILD_FADE", "SEVERE_DUMP")
                or (value_of(auc.get("auc_pct_chg")) or 0) >= 6
            ),
            cur_price=cp,
            cur_pct_chg=pct if cp else None,
            quote_status=status,
            after_auc_pct=after if after is not None else (distance(cp, mp) if cp and mp else None),
        )
        row.update(trigger(row, auction_only=pre and at.time() >= time(9, 25)))
