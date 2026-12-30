"""Space dragons, board ladder gaps, theme role dissection & big-noodle scanner."""

from __future__ import annotations

from typing import Any

from app.domains.market.pulse_fields import observed
from app.engines.anomaly_space_engine import calc_limit_down, detect_board_spec
from app.engines.call_auction.seal_state_machine import is_locked_lower
from app.engines.driver_attribution import attribute_stock_drivers
from app.services.market_data_service import fmt_hhmm, normalize_symbol
from app.utils.math_safe import safe_div, safe_float


def _format_space_dragons(sealed_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not sealed_rows:
        return []
    ordered = sorted(
        sealed_rows,
        key=lambda r: (
            -int(r.get("limit_times") or 1),
            str(r.get("first_time") or "15:00"),
            -safe_float(r.get("fd_amount_yi"), 0.0),
        ),
    )
    max_b = int(ordered[0].get("limit_times") or 1)
    selected = [r for r in ordered if int(r.get("limit_times") or 1) >= max(2, max_b - 2)][:6]
    if not selected:
        selected = ordered[:5]

    out: list[dict[str, Any]] = []
    for r in selected:
        sym = normalize_symbol(str(r.get("symbol") or ""))
        name = str(r.get("name") or sym)
        bc = int(r.get("limit_times") or 1)
        ftime = fmt_hhmm(str(r.get("first_time") or "")) or "—"
        open_t = int(r.get("open_times") or 0)
        fd_yi = round(safe_float(r.get("fd_amount_yi"), 0.0), 2)
        amt_yi = round(safe_float(r.get("amount_yi"), 0.0), 1)
        pct = round(safe_float(r.get("pct_chg"), 10.0), 2)
        ind = str(r.get("industry") or "核心板块")

        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(amt_yi >= 8.0), consec_boards=bc)
        meta_warn = drv.meta_pct >= 50
        drv_label = "情绪/玄学偏重" if meta_warn else ("主线景气" if drv.fund_pct >= 50 else "趋势共振")

        if ftime <= "09:30" and open_t == 0:
            sq, qt = "一字加速", "up"
            verdict = f"筹码极度锁死（封单{fd_yi:.2f}亿），无换手一字次日谨防放量爆头，无先手切忌硬顶。"
        elif ftime <= "09:45" and open_t == 0:
            sq, qt = "早盘秒板", "up"
            verdict = f"{ftime} 早盘主动抢先手封死，辨识度拉满，明早竞价强弱直接锚定全场接力情绪。"
        elif open_t == 0 and amt_yi >= 5.0:
            sq, qt = "换手强板", "gold"
            verdict = f"充分换手成交{amt_yi:.1f}亿后封死未开板，筹码结构健康，具备继续拓展高度潜力。"
        elif open_t <= 2:
            sq, qt = "分歧回封", "optic"
            verdict = f"盘中经历{open_t}次分歧换手回封（封单{fd_yi:.2f}亿），明早必须弱转强高开才算超预期。"
        else:
            sq, qt = "烂板承压", "down"
            verdict = f"盘中反复炸板{open_t}次、筹码分歧过大，次日若低开无强承接严防核按钮。"

        out.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "boards": bc,
                "first_time": ftime,
                "open_times": open_t,
                "fd_amount_yi": fd_yi,
                "amount_yi": amt_yi,
                "pct_chg": pct,
                "seal_quality": sq,
                "quality_tone": qt,
                "drv_label": drv_label,
                "meta_warn": meta_warn,
                "verdict": verdict,
            }
        )
    return out


