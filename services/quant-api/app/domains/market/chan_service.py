"""Read-only multi-period Chan analysis on the same observations as the candle chart."""

from typing import Any
from zlib import adler32

from app.domains.market.chan_schemas import ChanOverlayResponse
from app.domains.market.chart_history import _enrich_ohlc_with_indicators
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


def get_chan_overlay(
    db: DuckDBClient,
    symbol: str,
    period: str = "day",
    range_key: str = "1y",
    adjust: str = "qfq",
    as_of: str | None = None,
) -> ChanOverlayResponse:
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
    snapshot = _visible_snapshot(candles[-len(visible):]) if visible else {}
    return ChanOverlayResponse(**pack, bar_count=len(visible), **snapshot, **result)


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
