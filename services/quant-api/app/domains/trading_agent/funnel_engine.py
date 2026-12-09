"""4-Stage Hybrid Stock-Picking & Judgment Funnel fused with Layer-1 Hard-Risk Gate.

Stage 1: Deduplicated L1/L2/L3 intel collection (via collector_service)
Stage 2: Catalyst extraction & Atlas 20-track + Stock Dictionary mapping
Stage 3: Deterministic Quant & Risk Verification (K-line, MA, chip peak, LHB, crowding,
         10D/30D anomaly redline, 688/300 non-metaphysics guard, ARB_01~05 gate)
Stage 4: Evidence-chain bull/bear synthesis via fast/reasoning LLM (with Engine B fallback)
         Strict invariant: LLM can NEVER bypass Layer-1 hard vetoes or invent fake prices/codes.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any

import certifi
import httpx

from app.config import Settings
from app.connectors.research_sources.base import RawIntelRecord, evaluate_materiality
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.market.emotion_service import get_latest_market_emotion
from app.domains.trading_agent.mapper_service import enrich_item_mappings, map_text_to_atlas_tracks
from app.domains.trading_agent.personas_loader import (
    evaluate_hard_risk_gate,
    normalize_emotion_stage,
    normalize_index_regime,
)
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.unified_selection import evaluate_unified_stock
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.services.intel_service import get_stock_intel_dossier
from app.services.llm_config_service import resolve_llm_for_tier
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

_STYLE_LABELS: dict[str, str] = {
    "short_mainline": "短线主线与分歧低吸",
    "trend_leader": "趋势中军波段",
    "event_lurk": "公告与事件潜伏",
}


def get_current_market_gate(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    capital_tier: str = "MID",
    max_single_pos_pct: float = 25.0,
) -> dict[str, Any]:
    """Compute today's deterministic Layer-1 Market Regime & Arbitration Gate snapshot."""
    single_emo = get_latest_market_emotion(db, trade_date=trade_date)
    if single_emo.get("source_mode") == "emoindic_daily" and single_emo.get("trade_date"):
        zt_cnt = int(single_emo.get("zt_cnt") or 0)
        dt_cnt = int(single_emo.get("dt_cnt") or 0)
        break_rate = safe_float(single_emo.get("break_rate"), 0.0)
        stage = normalize_emotion_stage(
            str(single_emo.get("stage_label") or single_emo.get("emotion_stage") or ""),
            zt_cnt=zt_cnt,
            dt_cnt=dt_cnt,
            break_rate=break_rate,
        )
        idx_regime = str(single_emo.get("index_regime") or "NEUTRAL")
        gate = evaluate_hard_risk_gate(
            emotion_stage=stage,
            index_regime=idx_regime,
            capital_tier=capital_tier,
            max_single_pos_pct=max_single_pos_pct,
            zt_cnt=zt_cnt,
            dt_cnt=dt_cnt,
            break_rate=break_rate,
        )
        gate["zt_cnt"] = zt_cnt
        gate["dt_cnt"] = dt_cnt
        gate["break_rate"] = round(break_rate, 1)
        gate["trade_date"] = str(single_emo["trade_date"])
        return gate

    try:
        panoramic = get_hotmoney_panoramic_review(db, trade_date=trade_date)
    except Exception:
        panoramic = {}

    emotion_hdr = panoramic.get("emotion_header") or {}
    pulse_metrics = emotion_hdr.get("pulse_metrics") or {}
    stage_meta = panoramic.get("stage_meta") or {}
    pulse = panoramic.get("pulse") or {}

    raw_stage = str(
        emotion_hdr.get("stage_label")
        or stage_meta.get("label")
        or stage_meta.get("stage")
        or ""
    )
    zt_cnt = int(
        pulse_metrics.get("zt_count")
        or pulse.get("zt_cnt")
        or pulse.get("limit_up_count")
        or 0
    )
    dt_cnt = int(
        pulse_metrics.get("dt_count")
        or pulse.get("dt_cnt")
        or pulse.get("limit_down_count")
        or 0
    )
    break_rate = safe_float(
        pulse_metrics.get("break_rate_pct")
        or pulse.get("break_rate")
        or pulse.get("zb_rate"),
        0.0,
    )
    sh_pct = safe_float(pulse.get("sh_pct"), 0.0)
    cy_pct = safe_float(pulse.get("cy_pct"), 0.0)

    resolved_td = str(panoramic.get("trade_date") or trade_date or _latest_db_trade_date(db))
    # Supplement index pct & fallback pulse counts directly from market_pulse_daily
    try:
        mp_row = db.fetchone_dict(
            """
            SELECT sh_pct, cy_pct, limit_up_cnt, limit_down_cnt, seal_rate
            FROM market_pulse_daily
            WHERE CAST(trade_date AS VARCHAR) <= ?
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            [resolved_td[:10]],
        )
        if mp_row:
            if sh_pct == 0.0:
                sh_pct = safe_float(mp_row.get("sh_pct"), 0.0)
            if cy_pct == 0.0:
                cy_pct = safe_float(mp_row.get("cy_pct"), 0.0)
            if zt_cnt == 0:
                zt_cnt = int(safe_float(mp_row.get("limit_up_cnt"), 0))
            if dt_cnt == 0:
                dt_cnt = int(safe_float(mp_row.get("limit_down_cnt"), 0))
            if break_rate == 0.0 and mp_row.get("seal_rate") is not None:
                seal_r = safe_float(mp_row.get("seal_rate"), 75.0)
                break_rate = max(0.0, round(100.0 - seal_r, 1))
    except Exception:
        pass

    stage = normalize_emotion_stage(raw_stage, zt_cnt=zt_cnt, dt_cnt=dt_cnt, break_rate=break_rate)
    idx_regime = normalize_index_regime(sh_pct=sh_pct, cy_pct=cy_pct)
    gate = evaluate_hard_risk_gate(
        emotion_stage=stage,
        index_regime=idx_regime,
        capital_tier=capital_tier,
        max_single_pos_pct=max_single_pos_pct,
        zt_cnt=zt_cnt,
        dt_cnt=dt_cnt,
        break_rate=break_rate,
    )
    if emotion_hdr.get("position_cap_pct") is not None:
        gate["position_cap_pct"] = min(int(gate["position_cap_pct"]), int(safe_float(emotion_hdr.get("position_cap_pct"), 30)))
    gate["zt_cnt"] = zt_cnt
    gate["dt_cnt"] = dt_cnt
    gate["break_rate"] = round(break_rate, 1)
    gate["trade_date"] = resolved_td
    return gate


def _infer_event_type(text: str, category: str) -> str:
    low = text.lower()
    if category == "ANNOUNCEMENT" or any(k in text for k in ("中标", "重大合同", "业绩预增", "回购", "重组")):
        return "公告订单"
    if category == "OVERSEAS" or any(k in low for k in ("nvidia", "nvda", "tesla", "openai", "fed", "海外", "英伟达")):
        return "海外映射"
    if any(k in text for k in ("国务院", "发改委", "工信部", "央行", "政策", "补贴")):
        return "政策催化"
    if any(k in text for k in ("涨价", "缺货", "停产", "提价")):
        return "涨价周期"
    if any(k in text for k in ("减持", "立案", "亏损", "警示函", "停牌")):
        return "利空排雷"
    return "主线题材"


def build_structured_catalysts(
    db: DuckDBClient,
    run_id: str,
    trade_date: str,
    raw_items: list[RawIntelRecord],
    *,
    query: str = "",
    max_catalysts: int = 6,
) -> list[dict[str, Any]]:
    """Stage 2: Cluster raw intel items into structured catalysts with Atlas track/part anchors."""
    buckets: dict[str, dict[str, Any]] = {}

    for rec in raw_items[:45]:
        atlas_matches = map_text_to_atlas_tracks(f"{rec.title} {rec.summary}")
        track_key = str(atlas_matches[0]["track_key"]) if atlas_matches else ""
        part_id = str(atlas_matches[0]["part_id"]) if atlas_matches else ""
        theme_key = track_key or (rec.themes[0] if rec.themes else rec.category)
        is_domestic = rec.category != "OVERSEAS"
        score_syms = [] if not is_domestic else rec.symbols
        imp, _, direction = evaluate_materiality(
            rec.title,
            rec.summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=score_syms,
            atlas_tracks=rec.atlas_tracks,
        )
        if not is_domestic:
            imp = min(imp, 70)

        if theme_key not in buckets:
            buckets[theme_key] = {
                "catalyst_id": f"cat_{uuid.uuid4().hex[:12]}",
                "run_id": run_id,
                "market": "CN_A",
                "trade_date": trade_date,
                "title": rec.title[:140],
                "event_type": _infer_event_type(f"{rec.title} {rec.summary}", rec.category),
                "strength": "HIGH" if imp >= 70 else ("MEDIUM" if imp >= 48 else "LOW"),
                "direction": direction,
                "summary": rec.summary[:500] or rec.title,
                "themes": list(rec.themes),
                "atlas_track_key": track_key,
                "atlas_part_id": part_id,
                "evidence_item_ids": [rec.item_id],
                "candidate_symbols": list(rec.symbols),
                "score": imp,
                "_has_domestic": is_domestic,
            }
        else:
            b = buckets[theme_key]
            # Upgrade overseas-only headline to domestic Chinese catalyst when one joins the bucket
            if is_domestic and not b.get("_has_domestic"):
                b["title"] = rec.title[:140]
                b["summary"] = rec.summary[:500] or rec.title
                b["event_type"] = _infer_event_type(f"{rec.title} {rec.summary}", rec.category)
                b["_has_domestic"] = True
            if rec.item_id not in b["evidence_item_ids"]:
                b["evidence_item_ids"].append(rec.item_id)
            for s in rec.symbols:
                if s not in b["candidate_symbols"]:
                    b["candidate_symbols"].append(s)
            for t in rec.themes:
                if t not in b["themes"]:
                    b["themes"].append(t)
            cap = 95 if b.get("_has_domestic") else 74
            b["score"] = min(cap, max(b["score"], imp) + 5)
            if b["score"] >= 70:
                b["strength"] = "HIGH"

    # If query explicitly maps to an Atlas track or stock not yet in buckets, synthesize focused catalyst
    if query.strip():
        q_syms, q_themes, q_atlas = enrich_item_mappings(db, query, "")
        if q_atlas or q_syms:
            tk = str(q_atlas[0]["track_key"]) if q_atlas else ""
            pid = str(q_atlas[0]["part_id"]) if q_atlas else ""
            bkey = tk or f"query_{query[:16]}"
            if bkey not in buckets:
                buckets[bkey] = {
                    "catalyst_id": f"cat_{uuid.uuid4().hex[:12]}",
                    "run_id": run_id,
                    "market": "CN_A",
                    "trade_date": trade_date,
                    "title": f"定向调研：{query[:100]}",
                    "event_type": _infer_event_type(query, "FLASH"),
                    "strength": "HIGH",
                    "direction": "BULL",
                    "summary": f"围绕「{query[:140]}」检索并映射产业链与核心标的，进入量化硬核核验。",
                    "themes": q_themes or ["定向题材"],
                    "atlas_track_key": tk,
                    "atlas_part_id": pid,
                    "evidence_item_ids": [r.item_id for r in raw_items[:3]],
                    "candidate_symbols": q_syms,
                    "score": 82,
                }
            else:
                b = buckets[bkey]
                b["score"] = min(100, b["score"] + 15)
                b["strength"] = "HIGH"
                for s in q_syms:
                    if s not in b["candidate_symbols"]:
                        b["candidate_symbols"].append(s)

    catalysts = sorted(
        buckets.values(),
        key=lambda x: (
            -(1 if x.get("_has_domestic", True) else 0),
            -int(x["score"]),
            -len(x["candidate_symbols"]),
        ),
    )
    for c in catalysts:
        c.pop("_has_domestic", None)
    return catalysts[:max_catalysts]


def _evaluate_candidate_quant(
    db: DuckDBClient,
    symbol: str,
    catalyst: dict[str, Any],
    *,
    style_mode: str,
    market_gate: dict[str, Any],
    trade_date: str,
) -> dict[str, Any] | None:
    """Stage 3: Deterministic quant verification & Layer-1 hard-risk check for one symbol."""
    sym = normalize_symbol(symbol)
    if not sym:
        return None

    # Whitelist check: prevent hallucinated/unknown tickers
    dir_row = db.fetchone_dict("SELECT symbol, name, industry FROM stock_directory WHERE UPPER(symbol) = ?", [sym.upper()])
    if not dir_row:
        return None

    try:
        kdata = get_universal_kline(db, sym, period="day", range_key="6m")
    except Exception:
        return None

    q = kdata.get("quote") or {}
    bars = kdata.get("bars") or []
    price = safe_float(q.get("price"), 0.0)
    if price <= 0.0:
        return None

    pct_chg = safe_float(q.get("pctChg"), 0.0)
    vol_mult = safe_float(q.get("volMult"), 1.0)
    turnover_yi = safe_float(q.get("turnoverYi"), 0.0)
    ma5 = safe_float(q.get("ma5"), price)
    ma10 = safe_float(q.get("ma10"), price)
    ma20 = safe_float(q.get("ma20"), price)
    ma60 = safe_float(q.get("ma60"), price)
    chip_bins = kdata.get("chip_bins") or []
    peak_chip = safe_float(max(chip_bins, key=lambda b: b.get("weight", 0))["price"], price) if chip_bins else price

    # 5D / 10D return computation (strict zero-div protection)
    ret_5d = safe_pct_change(price, safe_float(bars[-6]["c"], price), 0.0) if len(bars) >= 6 else pct_chg
    ret_10d = safe_pct_change(price, safe_float(bars[-11]["c"], price), 0.0) if len(bars) >= 11 else ret_5d

    # Sector live ZT count
    ind = str(dir_row.get("industry") or kdata.get("industry") or "")
    sec_zt = 0
    latest_lp_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM limit_pool_history") or "")
    if latest_lp_td and ind and ind != "A股个股":
        sec_zt = int(
            db.fetch_scalar(
                """
                SELECT COUNT(*) FROM limit_pool_history lp
                JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
                WHERE lp.trade_date = ? AND lp.limit_type = 'u' AND lp.is_break = FALSE AND d.industry = ?
                """,
                [latest_lp_td, ind],
            )
            or 0
        )

    # Intel dossier (LHB, crowding, anomaly redline)
    try:
        dossier = get_stock_intel_dossier(db, sym)
    except Exception:
        dossier = {}
    lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
    crowd = dossier.get("crowding") or {}
    anom = dossier.get("anomaly") or {}

    crowd_score = int(crowd.get("crowd_score") or 0)
    crowd_label = str(crowd.get("signal_label") or "常态关注")
    lhb_profile = str(lhb_latest.get("seat_profile") or "")
    lhb_net_yi = safe_float(lhb_latest.get("net_yi"), 0.0)
    anomaly_risk = str(anom.get("risk_level") or "SAFE")
    anomaly_room = safe_float(anom.get("room_to_trigger_pct"), 100.0)
    dev_10d = max(ret_10d, safe_float(anom.get("dev_10d_pct"), 0.0))

    # Metaphysics check — strictly excludes 688/300 per AGENTS.md redline #4
    drv = attribute_stock_drivers(
        symbol=sym,
        name=str(dir_row.get("name") or kdata.get("name") or sym),
        has_hard_tech_orders=(sec_zt >= 2 or turnover_yi >= 8.0 or catalyst.get("strength") == "HIGH"),
        consec_boards=0,
    )
    meta_pct = int(getattr(drv, "meta_pct", 0) or (drv.get("meta_pct", 0) if isinstance(drv, dict) else 0))

    # Stock-level Layer-1 hard risk gate
    stock_gate = evaluate_hard_risk_gate(
        emotion_stage=str(market_gate.get("emotion_stage") or "混沌"),
        index_regime=str(market_gate.get("index_regime") or "震荡分化"),
        capital_tier=str(market_gate.get("capital_tier") or "MID"),
        stock_ret_10d=dev_10d,
        anomaly_risk=anomaly_risk,
        anomaly_room_pct=anomaly_room,
        crowd_score=crowd_score,
        crowd_label=crowd_label,
        lhb_profile=lhb_profile,
        zt_cnt=int(market_gate.get("zt_cnt") or 0),
        dt_cnt=int(market_gate.get("dt_cnt") or 0),
        break_rate=safe_float(market_gate.get("break_rate"), 0.0),
    )

    quant_score = 52.0
    bull_points: list[dict[str, Any]] = []
    risk_points: list[str] = list(stock_gate["hard_vetoes"])
    ev_ids = list(catalyst.get("evidence_item_ids") or [])[:4]

    if catalyst.get("direction") == "BEAR":
        quant_score -= 32.0
        risk_points.append(f"命中利空排雷催化：{catalyst.get('title', '')}")
    else:
        bull_points.append(
            {
                "label": f"{catalyst.get('event_type', '主线催化')}驱动",
                "detail": f"{catalyst.get('title', '')}（催化强度：{catalyst.get('strength', 'MEDIUM')}）",
                "evidence_ids": ev_ids,
            }
        )

    # Style-specific quantitative scoring
    if style_mode == "trend_leader":
        if turnover_yi >= 8.0:
            quant_score += 14.0
            bull_points.append({"label": f"容量充沛({turnover_yi:.1f}亿)", "detail": "日成交额具备大资金承接流动性，抗小盘量化收割。", "evidence_ids": []})
        if price >= ma20 >= ma60:
            quant_score += 14.0
            bull_points.append({"label": "中线多头排列", "detail": f"现价稳居20日线({ma20:.2f})与60日线({ma60:.2f})上方，趋势结构完整。", "evidence_ids": []})
        elif price < ma20:
            quant_score -= 12.0
            risk_points.append(f"现价低于20日均线({ma20:.2f})，中线趋势尚未转强")
        if pct_chg >= 5.5 and vol_mult >= 2.2:
            quant_score -= 10.0
            risk_points.append("大容量中军当日放量大涨，遵循只买缩量回踩纪律，严禁脉冲追高")
        if "机构" in lhb_profile or "共振" in lhb_profile:
            quant_score += 12.0
            bull_points.append({"label": lhb_profile, "detail": f"龙虎榜净额 {lhb_net_yi:+.2f} 亿，机构/北向合力承接。", "evidence_ids": []})
    elif style_mode == "event_lurk":
        if catalyst.get("event_type") == "公告订单":
            quant_score += 18.0
            bull_points.append({"label": "正式公告事件落地", "detail": "具备交易所公告/订单硬支撑，逻辑辨识度高。", "evidence_ids": ev_ids})
        if 1.2 <= vol_mult <= 3.2 and -1.0 <= ret_5d <= 15.0:
            quant_score += 14.0
            bull_points.append({"label": f"低位温和启动(量比{vol_mult:.2f})", "detail": f"近5日涨幅 {ret_5d:+.1f}% 未透支，筹码峰位于 {peak_chip:.2f} 元附近。", "evidence_ids": []})
        elif ret_5d > 22.0:
            quant_score -= 15.0
            risk_points.append(f"近5日已大涨 {ret_5d:+.1f}%，事件明牌透支风险偏高")
    else:  # short_mainline (default)
        if sec_zt >= 3:
            quant_score += 14.0
            bull_points.append({"label": f"板块有梯队({sec_zt}家涨停)", "detail": f"所属「{ind}」具备主线活口保护，非孤立独苗。", "evidence_ids": []})
        elif sec_zt == 0 and catalyst.get("strength") != "HIGH":
            quant_score -= 6.0
            risk_points.append("当前板块涨停助攻偏弱，需留意次日板块协同力度")
        if price >= ma5 * 0.985 >= ma10 * 0.97:
            quant_score += 12.0
            bull_points.append({"label": "均线承接扎实", "detail": f"站稳5日线({ma5:.2f})/10日线({ma10:.2f})，具备分歧低吸结构。", "evidence_ids": []})
        elif price < ma10:
            quant_score -= 12.0
            risk_points.append(f"跌破10日均线({ma10:.2f})，防左侧急跌接飞刀")
        if "游资" in lhb_profile or "共振" in lhb_profile:
            quant_score += 12.0
            bull_points.append({"label": lhb_profile, "detail": f"龙虎榜净额 {lhb_net_yi:+.2f} 亿，核心资金合力显著。", "evidence_ids": []})

    if meta_pct >= 65:
        quant_score -= 18.0
        risk_points.append(f"玄学/纯情绪炒作占比偏高({meta_pct}%)，退潮阶段极易失速")

    # Layer-1 hard veto penalties (cannot be bypassed by LLM!)
    has_stock_hard_veto = (
        dev_10d >= 75.0
        or anomaly_risk == "DANGER"
        or anomaly_room <= 15.0
        or crowd_score >= 82
        or "拉萨" in lhb_profile
        or "接盘" in lhb_profile
        or catalyst.get("direction") == "BEAR"
    )
    if has_stock_hard_veto:
        quant_score = min(quant_score - 28.0, 42.0)

    cat_score = float(catalyst.get("score") or 65.0)
    if catalyst.get("direction") == "BEAR":
        cat_score = 20.0
    composite = round(max(0.0, min(100.0, quant_score * 0.6 + cat_score * 0.4)), 1)

    unified = evaluate_unified_stock(
        db,
        sym,
        base_score=composite,
        trade_date=trade_date,
        catalyst_stance=str(catalyst.get("direction") or ""),
    )
    for vr in unified.veto_reasons:
        if vr not in risk_points:
            risk_points.append(vr)
    composite = unified.objective_score
    if not unified.gate_passed:
        has_stock_hard_veto = True
        quant_score = min(quant_score - 28.0, 42.0)

    # Deterministic price anchors (zero-div safe, strictly anchored to real K-line)
    anchor_low = round(min(price, ma5) * 0.985, 2)
    anchor_high = round(max(ma5, min(price * 1.01, ma5 * 1.02)), 2)
    if anchor_high < anchor_low:
        anchor_high = round(anchor_low * 1.02, 2)
    stop_price = round(min(ma10 * 0.96, anchor_low * 0.94), 2)
    if stop_price <= 0 or stop_price >= anchor_low:
        stop_price = round(max(0.01, anchor_low * 0.94), 2)
    target_price = round(price * (1.18 if style_mode == "trend_leader" else 1.15), 2)
    rr_ratio = round(safe_div(target_price - anchor_high, max(anchor_high - stop_price, 0.01), 2.0), 2)

    # Determine final grade under Layer-1 constraints
    if has_stock_hard_veto or not unified.gate_passed or composite < 48.0:
        grade = "AVOID"
    elif composite >= 80.0 and quant_score >= 68.0 and stock_gate["allow_new_buy"] and unified.allow_new_buy:
        grade = "S"
    elif composite >= 64.0:
        grade = "A"
    else:
        grade = "B"

    # Under ARB_01/ARB_02 market lockdown, cap new S auto-sync unless explicitly allowed
    auto_sync_eligible = grade == "S" and bool(stock_gate["allow_new_buy"])

    style_cn = _STYLE_LABELS.get(style_mode, "短线主线与分歧低吸")
    if grade == "AVOID":
        summary = (
            f"【排雷回避】{dir_row['name']} 触发风控红线（{risk_points[0] if risk_points else '量价结构转弱'}），"
            f"在当前「{stock_gate['emotion_stage']}」周期下建议坚决回避，不抄底不追高。"
        )
    else:
        summary = (
            f"【{grade}级 · {style_cn}】受益「{catalyst.get('title', '')[:32]}」，现价 {price:.2f}（{pct_chg:+.2f}%），"
            f"参考低吸区 {anchor_low:.2f}~{anchor_high:.2f}，纪律止损 {stop_price:.2f}（盈亏比 {rr_ratio:.1f}:1）；"
            f"当前天时「{stock_gate['emotion_stage']}」仓位硬顶 {stock_gate['position_cap_pct']}%。"
        )

    return {
        "pick_id": f"pk_{uuid.uuid4().hex[:12]}",
        "catalyst_id": str(catalyst["catalyst_id"]),
        "market": "CN_A",
        "trade_date": trade_date,
        "symbol": sym,
        "name": str(dir_row["name"]),
        "industry": ind,
        "style_mode": style_mode,
        "grade": grade,
        "composite_score": composite,
        "quant_score": round(max(0.0, min(100.0, quant_score)), 1),
        "catalyst_score": round(cat_score, 1),
        "conviction_summary": summary[:580],
        "bull_points": bull_points[:4],
        "risk_counterpoints": list(dict.fromkeys(risk_points))[:4] or ["留意次日早盘竞价承接与板块活口持续性，跌破止损位果断离场"],
        "quant_facts": {
            "price": round(price, 2),
            "pct_chg": round(pct_chg, 2),
            "vol_mult": round(vol_mult, 2),
            "turnover_yi": round(turnover_yi, 2),
            "ma5": round(ma5, 2),
            "ma10": round(ma10, 2),
            "ma20": round(ma20, 2),
            "peak_chip": round(peak_chip, 2),
            "ret_5d": round(ret_5d, 2),
            "ret_10d": round(dev_10d, 2),
            "sec_zt": sec_zt,
            "crowd_score": crowd_score,
            "crowd_label": crowd_label,
            "lhb_profile": lhb_profile,
            "lhb_net_yi": round(lhb_net_yi, 2),
            "anomaly_risk": anomaly_risk,
            "anomaly_room_pct": round(anomaly_room, 1),
            "meta_pct": meta_pct,
            "position_cap_pct": stock_gate["position_cap_pct"],
        },
        "strike_low": anchor_low,
        "strike_high": anchor_high,
        "stop_price": stop_price,
        "target_price": target_price,
        "rr_ratio": rr_ratio,
        "atlas_track_key": str(catalyst.get("atlas_track_key") or ""),
        "atlas_part_id": str(catalyst.get("atlas_part_id") or ""),
        "arbitration_rule_id": str(stock_gate["arbitration_rule_id"]),
        "auto_sync_eligible": auto_sync_eligible,
        "_has_hard_veto": has_stock_hard_veto,
    }


async def _optional_llm_refine_picks(
    db: DuckDBClient,
    picks: list[dict[str, Any]],
    catalysts: list[dict[str, Any]],
    market_gate: dict[str, Any],
    *,
    tier: str = "reasoning",
    user_id: str | None = None,
    settings: Settings | None = None,
) -> tuple[str, str, str | None, str | None]:
    """Stage 4: Structured fact-grounded LLM reasoning (honest fallback, never overrides hard vetoes)."""
    base_url, model, api_key = resolve_llm_for_tier(tier, settings=settings, db=db)
    if not api_key or not picks:
        return "量化规则视图", "ENGINE_B", None, None

    compact_picks = [
        {
            "symbol": p["symbol"],
            "name": p["name"],
            "grade": p["grade"],
            "has_hard_veto": p["_has_hard_veto"],
            "facts": p["quant_facts"],
            "levels": {
                "strike_low": p.get("strike_low"),
                "strike_high": p.get("strike_high"),
                "stop_price": p.get("stop_price"),
                "target_price": p.get("target_price"),
            },
            "risk_triggers": p["risk_counterpoints"][:2],
        }
        for p in picks[:6]
    ]
    compact_cats = [{"title": c["title"], "type": c["event_type"], "strength": c["strength"]} for c in catalysts[:4]]

    sys_prompt = (
        "你是A股实战情报研判与风控主裁。必须严格基于提供的结构化行情/龙虎榜/拥挤度/异动红线事实直接推理，"
        "用纯股民中文写出各标的明确结论（必须含做多理由/触发价位区间/失效止损条件/反方唱空理由），严禁空话套话，"
        "严禁编造价格或代码，严禁把 has_hard_veto=true 的标的改判为 S 或 A。只输出 JSON："
        '{"brief_title":"...","brief_summary":"...","refinements":[{"symbol":"...","summary":"...","extra_risk":"..."}]}'
    )
    user_prompt = json.dumps(
        {
            "market_gate": {
                "emotion_stage": market_gate["emotion_stage"],
                "index_regime": market_gate["index_regime"],
                "position_cap_pct": market_gate["position_cap_pct"],
                "hard_vetoes": market_gate.get("hard_vetoes") or [],
            },
            "catalysts": compact_cats,
            "picks": compact_picks,
        },
        ensure_ascii=False,
    )

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=20.0, verify=certifi.where()) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.25,
                    "max_tokens": 900,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            if resp.status_code != 200:
                return "量化规则视图", "ENGINE_B", None, None
            raw_text = str((((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content")) or "")
    except Exception:
        return "量化规则视图", "ENGINE_B", None, None

    latency_ms = int((time.perf_counter() - t0) * 1000)
    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
    m = re.search(r"\{[\s\S]*\}", clean)
    if not m:
        record_ai_usage_event(
            db, user_id=user_id, agent_role="intel_funnel", engine_mode="量化规则视图", model_name="", status="FALLBACK", latency_ms=latency_ms
        )
        return "量化规则视图", "ENGINE_B", None, None
    try:
        parsed = json.loads(m.group(0))
    except Exception:
        record_ai_usage_event(
            db, user_id=user_id, agent_role="intel_funnel", engine_mode="量化规则视图", model_name="", status="FALLBACK", latency_ms=latency_ms
        )
        return "量化规则视图", "ENGINE_B", None, None

    by_sym = {p["symbol"]: p for p in picks}
    applied_cnt = 0
    for ref in parsed.get("refinements") or []:
        if not isinstance(ref, dict):
            continue
        sym = normalize_symbol(str(ref.get("symbol") or ""))
        target = by_sym.get(sym)
        if not target:
            continue
        new_sum = str(ref.get("summary") or "").strip()
        if new_sum:
            target["conviction_summary"] = new_sum[:580]
            applied_cnt += 1
        extra_risk = str(ref.get("extra_risk") or "").strip()
        if extra_risk and extra_risk not in target["risk_counterpoints"]:
            target["risk_counterpoints"].insert(0, extra_risk[:200])
            applied_cnt += 1

    llm_title = str(parsed.get("brief_title") or "").strip()[:120] or None
    llm_summary = str(parsed.get("brief_summary") or "").strip()[:600] or None
    if applied_cnt == 0 and not llm_summary:
        record_ai_usage_event(
            db, user_id=user_id, agent_role="intel_funnel", engine_mode="量化规则视图", model_name="", status="FALLBACK", latency_ms=latency_ms
        )
        return "量化规则视图", "ENGINE_B", None, None

    record_ai_usage_event(
        db,
        user_id=user_id,
        agent_role="intel_funnel",
        engine_mode=f"大模型({tier})",
        model_name=model,
        status="OK",
        latency_ms=latency_ms,
    )
    return f"大模型证据链研判({model})", tier.upper(), llm_title, llm_summary


async def run_hybrid_funnel(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    raw_items: list[RawIntelRecord],
    style_mode: str = "short_mainline",
    query: str = "",
    capital_tier: str = "MID",
    max_picks: int = 8,
    model_tier: str = "reasoning",
    owner_user_id: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute full 4-stage hybrid funnel and persist `intel_agent_catalysts` + `intel_agent_picks`."""
    market_gate = get_current_market_gate(db, trade_date=trade_date, capital_tier=capital_tier)
    catalysts = build_structured_catalysts(db, run_id, trade_date, raw_items, query=query)

    # Candidate selection: gather unique mapped symbols across catalysts (fallback to top liquid stocks)
    cand_pairs: list[tuple[str, dict[str, Any]]] = []
    seen_syms: set[str] = set()
    for cat in catalysts:
        for sym in cat.get("candidate_symbols") or []:
            norm = normalize_symbol(sym)
            if norm and norm not in seen_syms:
                seen_syms.add(norm)
                cand_pairs.append((norm, cat))

    if not cand_pairs and catalysts:
        top_rows = db.fetchall_dicts(
            "SELECT symbol FROM screener_daily_snapshot ORDER BY trade_date DESC, amount_yi DESC LIMIT 8"
        )
        for r in top_rows:
            norm = normalize_symbol(str(r["symbol"]))
            if norm and norm not in seen_syms:
                seen_syms.add(norm)
                cand_pairs.append((norm, catalysts[0]))

    picks: list[dict[str, Any]] = []
    for sym, cat in cand_pairs[:18]:
        evaluated = _evaluate_candidate_quant(
            db,
            sym,
            cat,
            style_mode=style_mode,
            market_gate=market_gate,
            trade_date=trade_date,
        )
        if evaluated is not None:
            picks.append(evaluated)

    grade_order = {"S": 0, "A": 1, "B": 2, "AVOID": 3}
    picks.sort(key=lambda p: (grade_order.get(p["grade"], 9), -float(p["composite_score"])))
    picks = picks[:max_picks]

    engine_mode, resolved_tier, llm_title, llm_summary = await _optional_llm_refine_picks(
        db,
        picks,
        catalysts,
        market_gate,
        tier=model_tier,
        user_id=owner_user_id or None,
        settings=settings,
    )

    # Persist catalysts & picks
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        td_obj = date.fromisoformat(trade_date[:10])
    except ValueError:
        td_obj = now.date()

    if catalysts:
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_agent_catalysts (
                catalyst_id, run_id, market, trade_date, title, event_type, strength,
                direction, summary, themes_json, atlas_track_key, atlas_part_id,
                evidence_item_ids_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    c["catalyst_id"],
                    run_id,
                    "CN_A",
                    td_obj,
                    c["title"][:160],
                    c["event_type"][:24],
                    c["strength"][:16],
                    c["direction"][:16],
                    c["summary"][:980],
                    json.dumps(c["themes"], ensure_ascii=False),
                    c["atlas_track_key"][:48],
                    c["atlas_part_id"][:48],
                    json.dumps(c["evidence_item_ids"], ensure_ascii=False),
                    now,
                )
                for c in catalysts
            ],
        )

    if picks:
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_agent_picks (
                pick_id, run_id, catalyst_id, market, trade_date, symbol, name, industry,
                style_mode, grade, composite_score, quant_score, catalyst_score,
                conviction_summary, bull_points_json, risk_counterpoints_json, quant_facts_json,
                strike_low, strike_high, stop_price, target_price, rr_ratio,
                atlas_track_key, atlas_part_id, arbitration_rule_id, auto_sync_eligible, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    p["pick_id"],
                    run_id,
                    p["catalyst_id"],
                    p["market"],
                    td_obj,
                    p["symbol"],
                    p["name"],
                    p["industry"],
                    p["style_mode"],
                    p["grade"],
                    p["composite_score"],
                    p["quant_score"],
                    p["catalyst_score"],
                    p["conviction_summary"],
                    json.dumps(p["bull_points"], ensure_ascii=False),
                    json.dumps(p["risk_counterpoints"], ensure_ascii=False),
                    json.dumps(p["quant_facts"], ensure_ascii=False),
                    p["strike_low"],
                    p["strike_high"],
                    p["stop_price"],
                    p["target_price"],
                    p["rr_ratio"],
                    p["atlas_track_key"],
                    p["atlas_part_id"],
                    p["arbitration_rule_id"],
                    bool(p["auto_sync_eligible"]),
                    now,
                )
                for p in picks
            ],
        )

    for p in picks:
        p.pop("_has_hard_veto", None)

    s_cnt = sum(1 for p in picks if p["grade"] == "S")
    a_cnt = sum(1 for p in picks if p["grade"] == "A")
    avoid_cnt = sum(1 for p in picks if p["grade"] == "AVOID")
    top_cat = catalysts[0]["title"] if catalysts else "全市场主线跟踪"
    brief_title = llm_title or f"{trade_date} 情报研判 · {top_cat[:28]}"
    brief_summary = llm_summary or (
        f"当日天时定调「{market_gate['emotion_stage']}」（{market_gate['index_regime']}，仓位硬顶 {market_gate['position_cap_pct']}%）。"
        f"共提炼 {len(catalysts)} 条主线催化，核验输出 S级 {s_cnt} 只、A级 {a_cnt} 只、排雷回避 {avoid_cnt} 只。"
    )

    return {
        "market_gate": market_gate,
        "catalysts": catalysts,
        "picks": picks,
        "engine_mode": engine_mode,
        "model_tier": resolved_tier,
        "brief_title": brief_title,
        "brief_summary": brief_summary,
    }
