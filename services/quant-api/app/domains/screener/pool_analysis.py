"""Dated, evidence-backed explanations for personal watch candidates."""

from __future__ import annotations

from datetime import time
from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.pullback_validator import compute_odds_and_position
from app.engines.unified_selection import evaluate_unified_stock
from app.services.market_data_service import fmt_hhmm, get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def _pending(data: Row, source_tag: str, why: str) -> Row:
    day = data.get("latest_trade_date")
    price = safe_float(data["quote"].get("price"))
    return {
        "symbol": data["symbol"],
        "name": data["name"],
        "source_tag": source_tag,
        "ai_grade": "PENDING",
        "pattern_label": "资料待补",
        "ai_summary": {
            "trade_date": day,
            "grade_label": "待行情",
            "score": None,
            "price": price if price > 0 and day else None,
            "pct_chg": data["quote"].get("pctChg") if price > 0 and day else None,
            "sector_zt_count": None,
            "vol_mult": None,
            "industry": data.get("industry"),
            "peak_chip": None,
            "why_watch": why,
            "key_points": [],
            "action_rule": "已保留在观察列表，行情补齐后可重新分析。",
        },
        "ma5": None,
        "ma10": None,
        "peak_chip": None,
        "strike_low": None,
        "strike_high": None,
        "stop_price": None,
        "target_price": None,
        "rr_ratio": None,
    }


def _time(raw: object) -> str:
    try:
        hm = fmt_hhmm(str(raw or ""))
        parsed = time.fromisoformat(hm)
        if time(9, 25) <= parsed <= time(11, 30) or time(13) <= parsed <= time(15):
            return parsed.strftime("%H:%M")
    except (TypeError, ValueError):
        pass
    return ""


def _limit_history(db: DuckDBClient, sym: str, bars: list[Row]) -> tuple[Row | None, Row | None]:
    """A source label cannot establish a board. Require a same-session matching bar."""
    today = bars[-1]["iso"]
    recent = {b["iso"]: b for b in bars[-11:-1]}
    events = db.fetchall_dicts(
        """SELECT trade_date, limit_times, fd_amount_yi, first_time, open_times
             FROM limit_pool_history
            WHERE UPPER(symbol)=? AND trade_date BETWEEN ? AND ?
              AND limit_type='u' AND is_break=FALSE
            ORDER BY trade_date DESC""",
        [sym, min(recent, default=today), today],
    )
    for row in events:
        date = str(row["trade_date"])[:10]
        if date == today:
            return row, None
        # A more recent consecutive board supersedes an older first board.
        if row.get("limit_times") != 1 or date not in recent:
            return None, None
        ref = recent[date]
        if min(safe_float(ref.get(k)) for k in ("o", "c", "turnoverYi")) > 0 and bars[-1]["c"] < ref["c"]:
            return None, ref
        break
    return None, None


def _board_evidence(row: Row, count: int | None, industry: str, points: list[Row]) -> tuple[int, str, str]:
    first = _time(row.get("first_time"))
    opens = row.get("open_times")
    n = int(row.get("limit_times") or 0)
    board = "首板" if n == 1 else (f"{n}连板" if n > 1 else "涨停")
    seal = safe_float(row.get("fd_amount_yi"))
    label = f"{first} {board}" if first else f"{board} · 时间待核实"
    changes = 0
    if not first:
        points.append({"ok": False, "label": "首封时间缺失", "detail": "本次只记录涨停，不判断封板早晚。"})
    else:
        changes = 26 if first <= "10:15" and opens == 0 else 14 if first <= "11:30" else -12
        opening = f"开板 {opens} 次" if opens is not None and opens >= 0 else "开板次数待核对"
        points.append({"ok": changes > 0, "label": f"{first} 首次封板", "detail": opening})
    if count is not None:
        changes += 12 if count >= 3 else -8
        points.append(
            {
                "ok": count >= 3,
                "label": f"同行业 {count} 只涨停",
                "detail": f"按当前行业分类统计「{industry}」同日封板记录。",
            }
        )
    detail = f"封单 {seal:.2f} 亿。" if seal > 0 else ""
    return changes, label, f"当日收于涨停。{detail}后续留意开板后能否回封、同板块是否继续走强。"


def _pullback_evidence(q: Row, ref: Row, points: list[Row]) -> tuple[int, str, str]:
    ratio = q["turnoverYi"] / ref["turnoverYi"]
    middle = (ref["o"] + ref["c"]) / 2
    change = 22 if 0.38 <= ratio <= 0.78 else 6 if ratio <= 1 else -18
    word = "缩量" if ratio < 1 else "放量" if ratio > 1 else "等量"
    points.append(
        {
            "ok": change > 0,
            "label": f"成交额为首板日的 {ratio:.0%}",
            "detail": f"首板日 {ref['turnoverYi']:.2f} 亿，当日 {q['turnoverYi']:.2f} 亿。",
        }
    )
    if q["price"] >= max(q["ma5"], middle):
        change += 18
        state = "守住五日线与首板实体中点"
    elif q["price"] >= max(q["ma10"], ref["o"]):
        change += 8
        state = "仍在十日线及首板开盘价上方"
    else:
        change -= 22
        state = "关键支撑待确认"
    points.append(
        {
            "ok": q["price"] >= middle,
            "label": state,
            "detail": f"首板实体中点 {middle:.2f} 元，十日线 {q['ma10']:.2f} 元。",
        }
    )
    return (
        change,
        f"首板后{word}回调",
        f"{ref['iso']} 首板，收盘 {ref['c']:.2f} 元。回调后留意量价变化与首板实体中点。",
    )


