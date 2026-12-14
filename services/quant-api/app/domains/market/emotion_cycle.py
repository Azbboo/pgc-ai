"""One daily short-term cycle, independent of stock suitability and personal risk limits."""

from __future__ import annotations

from typing import Any

from app.utils.math_safe import clamp, safe_div

Row = dict[str, Any]

# 6 classic A-share emotion stages with disciplined position caps
EMOTION_STAGES: list[dict[str, Any]] = [
    {"key": "ice", "label": "冰点", "cap_pct": 10},
    {"key": "start", "label": "启动", "cap_pct": 50},
    {"key": "ferment", "label": "发酵", "cap_pct": 70},
    {"key": "climax", "label": "高潮", "cap_pct": 45},
    {"key": "diverge", "label": "分歧", "cap_pct": 40},
    {"key": "ebb", "label": "退潮", "cap_pct": 0},
]

EMOTION_LABEL_MAP: dict[str, str] = {s["key"]: s["label"] for s in EMOTION_STAGES}
EMOTION_CAP_MAP: dict[str, int] = {s["key"]: int(s["cap_pct"]) for s in EMOTION_STAGES}

def _compute_day_temp_and_stage(
    *,
    up_cnt: int,
    down_cnt: int,
    zt_cnt: int,
    dt_cnt: int,
    break_rate: float | None,
    max_board: int | None,
    l2_up_rate: float | None,
    deep_retrace: int | None,
    prev_temp: int | None = None,
    prev_dt: int | None = None,
    prev_zt: int | None = None,
) -> tuple[int, str, str, int, str]:
    """Classify A-share short-term emotion cycle into 6 classic stages + inflection label."""
    total_cnt = max(1, up_cnt + down_cnt)
    red_ratio = safe_div(up_cnt, total_cnt, 0.5) * 100.0

    raw_temp = (
        22.0
        + red_ratio * 0.42
        + min(24.0, zt_cnt * 0.16)
        + min(12.0, (max_board or 0) * 1.8)
        + ((l2_up_rate - 35.0) * 0.14 if l2_up_rate is not None else 0)
        - min(26.0, dt_cnt * 1.1)
        - max(0.0, (break_rate or 0) - 25.0) * 0.36
        - min(14.0, (deep_retrace or 0) * 0.28)
    )
    temp = int(round(clamp(raw_temp, 6.0, 99.0)))

    # Determine 6-stage emotion position faithfully like veteran short-term traders
    if (red_ratio < 24.0 and dt_cnt >= 15) or (red_ratio < 16.0) or (dt_cnt >= 30) or (zt_cnt <= 26 and red_ratio < 30.0):
        stage_key, stage_label, stage_idx = "ice", "冰点", 0
    elif ((break_rate or 0) >= 42.0 or (deep_retrace or 0) >= 25) and dt_cnt < 15:
        stage_key, stage_label, stage_idx = "diverge", "分歧", 4
    elif dt_cnt >= 15 or (prev_temp is not None and prev_temp >= 65 and temp <= 38 and dt_cnt >= 10):
        stage_key, stage_label, stage_idx = "ebb", "退潮", 5
    elif temp >= 80 and red_ratio >= 72.0 and break_rate is not None and break_rate <= 22.0:
        stage_key, stage_label, stage_idx = "climax", "高潮", 3
    elif (
        prev_temp is not None
        and prev_temp <= 42
        and temp >= prev_temp + 12
        and red_ratio >= 30.0
    ) or (
        prev_dt is not None
        and prev_dt >= 18
        and dt_cnt <= max(8, prev_dt // 3)
        and temp >= 38
    ):
        stage_key, stage_label, stage_idx = "start", "启动", 1
    elif temp >= 64 and (break_rate is None or break_rate <= 32.0):
        stage_key, stage_label, stage_idx = "ferment", "发酵", 2
    elif (break_rate or 0) >= 34.0 or (deep_retrace or 0) >= 18 or (prev_temp is not None and temp < prev_temp - 10):
        stage_key, stage_label, stage_idx = "diverge", "分歧", 4
    elif temp >= 46:
        stage_key, stage_label, stage_idx = "start", "启动", 1
    else:
        stage_key, stage_label, stage_idx = "ebb", "退潮", 5

    # Name only the change that the observations actually support.
    if prev_zt is not None and abs(zt_cnt - prev_zt) >= max(5, prev_zt * 0.3):
        inflection = f"涨停由 {prev_zt} 家变为 {zt_cnt} 家"
    elif prev_dt is not None and abs(dt_cnt - prev_dt) >= 5:
        inflection = f"跌停由 {prev_dt} 家变为 {dt_cnt} 家"
    elif break_rate is not None and break_rate >= 34:
        inflection = f"炸板率 {break_rate:.1f}%"
    elif deep_retrace is not None and deep_retrace >= 18:
        inflection = f"冲高回落 {deep_retrace} 家"
    elif prev_temp is not None and temp != prev_temp:
        inflection = f"情绪温度较上次记录 {temp - prev_temp:+d}°"
    else:
        inflection = f"涨跌样本中，红盘占 {red_ratio:.1f}%"

    return temp, stage_key, stage_label, stage_idx, inflection


def reading(day: Row, previous: Row) -> tuple[int | None, str, str, int, str]:
    """Prefer a complete published score. Otherwise compute from matching dated observations."""
    if day.get("published"):
        key, temp = day["published"]
        return temp, key, EMOTION_LABEL_MAP[key], list(EMOTION_LABEL_MAP).index(key), "采用当日归档情绪"
    up, down = day["up_count"], day["down_count"]
    zt, dt = day["zt_count"], day["dt_count"]
    if up is None or down is None or up + down <= 0 or zt is None or dt is None:
        return None, "unknown", "待补", -1, "涨跌或涨跌停记录不足，暂不判定情绪阶段"
    return _compute_day_temp_and_stage(
        up_cnt=up, down_cnt=down, zt_cnt=zt, dt_cnt=dt, break_rate=day["break_rate_pct"],
        max_board=day["max_board"], l2_up_rate=day["l2_up_rate"], deep_retrace=day["big_noodle_count"],
        prev_temp=previous.get("temp"), prev_dt=previous.get("dt_count"), prev_zt=previous.get("zt_count"),
    )
