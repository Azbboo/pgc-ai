"""Layer 1 Hard Risk Gate for UnifiedSelectionEngine (ADR-006)."""

from __future__ import annotations

from typing import Any

from app.domains.echelon.safety_space_service import compute_single_stock_safety
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.unified_selection.models import Layer1GateResult
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_STAGE_CAP = {
    "ebb": 15,
    "ice": 20,
    "diverge": 40,
    "climax": 45,
    "start": 50,
    "ferment": 70,
}


def evaluate_layer1_gate(
    db: DuckDBClient,
    symbol: str,
    *,
    base_score: float,
    trade_date: str | None = None,
    catalyst_stance: str = "",
    emotion_ctx: dict[str, Any] | None = None,
    anomaly_ctx: dict[str, Any] | None = None,
    lhb_ctx: dict[str, Any] | None = None,
) -> Layer1GateResult:
    """Compute deterministic Layer-1 hard-risk gate & veto reasons."""
    sym = str(symbol or "").upper()
    emo = emotion_ctx or get_latest_market_emotion(db, trade_date=trade_date)
    td = str(trade_date or emo.get("trade_date") or "")[:10]
    stage = str(emo.get("emotion_stage") or "ferment")
    emo_score = int(emo.get("emotion_score") or 50)
    idx_regime = str(emo.get("index_regime") or "NEUTRAL")

    cap = _STAGE_CAP.get(stage, 50)
    allow_new_buy = stage != "ebb"
    if idx_regime == "BEAR":
        cap = min(cap, 25)
        if stage in ("ebb", "ice"):
            allow_new_buy = False

    # Anomaly safety space: preloaded map -> compute_single_stock_safety -> intel_anomaly_watch fallback
    anom_row: dict[str, Any] | None = anomaly_ctx
    if anom_row is None:
        try:
            safety = compute_single_stock_safety(db, sym, trade_date=td or None)
            anom_row = safety.get("row") if isinstance(safety, dict) else None
        except Exception:
            anom_row = None
    if anom_row is None and td:
        anom_row = db.fetchone_dict(
            """
            SELECT risk_level, dev_10d_pct, room_to_trigger_pct
            FROM intel_anomaly_watch
            WHERE UPPER(symbol) = ? AND trade_date <= ?
            ORDER BY trade_date DESC LIMIT 1
            """,
            [sym, td],
        )

    risk_level = str((anom_row or {}).get("risk_level") or "SAFE").upper()
    dev_10d = round(safe_float((anom_row or {}).get("dev_10d_pct"), 0.0), 2)
    room_pct = round(safe_float((anom_row or {}).get("room_to_trigger_pct"), 100.0), 2)

    lhb_row = lhb_ctx
    if lhb_row is None and td:
        lhb_row = db.fetchone_dict(
            """
            SELECT seat_profile, net_yi
            FROM intel_lhb_summary
            WHERE UPPER(symbol) = ? AND trade_date <= ?
            ORDER BY trade_date DESC LIMIT 1
            """,
            [sym, td],
        )
    lhb_profile = str((lhb_row or {}).get("seat_profile") or "")
    lhb_is_lasa = ("拉萨" in lhb_profile) or ("接盘" in lhb_profile) or ("套壳" in lhb_profile)

    veto_reasons: list[str] = []
    if risk_level == "DANGER" or dev_10d >= 75.0 or room_pct <= 15.0:
        veto_reasons.append(f"触及异动监管红线(10日偏离{dev_10d:.1f}% / 余量{room_pct:.1f}%)")
    if lhb_is_lasa:
        veto_reasons.append(f"龙虎榜筹码风控否决({lhb_profile})")
    if str(catalyst_stance or "").upper() == "BEAR":
        veto_reasons.append("触发重大利空催化否决")
    if stage == "ebb" and (lhb_is_lasa or risk_level in ("DANGER", "WATCH") or base_score < 75.0):
        veto_reasons.append("退潮期防守铁闸：非极强前排禁止新开仓")

    return Layer1GateResult(
        gate_passed=(len(veto_reasons) == 0),
        allow_new_buy=allow_new_buy and (len(veto_reasons) == 0),
        position_cap_pct=cap,
        emotion_stage=stage,
        emotion_score=emo_score,
        index_regime=idx_regime,
        anomaly_risk=risk_level,
        dev_10d_pct=dev_10d,
        room_to_trigger_pct=room_pct,
        lhb_profile=lhb_profile,
        veto_reasons=veto_reasons,
    )
