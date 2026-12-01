"""Compatibility facade re-exporting app.domains.review.panoramic symbols."""

from __future__ import annotations

from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.helpers import (
    STAGE_META,
    _classify_seat,
    _compute_day_temp_and_stage,
    _load_hotmoney_seat_dict,
    _norm_seat_name,
)
from app.domains.review.panoramic.ladder_and_noodles import _compute_ladder_gaps
from app.domains.review.panoramic.service import get_hotmoney_panoramic_review

__all__ = [
    "STAGE_META",
    "_build_dragon_tiger_section",
    "_classify_seat",
    "_compute_day_temp_and_stage",
    "_compute_ladder_gaps",
    "_load_hotmoney_seat_dict",
    "_norm_seat_name",
    "get_hotmoney_panoramic_review",
]
