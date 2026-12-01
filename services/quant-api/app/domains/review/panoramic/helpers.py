"""Hot-Money & Veteran Retail Trader Post-Market Review Engine.

Aggregates 100% REAL A-share market sentiment cycles, yesterday's limit-up premium,
space-leader height battles, mainline role dissection with real catalysts,
Dragon-Tiger List seat-to-hot-money attribution (121 famous traders / institutions /
Lasa retail seats), big-noodle loss-effect scanners, and veteran-style next-day
game scripts with 09:25 call-auction anchors.

Gracefully falls back to local DuckDB snapshots when offline or in unit tests.
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.config import Settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.engines.seat_authenticity import (
    is_shared_quant_branch,
)
from app.utils.math_safe import clamp, safe_div, safe_float

_panoramic_cache_lock = threading.Lock()
_panoramic_cache: dict[str, tuple[float, dict[str, Any]]] = {}

_hotmoney_dict_lock = threading.Lock()
_hotmoney_dict_cache: tuple[float, list[tuple[str, str, str]]] = (0.0, [])

_theme_day_cache_lock = threading.Lock()
_theme_day_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

STAGE_META: list[dict[str, Any]] = [
    {"key": "ice", "label": "冰点", "idx": 0},
    {"key": "start", "label": "启动", "idx": 1},
    {"key": "ferment", "label": "发酵", "idx": 2},
    {"key": "climax", "label": "高潮", "idx": 3},
    {"key": "diverge", "label": "分歧", "idx": 4},
    {"key": "ebb", "label": "退潮", "idx": 5},
]

_NORTH_KEYWORDS = ("深股通", "沪股通", "港股通")
_LASA_KEYWORDS = ("拉萨", "山南香曲东路", "昌都两江大道", "林芝")


def _iso_from_compact(raw: str) -> str:
    clean = str(raw or "").replace("-", "").strip()[:8]
    if len(clean) == 8 and clean.isdigit():
        return f"{clean[:4]}-{clean[4:6]}-{clean[6:8]}"
    return clean


def _norm_seat_name(raw: str) -> str:
    s = str(raw or "").strip()
    for tok in (
        "股份有限公司",
        "有限责任公司",
        "证券营业部",
        "营业部",
        "证券",
        "有限",
        "股份",
    ):
        s = s.replace(tok, "")
    return s.strip()


def _load_hotmoney_seat_dict(settings: Settings) -> list[tuple[str, str, str]]:
    """Fetch and cache the 121-trader MeoZ hot-money seat dictionary for 12 hours."""
    global _hotmoney_dict_cache
    now = time.time()
    with _hotmoney_dict_lock:
        if _hotmoney_dict_cache[1] and (now - _hotmoney_dict_cache[0]) < 43200.0:
            return _hotmoney_dict_cache[1]

    if not settings.has_meoz_api_key():
        return []

    ad = get_meoz_adapter(settings)
    try:
        rows = ad.query("longhubang_hot_money", params={}, task_id="rev-hm-dict")
    except MeoZError:
        rows = []
    finally:
        ad.close()

    entries: list[tuple[str, str, str]] = []
    for item in rows:
        name = str(item.get("name") or "").strip()
        if not name or any(k in name for k in _NORTH_KEYWORDS):
            continue
        desc = str(item.get("description") or "").strip()
        raw_seats = item.get("seats") or "[]"
        try:
            seat_list = json.loads(raw_seats) if isinstance(raw_seats, str) else list(raw_seats)
        except Exception:
            seat_list = []
        for seat in seat_list:
            ns = _norm_seat_name(str(seat))
            if len(ns) >= 4:
                entries.append((ns, name, desc))

    # Prefer longer, more specific seat keys first
    entries.sort(key=lambda x: -len(x[0]))
    with _hotmoney_dict_lock:
        _hotmoney_dict_cache = (now, entries)
    return entries


def _classify_seat(
    seat_name: str,
    hm_entries: list[tuple[str, str, str]],
) -> tuple[str, str, str]:
    """Return (role_type, trader_label, trader_desc) for a Dragon-Tiger seat."""
    sn = str(seat_name or "").strip()
    if "机构专用" in sn:
        return "INST", "机构专用", "机构席位调仓或趋势配置"
    if any(k in sn for k in _NORTH_KEYWORDS):
        return "NORTH", "北向席位", "沪深股通外资通道"
    if "东方财富" in sn and any(k in sn for k in _LASA_KEYWORDS):
        return "LASA", "拉萨天团", "东方财富拉萨散户席位，高位多现接盘承接"

    ns = _norm_seat_name(sn)
    if is_shared_quant_branch(ns):
        return "QUANT", "混居量化席", "多路资金/量化高频混居大营业部"
    for key, hname, desc in hm_entries:
        if key in ns or (len(ns) >= 5 and ns in key):
            if "拉萨" in hname or hname == "T王":
                return "LASA", "拉萨天团" if "拉萨" in hname else "拉萨做T", desc
            if "量化" in hname:
                return "QUANT", hname, desc or "量化席位高频扫板或做T，次日竞价易兑现"
            return "HOT", hname, desc
    return "NORMAL", "", ""


def _fetch_theme_window_10d(
    settings: Settings,
    target_td: str,
    candidate_isos: list[str],
    today_rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Fetch and cache up to 10 trading days of `themedaily_jx` ending on target_td for honest multi-day trend stats."""
    window_isos = [d for d in sorted(set(candidate_isos)) if d <= target_td][-10:]
    if target_td not in window_isos:
        window_isos.append(target_td)
        window_isos = sorted(set(window_isos))[-10:]
    if len(window_isos) < 2:
        return {}

    now = time.time()
    day_rows: dict[str, list[dict[str, Any]]] = {}
    missing_isos: list[str] = []

    for iso in window_isos:
        if iso == target_td and today_rows:
            day_rows[iso] = today_rows
            with _theme_day_cache_lock:
                _theme_day_cache[iso] = (now, today_rows)
            continue
        with _theme_day_cache_lock:
            hit = _theme_day_cache.get(iso)
        if hit and (now - hit[0]) < 21600.0:
            day_rows[iso] = hit[1]
        else:
            missing_isos.append(iso)

    if missing_isos and settings.has_meoz_api_key():
        def _fetch_one(iso_d: str) -> tuple[str, list[dict[str, Any]]]:
            ad = get_meoz_adapter(settings)
            try:
                rows = ad.query(
                    "themedaily_jx",
                    params={"tradedate": iso_d.replace("-", "")},
                    task_id=f"hm10d-{iso_d}",
                )
                return iso_d, rows
            except MeoZError:
                return iso_d, []
            finally:
                ad.close()

        with ThreadPoolExecutor(max_workers=6) as pool:
            fetched = list(pool.map(_fetch_one, missing_isos))
        with _theme_day_cache_lock:
            for iso_d, rows in fetched:
                if rows:
                    _theme_day_cache[iso_d] = (now, rows)
                    day_rows[iso_d] = rows

    valid_isos = [d for d in window_isos if day_rows.get(d)]
    if len(valid_isos) < 2:
        return {}

    by_day_map: dict[str, dict[str, dict[str, Any]]] = {}
    by_day_top15: dict[str, set[str]] = {}
    for iso_d in valid_isos:
        rows = day_rows[iso_d]
        by_day_map[iso_d] = {str(r.get("theme_symbol") or ""): r for r in rows}
        top15 = sorted(rows, key=lambda r: -safe_float(r.get("strength"), 0.0))[:15]
        by_day_top15[iso_d] = {str(r.get("theme_symbol") or "") for r in top15}

    last5 = valid_isos[-5:]
    prior_all = [d for d in valid_isos if d < target_td]
    prior4 = prior_all[-4:]

    stats: dict[str, dict[str, Any]] = {}
    today_map = by_day_map.get(target_td) or by_day_map[valid_isos[-1]]
    for tsym in today_map.keys():
        pcts_all = [safe_float((by_day_map[d].get(tsym) or {}).get("pct_chg"), 0.0) for d in valid_isos]
        pcts_5 = [safe_float((by_day_map[d].get(tsym) or {}).get("pct_chg"), 0.0) for d in last5]
        pcts_prior = [safe_float((by_day_map[d].get(tsym) or {}).get("pct_chg"), 0.0) for d in prior_all]
        pcts_prior4 = [safe_float((by_day_map[d].get(tsym) or {}).get("pct_chg"), 0.0) for d in prior4]
        nets_5 = [safe_float((by_day_map[d].get(tsym) or {}).get("main_net_amount"), 0.0) / 1e8 for d in last5]
        top_days_5 = sum(1 for d in last5 if tsym in by_day_top15[d])
        stats[tsym] = {
            "prior_4d_pct": round(sum(pcts_prior4), 2),
            "prior_9d_pct": round(sum(pcts_prior), 2),
            "cum_5d_pct": round(sum(pcts_5), 2),
            "cum_10d_pct": round(sum(pcts_all), 2),
            "net_5d_yi": round(sum(nets_5), 1),
            "top_days_5d": top_days_5,
            "has_history": len(valid_isos) >= 4,
        }
    return stats


