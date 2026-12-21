"""Seat 02 (题材) Sector Anomaly Radar, Intraday Seesaw & 20x6 Rotation Matrix routes."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.domains.cross_market.schemas import CrossMarketResponse
from app.domains.cross_market.service import cross_market
from app.domains.sector import response_schemas as responses
from app.domains.sector.audit import Level, audit
from app.domains.sector.connections import lookup
from app.domains.sector.history_service import (
    get_mainlines_compare_payload,
    get_sector_history_payload,
)
from app.domains.sector.peers import PeerHistory, peer_history
from app.domains.sector.radar_service import (
    get_dual_engine_sector_board,
    get_sector_constituents,
)
from app.domains.sector.style import MarketStyle
from app.domains.sector.style_market import market_style
from app.domains.theme.anomalies_service import get_theme_anomalies_payload
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/themes", tags=["themes"])


@router.get("/anomalies")
def get_theme_anomalies(
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    kind: str = Query(default="ALL", pattern="^(ALL|IGNITE|BLEED|LAGGARD|ROTATION)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_theme_anomalies_payload(db, trade_date=trade_date, kind=kind)


@router.get("/resonance")
def get_theme_resonance_board(
    level: str = Query(default="CONCEPT", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    sort_by: str = Query(
        default="resonance",
        pattern="^(resonance|pct_1d|rs_5d|rs_20d|mf_net|intraday|red_ratio|vol_ratio|amount)$",
    ),
    stage: str = Query(default="ALL", pattern="^(ALL|EMERGING|FERMENTING|CROWDED|NEUTRAL)$"),
    q: str = Query(default="", max_length=64),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    limit: int = Query(default=40, ge=5, le=120),
    include_members: bool = Query(default=False),
    as_of: date | None = Query(default=None, description="Latest available date on or before this day"),
    track: str | None = Query(default=None, pattern="^(all|short|trend|emerging|confirmed|rotation|crowded)$"),
    offset: int = Query(default=0, ge=0, le=100000),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_dual_engine_sector_board(
        db,
        level=level,
        trade_date=trade_date,
        sort_by=sort_by,
        stage_filter=stage,
        q=q,
        track=track,
        include_members=include_members,
        as_of=as_of.isoformat() if as_of else None,
        limit=limit,
        offset=offset,
    )


@router.get("/resonance/{sector_code}/members")
def get_theme_resonance_members(
    sector_code: str,
    level: str = Query(default="CONCEPT", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    limit: int = Query(default=60, ge=5, le=120),
    offset: int = Query(default=0, ge=0, le=100000),
    peers: str | None = Query(default=None, max_length=39,
        pattern=r"^[0-9]{6}\.(SH|SZ|BJ)(,[0-9]{6}\.(SH|SZ|BJ)){0,3}$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_sector_constituents(
        db,
        sector_code,
        focus=peers.split(",") if peers else None,
        level=level,
        trade_date=trade_date,
        limit=limit,
        offset=offset,
    )


@router.get("/resonance/{sector_code}/history")
def get_theme_resonance_history(
    sector_code: str,
    level: str = Query(default="CONCEPT", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    days: int = Query(default=20, ge=5, le=90),
    intraday: bool = Query(default=True),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_sector_history_payload(
        db,
        sector_code,
        level=level,
        days=days,
        intraday=intraday,
        trade_date=trade_date,
    )


@router.get("/mainlines/compare")
def get_theme_mainlines_compare(
    level: str = Query(default="CONCEPT", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    days: int = Query(default=20, ge=5, le=60),
    top_n: int = Query(default=6, ge=3, le=8),
    intraday: bool = Query(default=False),
    selected: str | None = Query(default=None, max_length=96),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_mainlines_compare_payload(
        db,
        level=level,
        days=days,
        intraday=intraday,
        top_n=top_n,
        selected=selected,
        trade_date=trade_date,
    )


@router.get("/decision", response_model=responses.SectorAudit, response_model_exclude_unset=True)
def sector_audit(
    level: Level, trade_date: date, sector_code: str = Query(min_length=1, max_length=96),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return audit(db, level, sector_code, trade_date)


@router.get("/peers")
def compare_constituents(
    level: Level, trade_date: date, sector_code: str = Query(min_length=1, max_length=96),
    symbols: str = Query(max_length=39, pattern=r"^[0-9]{6}\.(SH|SZ|BJ)(,[0-9]{6}\.(SH|SZ|BJ)){1,3}$"),
    window: int = Query(default=20, ge=0, le=60),
    db: DuckDBClient = Depends(get_db),
) -> PeerHistory:
    return peer_history(db, level, sector_code, trade_date, symbols.split(","), window)


@router.get("/connections", response_model=responses.SectorConnectionPage, response_model_exclude_unset=True)
def sector_connections(
    level: Level, trade_date: date, sector_code: str = Query(min_length=1, max_length=96),
    category: Level | None = None, q: str = Query(default="", max_length=64),
    offset: int = Query(default=0, ge=0, le=100000), db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return lookup(db, level, sector_code, trade_date, category=category, query=q, offset=offset)


@router.get("/style")
def style_at_day(trade_date: date, db: DuckDBClient = Depends(get_db)) -> MarketStyle:
    return market_style(db, trade_date)


@router.get("/cross-market")
def get_cross_market(
    trade_date: date | None = None, as_of: date | None = None, include_members: bool = False,
    db: DuckDBClient = Depends(get_db),
) -> CrossMarketResponse:
    return CrossMarketResponse.model_validate(cross_market(db, trade_date, as_of, include_members))
