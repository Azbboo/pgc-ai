"""Dual-engine A-share sector taxonomy, super-sector rollup & resonance domain."""

from __future__ import annotations

from app.domains.sector.super_sectors import (
    CURATED_SECTOR_ETFS,
    SUPER_SECTORS,
    SuperSectorSpec,
    normalize_theme_key,
    resolve_super_sector_for_industry,
    resolve_super_sector_for_theme_name,
)

__all__ = [
    "CURATED_SECTOR_ETFS",
    "SUPER_SECTORS",
    "SuperSectorSpec",
    "normalize_theme_key",
    "resolve_super_sector_for_industry",
    "resolve_super_sector_for_theme_name",
]
