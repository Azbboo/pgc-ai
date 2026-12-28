"""Read-only multi-period Chan analysis on the same observations as the candle chart."""

from typing import Any
from zlib import adler32

from app.domains.market import kline_service
from app.domains.market.chan_refresh_guard import (
    RawChanRefreshSnapshot,
    canonicalize_refresh_symbol,
    get_chan_refresh_guard,
)
from app.domains.market.chan_schemas import ChanOverlayResponse
from app.domains.market.chart_history import _enrich_ohlc_with_indicators
from app.domains.market.directory_service import RANGE_LOOKBACK_DAYS
from app.domains.market.kline_service import load_kline_raw_bars
from app.engines.strategy_arena.chan_overlay import _valid, analyze_chan_overlay
from app.storage.duckdb_client import DuckDBClient


def _visible_snapshot(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Adler-32 over sorted chart prices in cents, mirrored by chanAnchors.ts."""
    rows = _valid([dict(iso=b["iso"], open=b["o"], high=b["h"], low=b["l"], close=b["c"]) for b in candles])
    if not rows:
        return {}
    sequence = "".join(
        f"{b['date']}:{round(b['high'] * 100)}:{round(b['low'] * 100)}:{round(b['close'] * 100)};"
        for b in rows
    )
    last = rows[-1]
    return dict(
        latest_bar_high=last["high"], latest_bar_low=last["low"], latest_bar_close=last["close"],
        visible_price_digest=f"{adler32(sequence.encode()):08x}",
    )


def _fetch_refresh_qfq_factors(snapshot: RawChanRefreshSnapshot) -> dict[str, float]:
    cfg = kline_service.get_settings()
    if (
        not snapshot.raw_bars
        or snapshot.symbol in kline_service._KNOWN_INDEX_NAMES
        or not cfg.has_meoz_api_key()
    ):
        return {}
    factor_start = min(kline_service.CHAN_FIXED_START.isoformat(), str(snapshot.raw_bars[0]["iso"])[:10])
    return kline_service.fetch_adj_factors(snapshot.symbol, factor_start, settings=cfg, cache_writes=False)


def _materialize_refresh_pack(
    snapshot: RawChanRefreshSnapshot,
    range_key: str,
    adjust: str,
    factors: dict[str, float],
) -> dict[str, Any]:
    r_key = range_key if range_key in RANGE_LOOKBACK_DAYS else "1y"
    adjust_norm = "none" if adjust == "none" else "qfq"
    raw_bars = [dict(bar) for bar in snapshot.raw_bars]
    adj_applied = False
    if raw_bars and adjust_norm == "qfq" and factors and snapshot.symbol not in kline_service._KNOWN_INDEX_NAMES:
        try:
            original = raw_bars
            raw_bars, adj_applied = kline_service.apply_qfq_adjustment(original, factors)
            if adj_applied and r_key != "all":
                start = len(raw_bars) - len(kline_service.visible_range(raw_bars, r_key))
                adj_applied = any(
                    original[i][field] != raw_bars[i][field]
                    for i in range(start, len(raw_bars))
                    for field in ("open", "high", "low", "close")
                )
        except Exception:
            adj_applied = False
    return dict(
        symbol=snapshot.symbol,
        code=snapshot.code,
        name=snapshot.name,
        industry=snapshot.industry,
        period=snapshot.period,
        range=r_key,
        adjust_mode=adjust_norm,
        adj_applied=adj_applied,
        data_origin=snapshot.data_origin if raw_bars else "unavailable",
        fetched_at=snapshot.fetched_at,
        is_closed_final=snapshot.is_closed_final,
        stale_reason=snapshot.stale_reason,
        latest_trade_date=str(raw_bars[-1]["iso"])[:10] if raw_bars else None,
        raw_bars=raw_bars,
        visible_bars=kline_service.visible_range(raw_bars, r_key),
    )


def get_chan_overlay(
    db: DuckDBClient,
    symbol: str,
    period: str = "day",
    range_key: str = "1y",
    adjust: str = "qfq",
    as_of: str | None = None,
    *,
    refresh: bool = False,
) -> ChanOverlayResponse:
    if refresh and not as_of:
        canonical = canonicalize_refresh_symbol(symbol)
        period_norm = period if period in ("day", "week", "month") else "day"
        adjust_norm = "none" if adjust == "none" else "qfq"
        snapshot, factors = get_chan_refresh_guard().execute(
            canonical,
            period_norm,
            lambda: load_kline_raw_bars(
                db,
                canonical,
                period_norm,
                "all",
                adjust="none",
                stable_history=True,
                cache_writes=False,
                force_refresh=True,
            ),
            needs_factors=(adjust_norm == "qfq"),
            fetch_factors=_fetch_refresh_qfq_factors,
        )
        pack = _materialize_refresh_pack(snapshot, range_key, adjust_norm, factors)
    else:
        pack = load_kline_raw_bars(
            db, symbol, period, range_key, adjust=adjust, as_of=as_of, stable_history=True, cache_writes=False
        )
    bars, visible = pack.pop("raw_bars"), pack.pop("visible_bars")
    # Use the chart's exact displayed extrema, retaining unrounded closes for histogram areas.
    candles = _enrich_ohlc_with_indicators(bars)
    aligned = [
        dict(b, open=c["o"], high=c["h"], low=c["l"], close=b["close"] if c["c"] > 0 else 0)
        for b, c in zip(bars, candles, strict=True)
    ]
    start = visible[0]["iso"] if visible else None
    result = analyze_chan_overlay(aligned, visible_start_date=start)
    snapshot_meta = _visible_snapshot(candles[-len(visible):]) if visible else {}
    return ChanOverlayResponse(**pack, bar_count=len(visible), **snapshot_meta, **result)


def compact_chan(data: dict[str, Any], period: str, adjust: str, applied: bool) -> dict[str, Any]:
    def latest(key: str, fields: str):
        return {k: data[key][-1][k] for k in fields.split()} if data[key] else None

    return dict(
        period=period,
        adjust_mode=adjust,
        adj_applied=applied,
        latest_pivot=latest("pivots", "start_date end_date zd zg is_confirmed is_extending"),
        latest_signal=latest(
            "signals", "anchor_date confirmed_date label_cn price invalidation_price reason_cn"
        ),
        latest_divergence=latest("divergence_pairs", "start_date end_date kind area_shrink_pct"),
        anchors=data["anchors"],
        overlay_summary_cn=data["summary_cn"],
        watch_note_cn=data["watch_note_cn"],
    )
