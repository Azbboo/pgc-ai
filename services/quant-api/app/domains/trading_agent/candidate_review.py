"""Require dated prices and separate incomplete observations from genuine zeros."""

from __future__ import annotations

import uuid
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.market.tradability import TRADABLE_SQL
from app.domains.trading_agent.personas_loader import with_stock_limits
from app.domains.trading_agent.pick_ranking import (
    DIP,
    LATENT,
    RELAY,
    TREND,
    breakout_ceiling,
    is_quasi_watch,
    setup_fields,
)
from app.domains.trading_agent.stock_evidence import price_evidence
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.unified_selection import evaluate_unified_stock
from app.services.intel_service import get_stock_intel_dossier
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

_STYLE_LABELS: dict[str, str] = {
    "short_mainline": "短线主线与分歧低吸",
    "trend_leader": "趋势中军波段",
    "event_lurk": "公告与事件潜伏",
}


def _evaluate_candidate_quant(
    db: DuckDBClient,
    symbol: str,
    catalyst: dict[str, Any],
    *,
    style_mode: str,
    market_gate: dict[str, Any],
    trade_date: str,
    market_ctx: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Stage 3: Deterministic quant verification & Layer-1 hard-risk check for one symbol."""
    sym = normalize_symbol(symbol)
    if not sym:
        return None

    # Whitelist check: prevent hallucinated/unknown tickers
    dir_row = db.fetchone_dict(
        f"""SELECT d.symbol, d.name FROM stock_directory d JOIN screener_daily_snapshot q USING(symbol)
           WHERE d.symbol=? AND q.trade_date=? AND {TRADABLE_SQL}
             AND upper(d.name) NOT LIKE '%ST%' AND d.name NOT LIKE '%退%' AND coalesce(d.list_status,'L')<>'D'""",
        [sym.upper(), trade_date],
    )
    if not dir_row:
        return None

    try:
        kdata = get_universal_kline(db, sym, period="day", range_key="6m", adjust="none", as_of=trade_date)
    except Exception:
        return None

    if kdata.get("symbol") != sym or kdata.get("adj_applied"):
        return None
    quote = price_evidence(kdata)
    if quote["as_of"] != trade_date[:10] or quote["observations"] < 10:
        return None
    price, pct_chg = quote["price"], quote["pct_chg"]
    ma5, ma10, ma20, ma60 = (quote[k] for k in ("ma5", "ma10", "ma20", "ma60"))
    if not price or not ma5 or not ma10 or pct_chg is None:
        return None
    vol_mult = quote["vol_mult"] or 0
    turnover_yi = quote["turnover_yi"]
    peak_chip = quote["peak_chip_price"]
    ret_5d, ret_10d = quote["ret_5d"], quote["ret_10d"]
    ctx = market_ctx or {}
    ind = str(ctx.get("industry") or "")
    boards = int(safe_float(ctx.get("boards")))
    recent = bool(ctx.get("had_recent_zt_5d"))
    has_catalyst = bool(ctx.get("has_catalyst_resonance", catalyst.get("evidence_item_ids")))
    positive = has_catalyst and catalyst.get("direction")=="BULL"
    setup_data = {
        "ma5":ma5,"turnover_yi":turnover_yi,"positive_catalyst":positive,
        **ctx, "symbol": sym, "name": dir_row["name"], "boards": boards, "pct_chg": pct_chg,
        "ret_5d": ret_5d, "ma10": ma10, "price": price,
    }
    setup = setup_fields(setup_data)
    quasi = is_quasi_watch(setup_data)
    track = setup["setup_type"]
    confirmed_setup = False
    stagnant = False
    resonance_sector = str(ctx.get("resonance_sector") or "")
    sources = list(ctx.get("market_sources") or [])
    strategy_hit = bool(ctx.get("strategy_hit"))
    has_pool = ctx.get("sec_zt") is not None
    sec_zt = int(ctx.get("sec_zt") or 0)

    # Intel dossier (LHB, crowding, anomaly redline)
    try:
        dossier = get_stock_intel_dossier(db, sym, as_of=trade_date)
    except Exception:
        dossier = {}
    lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
    crowd = dossier.get("crowding") or {}
    anom = dossier.get("anomaly") or {}

    if ctx.get("intraday") or str(lhb_latest.get("trade_date"))[:10] != trade_date:
        lhb_latest = {"seat_profile": ctx.get("lhb_profile"), "net_yi": ctx.get("lhb_net_yi")}
    if str(anom.get("trade_date"))[:10] != trade_date:
        anom = {}
    if str(dossier.get("quote_day"))[:10] != trade_date:
        crowd = {}
    crowd_score = observed(crowd.get("crowd_score"))
    crowd_label = str(crowd.get("signal_label") or "待核验")
    lhb_profile = str(lhb_latest.get("seat_profile") or "")
    lhb_net_yi = safe_float(lhb_latest.get("net_yi"), 0.0)
    anomaly_risk = str(anom.get("risk_level") or "")
    anomaly_room = observed(anom.get("room_to_trigger_pct"))
    dev_10d = max(ret_10d or 0, safe_float(anom.get("dev_10d_pct"), 0.0))

    # Metaphysics check — strictly excludes 688/300 per AGENTS.md redline #4
    drv = attribute_stock_drivers(
        symbol=sym,
        name=str(dir_row.get("name") or kdata.get("name") or sym),
        has_hard_tech_orders=(sec_zt >= 2 or (turnover_yi or 0) >= 8.0 or catalyst.get("strength") == "HIGH"),
        consec_boards=boards,
    )
    meta_pct = int(getattr(drv, "meta_pct", 0) or (drv.get("meta_pct", 0) if isinstance(drv, dict) else 0))

    # Stock-level Layer-1 hard risk gate
    stock_gate = with_stock_limits(market_gate,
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

    quant_score = 40.0
    bull_points: list[dict[str, Any]] = []
    risk_points: list[str] = list(stock_gate["hard_vetoes"])
    ev_ids = list(catalyst.get("evidence_item_ids") or [])[:4]

    if not has_pool:
        risk_points.append("当日涨停名单不足，暂不能判断板块协同")
    if not vol_mult:
        risk_points.append("前五日成交量不完整，暂不评价放量情况")
    if catalyst.get("direction") == "BEAR":
        quant_score -= 32.0
        risk_points.append(f"命中利空排雷催化：{catalyst.get('title', '')}")
    elif has_catalyst:
        bull_points.append({
            "label": catalyst.get("event_type") or "主线催化",
            "detail": catalyst.get("title", ""),
            "evidence_ids": ev_ids,
        })
    else:
        risk_points.append("盘面主线驱动，暂缺独立消息催化")

    lhb_positive = lhb_net_yi > 0 and "拉萨" not in lhb_profile
    if 1 <= boards <= 3:
        quant_score += min(4, 1 + boards)
    elif boards >= 4:
        quant_score -= 6
        risk_points.insert(0, "连板高度偏高，谨防高位分歧与异动监管风险")
    if resonance_sector:
        quant_score += 9
    if strategy_hit:
        quant_score += 6
    if lhb_positive:
        if "龙虎榜净买" not in sources:
            sources.append("龙虎榜净买")
        if any(label in lhb_profile for label in ("机构", "游资", "共振", "北向")):
            quant_score += 10
        else:
            quant_score += 5
    if sources:
        bull_points.append({"label": "盘面验证", "detail": "、".join(sources), "evidence_ids": []})
    if 1.3 <= vol_mult <= 4.0:
        quant_score += 6
    if track in LATENT:
        confirmed_setup = True
        quant_score += 10 + 4*bool(ctx.get("strategy_cluster")) + 3*positive + 3*bool(ctx.get("us_confirmation"))
        bull_points.insert(0,dict(label=setup["setup_label"],detail=ctx.get("latent_reason") or f"近五日涨幅{ret_5d:+.1f}%，站稳五日线和十日线，留意板块承接。",evidence_ids=ev_ids))
    if style_mode == "short_mainline" and track == DIP and ma5 >= ma10:
        quant_score += 10
        bull_points.append({
            "label": "短期均线支撑", "detail": f"5日线{ma5:.2f}元，10日线{ma10:.2f}元。", "evidence_ids": [],
        })
    elif price >= ma5 > ma10:
        quant_score += 10
        bull_points.append({
            "label": "均线承接扎实",
            "detail": f"股价站稳5日线（{ma5:.2f}元），5日线高于10日线（{ma10:.2f}元）。",
            "evidence_ids": [],
        })

    if quasi:
        liquid = (turnover_yi or 0) >= 5
        strong_close = safe_float(ctx.get("close_pos")) >= .65
        confirmed_setup = liquid and strong_close and bool(resonance_sector)
        quant_score += 6 * liquid + 6 * strong_close + 6 * bool(resonance_sector)
        risk_points.insert(0, "单日涨幅已大，严禁追高，仅候次日分歧承接")

    # Style-specific quantitative scoring
    if style_mode == "trend_leader":
        if (turnover_yi or 0) >= 8.0:
            quant_score += 10.0
            bull_points.append(
                {
                    "label": f"容量充沛({turnover_yi:.1f}亿)",
                    "detail": "日成交额具备大资金承接流动性，抗小盘量化收割。",
                    "evidence_ids": [],
                }
            )
        if ma20 and ma60 and price >= ma20 >= ma60:
            quant_score += 12.0
            bull_points.append(
                {
                    "label": "中线多头排列",
                    "detail": f"现价稳居20日线({ma20:.2f})与60日线({ma60:.2f})上方，趋势结构完整。",
                    "evidence_ids": [],
                }
            )
        elif ma20 and price < ma20:
            quant_score -= 12.0
            risk_points.append(f"现价低于20日均线({ma20:.2f})，中线趋势尚未转强")
        if not quasi and pct_chg >= 5.5 and vol_mult >= 2.2:
            quant_score -= 10.0
            risk_points.append("大容量中军当日放量大涨，遵循只买缩量回踩纪律，严禁脉冲追高")
    elif style_mode == "event_lurk":
        if catalyst.get("event_type") == "公告订单":
            quant_score += 14.0
            bull_points.append(
                {
                    "label": "正式公告事件落地",
                    "detail": "具备交易所公告/订单硬支撑，逻辑辨识度高。",
                    "evidence_ids": ev_ids,
                }
            )
        if peak_chip and ret_5d is not None and 1.2 <= vol_mult <= 3.2 and -1.0 <= ret_5d <= 15.0:
            quant_score += 8.0
            bull_points.append(
                {
                    "label": f"低位温和启动(量比{vol_mult:.2f})",
                    "detail": f"近5日涨幅 {ret_5d:+.1f}% 未透支，筹码峰位于 {peak_chip:.2f} 元附近。",
                    "evidence_ids": [],
                }
            )
        elif ret_5d is not None and ret_5d > 22.0:
            quant_score -= 15.0
            risk_points.append(f"近5日已大涨 {ret_5d:+.1f}%，事件明牌透支风险偏高")
    else:  # short_mainline (default)
        if track == TREND:
            breakout = 2.0 <= pct_chg <= breakout_ceiling(sym) and price >= ma5
            expanded = 1.2 <= vol_mult <= 3.8
            liquid = (turnover_yi or 0) >= 3.0
            quant_score += 10 * breakout + 4 * expanded + 4 * liquid
            confirmed_setup = breakout and expanded and liquid and bool(resonance_sector)
        elif track == DIP:
            strong = recent or bool(resonance_sector) or (ret_5d or 0) >= 8
            support = -4.5 <= pct_chg <= 3.5 and price >= ma10 * 0.985
            controlled = 0.55 <= vol_mult <= 2.2 and price >= ma5 * 0.97
            quant_score += 8 * strong + 10 * support + 6 * controlled
            confirmed_setup = strong and support and controlled
        if sec_zt >= 3 and not resonance_sector:
            quant_score += 6
            bull_points.append({
                "label": "板块有梯队", "detail": f"所属「{ind}」有{sec_zt}家涨停。", "evidence_ids": [],
            })
        if price < ma10:
            quant_score -= 12
            risk_points.append(f"跌破10日均线({ma10:.2f})，留意趋势转弱")
        # High turnover alone can put a stagnant defensive name in a leading sector.
        stagnant = (
            not boards and not lhb_positive and abs(pct_chg) < 2.2 and abs(ret_5d or 0) < 4
            and vol_mult < 1.35 and (
                not resonance_sector or (not recent and not ctx.get("had_surge_5d") and abs(pct_chg) < 2)
            )
        )
        backing = positive or ctx.get("early_ignition_subtheme") or ctx.get("strategy_cluster")
        if backing and (vol_mult>=1.15 or pct_chg>=1.5 or (ret_5d or 0)>=3):
            stagnant = False
        elif not backing and not boards and abs(pct_chg)<1.2 and vol_mult<1.1 and abs(ret_5d or 0)<4:
            stagnant = True
        if stagnant:
            quant_score -= 18
            risk_points.insert(0, "短线弹性与资金活跃度偏弱（偏慢波段/防御属性）")

    if meta_pct >= 65:
        quant_score -= 18.0
        risk_points.append(f"玄学/纯情绪炒作占比偏高({meta_pct}%)，退潮阶段极易失速")

    # Layer-1 hard veto penalties (cannot be bypassed by LLM!)
    has_stock_hard_veto = (
        dev_10d >= 75.0
        or anomaly_risk in ("DANGER", "CRITICAL")
        or (anomaly_room is not None and anomaly_room <= 15.0)
        or (crowd_score is not None and crowd_score >= 82)
        or "拉萨" in lhb_profile
        or "接盘" in lhb_profile
        or catalyst.get("direction") == "BEAR"
    )
    if has_stock_hard_veto:
        quant_score = min(quant_score - 28.0, 42.0)

    quant_score = max(0.0, min(96.0, quant_score))
    cat_score = min(88.0, safe_float(catalyst.get("score"), 48.0))
    if catalyst.get("direction") == "BEAR":
        cat_score = 20.0
    composite = round(quant_score * 0.65 + cat_score * 0.35, 1)

    unified = evaluate_unified_stock(
        db,
        sym,
        base_score=composite,
        trade_date=trade_date,
        catalyst_stance=str(catalyst.get("direction") or ""),
        preloaded_ctx={"seat_winrate_map": {}},  # Current seat win rates include later settlements.
    )
    for vr in unified.veto_reasons:
        if vr not in risk_points:
            risk_points.append(vr)
    # Layer 2 adds overlapping sector and seat bonuses to our base. Limit their
    # incremental weight without relaxing any gate or negative adjustment.
    overlay = min(3.0, (unified.objective_score - composite) * 0.25)
    composite = round(max(0.0, min(94.0, composite + overlay)), 1)
    if not unified.gate_passed or has_stock_hard_veto:
        has_stock_hard_veto = True
        quant_score = min(quant_score, 42.0)
        composite = min(composite, 45.0)

    # Deterministic price anchors (zero-div safe, strictly anchored to real K-line)
    if track in LATENT:
        anchor_low,anchor_high = round(max(price*0.98,min(price,ma5)),2),round(price*1.005,2)
        stop,target = max(price*0.95, ma10*0.98),price*1.10
    elif track == DIP:
        support_px = max(price * 0.98, min(ma5, ma10, price))
        anchor_low, anchor_high = round(support_px, 2), round(price * 1.005, 2)
        stop = min(ma10 * 0.98, price * 0.945)
        target = price * 1.10
    elif track == RELAY:
        anchor_low, anchor_high = round(price * 0.96, 2), round(price * 0.99, 2)
        stop, target = price * 0.93, price * 1.10
    else:
        anchor_low, anchor_high = round(price * 0.975, 2), round(price * 1.005, 2)
        stop = max(price * 0.94, min(ma5, ma10, price) * 0.96)
        target = price * (1.18 if style_mode == "trend_leader" else 1.12)
    stop_price = round(min(stop, anchor_low - 0.01), 2)
    target_price = round(target, 2)
    if not 0 < stop_price < anchor_low <= anchor_high < target_price:
        return None
    rr_ratio = round(safe_div(target_price - anchor_high, anchor_high - stop_price), 2)

    # Determine final grade under Layer-1 constraints
    multi_market = sum((bool(boards), bool(resonance_sector or sec_zt >= 3), lhb_positive, strategy_hit)) >= 2
    if has_stock_hard_veto or stagnant or composite < 56:
        grade = "AVOID"
    elif (composite >= 82 and quant_score >= 70 and has_catalyst
          and stock_gate["allow_new_buy"] and unified.allow_new_buy):
        grade = "S"
    elif composite >= 70 and quant_score >= 60 and (has_catalyst or multi_market or confirmed_setup):
        grade = "A"
    else:
        grade = "B"

    # Under ARB_01/ARB_02 market lockdown, cap new S auto-sync unless explicitly allowed
    auto_sync_eligible = not quasi and grade == "S" and bool(stock_gate["allow_new_buy"])

    style_cn = _STYLE_LABELS.get(style_mode, "短线主线与分歧低吸")
    if grade == "AVOID":
        summary = (
            f"【排雷回避】{dir_row['name']} {'触发风控红线' if has_stock_hard_veto else '量价与催化评分不足'}"
            f"（{risk_points[0] if risk_points else '量价结构转弱'}），"
            f"在当前「{stock_gate['emotion_stage']}」周期下建议坚决回避，不抄底不追高。"
        )
    else:
        summary = (
            f"【{grade}级 · {style_cn}】关联「{catalyst.get('title', '')[:32]}」，{trade_date} 行情参考 {price:.2f}（{pct_chg:+.2f}%），"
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
        "risk_counterpoints": list(dict.fromkeys(risk_points))[:4]
        or ["留意次日早盘竞价承接与板块活口持续性，跌破止损位果断离场"],
        **setup,
        "quant_facts": {
            **setup,
            **({"quasi_zt_watch": True, "close_pos": ctx.get("close_pos")} if quasi else {}),
            "candidate_sources": sources,
            "subtheme_codes":ctx.get("subtheme_codes",[]),
            "latent_wave":ctx.get("latent_wave"), "latent_reason":ctx.get("latent_reason"),
            "early_ignition_subtheme":ctx.get("early_ignition_subtheme"),
            "strategy_cluster":bool(ctx.get("strategy_cluster")),
            "cluster_rank":ctx.get("cluster_rank"),
            "us_confirmation":bool(ctx.get("us_confirmation")),
            "market_sources": sources,
            "had_recent_zt_5d": recent,
            "had_surge_5d": bool(ctx.get("had_surge_5d")),
            "pullback_candidate": bool(ctx.get("pullback_candidate")),
            "has_catalyst_resonance": has_catalyst,
            "boards": boards,
            "resonance_sector": resonance_sector,
            "price": round(price, 2),
            "pct_chg": round(pct_chg, 2),
            "vol_mult": round(vol_mult, 2) if vol_mult > 0 else None,
            "turnover_yi": round(turnover_yi, 2) if turnover_yi is not None else None,
            "ma5": round(ma5, 2),
            "ma10": round(ma10, 2),
            "ma20": round(ma20, 2) if ma20 else None,
            "peak_chip": round(peak_chip, 2) if peak_chip else None,
            "ret_5d": ret_5d,
            "ret_10d": ret_10d,
            "sec_zt": sec_zt if has_pool else None,
            "crowd_score": crowd_score if crowd else None,
            "crowd_label": crowd_label,
            "lhb_profile": lhb_profile,
            "lhb_net_yi": round(lhb_net_yi, 2),
            "anomaly_risk": anomaly_risk if anom else None,
            "anomaly_room_pct": round(anomaly_room, 1)
            if anomaly_room is not None
            else None,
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
