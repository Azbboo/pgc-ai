"""Strongly typed dataclasses for ADR-006 UnifiedSelectionEngine."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Layer1GateResult:
    """Layer 1 hard risk gate output (market emotion + dual-index + safety space + LHB + catalyst)."""

    gate_passed: bool
    allow_new_buy: bool
    position_cap_pct: int
    emotion_stage: str
    emotion_score: int | None
    index_regime: str
    anomaly_risk: str
    dev_10d_pct: float
    room_to_trigger_pct: float
    lhb_profile: str
    veto_reasons: list[str] = field(default_factory=list)
    strategy_track: str = "SHORT_TERM"
    fundamental_warnings: list[str] = field(default_factory=list)
    sector_countertrend_exempt: bool = False


@dataclass(frozen=True)
class Layer2ObjectiveBreakdown:
    """Layer 2 strictly backtestable objective adjustments (never mutated by Layer 3)."""

    theme_flow_bonus: float = 0.0
    lhb_winrate_bonus: float = 0.0
    inst_northbound_bonus: float = 0.0
    capital_etf_bonus: float = 0.0
    sector_resonance_bonus: float = 0.0
    matched_super_sector: str = ""
    matched_theme_names: list[str] = field(default_factory=list)
    matched_traders: list[str] = field(default_factory=list)
    lhb_auth_badge: str = ""


@dataclass(frozen=True)
class Layer3OverlaySummary:
    """Layer 3 live-only & tenant-isolated personalization overlay (zero backtest pollution)."""

    catalyst_tags: list[str] = field(default_factory=list)
    kol_consensus_badge: str = ""
    personal_memory_alerts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class UnifiedSelectionVerdict:
    """Single-source verdict shared across screener, strategy arena, research pool, and agent funnel."""

    symbol: str
    trade_date: str
    base_score: float
    objective_score: float
    final_grade: str  # S | A | B | AVOID
    gate_passed: bool
    allow_new_buy: bool
    position_cap_pct: int
    veto_reasons: list[str] = field(default_factory=list)
    layer1: Layer1GateResult | None = None
    layer2: Layer2ObjectiveBreakdown = field(default_factory=Layer2ObjectiveBreakdown)
    layer3: Layer3OverlaySummary = field(default_factory=Layer3OverlaySummary)
    warnings: list[str] = field(default_factory=list)
    strategy_track: str = "SHORT_TERM"
    fundamental_warnings: list[str] = field(default_factory=list)
