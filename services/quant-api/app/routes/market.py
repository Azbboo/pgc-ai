"""Full-Market 5,000+ A-Share Search, Universal Multi-Period & Multi-Range K-Line, Index History, Auction & Limit-Up Radar routes."""

from __future__ import annotations

import time
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.auth.security import AuthUser, get_current_user, require_admin
from app.config import Settings, get_settings
from app.connectors.meoz_live_enrichment import fetch_minute_emotion_curve_live
from app.domains.admin.command_results import finish_manual
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.market.broken_board_rebound import get_broken_board_auction_scan
from app.domains.market.chan_refresh_guard import (
    ChanRefreshInvalidSymbolError,
    ChanRefreshRateLimitError,
)
from app.domains.market.chan_schemas import ChanOverlayResponse
from app.domains.market.chan_service import get_chan_overlay
from app.domains.market.directory_service import (
    get_latest_real_trade_date,
    get_stock_directory_count,
)
from app.domains.market.fundamentals_checklist import get_stock_fundamentals_checklist
from app.domains.market.fundamentals_schemas import StockFundamentalsResponse
from app.domains.market.live_enrichment_schemas import (
    EmotionMinutePoint,
    EmotionMinuteResponse,
    StockLiveEnrichmentResponse,
    ThemeHotLiveResponse,
)
from app.domains.market.live_enrichment_service import (
    get_stock_live_enrichment,
    get_theme_hot_live,
)
from app.domains.market.live_enrichment_validators import parse_query_iso_date
from app.domains.market.replay import ReplayQuery, ReplayWindow, replay_window
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.services.creative_analytics_service import (
    get_drill_pack,
    get_stock_kline_markers,
)
from app.services.market_data_service import (
    get_auction_scan,
    get_limit_radar,
    get_real_index_history,
    get_universal_kline,
    search_full_market,
    sync_full_ashare_directory,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/search")
def market_search(
    q: str = Query(default="", max_length=64),
    limit: int = Query(default=20, ge=1, le=50),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    """Search across all 5,660+ listed A-shares by code, Chinese name, or pinyin initials (cnspell)."""
    return search_full_market(db, q=q, limit=limit)


@router.get("/replay")
def market_replay(
    request: Request,
    response: Response,
    query: Annotated[ReplayQuery, Query()],
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ReplayWindow:
    """按交易日对齐观察池的历史原价快照。无有效收盘的交易日保留空位。"""
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise HTTPException(422, "观察池、天数和截止日期各限填写一次")
    response.headers["Cache-Control"] = "private, no-store"
    return replay_window(db, query, demo=settings.allow_market_demo_seed())


@router.post("/sync-directory")
def market_sync_directory(
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings), "sync_directory")
        res: dict[str, Any] = {
            "status": "queued",
            "queued": True,
            "source": "worker_queue",
            "action": "sync_directory",
            "count": get_stock_directory_count(db),
            "command": cmd,
            "message": "已通知后台同步服务更新证券目录",
        }
    else:
        res = sync_full_ashare_directory(db)
    finish_manual(get_redis_runtime(settings), "sync_directory", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="market_sync_trigger",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="stock_directory",
        resource_id="full_ashare",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={},
        after=res,
    )
    return res


@router.get("/kline/{symbol}")
def market_kline(
    symbol: str,
    period: str = Query(default="day", pattern="^(intraday|day|week|month)$"),
    range: str = Query(default="1y", pattern="^(6m|1y|3y|all)$"),
    adjust: str = Query(default="qfq", pattern="^(qfq|none)$"),
    refresh: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return multi-year daily / weekly / monthly K-line + MA5/10/20/60 + MACD + Chip Distribution for ANY stock or index."""
    return get_universal_kline(
        db,
        symbol=symbol,
        period=period,
        range_key=range,
        force_refresh=refresh,
        adjust=adjust,
    )


@router.get(
    "/kline/{symbol}/chan",
    response_model=ChanOverlayResponse,
    responses={
        429: {
            "description": "刷新过于频繁，请按 Retry-After 秒后重试",
            "headers": {
                "Retry-After": {
                    "description": "允许再次强制刷新的等待秒数（正整数）",
                    "schema": {"type": "integer", "minimum": 1},
                }
            },
        }
    },
)
def market_chan(
    symbol: str,
    period: Literal["day", "week", "month"] = "day",
    range: Literal["6m", "1y", "3y", "all"] = "1y",
    adjust: Literal["qfq", "none"] = "qfq",
    as_of: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    refresh: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
) -> ChanOverlayResponse:
    if as_of:
        try:
            date.fromisoformat(as_of)
        except ValueError as exc:
            raise HTTPException(422, "截止日期无效") from exc
    try:
        return get_chan_overlay(db, symbol, period, range, adjust, as_of, refresh=refresh)
    except ChanRefreshInvalidSymbolError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ChanRefreshRateLimitError as exc:
        raise HTTPException(
            429,
            detail=exc.detail,
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


@router.get("/fundamentals/{symbol}", response_model=StockFundamentalsResponse)
def market_stock_fundamentals(
    symbol: str,
    trade_date: str | None = Query(default=None),
    as_of: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StockFundamentalsResponse:
    """Return ST/suspend/pricelimit risk flags, core financial metrics, chip holders, 5d flow & deterministic checklist."""
    return get_stock_fundamentals_checklist(
        db,
        symbol,
        trade_date=trade_date,
        as_of=as_of,
        settings=settings,
    )


@router.get("/emotion-minute", response_model=EmotionMinuteResponse)
def market_emotion_minute(
    trade_date: str | None = Query(default=None),
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EmotionMinuteResponse:
    """Return minute-level A-share market emotion curve from MeoZ Flagship (`emoindic_minute`)."""
    parsed = parse_query_iso_date(trade_date, "交易日期")
    td = parsed.isoformat() if parsed is not None else get_latest_real_trade_date(settings, db=db)
    curve = fetch_minute_emotion_curve_live(td, settings=settings)
    points = []
    for pt in curve:
        try:
            points.append(EmotionMinutePoint.model_validate(pt, strict=True))
        except (TypeError, ValueError, OverflowError):
            continue
    return EmotionMinuteResponse(trade_date=td, points=points, count=len(points))


@router.get("/enrichment/{symbol}", response_model=StockLiveEnrichmentResponse)
def market_stock_enrichment(
    symbol: str,
    as_of: str | None = Query(default=None),
    qa_limit: int = Query(default=15, ge=1, le=50),
    ex_limit: int = Query(default=10, ge=1, le=30),
    _user: AuthUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> StockLiveEnrichmentResponse:
    """Return read-only top-10 float holders, interactive Q&A, and ex-rights records with strict as_of causality."""
    return get_stock_live_enrichment(
        symbol,
        as_of=as_of,
        qa_limit=qa_limit,
        ex_limit=ex_limit,
        settings=settings,
    )


@router.get("/themes/hot-live", response_model=ThemeHotLiveResponse)
def market_themes_hot_live(
    as_of: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ThemeHotLiveResponse:
    """Return live intraday hot theme rankings (`theme_hot_kp`); strictly disabled for historical dates."""
    return get_theme_hot_live(
        as_of=as_of,
        limit=limit,
        db=db,
        settings=settings,
    )


@router.get("/index-history")
def market_index_history(
    days: int = Query(default=60, ge=10, le=250),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return 20 / 60 / 120+ trading days of real A-share major index history (上证 / 创业板 / 科创50)."""
    return get_real_index_history(db, days=days)


@router.get("/auction-scan")
def market_auction_scan(db: DuckDBClient = Depends(get_db)) -> list[dict[str, Any]]:
    return get_auction_scan(db)


@router.get("/broken-board-auction")
def market_broken_board_auction(
    mode: str = Query(default="selected", pattern="^(selected|all)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """09:25 Broken-Board Next-Day Red-Open Weak-to-Strong Scanner (selected high-win-rate vs all red opens)."""
    return get_broken_board_auction_scan(db, mode=mode)


@router.get("/limit-radar")
def market_limit_radar(db: DuckDBClient = Depends(get_db)) -> list[dict[str, Any]]:
    return get_limit_radar(db)


@router.get("/kline-markers/{symbol}")
def market_kline_markers(
    symbol: str,
    range: str = Query(default="1y", pattern="^(6m|1y|3y|all)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return real K-line DNA markers (涨停/炸板/真席买/游资出) aligned to candle dates."""
    return get_stock_kline_markers(db, symbol=symbol, range_key=range)


@router.get("/drill-pack")
def market_drill_pack(
    symbol: str | None = Query(default=None),
    mode: str = Query(default="random", pattern="^(random|target)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return real historical K-line window for A-share T+1 blind trading drill."""
    return get_drill_pack(db, symbol=symbol, mode=mode)
