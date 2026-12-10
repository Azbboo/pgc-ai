"""User Research Pool & AI Auto-Grading Engine (S重点盯 / A关注 / B观望 / 淘汰回避) with Pure-Chinese Trader Explanations."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import (
    enforce_monthly_quota,
    get_monthly_research_pool_count,
    get_user_quota_lock,
)
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.pullback_validator import compute_odds_and_position
from app.engines.unified_selection import evaluate_unified_stock
from app.engines.v3_buy_lifecycle import (
    ENTRY_MODE_LABELS_CN,
    LIFECYCLE_LABELS_CN,
    compute_v3_defense_levels,
    infer_default_entry_mode,
)
from app.services.market_data_service import fmt_hhmm, get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


def analyze_pool_stock(db: DuckDBClient, symbol: str, source_tag: str = "手动加入") -> dict[str, Any]:
    """Deeply analyze any stock entering the user's research pool with S/A/B/AVOID grade and plain-Chinese trader logic."""
    sym = normalize_symbol(symbol)
    kdata = get_universal_kline(db, sym, period="day", range_key="6m")
    q = kdata["quote"]
    bars = kdata["bars"]
    chip_bins = kdata["chip_bins"]
    peak_chip = max(chip_bins, key=lambda b: b["weight"])["price"] if chip_bins else q["price"]

    # Check recent 10-day real limit-up history for this stock
    lp_rows = db.fetchall_dicts(
        """
        SELECT trade_date, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, amount_yi
        FROM limit_pool_history
        WHERE UPPER(symbol) = ?
        ORDER BY trade_date DESC
        LIMIT 5
        """,
        [sym],
    )
    latest_lp_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM limit_pool_history") or "")
    today_lp = next((r for r in lp_rows if str(r["trade_date"]) == latest_lp_td), None)
    recent_fb = next((r for r in lp_rows if str(r["trade_date"]) != latest_lp_td and r["limit_type"] == "u" and not r["is_break"]), None)

    # Sector live protection count
    ind = kdata["industry"]
    sec_zt = 0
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

    # Check metaphysics/meme warning (strictly excludes 688/300)
    drv = attribute_stock_drivers(
        symbol=sym,
        name=kdata["name"],
        has_hard_tech_orders=(sec_zt >= 3 or q["turnoverYi"] >= 8.0),
        consec_boards=int(today_lp["limit_times"]) if today_lp else 0,
    )

    score = 55
    key_points: list[dict[str, Any]] = []
    pattern_label = ""
    why_watch = ""

    # Case A: Today's First Board or Consecutive Board
    if today_lp and today_lp["limit_type"] == "u" and not today_lp["is_break"]:
        ftime = fmt_hhmm(str(today_lp.get("first_time") or "")) or "14:30"
        fd = safe_float(today_lp.get("fd_amount_yi"), 0.0)
        open_t = int(today_lp.get("open_times") or 0)
        boards = int(today_lp.get("limit_times") or 1)
        if ftime <= "10:15" and open_t == 0:
            score += 26
            pattern_label = f"{ftime}早盘零炸板硬{'首板' if boards == 1 else f'{boards}板'}"
            key_points.append({"ok": True, "label": "早盘先手硬板", "detail": f"{ftime} 早盘封死且全天 0 炸板，封单 {fd:.2f} 亿，主力做多意愿极强。"})
        elif ftime <= "11:30":
            score += 14
            pattern_label = f"{ftime}上午换手{'首板' if boards == 1 else f'{boards}板'}"
            key_points.append({"ok": True, "label": "上午换手上板", "detail": f"上午 {ftime} 封板（炸板 {open_t} 次），换手较充分。"})
        else:
            score -= 12
            pattern_label = f"{ftime}午后跟风弱首板"
            key_points.append({"ok": False, "label": "午后跟风风险", "detail": f"{ftime} 尾盘才封板，属于情绪高潮被动补涨特征，次日容易冲高回落。"})

        if sec_zt >= 3:
            score += 12
            key_points.append({"ok": True, "label": f"板块有梯队({sec_zt}家涨停)", "detail": f"所属「{ind}」今日共 {sec_zt} 只涨停，板块有活口保护不是孤立单干。"})
        else:
            score -= 8
            key_points.append({"ok": False, "label": "板块孤立偏弱", "detail": f"所属「{ind}」涨停不足 3 家，缺少同板块助攻，次日溢价打折。"})

        why_watch = (
            f"该股今日走出「{pattern_label}」，封单 {fd:.2f} 亿，成交 {q['turnoverYi']:.1f} 亿。"
            + ("早盘先手叠加板块强助攻，明日竞价高开且不放巨量滞涨可重点盯盘承接或分歧低吸。" if score >= 75 else "封板时点偏晚或板块助攻不足，明日只宜观察承接，切忌盲目顶一字或追高接力。")
        )

    # Case B: Post-First-Board Pullback (近期首板后调整)
    elif recent_fb is not None or "回调" in source_tag or "首板后" in source_tag:
        fb_date = str(recent_fb["trade_date"]) if recent_fb else ""
        fb_bar = next((b for b in bars if b["iso"] == fb_date), bars[-3] if len(bars) >= 3 else bars[-1])
        fb_half = round((fb_bar["o"] + fb_bar["c"]) / 2.0, 2)
        shrink = safe_div(q["turnoverYi"], max(fb_bar["turnoverYi"], 0.1), 0.75)

        if 0.38 <= shrink <= 0.78:
            score += 22
            key_points.append({"ok": True, "label": f"回调缩量健康({int(shrink * 100)}%)", "detail": f"回调日成交萎缩至首板日的 {int(shrink * 100)}%，说明获利盘抛压已大幅减轻，属于良性洗盘。"})
        elif shrink <= 1.0:
            score += 6
            key_points.append({"ok": True, "label": f"温和缩量({int(shrink * 100)}%)", "detail": "量能有所收敛，但仍需次日早盘进一步确认缩量企稳。"})
        else:
            score -= 18
            key_points.append({"ok": False, "label": "回调放量派发警示", "detail": f"调整期反倒放量（占首板日 {int(shrink * 100)}%），谨防主力借反弹出货。"})

        if q["price"] >= q["ma5"] * 0.985 and q["price"] >= fb_half:
            score += 18
            key_points.append({"ok": True, "label": "守稳5日线与首板半分位", "detail": f"现价 {q['price']:.2f} 稳在 5 日线({q['ma5']:.2f})与首板阳线半分位({fb_half:.2f})上方，强势洗盘形态完整。"})
        elif q["price"] >= q["ma10"] * 0.985:
            score += 8
            key_points.append({"ok": True, "label": "回踩10日线支撑", "detail": f"现价紧贴 10 日线({q['ma10']:.2f})，未跌破首板起涨价({fb_bar['o']:.2f})，具备低吸博反弹性价比。"})
        else:
            score -= 22
            key_points.append({"ok": False, "label": "跌破关键支撑位", "detail": f"已失守 10 日线({q['ma10']:.2f})或首板起涨位，形态转弱成破位下跌，切勿盲目接飞刀。"})

        pattern_label = f"近期首板({fb_date[5:] if fb_date else '近5日'}) · 缩量回调蓄势"
        why_watch = (
            f"前期曾出首板确立资金记忆，当前处于调整蓄势期（量能为首板日 {int(shrink * 100)}%，筹码密集峰在 {peak_chip:.2f} 元）。"
            + ("量缩价稳且守住关键均线，属于高盈亏比的回踩低吸候选！" if score >= 75 else "目前缩量或支撑结构仍不够扎实，先放观察区切勿急于左侧抄底。")
        )

    # Case C: Volume Breakout or Manual Pool Addition
    else:
        vm = q["volMult"]
        if 1.5 <= vm <= 3.2 and q["pctChg"] > 0:
            score += 18
            pattern_label = f"温和放量{vm:.1f}倍 · 趋势启动"
            key_points.append({"ok": True, "label": f"温和放量 {vm:.2f}倍", "detail": "量能落在 1.5~3.2 倍健康启动甜区，资金进场温和且未透支高潮。"})
        elif vm > 3.5 and q["pctChg"] < 0:
            score -= 24
            pattern_label = f"高位天量{vm:.1f}倍派发警示"
            key_points.append({"ok": False, "label": "天量长阴派发", "detail": f"爆出 {vm:.2f} 倍天量下跌，典型筹码派发信号，严禁抄底。"})
        else:
            pattern_label = f"放量观察 · 量比{vm:.1f}倍"
            key_points.append({"ok": q["pctChg"] >= 0, "label": f"今日涨跌 {q['pctChg']:+.2f}%", "detail": f"现价 {q['price']:.2f}，成交 {q['turnoverYi']:.1f} 亿。"})

        if q["price"] >= q["ma5"] >= q["ma10"]:
            score += 14
            key_points.append({"ok": True, "label": "均线多头排列", "detail": f"5日线({q['ma5']:.2f}) > 10日线({q['ma10']:.2f})，且 MACD {'水上红柱' if q['macd'] > 0 else '金叉蓄势'}。"})
        elif q["price"] < q["ma10"]:
            score -= 14
            key_points.append({"ok": False, "label": "跌破10日均线", "detail": f"现价低于 10 日线({q['ma10']:.2f})，上方套牢盘较重。"})

        why_watch = f"{kdata['name']} 所属「{ind}」，当前呈「{pattern_label}」特征，近阶段筹码最密集峰在 {peak_chip:.2f} 元附近。建议围绕 5 日/10 日均线缩量分歧时择机低吸，不追盘中急拉。"

    # Metaphysics pure-hype penalty
    if drv.meta_pct >= 50:
        score -= 20
        key_points.append({"ok": False, "label": f"玄学/热梗情绪偏高({drv.meta_pct}%)", "detail": drv.meta_note})

    # Converge onto UnifiedSelectionEngine (Layer-1 hard risk gate + Layer-2 objective bonus)
    verdict = evaluate_unified_stock(db, sym, base_score=score)
    score = int(round(verdict.objective_score))
    grade = verdict.final_grade
    if grade == "S":
        grade_label = "S · 重点盯盘"
    elif grade == "A":
        grade_label = "A · 值得关注"
    elif grade == "B":
        grade_label = "B · 观察待确认"
    else:
        grade_label = "淘汰回避"

    for reason in verdict.veto_reasons:
        key_points.append({"ok": False, "label": "统一风控闸门否决", "detail": reason})
    if verdict.layer2.theme_flow_bonus > 0 and verdict.layer2.matched_theme_names:
        key_points.append(
            {
                "ok": True,
                "label": f"主线资金共振(+{verdict.layer2.theme_flow_bonus:.0f}分)",
                "detail": f"所属概念「{'、'.join(verdict.layer2.matched_theme_names)}」位于十日线上方且资金净流入。",
            }
        )
    if verdict.layer2.lhb_winrate_bonus > 0 and verdict.layer2.matched_traders:
        key_points.append(
            {
                "ok": True,
                "label": f"高胜率游资席位(+{verdict.layer2.lhb_winrate_bonus:.0f}分)",
                "detail": f"近期买榜现高胜率游资（{'、'.join(verdict.layer2.matched_traders)}）。",
            }
        )

    strike_low = round(min(q["ma5"] * 0.985, q["ma10"] * 1.01), 2)
    strike_high = round(max(q["ma5"] * 1.01, q["price"] * 0.99), 2)
    if strike_low > strike_high:
        strike_low, strike_high = round(strike_high * 0.97, 2), strike_low
    trig_mid = round((strike_low + strike_high) / 2.0, 2)
    stop_price = round(min(strike_low * 0.945, q["ma10"] * 0.96), 2)
    target_price = round(max(q["price"] * 1.16, trig_mid * 1.18), 2)
    odds = compute_odds_and_position(
        current_price=q["price"],
        trig_price=trig_mid,
        stop_price=stop_price,
        target_price=target_price,
    )
    rr_ratio = safe_float(odds["low_buy"]["rr_ratio"], 0.0)

    summary = {
        "grade_label": grade_label,
        "score": score,
        "industry": ind,
        "sector_zt_count": sec_zt,
        "price": q["price"],
        "pct_chg": q["pctChg"],
        "vol_mult": q["volMult"],
        "ma5": round(safe_float(q.get("ma5"), q["price"]), 2),
        "ma10": round(safe_float(q.get("ma10"), q["price"]), 2),
        "peak_chip": round(safe_float(peak_chip, q["price"]), 2),
        "why_watch": why_watch,
        "key_points": key_points,
        "unified_gate": {
            "gate_passed": verdict.gate_passed,
            "allow_new_buy": verdict.allow_new_buy,
            "position_cap_pct": verdict.position_cap_pct,
            "veto_reasons": verdict.veto_reasons,
            "theme_flow_bonus": verdict.layer2.theme_flow_bonus,
            "lhb_winrate_bonus": verdict.layer2.lhb_winrate_bonus,
        },
        "action_rule": (
            f"参考低吸带 {strike_low:.2f}~{strike_high:.2f} 元，纪律止损 {stop_price:.2f} 元（低吸盈亏比 {rr_ratio:.2f}:1），切忌高开 +5% 以上追高。"
            if grade != "AVOID"
            else "当前风险收益比不佳或处于退潮/跟风位，建议移出池外严防接飞刀。"
        ),
    }

    return {
        "symbol": sym,
        "name": kdata["name"],
        "source_tag": source_tag,
        "ai_grade": grade,
        "pattern_label": pattern_label,
        "ai_summary": summary,
        "strike_low": strike_low,
        "strike_high": strike_high,
        "stop_price": stop_price,
        "target_price": target_price,
        "rr_ratio": rr_ratio,
        "ma5": summary["ma5"],
        "ma10": summary["ma10"],
        "peak_chip": summary["peak_chip"],
    }