def _compute_ladder_gaps(sealed_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    by_b: dict[int, list[str]] = {}
    for r in sealed_rows:
        bc = int(r.get("limit_times") or 1)
        by_b.setdefault(bc, []).append(str(r.get("name") or r.get("symbol")))
    if not by_b:
        return [], "当日无有效连板高度记录，短线接力情绪极弱，以低吸或防守为主。"

    max_b = max(by_b.keys())
    gaps: list[dict[str, Any]] = []
    missing_levels: list[int] = []
    for b in range(max_b, 0, -1):
        names = by_b.get(b, [])
        if b >= 2 and not names:
            missing_levels.append(b)
        gaps.append({"boards": b, "count": len(names), "names": names[:4]})

    if missing_levels:
        miss_str = "、".join(f"{m}板" for m in missing_levels)
        low_b = max(1, min(missing_levels) - 1)
        alert = f"梯队出现断层（缺失 {miss_str}），最高 {max_b} 板独木难支；高标一旦分歧，资金易回流 {low_b} 进 {low_b + 1} 或低位首板做身位卡位。"
    elif max_b >= 5:
        alert = f"连板梯队完整（1 ➔ {max_b} 板无断层），短线接力生态顺畅，盯紧高标与中位晋级换手。"
    elif max_b >= 3:
        alert = f"连板高度停留在 {max_b} 板，梯队虽无断层但空间尚未完全打开，宜围绕主线核心做 1 进 2 或分歧低吸。"
    else:
        alert = f"全场高度被压制在 {max_b} 板，高度打不开时切忌盲目接力，重点看趋势容量核心承接。"
    return gaps, alert


def _dissect_theme_roles(
    members: list[dict[str, Any]],
    zt_by_sym: dict[str, dict[str, Any]],
    brk_by_sym: dict[str, dict[str, Any]],
    *, stage: str = "",
) -> list[dict[str, Any]]:
    """Dissect a theme's stocks into veteran roles: 点火先锋 / 空间高度 / 容量中军 / 20cm弹性 / 跟风警示."""
    if not members:
        return []
    roles: list[dict[str, Any]] = []
    used: set[str] = set()

    def _make_item(row: dict[str, Any], role: str, tone: str, note: str) -> dict[str, Any]:
        sym = normalize_symbol(str(row["symbol"]))
        zt = zt_by_sym.get(sym)
        brk = brk_by_sym.get(sym)
        return {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(row.get("name") or sym),
            "role": role,
            "role_tone": tone,
            "pct_chg": round(safe_float(row.get("pct_chg"), 0.0), 2),
            "amount_yi": round(safe_float(row.get("amount_yi"), 0.0), 1),
            "boards": int(zt.get("limit_times") or 0) if zt else 0,
            "first_time": fmt_hhmm(str((zt or brk or {}).get("first_time") or "")) or "",
            "fd_amount_yi": round(safe_float((zt or {}).get("fd_amount_yi"), 0.0), 2),
            "is_break": bool(brk is not None and zt is None),
            "tag_note": note,
        }

    # 1. 空间高度 (highest consecutive boards >= 2)
    multi_boards = [
        m for m in members
        if int((zt_by_sym.get(normalize_symbol(str(m["symbol"]))) or {}).get("limit_times") or 0) >= 2
    ]
    if multi_boards:
        multi_boards.sort(
            key=lambda m: (
                -int(zt_by_sym[normalize_symbol(str(m["symbol"]))].get("limit_times") or 0),
                str(zt_by_sym[normalize_symbol(str(m["symbol"]))].get("first_time") or "15:00"),
            )
        )
        top = multi_boards[0]
        sym = normalize_symbol(str(top["symbol"]))
        used.add(sym)
        bc = int(zt_by_sym[sym].get("limit_times") or 2)
        roles.append(_make_item(top, "空间高度", "up", f"{bc}板身位标杆"))

    # 2. 点火先锋 (earliest sealed limit-up)
    zt_members = [m for m in members if normalize_symbol(str(m["symbol"])) in zt_by_sym and normalize_symbol(str(m["symbol"])) not in used]
    if zt_members:
        zt_members.sort(
            key=lambda m: (
                str(zt_by_sym[normalize_symbol(str(m["symbol"]))].get("first_time") or "15:00"),
                -safe_float(zt_by_sym[normalize_symbol(str(m["symbol"]))].get("fd_amount_yi"), 0.0),
            )
        )
        ig = zt_members[0]
        sym = normalize_symbol(str(ig["symbol"]))
        used.add(sym)
        ft = fmt_hhmm(str(zt_by_sym[sym].get("first_time") or ""))
        roles.append(_make_item(ig, "点火先锋", "up", f"{ft or '早盘'}率先封板定调"))

    # 3. 20cm弹性 (300/688 surging >= 10% or 20cm limit-up)
    elastic = [
        m for m in members
        if normalize_symbol(str(m["symbol"])) not in used
        and str(m["symbol"]).split(".")[0].startswith(("300", "301", "688"))
        and safe_float(m.get("pct_chg"), 0.0) >= 9.0
    ]
    if elastic:
        elastic.sort(key=lambda m: (-safe_float(m.get("pct_chg"), 0.0), -safe_float(m.get("amount_yi"), 0.0)))
        el = elastic[0]
        sym = normalize_symbol(str(el["symbol"]))
        used.add(sym)
        roles.append(_make_item(el, "20cm弹性", "purple", "大号高弹性先锋"))

    from .focus_qualification import qualifies_b1
    cap_cands = [m for m in members if m["symbol"] not in used and not m.get("soft")
                 and not m.get("hard") and qualifies_b1(m,stage)]
    if cap_cands:
        cap_cands.sort(key=lambda m: (-m["amount_yi"], m["symbol"]))
        cap = cap_cands[0]
        sym = normalize_symbol(str(cap["symbol"]))
        used.add(sym)
        roles.append(_make_item(cap, "容量中军", "gold", f"成交{safe_float(cap.get('amount_yi')):.1f}亿"))

    # 5. 跟风警示 (broken limit-up or afternoon late weak follower)
    brk_cands = [m for m in members if normalize_symbol(str(m["symbol"])) in brk_by_sym and normalize_symbol(str(m["symbol"])) not in used]
    if brk_cands:
        brk_cands.sort(key=lambda m: safe_float(m.get("pct_chg"), 0.0))
        bk = brk_cands[0]
        sym = normalize_symbol(str(bk["symbol"]))
        used.add(sym)
        roles.append(_make_item(bk, "炸板警示", "down", "盘中触及涨停后开板"))
    elif len(roles) < 4:
        # Add one more active front runner if available
        rest = [m for m in members if normalize_symbol(str(m["symbol"])) not in used]
        rest.sort(key=lambda m: (-safe_float(m.get("pct_chg"), 0.0), -safe_float(m.get("amount_yi"), 0.0)))
        if rest:
            ex = rest[0]
            sym = normalize_symbol(str(ex["symbol"]))
            used.add(sym)
            if safe_float(ex.get("pct_chg"), 0.0) >= 8.0:
                roles.append(_make_item(ex, "助攻前排", "optic", "前排合力助攻"))

    return roles[:4]


def _compose_theme_battle_summary(
    theme_name: str,
    rank_idx: int,
    roles: list[dict[str, Any]],
    pct_chg: float,
    tier_tag: str = "支线轮动",
    trend_pos: str = "震荡整理",
) -> str:
    summary = f"「{theme_name}」当日 {pct_chg:+.1f}%，阶段判断为{tier_tag}，多日走势为{trend_pos}。"
    if not roles:
        return summary + "缺少可核对的成员表现。"
    if any(r["role"] == "炸板警示" for r in roles):
        return summary + "有成分股盘中开板，关注次日分化。"
    return summary + "对照领涨股与板块的次日表现，检查强度能否延续。"


def closing_limit(symbol: str, row: dict) -> bool | None:
    """Raw daily prices only. Never reconstruct yesterday's price from a rounded return."""
    prev, close, low = (
        observed(row.get("raw_" + k, row.get(k)), positive=True) for k in ("prev_close", "close", "low")
    )
    if None in (prev, close, low) or low > close:
        return None
    spec = detect_board_spec(symbol, row.get("name") or "")
    lower = calc_limit_down(prev, spec.limit_ratio)
    if low < lower:
        return None
    if close != low or close != lower:
        return False
    if spec.board_kind in {"ST", "BSE"}:
        return True
    return is_locked_lower(symbol, dict(raw_prev_close=prev, raw_close=close, raw_low=low), at_close=True)


def _locked_row(sym, snapshot, pool):
    amount = observed(snapshot.get("amount_yi"), pool.get("amount_yi"))
    trade = f"（成交{amount:.1f}亿）" if amount is not None else ""
    pct = observed(snapshot.get("pct_chg"), pool.get("pct_chg"))
    if pct is None and closing_limit(sym, snapshot):
        close = observed(snapshot.get("raw_close"), snapshot.get("close"))
        prev = observed(snapshot.get("raw_prev_close"), snapshot.get("prev_close"))
        pct = round(100 * (close / prev - 1), 2)
    return dict(
        symbol=sym, code=sym.split(".")[0],
        name=snapshot.get("name") or pool.get("name") or sym,
        industry=snapshot.get("industry") or pool.get("industry") or "A股",
        pct_chg=pct, amount_yi=amount, risk_tag="跌停核按钮", is_limit_down=True,
        trap_reason=f"收盘封死跌停{trade}，退潮核按钮情绪源，切勿盲目接飞刀。",
    )


def _scan_noodles(
    lp_rows: list[dict[str, Any]],
    snap_rows: list[dict[str, Any]],
    yes_high_feedback: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build 3 concrete loss-effect lists: broken boards, limit-downs/nukes, deep intraday retrace traps."""
    snap_by_sym = {normalize_symbol(str(r["symbol"])): r for r in snap_rows}

    broken_boards: list[dict[str, Any]] = []

    for r in lp_rows:
        sym = normalize_symbol(str(r["symbol"]))
        name = str(r.get("name") or sym)
        ind = str(r.get("industry") or "A股")
        pct = round(safe_float(r.get("pct_chg"), 0.0), 2)
        amt = round(safe_float(r.get("amount_yi"), 0.0), 1)
        sq = snap_by_sym.get(sym)
        high_px = safe_float((sq or {}).get("high"), 0.0)
        close_px = safe_float((sq or {}).get("close"), safe_float(r.get("close"), 0.0))
        if high_px > 0 and close_px > 0:
            dd_pct = round(safe_div(close_px - high_px, high_px, 0.0) * 100.0, 2)
        else:
            cap_pct = 20.0 if sym.split(".")[0].startswith(("300", "301", "688")) else 10.0
            dd_pct = round(min(0.0, pct - cap_pct), 2)

        if r.get("limit_type") == "u" and r.get("is_break"):
            ft = fmt_hhmm(str(r.get("first_time") or "")) or "盘中"
            open_t = int(r.get("open_times") or 1)
            if dd_pct <= -6.0:
                reason = f"{ft} 封板后被砸开，高点回撤 {abs(dd_pct):.1f}%，打板客当日直接吃大面。"
                rtag = "炸板大面"
            elif ft >= "13:00":
                reason = f"午后 {ft} 跟风拉板回落，属于典型后排偷鸡失手，次日容易低开套人。"
                rtag = "午后跟风炸"
            else:
                reason = f"盘中开板 {open_t} 次未能回封（成交{amt:.1f}亿），承接不济谨防次日核按钮。"
                rtag = "分歧炸板"
            broken_boards.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": name,
                    "industry": ind,
                    "pct_chg": pct,
                    "high_drawdown_pct": dd_pct,
                    "amount_yi": amt,
                    "open_times": open_t,
                    "first_time": ft,
                    "trap_reason": reason,
                    "risk_tag": rtag,
                }
            )
    # A nonempty provider pool can still omit individual locked closes.
    locked = {
        normalize_symbol(str(r["symbol"])): r for r in lp_rows
        if str(r.get("limit_type")).lower() == "d" and not r.get("is_break")
    }
    for sym, bar in snap_by_sym.items():
        if closing_limit(sym, bar):
            locked.setdefault(sym, {})
    limit_downs_and_nukes = [_locked_row(s, snap_by_sym.get(s, {}), r) for s, r in locked.items()]
    seen_nukes = set(locked)
    for yf in yes_high_feedback:
        if yf["symbol"] not in seen_nukes and not yf.get("promoted") and yf["close_pct"] < -3.0:
            seen_nukes.add(yf["symbol"])
            auction = f"（竞价 {yf['auc_pct']:+.1f}%）" if yf.get("auc_pct") is not None else ""
            limit_downs_and_nukes.append(
                {
                    "symbol": yf["symbol"],
                    "code": yf["code"],
                    "name": yf["name"],
                    "industry": "昨日连板",
                    "pct_chg": yf["close_pct"],
                    "amount_yi": observed(snap_by_sym.get(yf["symbol"], {}).get("amount_yi"), yf.get("amount_yi")),
                    "trap_reason": f"昨日 {yf['pre_boards']} 板高标今日断板大跌 {yf['close_pct']:+.1f}%{auction}，高位接力负反馈明显。",
                    "risk_tag": "高标断板核" if yf["close_pct"] <= -4 else "断板大阴警示",
                    "is_limit_down": False,
                }
            )

    broken_boards.sort(key=lambda x: (x["high_drawdown_pct"], x["pct_chg"], -x["amount_yi"]))
    limit_downs_and_nukes.sort(key=lambda x: (
        x["pct_chg"] is None, x["pct_chg"], -(x["amount_yi"] or 0), x["symbol"]
    ))

    # Full-market deep intraday retrace traps (冲高回落大面: reached >= +5% intraday, dropped >= 6.5% from high)
    deep_retrace_traps: list[dict[str, Any]] = []
    for sr in snap_rows:
        if "ST" in str(sr.get("name")).upper() or "退" in str(sr.get("name")):
            continue
        pre = safe_float(sr.get("prev_close"), 0.0)
        hi = safe_float(sr.get("high"), 0.0)
        cl = safe_float(sr.get("close"), 0.0)
        amt = safe_float(sr.get("amount_yi"), 0.0)
        if pre <= 0 or hi <= 0 or cl <= 0 or amt < 1.5:
            continue
        hi_pct = safe_div(hi - pre, pre, 0.0) * 100.0
        dd_pct = safe_div(cl - hi, hi, 0.0) * 100.0
        if hi_pct >= 5.0 and dd_pct <= -6.0:
            sym = normalize_symbol(str(sr["symbol"]))
            name = str(sr.get("name") or sym)
            drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(amt >= 10.0), consec_boards=0)
            meta_warn = drv.meta_pct >= 50
            trap_reason = (
                f"盘中一度冲高至 +{hi_pct:.1f}%，收盘回落至 {safe_float(sr.get('pct_chg')):+.1f}%（高点回撤 {abs(dd_pct):.1f}%）。"
            )
            if meta_warn:
                trap_reason += " 名称联想仅作线索。"
            deep_retrace_traps.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": name,
                    "industry": str(sr.get("industry") or "A股"),
                    "high_pct": round(hi_pct, 2),
                    "pct_chg": round(safe_float(sr.get("pct_chg"), 0.0), 2),
                    "drawdown_pct": round(dd_pct, 2),
                    "amount_yi": round(amt, 1),
                    "trap_reason": trap_reason,
                    "meta_warn": meta_warn,
                }
            )
    deep_retrace_traps.sort(key=lambda x: (x["drawdown_pct"], -x["amount_yi"]))

    return broken_boards, limit_downs_and_nukes, deep_retrace_traps


