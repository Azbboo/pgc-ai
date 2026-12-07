"""Deterministic A-share 10-day severe regulatory anomaly safety-space simulation engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change

SafetyMode = Literal["EXACT", "SIMPLE"]

# Standard CN A-share market closure dates (2025-2027) beyond Sat/Sun.
_CN_MARKET_HOLIDAYS: set[str] = {
    # 2025
    "2025-01-01",
    "2025-01-28", "2025-01-29", "2025-01-30", "2025-01-31",
    "2025-02-01", "2025-02-02", "2025-02-03", "2025-02-04",
    "2025-04-04", "2025-05-01", "2025-05-02", "2025-05-05",
    "2025-06-02",
    "2025-10-01", "2025-10-02", "2025-10-03", "2025-10-06", "2025-10-07", "2025-10-08",
    # 2026
    "2026-01-01", "2026-01-02",
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23",
    "2026-04-06",
    "2026-05-01", "2026-05-04", "2026-05-05",
    "2026-06-19",
    "2026-09-25",
    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    # 2027
    "2027-01-01",
    "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11",
    "2027-04-05",
    "2027-05-03", "2027-05-04", "2027-05-05",
    "2027-06-09",
    "2027-09-15",
    "2027-10-01", "2027-10-04", "2027-10-05", "2027-10-06", "2027-10-07",
}


@dataclass(frozen=True)
class BoardSpec:
    board_kind: str  # MAIN | CHINEXT | STAR | BSE | ST
    board_label: str
    limit_ratio: float
    ord_3d_pct: float
    ord_10d_limit: int
    severe_10d_pct: float
    severe_30d_pct: float
    bench_key: str  # sh | cy | kc50


def detect_board_spec(symbol: str, name: str = "") -> BoardSpec:
    """Resolve exchange board rules (limit ratio, ordinary/severe anomaly thresholds, benchmark)."""
    clean_name = (name or "").upper()
    sym_upper = (symbol or "").strip().upper()
    code = sym_upper.split(".")[0]

    if "ST" in clean_name:
        return BoardSpec("ST", "ST 5%", 0.05, 12.0, 4, 100.0, 200.0, "sh")
    if sym_upper.endswith(".BJ") or code.startswith(("8", "4", "92")):
        return BoardSpec("BSE", "北交所 30%", 0.30, 30.0, 3, 100.0, 200.0, "sh")
    if code.startswith(("300", "301")):
        return BoardSpec("CHINEXT", "创业板 20%", 0.20, 30.0, 3, 100.0, 200.0, "cy")
    if code.startswith(("688", "689")):
        return BoardSpec("STAR", "科创板 20%", 0.20, 30.0, 3, 100.0, 200.0, "kc50")
    return BoardSpec("MAIN", "主板 10%", 0.10, 20.0, 4, 100.0, 200.0, "sh")


def round_cent(value: float) -> float:
    """Round price to exact 0.01 yuan using A-share half-up convention."""
    v = safe_float(value, 0.0)
    if v <= 0:
        return 0.0
    return float(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def floor_cent(value: float) -> float:
    """Floor price to 0.01 yuan safely."""
    v = safe_float(value, 0.0)
    if v <= 0:
        return 0.0
    return float(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def calc_limit_up(prev_close: float, limit_ratio: float) -> float:
    """Compute exact A-share limit-up price rounded to 0.01 yuan."""
    pc = safe_float(prev_close, 0.0)
    if pc <= 0:
        return 0.0
    d_pc = Decimal(str(pc))
    d_mult = Decimal("1") + Decimal(str(limit_ratio))
    return float((d_pc * d_mult).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def calc_limit_down(prev_close: float, limit_ratio: float) -> float:
    """Compute exact A-share limit-down price rounded to 0.01 yuan."""
    pc = safe_float(prev_close, 0.0)
    if pc <= 0:
        return 0.0
    d_pc = Decimal(str(pc))
    d_mult = Decimal("1") - Decimal(str(limit_ratio))
    return max(0.01, float((d_pc * d_mult).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))


def next_cn_trading_dates(as_of_iso: str, count: int = 10) -> list[dict[str, Any]]:
    """Return next `count` CN A-share trading dates after `as_of_iso` skipping weekends and holidays."""
    try:
        cur = date.fromisoformat(str(as_of_iso)[:10])
    except ValueError:
        cur = date.today()
    out: list[dict[str, Any]] = []
    guard = 0
    while len(out) < count and guard < 120:
        cur = cur + timedelta(days=1)
        guard += 1
        iso = cur.isoformat()
        if cur.weekday() >= 5 or iso in _CN_MARKET_HOLIDAYS:
            continue
        idx = len(out) + 1
        out.append({"day_idx": idx, "iso": iso, "mmdd": iso[5:], "label": f"T+{idx}"})
    return out


def _window_cap_price(
    closes: list[float],
    dates: list[str],
    idx_levels: list[float],
    t: int,
    max_window: int,
    threshold_ratio: float,
) -> tuple[float, str, float]:
    """Find tightest cap price across lookback 1..max_window ending at step t."""
    best_cap = float("inf")
    best_date = dates[max(0, t - 1)]
    best_base_close = closes[max(0, t - 1)]
    limit_w = min(max_window, t)
    for w in range(1, limit_w + 1):
        base_idx = t - w
        base_c = closes[base_idx]
        if base_c <= 0:
            continue
        idx_ret = safe_div(idx_levels[t], idx_levels[base_idx], 1.0) - 1.0
        cap = base_c * (1.0 + threshold_ratio + idx_ret)
        if cap < best_cap:
            best_cap = cap
            best_date = dates[base_idx]
            best_base_close = base_c
    if best_cap == float("inf"):
        return 0.0, "", 0.0
    return best_cap, best_date, best_base_close


def _max_window_deviation_pct(
    closes: list[float],
    idx_levels: list[float],
    end_idx: int,
    max_window: int,
) -> float:
    """Maximum cumulative benchmark-adjusted deviation (%) across 1..max_window ending at end_idx."""
    if end_idx <= 0 or closes[end_idx] <= 0:
        return 0.0
    best = 0.0
    for w in range(1, min(max_window, end_idx) + 1):
        base_c = closes[end_idx - w]
        if base_c <= 0:
            continue
        stock_ret = (closes[end_idx] / base_c) - 1.0
        idx_ret = safe_div(idx_levels[end_idx], idx_levels[end_idx - w], 1.0) - 1.0
        dev_pct = (stock_ret - idx_ret) * 100.0
        if dev_pct > best:
            best = dev_pct
    return round(max(0.0, best), 2)


def _passes_strict_safe_cap(
    candidate_px: float,
    closes: list[float],
    idx_levels: list[float],
    t: int,
    severe_10d_ratio: float = 1.0,
    severe_30d_ratio: float = 2.0,
) -> bool:
    """Verify candidate close keeps all 10d and 30d deviations strictly below thresholds."""
    if candidate_px <= 0:
        return True
    for w in range(1, min(10, t) + 1):
        base_c = closes[t - w]
        if base_c <= 0:
            continue
        dev = (candidate_px / base_c - 1.0) - (safe_div(idx_levels[t], idx_levels[t - w], 1.0) - 1.0)
        if dev >= severe_10d_ratio - 1e-9:
            return False
    for w in range(1, min(30, t) + 1):
        base_c = closes[t - w]
        if base_c <= 0:
            continue
        dev = (candidate_px / base_c - 1.0) - (safe_div(idx_levels[t], idx_levels[t - w], 1.0) - 1.0)
        if dev >= severe_30d_ratio - 1e-9:
            return False
    return True


def _count_ordinary_anomalies_10d(
    closes: list[float],
    idx_levels: list[float],
    ord_3d_pct: float,
) -> int:
    """Count non-overlapping ordinary abnormal fluctuations in the trailing 10 trading days."""
    n = len(closes)
    if n < 3:
        return 0
    start = max(2, n - 10)
    last_trigger = start - 1
    count = 0
    for i in range(start, n):
        triggered = False
        for span in (2, 3):
            base = i - span
            if base < max(0, last_trigger):
                continue
            if closes[base] <= 0 or closes[i] <= 0:
                continue
            dev_pct = ((closes[i] / closes[base] - 1.0) - (safe_div(idx_levels[i], idx_levels[base], 1.0) - 1.0)) * 100.0
            if abs(dev_pct) >= ord_3d_pct:
                triggered = True
                break
        if triggered:
            count += 1
            last_trigger = i
    return count


def _run_horizon_path(
    *,
    spec: BoardSpec,
    base_closes: list[float],
    base_dates: list[str],
    base_idx_levels: list[float],
    future_dates: list[dict[str, Any]],
    mode: SafetyMode,
    assumed_index_pct: float,
    custom_overrides: dict[int, float] | None,
) -> tuple[list[dict[str, Any]], float, int]:
    """Run T+1..T+H simulation and return (day_cells, cum_pct, consec_limit_days)."""
    closes = list(base_closes)
    dates = list(base_dates)
    idx_levels = list(base_idx_levels)
    t0 = len(closes) - 1

    # Baseline safe cap right at T+0 to help evaluate T+1 roll-off release
    c10_0, _, _ = _window_cap_price(closes, dates, idx_levels, t0, 10, 1.0)
    c30_0, _, _ = _window_cap_price(closes, dates, idx_levels, t0, 30, 2.0)
    prev_safe_cap = floor_cent(round_cent(min(c10_0, c30_0)) - 0.01) if min(c10_0, c30_0) > 0 else 0.0
    prev_bottleneck = "NONE" if prev_safe_cap >= calc_limit_up(closes[t0], spec.limit_ratio) else "CAP"

    idx_step_mult = 1.0 if mode == "SIMPLE" else max(0.85, 1.0 + safe_float(assumed_index_pct, 0.0) / 100.0)
    overrides = custom_overrides or {}
    cells: list[dict[str, Any]] = []

    for fd in future_dates:
        day_idx = int(fd["day_idx"])
        prev_close = closes[-1]
        dates.append(str(fd["iso"]))
        idx_levels.append(idx_levels[-1] * idx_step_mult)
        t = len(closes)  # index of this simulated day once appended

        # Temporarily evaluate caps with idx_levels[t]
        cap10_px, base10_date, _ = _window_cap_price(closes, dates, idx_levels, t, 10, 1.0)
        cap30_px, base30_date, _ = _window_cap_price(closes, dates, idx_levels, t, 30, 2.0)
        raw_min_cap = min(cap10_px, cap30_px)
        trigger_px = round_cent(raw_min_cap)
        safe_cap_px = floor_cent(trigger_px - 0.01) if trigger_px > 0.01 else 0.0
        while safe_cap_px > 0.01 and not _passes_strict_safe_cap(safe_cap_px, closes, idx_levels, t):
            safe_cap_px = round_cent(safe_cap_px - 0.01)

        lim_up = calc_limit_up(prev_close, spec.limit_ratio)
        lim_down = calc_limit_down(prev_close, spec.limit_ratio)

        if safe_cap_px >= lim_up:
            bottleneck = "NONE"
            tight_base_date = base10_date if cap10_px <= cap30_px else base30_date
        elif cap10_px <= cap30_px:
            bottleneck = "10D_100"
            tight_base_date = base10_date
        else:
            bottleneck = "30D_200"
            tight_base_date = base30_date

        # Window roll-off metadata (bar leaving 10d or 30d window today)
        roll_idx = t - 11 if cap10_px <= cap30_px else t - 31
        rolled_off_date = dates[roll_idx] if 0 <= roll_idx < len(dates) else ""
        rolled_off_close = round(closes[roll_idx], 2) if 0 <= roll_idx < len(closes) else 0.0
        window_released = bool(
            rolled_off_date
            and prev_bottleneck != "NONE"
            and (
                (bottleneck == "NONE")
                or (safe_cap_px > prev_safe_cap + 0.02 and safe_cap_px > prev_close)
            )
        )

        is_overridden = day_idx in overrides
        would_trigger = False
        if is_overridden:
            ov_pct = clamp(safe_float(overrides[day_idx], 0.0), -spec.limit_ratio * 100.0, spec.limit_ratio * 100.0)
            target_px = round_cent(prev_close * (1.0 + ov_pct / 100.0))
            sim_close = clamp(target_px, lim_down, lim_up)
            would_trigger = trigger_px > 0 and sim_close >= trigger_px
            if would_trigger:
                status = "TRIGGERED"
            elif sim_close >= lim_up:
                status = "LIMIT_UP"
            elif sim_close > prev_close:
                status = "PARTIAL"
            else:
                status = "NO_ROOM"
        else:
            if safe_cap_px >= lim_up:
                sim_close = lim_up
                status = "LIMIT_UP"
            elif safe_cap_px > prev_close:
                sim_close = safe_cap_px
                status = "PARTIAL"
            else:
                sim_close = prev_close
                status = "NO_ROOM"

        pct_chg = safe_pct_change(sim_close, prev_close)
        max_safe_pct = safe_pct_change(min(lim_up, safe_cap_px) if safe_cap_px > 0 else prev_close, prev_close)
        trigger_pct = safe_pct_change(trigger_px, prev_close) if trigger_px > 0 else 0.0

        closes.append(sim_close)
        prev_safe_cap = safe_cap_px
        prev_bottleneck = bottleneck

        cells.append(
            {
                "day_idx": day_idx,
                "trade_date": str(fd["iso"]),
                "mmdd": str(fd["mmdd"]),
                "label": str(fd["label"]),
                "pct_chg": pct_chg,
                "max_safe_pct": max_safe_pct,
                "sim_close": round(sim_close, 2),
                "safe_cap_price": round(safe_cap_px, 2),
                "trigger_price": round(trigger_px, 2),
                "trigger_pct": trigger_pct,
                "limit_up_price": round(lim_up, 2),
                "status": status,
                "bottleneck": bottleneck,
                "tight_base_date": tight_base_date,
                "rolled_off_date": rolled_off_date,
                "rolled_off_close": rolled_off_close,
                "window_released": window_released,
                "is_overridden": is_overridden,
                "would_trigger": would_trigger,
            }
        )

    cum_pct = safe_pct_change(closes[-1], base_closes[t0])
    consec_limit = 0
    for c in cells:
        if c["status"] == "LIMIT_UP":
            consec_limit += 1
        else:
            break
    return cells, cum_pct, consec_limit


def compute_safety_space(
    *,
    symbol: str,
    name: str,
    history_bars: list[dict[str, Any]],
    mode: SafetyMode = "EXACT",
    assumed_index_pct: float = 0.0,
    custom_overrides: dict[int, float] | None = None,
    horizon: int = 10,
) -> dict[str, Any]:
    """Simulate future H-day severe anomaly safety space from historical daily closes."""
    spec = detect_board_spec(symbol, name)
    clean_bars = [
        {
            "trade_date": str(b["trade_date"])[:10],
            "close": safe_float(b.get("close"), 0.0),
            "bench_pct": safe_float(b.get("bench_pct"), 0.0),
        }
        for b in (history_bars or [])
        if safe_float(b.get("close"), 0.0) > 0.0
    ]
    clean_bars.sort(key=lambda x: x["trade_date"])

    if len(clean_bars) < 2:
        as_of = clean_bars[-1]["trade_date"] if clean_bars else date.today().isoformat()
        last_close = round(clean_bars[-1]["close"], 2) if clean_bars else 0.0
        future_dates = next_cn_trading_dates(as_of, horizon)
        return {
            "symbol": symbol,
            "name": name or symbol,
            "board_kind": spec.board_kind,
            "board_label": spec.board_label,
            "limit_ratio_pct": int(round(spec.limit_ratio * 100)),
            "as_of_date": as_of,
            "close": last_close,
            "dev_10d_pct": 0.0,
            "dev_30d_pct": 0.0,
            "room_to_trigger_pct": 100.0,
            "ord_anomaly_count_10d": 0,
            "ord_anomaly_limit": spec.ord_10d_limit,
            "ord_anomaly_risk": "SAFE",
            "risk_level": "SAFE",
            "t1_safe_cap_price": 0.0,
            "t1_trigger_price": 0.0,
            "t1_trigger_pct": 0.0,
            "t1_max_safe_pct": 0.0,
            "t1_status": "NO_ROOM",
            "t1_bottleneck": "NONE",
            "cum_10d_pct": 0.0,
            "consec_safe_limit_days": 0,
            "control_hint": "",
            "days": [
                {
                    "day_idx": fd["day_idx"],
                    "trade_date": fd["iso"],
                    "mmdd": fd["mmdd"],
                    "label": fd["label"],
                    "pct_chg": 0.0,
                    "max_safe_pct": 0.0,
                    "sim_close": last_close,
                    "safe_cap_price": 0.0,
                    "trigger_price": 0.0,
                    "trigger_pct": 0.0,
                    "limit_up_price": calc_limit_up(last_close, spec.limit_ratio),
                    "status": "NO_ROOM",
                    "bottleneck": "NONE",
                    "tight_base_date": "",
                    "rolled_off_date": "",
                    "rolled_off_close": 0.0,
                    "window_released": False,
                    "is_overridden": False,
                    "would_trigger": False,
                }
                for fd in future_dates
            ],
        }

    base_closes = [b["close"] for b in clean_bars]
    base_dates = [b["trade_date"] for b in clean_bars]
    idx_levels = [100.0]
    for b in clean_bars[1:]:
        step = 1.0 if mode == "SIMPLE" else max(0.80, 1.0 + b["bench_pct"] / 100.0)
        idx_levels.append(idx_levels[-1] * step)

    t0 = len(base_closes) - 1
    dev_10d_pct = _max_window_deviation_pct(base_closes, idx_levels, t0, 10)
    dev_30d_pct = _max_window_deviation_pct(base_closes, idx_levels, t0, 30)
    room_pct = round(max(0.0, min(spec.severe_10d_pct - dev_10d_pct, spec.severe_30d_pct - dev_30d_pct)), 1)

    ord_cnt = _count_ordinary_anomalies_10d(
        base_closes,
        idx_levels if mode == "EXACT" else [100.0] * len(base_closes),
        spec.ord_3d_pct,
    )
    ord_risk = (
        "DANGER"
        if ord_cnt >= spec.ord_10d_limit - 1
        else ("WATCH" if ord_cnt >= max(1, spec.ord_10d_limit - 2) else "SAFE")
    )

    as_of_iso = base_dates[-1]
    future_dates = next_cn_trading_dates(as_of_iso, horizon)
    cells, cum_10d_pct, consec_limit = _run_horizon_path(
        spec=spec,
        base_closes=base_closes,
        base_dates=base_dates,
        base_idx_levels=idx_levels,
        future_dates=future_dates,
        mode=mode,
        assumed_index_pct=assumed_index_pct,
        custom_overrides=custom_overrides,
    )

    t1 = cells[0]
    risk_level = (
        "DANGER"
        if (t1["status"] in ("NO_ROOM", "TRIGGERED") or room_pct <= 12.0 or ord_risk == "DANGER")
        else ("WATCH" if (t1["status"] == "PARTIAL" or room_pct <= 25.0 or ord_risk == "WATCH") else "SAFE")
    )

    control_hint = ""
    if not custom_overrides:
        constrained = next((c["day_idx"] for c in cells[:3] if c["status"] in ("PARTIAL", "NO_ROOM")), None)
        if constrained is not None:
            test_cells, test_cum, test_consec = _run_horizon_path(
                spec=spec,
                base_closes=base_closes,
                base_dates=base_dates,
                base_idx_levels=idx_levels,
                future_dates=future_dates,
                mode=mode,
                assumed_index_pct=assumed_index_pct,
                custom_overrides={constrained: -3.0},
            )
            later_limits = sum(1 for c in test_cells[constrained:] if c["status"] == "LIMIT_UP")
            base_later_limits = sum(1 for c in cells[constrained:] if c["status"] == "LIMIT_UP")
            if later_limits > base_later_limits or test_cum > cum_10d_pct + 2.0 or test_consec > consec_limit:
                control_hint = (
                    f"若 T+{constrained} 主动回踩 -3.0% 控异动，后续可多释放 {max(0, later_limits - base_later_limits)} 个涨停"
                    f"（十日总空间 {test_cum:+.2f}%）"
                )

    return {
        "symbol": symbol,
        "name": name or symbol,
        "board_kind": spec.board_kind,
        "board_label": spec.board_label,
        "limit_ratio_pct": int(round(spec.limit_ratio * 100)),
        "as_of_date": as_of_iso,
        "close": round(base_closes[-1], 2),
        "dev_10d_pct": dev_10d_pct,
        "dev_30d_pct": dev_30d_pct,
        "room_to_trigger_pct": room_pct,
        "ord_anomaly_count_10d": ord_cnt,
        "ord_anomaly_limit": spec.ord_10d_limit,
        "ord_anomaly_risk": ord_risk,
        "risk_level": risk_level,
        "t1_safe_cap_price": t1["safe_cap_price"],
        "t1_trigger_price": t1["trigger_price"],
        "t1_trigger_pct": t1["trigger_pct"],
        "t1_max_safe_pct": t1["max_safe_pct"],
        "t1_status": t1["status"],
        "t1_bottleneck": t1["bottleneck"],
        "cum_10d_pct": cum_10d_pct,
        "consec_safe_limit_days": consec_limit,
        "control_hint": control_hint,
        "days": cells,
    }
