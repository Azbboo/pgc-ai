"""Intraday Sector Anomaly 3-Way Classifier Engine (docs/03 §3).

Classifies intraday sector pulses into:
  - IGNITE: 09:25 <= t <= 11:15, 5m speed >= 1.8%, early front-runner limit-up
  - BLEED:  mainline tech gain >= 2.0% while crowd/meta sector drops <= -3.0% in 15m window
  - LAGGARD: t >= 14:00 AND market_advancers > 4000 (climax passive follow-up trap)
  - ROTATION: regular rotation event
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.utils.math_safe import safe_float

AnomalyKind = Literal["IGNITE", "BLEED", "LAGGARD", "ROTATION"]


@dataclass
class AnomalyClassification:
    kind: AnomalyKind
    label: str
    risk_directive: str


def _parse_hhmm(time_str: str) -> int:
    """Convert 'HH:MM' to minutes since midnight; returns -1 on invalid input."""
    try:
        parts = time_str.strip().split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return -1


def classify_sector_anomaly(
    *,
    event_time: str,
    speed_5m_pct: float = 0.0,
    sector_gain_pct: float = 0.0,
    has_early_leader_seal: bool = False,
    mainline_tech_gain_pct: float = 0.0,
    window_15m_drop_pct: float = 0.0,
    is_meta_or_crowd_sector: bool = False,
    market_advancers: int = 2500,
) -> AnomalyClassification:
    """Deterministically classify an intraday sector anomaly strictly per Quant Spec §3."""
    mins = _parse_hhmm(event_time)
    spd = safe_float(speed_5m_pct, 0.0)
    tech_gain = safe_float(mainline_tech_gain_pct, 0.0)
    drop_15m = safe_float(window_15m_drop_pct, 0.0)
    adv = int(market_advancers or 0)

    # 1. BLEED: Mainline siphon bleeding dive (highest risk alert)
    if tech_gain >= 2.0 and drop_15m <= -3.0 and (is_meta_or_crowd_sector or sector_gain_pct < 0):
        return AnomalyClassification(
            kind="BLEED",
            label="主线虹吸抽血跳水",
            risk_directive="跷跷板抽血警报：资金向硬科技回流，严禁抄底被抽血玄学/抱团高标",
        )

    # 2. IGNITE: Morning first-mover ignition (09:25 ~ 11:15)
    if (9 * 60 + 25) <= mins <= (11 * 60 + 15) and spd >= 1.8 and has_early_leader_seal:
        return AnomalyClassification(
            kind="IGNITE",
            label="早盘先手点火",
            risk_directive="主动进攻主线确认：锁定早盘先手龙一及核心容量中军回踩买点",
        )

    # 3. LAGGARD: Afternoon climax passive follow-up (>= 14:00 & advancers > 4000)
    if mins >= (14 * 60) and adv > 4000:
        return AnomalyClassification(
            kind="LAGGARD",
            label="午后被动跟风补涨",
            risk_directive="情绪高潮后排陷阱：次日高分化低开风险区，严格禁止追涨",
        )

    return AnomalyClassification(
        kind="ROTATION",
        label="盘中常态轮动",
        risk_directive="观察持续性与封单强度，未达主线点火阈值前不主动追高",
    )
