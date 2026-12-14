"""Layer 1 Differentiated Dual-Track Hard Risk Gate for UnifiedSelectionEngine (ADR-006 / ADR-007).

Track differentiation:
- SHORT_TERM: preserves existing `ebb`/`ice` short-term iron gate, regulatory anomaly redline,
  and Lasa seat veto; fundamental risks surface as warning badges without blocking speculative plays.
- TREND_ROTATION: exempts pure short-term `ebb` blanket veto so high-to-low rotations into
  counter-trend emerging sectors (e.g., 大消费 / 红利) are NOT mis-killed; governs via broad-index
  MA20 regime + sector counter-trend RS, and enforces Layer-1 hard veto on official ST, suspension,
  earnings loss / severe drop forecast (<= -50%), and major reduction/investigation notices.
"""

from __future__ import annotations

import json
from typing import Any

from app.domains.echelon.safety_space_service import compute_single_stock_safety
from app.domains.market.emotion_cycle import EMOTION_CAP_MAP as _STAGE_CAP
from app.domains.market.emotion_service import get_latest_market_emotion
from app.engines.unified_selection.models import Layer1GateResult
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_SEVERE_FORECAST_TYPES = ("首亏", "续亏", "略减", "预减", "不确定")
_SEVERE_RISK_KEYWORDS = ("减持", "立案", "退市", "停牌核查", "警示函", "违约", "ST")


def _extract_fundamental_flags(fund_row: dict[str, Any] | None) -> list[str]:
    """Extract human-readable Chinese fundamental risk tags from `stock_fundamental_risk`."""
    if not fund_row:
        return []
    flags: list[str] = []
    if bool(fund_row.get("is_st_official")):
        flags.append("官方ST风险警示")
    if bool(fund_row.get("is_suspended")):
        flags.append("停牌状态不可交易")

    ft = str(fund_row.get("forecast_type") or "").strip()
    fmin = fund_row.get("forecast_profit_min_pct")
    if ft in ("首亏", "续亏"):
        flags.append(f"业绩预告{ft}")
    elif ft in _SEVERE_FORECAST_TYPES and fmin is not None and safe_float(fmin, 0.0) <= -50.0:
        flags.append(f"业绩大幅预减({safe_float(fmin):.0f}%)")

    raw_tags = fund_row.get("risk_tags")
    if raw_tags is None:
        try:
            parsed = json.loads(str(fund_row.get("risk_tags_json") or "[]"))
            raw_tags = parsed if isinstance(parsed, list) else []
        except Exception:
            raw_tags = []
    matched_tags = [
        str(t).strip()
        for t in (raw_tags or [])
        if str(t).strip() and any(kw in str(t) for kw in _SEVERE_RISK_KEYWORDS)
    ]
    if bool(fund_row.get("major_risk_flag")):
        if matched_tags:
            flags.append(f"重大公告雷区({matched_tags[0]})")
        elif not flags:
            flags.append("重大公告风险预警")
    elif matched_tags:
        flags.append(f"公告警示({matched_tags[0]})")

    return list(dict.fromkeys(flags))


def _load_fundamental_risk_row(db: DuckDBClient, sym: str, td: str) -> dict[str, Any] | None:
    if not td:
        return None
    try:
        return db.fetchone_dict(
            """
            SELECT forecast_type, forecast_profit_min_pct, is_st_official, is_suspended,
                   major_risk_flag, risk_tags_json
            FROM stock_fundamental_risk
            WHERE UPPER(symbol) = ? AND as_of_date <= ?
            ORDER BY as_of_date DESC LIMIT 1
            """,
            [sym, td],
        )
    except Exception:
        return None


