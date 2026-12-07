"""Multi-source public intelligence collectors & pluggable web search adapters (ADR-004)."""

from app.connectors.research_sources.base import (
    RawIntelRecord,
    compute_content_hash,
    evaluate_materiality,
    make_item_id,
)
from app.connectors.research_sources.public_feeds import collect_public_feeds
from app.connectors.research_sources.web_search import (
    get_redacted_search_config,
    search_web_intel,
    set_search_config,
)

__all__ = [
    "RawIntelRecord",
    "collect_public_feeds",
    "compute_content_hash",
    "evaluate_materiality",
    "get_redacted_search_config",
    "make_item_id",
    "search_web_intel",
    "set_search_config",
]
