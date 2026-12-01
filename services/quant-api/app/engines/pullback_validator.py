"""Leader Pullback 4-Dimension Verification Engine & Odds/Position Sizer (docs/03 §2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.utils.math_safe import clamp, safe_div, safe_float


@dataclass
class PullbackCheck:
    ok: bool
    txt: str


@dataclass
class PullbackReport:
    checks: list[PullbackCheck]
    passed_count: int
    strike_low: float
    strike_high: float
    dev_10d_pct: float
    dev_30d_pct: float
    dev_note: str
    is_actionable_pullback: bool


def evaluate_pullback_4d(
    *,
    close: float,
    ma5: float,
    ma10: float,
    prev_close: float = 0.0,
    breakout_open: float | None = None,
    breakout_close: float | None = None,
    vol_ratio_vs_peak: float = 0.65,
    vol_mult_5d: float = 1.6,
    turnover_rate: float = 12.0,
    pct_chg: float = 0.0,
    sector_zt_count: int = 5,
    sector_dt_count: int = 0,
    high_leader_nuked: bool = False,
    dev_10d_pct: float = 35.0,
    dev_30d_pct: float = 55.0,
    under_monitor_warning: bool = False,
    is_strong_trend: bool = True,
) -> PullbackReport:
    """Evaluate all 4 pullback low-buy dimensions strictly per Quant Spec §2."""
    c = safe_float(close, 0.0)
    m5 = safe_float(ma5, c)
    m10 = safe_float(ma10, c)
    v_peak = safe_float(vol_ratio_vs_peak, 0.7)
    v_mult = safe_float(vol_mult_5d, 1.0)
    t_rate = safe_float(turnover_rate, 0.0)
    chg = safe_float(pct_chg, 0.0)
    d10 = clamp(safe_float(dev_10d_pct, 0.0), 0.0, 200.0)
    d30 = clamp(safe_float(dev_30d_pct, 0.0), 0.0, 300.0)

    # 1. Space floor check
    if breakout_open is not None and breakout_close is not None and breakout_close > breakout_open:
        half_body = (safe_float(breakout_open) + safe_float(breakout_close)) / 2.0
    else:
        half_body = m10 * 0.99

    if is_strong_trend:
        space_floor = m5 * 0.985
        space_ok = c >= space_floor and c >= m10 * 0.985
        space_txt = (
            f"空间底线达标：现价 {c:.2f} 守稳 MA5*0.985 ({space_floor:.2f})"
            if space_ok
            else f"空间破位警示：现价 {c:.2f} 跌破强趋势底线 {space_floor:.2f}（严防破位 A 杀）"
        )
    else:
        space_floor = max(m10, half_body)
        space_ok = c >= m10 and c >= half_body
        space_txt = (
            f"波段底线达标：守稳 MA10 ({m10:.2f}) 且不破突破阳线半分位 ({half_body:.2f})"
            if space_ok
            else f"破位警示：失守 MA10 ({m10:.2f}) 或突破阳线半分位 ({half_body:.2f})"
        )

    # 2. Volume shrink check
    is_climax_dump = (v_mult > 3.5) and (chg <= -3.0)
    if is_climax_dump:
        vol_ok = False
        vol_txt = f"天量派发警示：高位爆出 {v_mult:.2f}x 天量长阴 ({chg:+.2f}%)，主力出货严禁抄底"
    elif v_peak <= 0.80:
        vol_ok = True
        if t_rate > 35.0:
            vol_txt = f"缩量达标 ({v_peak * 100:.0f}% 前高量)，但换手 {t_rate:.1f}% > 35%，次日早盘需补验缩量"
        elif 0.45 <= v_peak <= 0.75:
            vol_txt = f"黄金缩量洗盘：回调量萎缩至前高 {v_peak * 100:.0f}%（落在 45%~75% 最佳甜区）"
        else:
            vol_txt = f"温和缩量达标：成交量萎缩至前高 {v_peak * 100:.0f}% (<=80%)"
    else:
        vol_ok = False
        vol_txt = f"量能未收敛：回调量占前高 {v_peak * 100:.0f}% (>80%)，筹码分歧尚未出清"

    # 3. Sector live protection check
    sector_ok = (sector_zt_count >= 3 and not high_leader_nuked) and (sector_dt_count < 3)
    if sector_ok:
        sec_txt = f"板块活口保护充分：主线当日涨停 {sector_zt_count} 家，高标未核按钮"
    else:
        sec_txt = (
            f"板块退潮警示：主线涨停仅 {sector_zt_count} 家 / 跌停 {sector_dt_count} 家"
            + ("，空间高标核按钮" if high_leader_nuked else "")
        )

    # 4. Severe anomaly margin check (10d 100% threshold -> usage < 70%)
    dev_ok = (d10 < 70.0) and (not under_monitor_warning)
    margin_10d = max(0.0, 100.0 - d10)
    if dev_ok:
        dev_txt = f"异动余量安全：10日偏离占用 {d10:.0f}%（距100%红线余量 {margin_10d:.0f}%），无停牌预警"
        dev_note = f"10日偏离 {d10:.0f}% / 30日 {d30:.0f}%（安全余量充足）"
    else:
        dev_txt = (
            f"异动红线预警：10日偏离已占用 {d10:.0f}% (>=70%)"
            + (" 且已触发重点监控" if under_monitor_warning else "，仅作情绪风向标严禁重仓接力")
        )
        dev_note = f"高危监管红线：10日偏离 {d10:.0f}%，禁重仓追接力"

    checks = [
        PullbackCheck(ok=space_ok, txt=space_txt),
        PullbackCheck(ok=vol_ok, txt=vol_txt),
        PullbackCheck(ok=sector_ok, txt=sec_txt),
        PullbackCheck(ok=dev_ok, txt=dev_txt),
    ]
    passed = sum(1 for item in checks if item.ok)

    # Golden strike zone bounded around MA5/MA10 support
    base_low = min(m5 * 0.985, m10 * 1.01) if m5 > 0 and m10 > 0 else c * 0.95
    base_high = max(m5 * 1.01, c * 0.99) if m5 > 0 else c * 0.99
    if base_low > base_high:
        base_low, base_high = base_high * 0.97, base_low

    return PullbackReport(
        checks=checks,
        passed_count=passed,
        strike_low=round(max(0.01, base_low), 2),
        strike_high=round(max(0.01, base_high), 2),
        dev_10d_pct=round(d10, 1),
        dev_30d_pct=round(d30, 1),
        dev_note=dev_note,
        is_actionable_pullback=(passed >= 3 and space_ok and vol_ok),
    )


def compute_odds_and_position(
    *,
    current_price: float,
    trig_price: float,
    stop_price: float,
    target_price: float,
    risk_budget_pct: float = 1.5,
) -> dict[str, Any]:
    """Compare Strike-Zone Low-Buy R:R & position cap vs +5% Chasing R:R (zero-div safe)."""
    cur = max(0.01, safe_float(current_price, 1.0))
    trig = max(0.01, safe_float(trig_price, cur))
    stop = max(0.01, safe_float(stop_price, trig * 0.94))
    target = max(0.01, safe_float(target_price, trig * 1.15))
    budget = clamp(safe_float(risk_budget_pct, 1.5), 0.5, 5.0)

    # Low-buy calculations
    low_risk = max(0.0, trig - stop)
    low_reward = max(0.0, target - trig)
    low_stop_pct = safe_div(low_risk, trig, 0.0) * 100.0
    low_upside_pct = safe_div(low_reward, trig, 0.0) * 100.0
    low_rr = safe_div(low_reward, low_risk, 0.0) if low_risk > 1e-6 else 0.0

    # Suggested max position cap = risk_budget / stop_loss_pct (capped at 35%)
    suggested_pos_pct = clamp(safe_div(budget, max(low_stop_pct, 1.0), 0.0) * 100.0, 0.0, 35.0)
    if low_rr < 1.2 or low_risk <= 1e-6:
        suggested_pos_pct = 0.0

    # +5% Chase anchored above max(current_price, trig_price) so declining stocks never invert R:R
    chase_entry = round(max(cur, trig) * 1.05, 2)
    chase_risk = max(0.01, chase_entry - stop)
    chase_reward = max(0.0, target - chase_entry)
    chase_stop_pct = safe_div(chase_risk, chase_entry, 0.0) * 100.0
    chase_upside_pct = safe_div(chase_reward, chase_entry, 0.0) * 100.0
    chase_rr = safe_div(chase_reward, chase_risk, 0.0) if chase_risk > 1e-6 else 0.0

    return {
        "trig_price": round(trig, 2),
        "stop_price": round(stop, 2),
        "target_price": round(target, 2),
        "risk_budget_pct": round(budget, 2),
        "low_buy": {
            "stop_loss_pct": round(low_stop_pct, 2),
            "upside_pct": round(low_upside_pct, 2),
            "rr_ratio": round(low_rr, 2),
            "suggested_pos_pct": round(suggested_pos_pct, 1),
            "verdict": "赔率优越·可执行击球带低吸" if low_rr >= 2.0 else "赔率偏窄·等待更深回踩",
        },
        "chase_plus5": {
            "entry_price": chase_entry,
            "stop_loss_pct": round(chase_stop_pct, 2),
            "upside_pct": round(chase_upside_pct, 2),
            "rr_ratio": round(chase_rr, 2),
            "verdict": "负期望追高陷阱·禁止追涨" if chase_rr < 1.2 else "追高盈亏比衰减显著",
        },
    }
