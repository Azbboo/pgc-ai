"""Compatibility facade re-exporting app.domains.intel clip services."""

from __future__ import annotations

from app.domains.intel.clip_service import (
    delete_clip,
    get_author_scorecard,
    list_clips,
    parse_and_save_clip,
)

__all__ = ["delete_clip", "get_author_scorecard", "list_clips", "parse_and_save_clip"]
