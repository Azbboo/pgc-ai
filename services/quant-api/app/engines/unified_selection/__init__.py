"""ADR-006 Unified 3-Layer Selection & Risk-Gate Engine."""

from app.engines.unified_selection.engine import evaluate_unified_batch, evaluate_unified_stock
from app.engines.unified_selection.gate import evaluate_layer1_gate
from app.engines.unified_selection.models import (
    Layer1GateResult,
    Layer2ObjectiveBreakdown,
    Layer3OverlaySummary,
    UnifiedSelectionVerdict,
)

__all__ = [
    "Layer1GateResult",
    "Layer2ObjectiveBreakdown",
    "Layer3OverlaySummary",
    "UnifiedSelectionVerdict",
    "evaluate_layer1_gate",
    "evaluate_unified_batch",
    "evaluate_unified_stock",
]