def _load_benchmark_regime(db: DuckDBClient, td: str) -> dict[str, dict[str, Any]]:
    if not td:
        return {}
    try:
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol, close, ma20, pct_chg
            FROM index_benchmark_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM index_benchmark_daily WHERE trade_date <= ?)
              AND UPPER(symbol) IN ('000300.SH', '000905.SH')
            """,
            [td],
        )
        return {str(r["symbol"]).upper(): r for r in rows}
    except Exception:
        return {}


def evaluate_layer1_gate(
    db: DuckDBClient,
    symbol: str,
    *,
    base_score: float,
    trade_date: str | None = None,
    catalyst_stance: str = "",
    strategy_track: str = "SHORT_TERM",
    emotion_ctx: dict[str, Any] | None = None,
    anomaly_ctx: dict[str, Any] | None = None,
    lhb_ctx: dict[str, Any] | None = None,
    fundamental_risk_ctx: dict[str, Any] | None = None,
    benchmark_ctx: dict[str, dict[str, Any]] | None = None,
    sector_ctx: dict[str, Any] | None = None,
) -> Layer1GateResult:
    """Compute deterministic Layer-1 hard-risk gate & veto reasons differentiated by `strategy_track`."""
    sym = str(symbol or "").upper()
    track = "TREND_ROTATION" if str(strategy_track or "").upper() == "TREND_ROTATION" else "SHORT_TERM"

    emo = emotion_ctx or get_latest_market_emotion(db, trade_date=trade_date)
    td = str(trade_date or emo.get("trade_date") or "")[:10]
    stage = str(emo.get("emotion_stage") or "unknown")
    emo_score = int(emo["emotion_score"]) if emo.get("emotion_score") is not None else None
    idx_regime = str(emo.get("index_regime") or "NEUTRAL")

    # Anomaly safety space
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

    fund_row = fundamental_risk_ctx if fundamental_risk_ctx is not None else _load_fundamental_risk_row(db, sym, td)
    fund_flags = _extract_fundamental_flags(fund_row)

    veto_reasons: list[str] = []
    sector_countertrend_exempt = False

    if risk_level == "DANGER" or dev_10d >= 75.0 or room_pct <= 15.0:
        veto_reasons.append(f"触及异动监管红线(10日偏离{dev_10d:.1f}% / 余量{room_pct:.1f}%)")
    if lhb_is_lasa:
        veto_reasons.append(f"龙虎榜筹码风控否决({lhb_profile})")
    if str(catalyst_stance or "").upper() == "BEAR":
        veto_reasons.append("触发重大利空催化否决")

    if track == "TREND_ROTATION":
        # Trend track hard-vetoes fundamental mines (ST/suspend/loss forecast/major reduction)
        for ff in fund_flags:
            veto_reasons.append(f"趋势轨排雷拦截：{ff}")

        # Broad-index MA20 regime + super-sector counter-trend RS governs trend track instead of short-term ebb
        bench = benchmark_ctx if benchmark_ctx is not None else _load_benchmark_regime(db, td)
        hs300 = bench.get("000300.SH") or {}
        csi500 = bench.get("000905.SH") or {}
        hs300_below = safe_float(hs300.get("ma20")) > 0 and safe_float(hs300.get("close")) < safe_float(hs300.get("ma20"))
        csi500_below = safe_float(csi500.get("ma20")) > 0 and safe_float(csi500.get("close")) < safe_float(csi500.get("ma20"))
        dual_index_weak = hs300_below and csi500_below

        sec = sector_ctx or {}
        sec_stage = str(sec.get("lifecycle_stage") or "NEUTRAL").upper()
        sec_rs1 = safe_float(sec.get("rs_1d_pct"), 0.0)
        sec_rs5 = safe_float(sec.get("rs_5d_pct"), 0.0)
        sec_countertrend_strong = (
            sec_stage in ("EMERGING", "FERMENTING")
            or sec_rs1 >= 0.8
            or sec_rs5 >= 1.5
        )

        if stage in ("ebb", "ice") and sec_countertrend_strong:
            sector_countertrend_exempt = True
            cap = max(45, _STAGE_CAP.get(stage, 45))
            allow_new_buy = True
        elif dual_index_weak and not sec_countertrend_strong:
            cap = 20
            allow_new_buy = False
            veto_reasons.append("宽基双破20日线且板块走弱：趋势轨降仓防守")
        elif idx_regime == "BEAR" and not sec_countertrend_strong:
            cap = 25
            allow_new_buy = False
        else:
            cap = max(45, _STAGE_CAP.get(stage, 55))
            allow_new_buy = True
    else:
        # Short-term track preserves exact ADR-006 iron gate
        cap = _STAGE_CAP.get(stage, 0)
        allow_new_buy = stage in _STAGE_CAP and stage != "ebb"
        if idx_regime == "BEAR":
            cap = min(cap, 25)
            if stage in ("ebb", "ice"):
                allow_new_buy = False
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
        strategy_track=track,
        fundamental_warnings=fund_flags,
        sector_countertrend_exempt=sector_countertrend_exempt,
    )