def _compute_day_temp_and_stage(
    *,
    up_cnt: int,
    down_cnt: int,
    zt_cnt: int,
    dt_cnt: int,
    break_rate: float,
    max_board: int,
    l2_up_rate: float,
    deep_retrace: int,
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
        + min(12.0, max_board * 1.8)
        + (l2_up_rate - 35.0) * 0.14
        - min(26.0, dt_cnt * 1.1)
        - max(0.0, break_rate - 25.0) * 0.36
        - min(14.0, deep_retrace * 0.28)
    )
    temp = int(round(clamp(raw_temp, 6.0, 99.0)))

    # Determine 6-stage emotion position faithfully like veteran short-term traders
    if (red_ratio < 24.0 and dt_cnt >= 15) or (red_ratio < 16.0) or (dt_cnt >= 30) or (zt_cnt <= 26 and red_ratio < 30.0):
        stage_key, stage_label, stage_idx = "ice", "冰点", 0
    elif (break_rate >= 42.0 or deep_retrace >= 25) and dt_cnt < 15:
        stage_key, stage_label, stage_idx = "diverge", "分歧", 4
    elif dt_cnt >= 15 or (prev_temp is not None and prev_temp >= 65 and temp <= 38 and dt_cnt >= 10):
        stage_key, stage_label, stage_idx = "ebb", "退潮", 5
    elif temp >= 80 and red_ratio >= 72.0 and break_rate <= 22.0:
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
    elif temp >= 64 and break_rate <= 32.0:
        stage_key, stage_label, stage_idx = "ferment", "发酵", 2
    elif break_rate >= 34.0 or deep_retrace >= 18 or (prev_temp is not None and temp < prev_temp - 10):
        stage_key, stage_label, stage_idx = "diverge", "分歧", 4
    elif temp >= 46:
        stage_key, stage_label, stage_idx = "start", "启动", 1
    else:
        stage_key, stage_label, stage_idx = "ebb", "退潮", 5

    # Inflection nuance comparing today vs yesterday
    if stage_key == "climax":
        if prev_temp is not None and prev_temp <= 48:
            inflection = "冰点后强反攻高潮 · 明早必迎强分歧"
        else:
            inflection = "主线全面加速高潮 · 谨防次日一致转分歧"
    elif stage_key == "ferment":
        if prev_temp is not None and prev_temp < temp:
            inflection = "主线持续发酵加强 · 顺势聚焦前排"
        else:
            inflection = "主线高位震荡发酵 · 去弱留强"
    elif stage_key == "start":
        if prev_dt is not None and prev_dt >= 15:
            inflection = "大退潮后企稳试错 · 寻找新周期活口"
        else:
            inflection = "情绪回暖启动 · 先手试错主线前排"
    elif stage_key == "diverge":
        if prev_temp is not None and prev_temp >= 75:
            inflection = "高潮次日剧烈分歧 · 淘汰后排看真核承接"
        elif prev_zt is not None and zt_cnt < prev_zt * 0.7:
            inflection = "接力分歧加大 · 炸板大面增多严控追高"
        else:
            inflection = "良性分歧换手 · 只低吸主线前排核心"
    elif stage_key == "ebb":
        inflection = "退潮亏钱效应扩散 · 管住手严防补跌"
    else:
        inflection = "情绪极致冰点 · 熬过恐慌静待反攻信号"

    return temp, stage_key, stage_label, stage_idx, inflection


