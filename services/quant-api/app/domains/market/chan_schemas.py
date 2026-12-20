"""Dated annotations, independent of frontend chart coordinates."""

from typing import Literal

from pydantic import BaseModel, FiniteFloat


class _Span(BaseModel):
    start_date: str
    end_date: str
    clipped_left: bool


class ChanStrokeItem(_Span):
    valid_start_index: int
    valid_end_index: int
    direction: Literal["up", "down"]
    start_idx: int
    end_idx: int
    start_price: FiniteFloat
    end_price: FiniteFloat
    high: FiniteFloat
    low: FiniteFloat
    is_developing: bool
    is_confirmed: bool
    confirmed_index: int | None
    confirmed_date: str | None
    macd_area: FiniteFloat


class ChanPivotItem(_Span):
    valid_start_index: int
    valid_end_index: int
    pivot_id: str
    start_index: int
    end_index: int
    start_stroke: int
    end_stroke: int
    zd: FiniteFloat
    zg: FiniteFloat
    dd: FiniteFloat
    gg: FiniteFloat
    stroke_count: int
    is_confirmed: bool
    is_extending: bool
    closed_by_stroke: int | None


class ChanSignalItem(BaseModel):
    signal_id: str
    kind: Literal["buy1", "buy2", "buy3", "sell1", "sell2", "sell3"]
    side: Literal["buy", "sell"]
    label_cn: str
    anchor_date: str
    anchor_index: int
    confirmed_date: str
    confirmed_index: int
    price: FiniteFloat
    invalidation_price: FiniteFloat
    reason_cn: str
    invalidation_cn: str
    pivot_id: str
    divergence_pair_id: str | None
    area_shrink_pct: FiniteFloat | None


class ChanFractalItem(BaseModel):
    kind: Literal["top", "bottom"]
    anchor_date: str
    anchor_index: int
    price: FiniteFloat
    is_confirmed: bool


class ChanDivergencePairItem(_Span):
    pair_id: str
    signal_id: str
    kind: Literal["bullish", "bearish"]
    first_end_date: str
    second_start_date: str
    first_area: FiniteFloat
    second_area: FiniteFloat
    area_shrink_pct: FiniteFloat


class ChanChartAnchorItem(BaseModel):
    kind: Literal["pivot", "signal", "stroke"]
    label_cn: str
    start_date: str
    end_date: str
    price_low: FiniteFloat
    price_high: FiniteFloat
    signal_id: str | None


class ChanOverlayResponse(BaseModel):
    symbol: str
    name: str
    industry: str
    period: Literal["day", "week", "month"]
    range: Literal["6m", "1y", "3y", "all"]
    adjust_mode: Literal["qfq", "none"]
    adj_applied: bool
    latest_trade_date: str | None
    data_origin: Literal["live", "cached", "offline", "unavailable"]
    stale_reason: str | None
    bar_count: int
    latest_bar_high: FiniteFloat | None = None
    latest_bar_low: FiniteFloat | None = None
    latest_bar_close: FiniteFloat | None = None
    visible_price_digest: str | None = None
    strokes: list[ChanStrokeItem]
    pivots: list[ChanPivotItem]
    signals: list[ChanSignalItem]
    fractals: list[ChanFractalItem]
    divergence_pairs: list[ChanDivergencePairItem]
    anchors: list[ChanChartAnchorItem]
    summary_cn: str
    watch_note_cn: str
