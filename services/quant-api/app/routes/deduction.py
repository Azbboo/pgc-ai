"""Post-Market Review Summary, Auction Judge, User-Isolated Risk Book, 5-Slot Tracker & Mirror Ledger routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.review.auction_service import evaluate_auction_scenario
from app.domains.review.daily_summary_service import build_daily_review_summary
from app.domains.review.risk_book_service import (
    load_risk_book,
    save_risk_book,
    settle_slot_to_trade_log,
)
from app.schemas import (
    AuctionJudgeRequest,
    AuctionJudgeResponse,
    ConvertSlotToLogRequest,
    RiskBookPayload,
)
from app.services.creative_analytics_service import get_seat_dossier
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["deduction"])


@router.post("/deduction/auction-judge", response_model=AuctionJudgeResponse)
def auction_judge(body: AuctionJudgeRequest) -> AuctionJudgeResponse:
    """09:25 Call Auction 3-factor deterministic scenario matching (A/B/C)."""
    return evaluate_auction_scenario(body)


@router.get("/user/risk-book")
def get_user_risk_book(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return load_risk_book(db, user.user_id)


@router.put("/user/risk-book")
def update_user_risk_book(
    body: RiskBookPayload,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return save_risk_book(db, user.user_id, body)


@router.post("/user/slots/{slot_idx}/convert-log")
def convert_slot_to_trade_log(
    slot_idx: int,
    body: ConvertSlotToLogRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """One-click settle a tracked conditional slot into the behavioral discipline trade ledger."""
    return settle_slot_to_trade_log(db, user.user_id, slot_idx, body)


@router.get("/review/daily-summary")
def get_daily_review_summary(
    trade_date: str | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Post-Market Daily Review Bundle: Selected-date top themes + user watchlist & research-pool performance."""
    return build_daily_review_summary(
        db,
        trade_date=trade_date,
        user_id=user.user_id if user else "",
    )


@router.get("/review/hotmoney-panoramic")
def get_review_hotmoney_panoramic(
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Veteran Hot-Money Panoramic Post-Market Review (Emotion Cycle / Mainlines / Height / Dragon-Tiger / Noodles / Script)."""
    return get_hotmoney_panoramic_review(db, trade_date=trade_date)


@router.get("/review/seat-dossier")
def get_review_seat_dossier(
    trader: str = Query(..., min_length=1, max_length=64),
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Hot-Money Seat Dossier with multi-day real appearances & next-day open/close premium stats."""
    return get_seat_dossier(db, trader_name=trader, trade_date=trade_date)
