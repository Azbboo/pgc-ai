"""Observe today's strategy hits in the standalone worker, independently of arena requests."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from datetime import datetime
from datetime import time as clock_time
from weakref import ReferenceType, WeakKeyDictionary, ref

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.barrage.strategy_signals import publish_intraday_strategy_signals  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.domains.strategy.intraday_timeline import (  # noqa: E402
    MIN_LIVE_BARS,
    apply_intraday_timeline_tick,
    can_enter,
    capture_window,
    opening_ids,
    settle_intraday_timeline_outcomes,
)
from app.domains.strategy.intraday_timeline_store import (  # noqa: E402
    Row,
    live_timeline_rows,
    load_timeline_rows_db,
    load_timeline_state,
    save_timeline_rows_redis,
    upsert_timeline_rows_db,
)
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data  # noqa: E402
from app.domains.strategy.query_service import _scan_strategies  # noqa: E402
from app.domains.strategy.repository import list_strategy_versions, load_market_history_bundle  # noqa: E402
from app.engines.call_auction import format_tail_feature_row  # noqa: E402
from app.engines.strategy_arena import LIVE_STRATEGY_IDS, MarketHistoryBundle  # noqa: E402
from app.infra.redis_client import get_redis_runtime  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.utils.math_safe import safe_float  # noqa: E402

_logger = logging.getLogger(__name__)


@dataclass
class _Session:
    day: str
    history: ReferenceType[MarketHistoryBundle] | None = None
    loaded_at: float = 0.0
    settled: bool = False


_sessions: WeakKeyDictionary[DuckDBClient, _Session] = WeakKeyDictionary()


def _history(db: DuckDBClient, state: _Session) -> MarketHistoryBundle:
    # Every timeline write advances DuckDB's generation. Reuse the repository's one
    # resident graph across ticks, without pinning a second graph during verification.
    bundle = state.history() if state.history else None
    if bundle is None or time.monotonic() - state.loaded_at >= 900:
        del bundle
        bundle = load_market_history_bundle(db, initialize=False, use_cache=True, eval_days=1)
        state.history = ref(bundle)
        state.loaded_at = time.monotonic()
    return bundle


def _auction_inputs(db: DuckDBClient, bundle: MarketHistoryBundle, td: str) -> MarketHistoryBundle:
    # Today's auction can be frozen after history was loaded, or before the
    # screener has a row for today. Reload only this session's three small inputs.
    auctions = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])
    if not auctions:
        return bundle
    frames = db.fetchall_dicts("SELECT * FROM daily_auction_fd_frames WHERE trade_date = ?", [td])
    ticks = db.fetchall_dicts(
        "SELECT * FROM daily_auction_tick_features WHERE trade_date = ? AND tick_count > 0", [td],
    )
    return replace(
        bundle,
        auction_by_date={**bundle.auction_by_date, td: {r["symbol"].upper(): r for r in auctions}},
        fd_frames_by_date={**bundle.fd_frames_by_date, td: {r["symbol"].upper(): r for r in frames}},
        auction_tick_features_by_date={
            **bundle.auction_tick_features_by_date, td: {r["symbol"].upper(): format_tail_feature_row(r) for r in ticks},
        },
    )


def in_broadcast_window(at_dt: datetime) -> bool:
    t = at_dt.time()
    return clock_time(9, 25) <= t <= clock_time(11, 30) or clock_time(13, 0) <= t <= clock_time(15, 0)


def _capture(db: DuckDBClient, settings: Settings, state: _Session, now: datetime | None) -> Row:
    base = _history(db, state)
    observed = now or sessions.now_cn()
    td, at = observed.date().isoformat(), observed.strftime("%H:%M")
    if td != state.day or not capture_window(at):
        return {"skipped": True, "reason": "outside_window"}
    opening: dict[str, Row] | None = {} if at <= "09:35" else None
    live, meta, _ = overlay_live_intraday_data(
        base, settings=settings, force_refresh=False, now_cn=observed, opening_quotes=opening, timeline_capture=True,
        realtime=now is None,
    )
    received = now or sessions.now_cn()
    at = received.strftime("%H:%M")
    if received.date() != observed.date() or not capture_window(at):
        return {"skipped": True, "reason": "outside_window"}
    # A limits-only observation cannot supply a new candle.
    day_bars = live.bars_by_date.get(td)
    if not meta["is_live"] or td not in live.date_to_idx:
        return {"skipped": True, "reason": "no_live_snapshot"}
    if day_bars is base.bars_by_date.get(td):
        day_bars = []
    bars = {
        b["symbol"].upper(): b for b in day_bars or []
        if b.get("symbol") and b.get("trade_date", td) == td and safe_float(b.get("close")) > 0
    }
    if at < "09:30" and opening:
        bars = {**opening, **bars}
        live = replace(live, bars_by_date={**live.bars_by_date, td: list(bars.values())})
    if len(bars) < MIN_LIVE_BARS:
        return {"skipped": True, "reason": "insufficient_bars"}
    if at <= "09:35":
        live = _auction_inputs(db, live, td)
    versions = {v["strategy_id"]: v for v in list_strategy_versions(db, status_filter="ACTIVE")
                if v["status"] == "ACTIVE" and v["strategy_id"] in LIVE_STRATEGY_IDS}
    auctions = opening_ids(versions)
    ids = {sid for sid in versions if can_enter(sid, at, auctions)}
    from app.domains.strategy.score_inputs import with_history

    eligible = {sid: version for sid, version in versions.items() if sid in ids}
    picks = _scan_strategies(with_history(db, live, td, eligible), eligible, td, strategy_ids=ids) if ids else {}
    # Freeze the archive before the upsert so this minute's new hits stay distinguishable.
    persisted = live_timeline_rows(load_timeline_rows_db(db, td))
    prev_rows = load_timeline_state(db, settings, td, persisted_rows=persisted)
    bars_map = {**(opening or {}), **bars}
    result = apply_intraday_timeline_tick(
        prev_rows, trade_date=td, tick_hhmm=at,
        bars_map=bars_map, limits_map=live.limits_by_date.get(td, {}),
        picks_by_sid=picks, auctions=auctions,
    )
    if result["skipped"]:
        return {"skipped": True}
    rows = result["rows"]
    saved = upsert_timeline_rows_db(db, rows)
    published = 0
    if saved:
        save_timeline_rows_redis(settings, td, rows)
    if saved and in_broadcast_window(received):
        try:
            published = publish_intraday_strategy_signals(
                db, get_redis_runtime(settings), trade_date=td, prev_rows=prev_rows,
                next_rows=rows, picks_by_sid=picks, bars_map=bars_map, persisted_prev_rows=persisted,
            )["published"]
        except Exception as exc:
            _logger.warning("Strategy barrage publication failed (%s)", type(exc).__name__)
    return {
        "skipped": False, "tick_hhmm": at, "trade_date": td, "saved": saved,
        "signals_published": published,
    }


def settle_once(db: DuckDBClient, settings: Settings, *, now_cn: datetime | None = None) -> Row:
    """Isolate timeline failures from verification and one-shot market jobs."""
    try:
        return settle_intraday_timeline_outcomes(db, settings, now_cn=now_cn)
    except Exception as exc:
        _logger.warning("Intraday settlement failed (%s)", type(exc).__name__)
        return {"skipped": True, "reason": "settlement_error"}


def run_intraday_timeline_tick(db: DuckDBClient, settings: Settings, *, now_cn: datetime | None = None) -> Row:
    try:
        if now_cn is not None and now_cn.tzinfo:
            now_cn = now_cn.astimezone(sessions.CN)
        now = now_cn or sessions.now_cn()
        td = now.date().isoformat()
        at = now.strftime("%H:%M")
        if db.read_only or not sessions.session_day(now.date()):
            return {"skipped": True, "reason": "unavailable"}
        state = _sessions.get(db)
        if state is None or state.day != td:
            state = _sessions[db] = _Session(td)
        if at >= "15:02" and not state.settled:
            result = settle_once(db, settings, now_cn=now)
            state.settled = not result.get("skipped")
            return result
        if not capture_window(at):
            return {"skipped": True, "reason": "outside_window"}
        if not settings.has_meoz_api_key():
            return {"skipped": True, "reason": "no_live_feed"}
        return _capture(db, settings, state, now_cn)
    except Exception as exc:
        _logger.warning("Intraday observation skipped (%s)", type(exc).__name__)
        return {"skipped": True, "reason": "capture_error"}