def list_research_pool(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    try:
        from app.domains.trading_agent.sync_service import lazy_sync_user_if_stale

        lazy_sync_user_if_stale(db, user_id)
    except Exception:
        pass
    rows = db.fetchall_dicts(
        """
        SELECT p.pool_id, p.symbol, p.name, p.source_tag, p.ai_grade, p.pattern_label,
               p.ai_summary_json, p.strike_low, p.strike_high, p.stop_price, p.target_price,
               p.rr_ratio, p.added_at, p.analyzed_at,
               COALESCE(p.lifecycle_stage, 'WATCHING') AS lifecycle_stage,
               COALESCE(p.entry_mode, 'RIGHT_DIP') AS entry_mode,
               p.entry_price, CAST(p.entry_date AS VARCHAR) AS entry_date,
               COALESCE(p.tp1_price, 0.0) AS tp1_price,
               COALESCE(p.trailing_stop, 0.0) AS trailing_stop,
               COALESCE(p.watch_days, 0) AS watch_days,
               COALESCE(p.exit_reason, '') AS exit_reason,
               p.stage_updated_at,
               m.plan_status, m.planned_pct, m.source_strategy,
               COALESCE(m.origin_type, 'MANUAL') AS origin_type,
               COALESCE(m.agent_pick_id, '') AS agent_pick_id,
               CAST(m.added_trade_date AS VARCHAR) AS added_trade_date,
               m.alerts_mounted, m.ma5, m.ma10, m.peak_chip,
               m.audit_t1_open_pct, m.audit_t1_high_pct, m.audit_t1_close_pct,
               m.audit_t3_close_pct, m.audit_note
        FROM user_research_pool p
        LEFT JOIN user_battle_plan_meta m
          ON m.user_id = p.user_id AND UPPER(m.symbol) = UPPER(p.symbol)
        WHERE p.user_id = ?
          AND COALESCE(m.plan_status, 'READY') <> 'AI_ARCHIVED'
        ORDER BY CASE WHEN COALESCE(m.plan_status, '') = 'AI_PENDING' THEN 0 ELSE 1 END,
                 CASE p.ai_grade WHEN 'S' THEN 1 WHEN 'A' THEN 2 WHEN 'B' THEN 3 ELSE 4 END,
                 p.analyzed_at DESC
        """,
        [user_id],
    )
    # Also detect active monitor_rules so alerts_mounted reflects reality
    rule_syms = {
        str(r["symbol"]).upper()
        for r in db.fetchall_dicts(
            "SELECT DISTINCT UPPER(symbol) AS symbol FROM monitor_rules "
            "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND enabled = TRUE",
            [user_id],
        )
    }
    pool_syms = [str(r["symbol"]).upper() for r in rows]
    from app.domains.market.radar_service import get_market_auction_map

    auc_map = get_market_auction_map(db, symbols=pool_syms) if pool_syms else {}
    out = []
    for r in rows:
        summary = json.loads(r["ai_summary_json"]) if isinstance(r["ai_summary_json"], str) else (r["ai_summary_json"] or {})
        sym = str(r["symbol"]).upper()
        auc = auc_map.get(sym)
        price = safe_float(summary.get("price"), 0.0)
        ma5 = round(safe_float(r.get("ma5"), safe_float(summary.get("ma5"), price)), 2)
        ma10 = round(safe_float(r.get("ma10"), safe_float(summary.get("ma10"), price)), 2)
        peak_chip = round(safe_float(r.get("peak_chip"), safe_float(summary.get("peak_chip"), price)), 2)
        grade = str(r["ai_grade"])
        default_pct = 20 if grade == "S" else (15 if grade == "A" else (10 if grade == "B" else 0))
        out.append(
            {
                "pool_id": str(r["pool_id"]),
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(r["name"]),
                "source_tag": str(r["source_tag"]),
                "ai_grade": grade,
                "pattern_label": str(r["pattern_label"]),
                "ai_summary": summary,
                "strike_low": round(safe_float(r["strike_low"]), 2),
                "strike_high": round(safe_float(r["strike_high"]), 2),
                "stop_price": round(safe_float(r["stop_price"]), 2),
                "target_price": round(safe_float(r["target_price"]), 2),
                "rr_ratio": round(safe_float(r["rr_ratio"]), 2),
                "analyzed_at": str(r["analyzed_at"]),
                "ma5": ma5,
                "ma10": ma10,
                "peak_chip": peak_chip,
                "plan_status": str(r.get("plan_status") or ("READY" if grade in ("S", "A") else "WATCH")),
                "origin_type": str(r.get("origin_type") or "MANUAL"),
                "agent_pick_id": str(r.get("agent_pick_id") or ""),
                "planned_pct": int(r.get("planned_pct")) if r.get("planned_pct") is not None else default_pct,
                "source_strategy": str(r.get("source_strategy") or r["source_tag"]),
                "added_trade_date": str(r["added_trade_date"])[:10] if r.get("added_trade_date") else "",
                "alerts_mounted": bool(r.get("alerts_mounted")) or (sym in rule_syms),
                "audit_t1_open_pct": r.get("audit_t1_open_pct"),
                "audit_t1_high_pct": r.get("audit_t1_high_pct"),
                "audit_t1_close_pct": r.get("audit_t1_close_pct"),
                "audit_t3_close_pct": r.get("audit_t3_close_pct"),
                "audit_note": str(r.get("audit_note") or ""),
                "auc_pct": auc["aucPct"] if auc else None,
                "auc_strength": int(auc["aucStrength"]) if auc else None,
                "auc_signal": str(auc["signal"]) if auc else None,
                "auc_amt_yi": auc["aucAmtYi"] if auc else None,
                "auc_vol_ratio": auc["aucVolRatio"] if auc else None,
                "lifecycle_stage": str(r.get("lifecycle_stage") or "WATCHING"),
                "lifecycle_label": LIFECYCLE_LABELS_CN.get(str(r.get("lifecycle_stage") or "WATCHING"), "观察等买点"),
                "entry_mode": str(r.get("entry_mode") or "RIGHT_DIP"),
                "entry_mode_label": ENTRY_MODE_LABELS_CN.get(str(r.get("entry_mode") or "RIGHT_DIP"), "缩量右侧回踩确认"),
                "entry_price": round(safe_float(r["entry_price"]), 2) if r.get("entry_price") is not None else None,
                "entry_date": str(r["entry_date"])[:10] if r.get("entry_date") else None,
                "tp1_price": round(safe_float(r.get("tp1_price"), 0.0), 2),
                "trailing_stop": round(safe_float(r.get("trailing_stop"), 0.0), 2),
                "watch_days": int(r.get("watch_days") or 0),
                "exit_reason": str(r.get("exit_reason") or ""),
                "stage_updated_at": str(r["stage_updated_at"]) if r.get("stage_updated_at") else None,
            }
        )
    return out


def add_and_analyze_pool(
    db: DuckDBClient,
    user_id: str,
    symbols: list[str],
    source_tag: str = "选股入池",
    source_strategy: str = "",
    planned_pct: int | None = None,
    *,
    emit_audit: bool = True,
) -> list[dict[str, Any]]:
    now = datetime.now(UTC).replace(tzinfo=None)
    with get_user_quota_lock(user_id):
        if emit_audit:
            req_syms = list(dict.fromkeys(s for s in (normalize_symbol(x) for x in symbols[:15]) if s))
            if req_syms:
                existing_rows = db.fetchall_dicts(
                    "SELECT UPPER(symbol) AS sym FROM user_research_pool WHERE user_id = ?",
                    [user_id],
                )
                existing_syms = {str(r["sym"]) for r in existing_rows}
                new_units = sum(1 for s in req_syms if s not in existing_syms)
                if new_units > 0:
                    used = get_monthly_research_pool_count(db, user_id)
                    enforce_monthly_quota(
                        db,
                        user_id,
                        used_count=used,
                        requested_units=new_units,
                        quota_key="research_pool_monthly",
                        item_label="研选池入池",
                    )
        added_symbols: list[str] = []
        latest_td_raw = (
            db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
            or db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
        )
        for raw_sym in symbols[:15]:
            sym = normalize_symbol(raw_sym)
            if not sym:
                continue
            added_symbols.append(sym)
            analysis = analyze_pool_stock(db, sym, source_tag=source_tag)
            existing = db.fetchone_dict(
                """
                SELECT pool_id, added_at, lifecycle_stage, entry_mode, entry_price, entry_date,
                       watch_days, exit_reason, stage_updated_at
                FROM user_research_pool WHERE user_id = ? AND UPPER(symbol) = ?
                """,
                [user_id, sym],
            )
            pid = str(existing["pool_id"]) if existing else f"pool-{uuid.uuid4().hex[:10]}"
            added_at = existing["added_at"] if (existing is not None and existing.get("added_at") is not None) else now
            cur_stage = str((existing or {}).get("lifecycle_stage") or "WATCHING")
            cur_mode = str(
                (existing or {}).get("entry_mode")
                or infer_default_entry_mode(
                    source_tag=source_strategy or source_tag,
                    pattern_label=analysis["pattern_label"],
                    has_today_zt=("首板" in analysis["pattern_label"] or "连板" in analysis["pattern_label"]),
                )
            )
            ep_anchor = safe_float(
                (existing or {}).get("entry_price") or analysis["ai_summary"].get("price"),
                analysis["strike_high"] or 1.0,
            )
            defense = compute_v3_defense_levels(
                entry_price=ep_anchor,
                struct_low=analysis["strike_low"],
                entry_mode=cur_mode,
                ma5=analysis["ma5"],
                ma10=analysis["ma10"],
            )
            summary_obj = dict(analysis["ai_summary"])
            summary_obj["v3_action_hint"] = defense["defense_note"]
            summary_obj["hard_stop_price"] = defense["hard_stop_price"]
            db.execute(
                """
                INSERT OR REPLACE INTO user_research_pool
                (pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label,
                 ai_summary_json, strike_low, strike_high, stop_price, target_price,
                 rr_ratio, lifecycle_stage, entry_mode, entry_price, entry_date,
                 tp1_price, trailing_stop, watch_days, exit_reason, stage_updated_at,
                 added_at, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    pid,
                    user_id,
                    analysis["symbol"],
                    analysis["name"],
                    analysis["source_tag"],
                    analysis["ai_grade"],
                    analysis["pattern_label"],
                    json.dumps(summary_obj, ensure_ascii=False),
                    analysis["strike_low"],
                    analysis["strike_high"],
                    analysis["stop_price"],
                    analysis["target_price"],
                    analysis["rr_ratio"],
                    cur_stage,
                    cur_mode,
                    (existing or {}).get("entry_price"),
                    (existing or {}).get("entry_date"),
                    defense["tp1_price"],
                    defense["trailing_stop"],
                    int((existing or {}).get("watch_days") or 0),
                    str((existing or {}).get("exit_reason") or ""),
                    (existing or {}).get("stage_updated_at") or now,
                    added_at,
                    now,
                ],
            )
            grade = analysis["ai_grade"]
            p_pct = planned_pct if planned_pct is not None else (20 if grade == "S" else (15 if grade == "A" else (10 if grade == "B" else 0)))
            existing_meta = db.fetchone_dict(
                "SELECT added_trade_date, alerts_mounted, audit_t1_open_pct, audit_t1_high_pct, audit_t1_close_pct, audit_t3_close_pct, audit_note, plan_status FROM user_battle_plan_meta WHERE user_id = ? AND UPPER(symbol) = ?",
                [user_id, sym],
            )
            db.execute(
                """
                INSERT OR REPLACE INTO user_battle_plan_meta
                (user_id, symbol, plan_status, planned_pct, source_strategy, added_trade_date,
                 alerts_mounted, ma5, ma10, peak_chip,
                 audit_t1_open_pct, audit_t1_high_pct, audit_t1_close_pct, audit_t3_close_pct, audit_note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    user_id,
                    analysis["symbol"],
                    str((existing_meta or {}).get("plan_status") or ("READY" if grade in ("S", "A") else "WATCH")),
                    p_pct,
                    source_strategy or source_tag,
                    (existing_meta or {}).get("added_trade_date") or latest_td_raw,
                    bool((existing_meta or {}).get("alerts_mounted", False)),
                    analysis["ma5"],
                    analysis["ma10"],
                    analysis["peak_chip"],
                    (existing_meta or {}).get("audit_t1_open_pct"),
                    (existing_meta or {}).get("audit_t1_high_pct"),
                    (existing_meta or {}).get("audit_t1_close_pct"),
                    (existing_meta or {}).get("audit_t3_close_pct"),
                    str((existing_meta or {}).get("audit_note") or ""),
                    now,
                ],
            )
        if emit_audit and added_symbols:
            write_audit_log(
                db,
                category="user_action",
                action="research_pool_update",
                actor_user_id=user_id,
                resource_type="research_pool",
                resource_id=",".join(added_symbols)[:64],
                detail={"op": "add", "symbols": added_symbols, "source_tag": source_tag},
            )
    return list_research_pool(db, user_id)


def update_battle_plan_meta(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    *,
    plan_status: str | None = None,
    planned_pct: int | None = None,
    alerts_mounted: bool | None = None,
) -> list[dict[str, Any]]:
    sym = normalize_symbol(symbol)
    existing = db.fetchone_dict(
        "SELECT * FROM user_battle_plan_meta WHERE user_id = ? AND UPPER(symbol) = ?",
        [user_id, sym],
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    if existing:
        db.execute(
            """
            UPDATE user_battle_plan_meta
            SET plan_status = ?, planned_pct = ?, alerts_mounted = ?, updated_at = ?
            WHERE user_id = ? AND UPPER(symbol) = ?
            """,
            [
                plan_status if plan_status is not None else existing["plan_status"],
                planned_pct if planned_pct is not None else existing["planned_pct"],
                alerts_mounted if alerts_mounted is not None else existing["alerts_mounted"],
                now,
                user_id,
                sym,
            ],
        )
        write_audit_log(
            db,
            category="user_action",
            action="research_pool_update",
            actor_user_id=user_id,
            resource_type="battle_plan_meta",
            resource_id=sym,
            detail={"op": "update_meta", "plan_status": plan_status, "planned_pct": planned_pct, "alerts_mounted": alerts_mounted},
        )
    return list_research_pool(db, user_id)