def _volume_evidence(q: Row, points: list[Row]) -> tuple[int, str, str]:
    mult = q.get("volMult")
    delta = 0
    if mult is None:
        label = "量比待核对"
        points.append({"ok": False, "label": label, "detail": "缺少可比成交量，本次不判断放量。"})
    elif 1.5 <= mult <= 3.2 and q["pctChg"] > 0:
        label = f"温和放量 {mult:.1f} 倍"
        delta = 18
    elif mult > 3.5 and q["pctChg"] < 0:
        label = f"放量下跌 · 量比 {mult:.1f} 倍"
        delta = -24
    else:
        label = f"量比 {mult:.1f} 倍"
    if q["price"] >= q["ma5"] >= q["ma10"]:
        delta += 14
        points.append(
            {
                "ok": True,
                "label": "价格在短期均线上方",
                "detail": f"五日线 {q['ma5']:.2f} 元，十日线 {q['ma10']:.2f} 元。",
            }
        )
    elif q["price"] < q["ma10"]:
        delta -= 14
        points.append({"ok": False, "label": "价格低于十日线", "detail": f"十日线 {q['ma10']:.2f} 元。"})
    return (
        delta,
        label,
        f"当日涨跌 {q['pctChg']:+.2f}%，成交 {q['turnoverYi']:.2f} 亿。留意后续成交量和均线方向。",
    )


def analyze_pool_stock(db: DuckDBClient, symbol: str, source_tag: str = "手动加入") -> Row:
    sym = normalize_symbol(symbol)
    data = get_universal_kline(db, sym, period="day", range_key="6m")
    day = data.get("latest_trade_date")
    bars = data["bars"]
    q = data["quote"]
    if not day or not bars or q["price"] <= 0 or bars[-1]["iso"] != day:
        return _pending(data, source_tag, "暂缺可核实的日线行情，保留观察，暂不评级。")
    if safe_float(q.get("turnoverYi")) <= 0:
        return _pending(data, source_tag, "当日成交额不完整，保留观察，暂不评级。")
    complete = len(bars) >= 10 and min(safe_float(q.get(k)) for k in ("ma5", "ma10")) > 0
    latest = str(db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot") or "")[:10]
    if latest and day < latest:
        return _pending(data, source_tag, f"该股行情停在 {day}，缺少 {latest} 的可比记录。")
    chips = [b for b in data.get("chip_bins", []) if b["weight"] > 0 and b["price"] > 0]
    peak_chip = round(max(chips, key=lambda b: b["weight"])["price"], 2) if chips else None
    today, ref = _limit_history(db, sym, bars)
    ind = data["industry"]
    sec_zt = None
    if (
        ind
        and ind != "A股个股"
        and db.fetch_scalar(
            "SELECT 1 FROM limit_pool_history WHERE trade_date=? AND limit_type='u' LIMIT 1", [day]
        )
    ):
        sec_zt = int(
            db.fetch_scalar(
                """
            SELECT COUNT(DISTINCT lp.symbol) FROM limit_pool_history lp
            JOIN stock_directory d ON UPPER(d.symbol)=UPPER(lp.symbol)
            WHERE lp.trade_date=? AND lp.limit_type='u' AND lp.is_break=FALSE AND d.industry=?
        """,
                [day, ind],
            )
            or 0
        )
    key_points: list[Row] = []
    if today:
        bonus, pattern_label, why_watch = _board_evidence(today, sec_zt, ind, key_points)
    elif not complete:
        return _pending(data, source_tag, "十日均线尚不完整，保留观察，暂不评级。")
    elif ref:
        bonus, pattern_label, why_watch = _pullback_evidence(q, ref, key_points)
    else:
        bonus, pattern_label, why_watch = _volume_evidence(q, key_points)
    score = 55 + bonus
    drv = attribute_stock_drivers(
        symbol=sym,
        name=data["name"],
        has_hard_tech_orders=(sec_zt or 0) >= 3 or q["turnoverYi"] >= 8,
        consec_boards=int((today or {}).get("limit_times") or 0),
    )

    # Metaphysics pure-hype penalty
    if drv.meta_pct >= 50:
        score -= 20
        key_points.append(
            {"ok": False, "label": f"玄学/热梗情绪偏高({drv.meta_pct}%)", "detail": drv.meta_note}
        )

    # Converge onto UnifiedSelectionEngine (Layer-1 hard risk gate + Layer-2 objective bonus)
    verdict = evaluate_unified_stock(db, sym, base_score=score, trade_date=day)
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
        key_points.append({"ok": False, "label": "风险条件未通过", "detail": reason})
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

    if not complete:
        row = _pending(data, source_tag, why_watch)
        row.update(ai_grade=grade, pattern_label=pattern_label)
        row["ai_summary"].update(
            grade_label=grade_label,
            today_board=True,
            score=score,
            sector_zt_count=sec_zt,
            key_points=key_points,
            action_rule="十日均线尚不完整，暂不计算价位。",
        )
        return row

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
        "trade_date": day,
        "today_board": bool(today),
        "score": score,
        "industry": ind,
        "sector_zt_count": sec_zt,
        "price": q["price"],
        "pct_chg": q["pctChg"],
        "vol_mult": q["volMult"],
        "ma5": round(safe_float(q.get("ma5"), q["price"]), 2),
        "ma10": round(safe_float(q.get("ma10"), q["price"]), 2),
        "peak_chip": peak_chip,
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
            f"观察区间 {strike_low:.2f} 至 {strike_high:.2f} 元，防守和第一目标以当前计划为准。"
            if grade != "AVOID"
            else "当前未通过风险条件，留意上方原因。"
        ),
    }

    return {
        "symbol": sym,
        "name": data["name"],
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