def _match_theme_catalyst(theme_name: str, reasons_map: list[tuple[str, str]]) -> str:
    """Fuzzy-match curated theme name to real XBG catalyst reason."""
    if not reasons_map or not theme_name:
        return ""
    tn = theme_name.replace(" ", "").lower()
    # 1. Exact or substring match
    for rname, reason in reasons_map:
        rn = rname.replace(" ", "").lower()
        if rn == tn or (len(rn) >= 2 and rn in tn) or (len(tn) >= 2 and tn in rn):
            return reason
    # 2. Keyword overlap for common A-share synonyms
    synonym_groups = [
        ("芯片", "半导体", "光刻", "存储", "封装", "ic"),
        ("算力", "ai", "人工智能", "数据中心", "云计算", "液冷", "服务器", "东数西算"),
        ("光通信", "光模块", "cpo", "光芯片", "铜缆"),
        ("机器人", "人形", "减速器", "丝杠", "电机"),
        ("无人驾驶", "智能驾驶", "车联网", "汽车", "智驾"),
        ("黄金", "有色", "钴", "铜", "稀土", "锂", "金属"),
        ("化工", "石油", "油气", "化纤", "煤化工"),
        ("pcb", "覆铜板", "电子", "消费电子", "果链", "华为"),
        ("军工", "商业航天", "低空", "卫星", "无人机"),
        ("医药", "创新药", "中药", "医疗", "生物"),
        ("固态电池", "锂电", "新能源", "光伏", "风电", "储能"),
        ("券商", "金融", "多元金融", "互金", "跨境支付"),
    ]
    for grp in synonym_groups:
        if any(k in tn for k in grp):
            for rname, reason in reasons_map:
                rn = rname.replace(" ", "").lower()
                if any(k in rn for k in grp):
                    return f"{rname}：{reason}"
    return ""


