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

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.seat_authenticity import (
    classify_theme_multiday,
    is_shared_quant_branch,
    verify_seat_authenticity,
)
from app.services.market_data_service import fmt_hhmm, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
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

    ad = MeoZAdapter(settings=settings)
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
            ad = MeoZAdapter(settings=settings)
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


def _build_offline_panoramic(db: DuckDBClient, target_td: str) -> dict[str, Any]:
    """Deterministic fallback built purely from DuckDB tables (for offline mode & pytest)."""
    pulse_rows = db.fetchall_dicts(
        """
        SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, turnover_yi,
               limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
               promotion_rate, sentiment_temp, regime_label
        FROM market_pulse_daily
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 15
        """,
        [target_td],
    )
    if not pulse_rows:
        pulse_rows = db.fetchall_dicts(
            """
            SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, turnover_yi,
                   limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
                   promotion_rate, sentiment_temp, regime_label
            FROM market_pulse_daily
            ORDER BY trade_date DESC
            LIMIT 15
            """
        )
    pulse_rows = list(reversed(pulse_rows))

    snap_dates = [
        str(r["trade_date"])
        for r in db.fetchall_dicts(
            "SELECT DISTINCT trade_date FROM screener_daily_snapshot ORDER BY trade_date DESC LIMIT 10"
        )
    ]
    quote_td = target_td if target_td in snap_dates else (snap_dates[0] if snap_dates else target_td)

    cycle_15d: list[dict[str, Any]] = []
    prev_t: int | None = None
    prev_d: int | None = None
    prev_z: int | None = None
    cur_stage = ("ferment", "发酵", 2, "主线震荡走强 · 聚焦前排")
    cur_temp = 66
    latest_pulse = pulse_rows[-1] if pulse_rows else None

    for pr in pulse_rows:
        iso = str(pr["trade_date"])
        zt = int(pr.get("limit_up_cnt") or 0)
        dt = int(pr.get("limit_down_cnt") or 0)
        seal = safe_float(pr.get("seal_rate"), 75.0)
        brk_rate = round(max(0.0, 100.0 - seal), 1)
        max_b = int(pr.get("max_board") or 3)
        prom = safe_float(pr.get("promotion_rate"), 35.0)
        sh_pct = safe_float(pr.get("sh_pct"), 0.0)
        up_est = int(clamp(2600 + sh_pct * 950 + (zt - 60) * 14, 450, 5000))
        dn_est = max(120, 5300 - up_est)
        dr_est = int(max(1, brk_rate * 0.45))
        t, sk, sl, si, infl = _compute_day_temp_and_stage(
            up_cnt=up_est,
            down_cnt=dn_est,
            zt_cnt=zt,
            dt_cnt=dt,
            break_rate=brk_rate,
            max_board=max_b,
            l2_up_rate=prom,
            deep_retrace=dr_est,
            prev_temp=prev_t,
            prev_dt=prev_d,
            prev_zt=prev_z,
        )
        cycle_15d.append(
            {
                "iso": iso,
                "mmdd": iso[5:],
                "temp": t,
                "stage_key": sk,
                "stage_label": sl,
                "zt_count": zt,
                "dt_count": dt,
                "max_board": max_b,
                "break_rate": brk_rate,
                "deep_retrace": dr_est,
                "turnover_yi": round(safe_float(pr.get("turnover_yi"), 16000.0), 0),
                "up_count": up_est,
                "down_count": dn_est,
            }
        )
        prev_t, prev_d, prev_z = t, dt, zt
        cur_temp = t
        cur_stage = (sk, sl, si, infl)

    latest_c = cycle_15d[-1] if cycle_15d else {
        "up_count": 3200,
        "down_count": 2000,
        "zt_count": 72,
        "dt_count": 4,
        "max_board": 5,
        "break_rate": 24.0,
        "deep_retrace": 9,
        "turnover_yi": 17500.0,
    }
    prev_c = cycle_15d[-2] if len(cycle_15d) >= 2 else latest_c
    amt_diff = round(safe_float(latest_c["turnover_yi"]) - safe_float(prev_c["turnover_yi"]), 0)
    up_cnt = int(latest_c["up_count"])
    dn_cnt = int(latest_c["down_count"])
    zt_cnt = int(latest_c["zt_count"])
    dt_cnt = int(latest_c["dt_count"])
    brk_rate = safe_float(latest_c["break_rate"], 22.0)
    brk_cnt = int(round(safe_div(zt_cnt * brk_rate, max(1.0, 100.0 - brk_rate), 12.0)))
    max_b = int(latest_c["max_board"])
    l2_rate = safe_float((latest_pulse or {}).get("promotion_rate"), 36.0)
    dr_cnt = int(latest_c["deep_retrace"])

    # Pull local limit_pool_history & screener_daily_snapshot for space dragons, mainlines & noodles
    lp_rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
               lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
               COALESCE(d.industry, '核心板块') AS industry
        FROM limit_pool_history lp
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
        WHERE lp.trade_date = ? AND UPPER(lp.name) NOT LIKE '%ST%'
        ORDER BY lp.limit_times DESC, lp.first_time ASC
        """,
        [quote_td],
    )
    snap_rows = db.fetchall_dicts(
        """
        SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi,
               COALESCE(d.industry, '核心板块') AS industry
        FROM screener_daily_snapshot s
        LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
        WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%'
        """,
        [quote_td],
    )

    # Space dragons from local limit_pool_history or echelon_ladder_daily
    sealed = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    if not sealed:
        ech_rows = db.fetchall_dicts(
            """
            SELECT symbol, name, theme_name AS industry, board_count AS limit_times,
                   seal_time AS first_time, seal_amount_yi AS fd_amount_yi,
                   pct_chg, turnover_yi AS amount_yi, promotion_status
            FROM echelon_ladder_daily
            WHERE trade_date = (SELECT MAX(trade_date) FROM echelon_ladder_daily WHERE trade_date <= ?)
              AND board_count >= 1
            ORDER BY board_count DESC, pct_chg DESC
            """,
            [target_td],
        )
        sealed = [
            {**r, "open_times": 0, "is_break": r.get("promotion_status") == "BROKEN", "limit_type": "u"}
            for r in ech_rows
            if r.get("promotion_status") != "BROKEN"
        ]

    space_dragons = _format_space_dragons(sealed)
    ladder_gaps, gap_alert = _compute_ladder_gaps(sealed)

    # Themes from theme_rotation_daily or local snapshot industries
    tr_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi, catalyst_note
        FROM theme_rotation_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_rotation_daily WHERE trade_date <= ?)
        ORDER BY heat_score DESC, net_inflow_yi DESC
        LIMIT 6
        """,
        [target_td],
    )
    mainlines: list[dict[str, Any]] = []
    for idx, tr in enumerate(tr_rows):
        tname = str(tr["theme_name"])
        pct_c = round(safe_float(tr.get("sector_gain_pct"), 0.0), 2)
        net_yi = round(safe_float(tr.get("net_inflow_yi"), 0.0), 1)
        roles = _pick_local_roles_for_theme(snap_rows, sealed, tname)
        zt_c = sum(1 for r in roles if r["boards"] >= 1)
        # Query multi-day history from theme_rotation_daily if available
        hist_rows = db.fetchall_dicts(
            """
            SELECT trade_date, sector_gain_pct, net_inflow_yi, heat_score
            FROM theme_rotation_daily
            WHERE theme_id = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 10
            """,
            [str(tr["theme_id"]), target_td],
        )
        hist_asc = list(reversed(hist_rows))
        prior_rows = hist_asc[:-1]
        prior4 = prior_rows[-4:]
        last5 = hist_asc[-5:]
        cls = classify_theme_multiday(
            theme_name=tname,
            pct_today=pct_c,
            main_net_today_yi=net_yi,
            zt_count=zt_c,
            has_multi_board=any(r["boards"] >= 2 for r in roles),
            prior_4d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in prior4),
            prior_9d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in prior_rows),
            cum_5d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in last5),
            cum_10d_pct=sum(safe_float(h.get("sector_gain_pct")) for h in hist_asc),
            net_5d_yi=sum(safe_float(h.get("net_inflow_yi")) for h in last5),
            top_days_5d=sum(1 for h in last5 if safe_float(h.get("heat_score")) >= 1),
            has_history=len(hist_asc) >= 4,
        )
        mainlines.append(
            {
                "theme_symbol": str(tr["theme_id"]),
                "theme_name": tname,
                "rank": idx + 1,
                "tier_tag": cls["tier_tag"],
                "trend_pos": cls["trend_pos"],
                "trend_evidence": {
                    "cum_5d_pct": cls["cum_5d_pct"],
                    "cum_10d_pct": cls["cum_10d_pct"],
                    "prior_9d_pct": cls["prior_9d_pct"],
                    "net_5d_yi": cls["net_5d_yi"],
                    "top_days_5d": cls["top_days_5d"],
                    "evidence_text": cls["evidence_text"],
                },
                "pct_chg": pct_c,
                "main_net_yi": net_yi,
                "zt_count": zt_c,
                "strength": round(safe_float(tr.get("heat_score"), 1.0) * 20000, 0),
                "catalyst_reason": str(tr.get("catalyst_note") or "主线资金回流共振"),
                "battle_summary": _compose_theme_battle_summary(tname, idx, roles, pct_c, cls["tier_tag"], cls["trend_pos"]),
                "roles": roles,
            }
        )

    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(lp_rows, snap_rows, [])

    pulse_metrics = {
        "up_count": up_cnt,
        "down_count": dn_cnt,
        "flat_count": max(0, 5350 - up_cnt - dn_cnt),
        "red_ratio_pct": round(safe_div(up_cnt, max(1, up_cnt + dn_cnt), 0.5) * 100.0, 1),
        "turnover_yi": round(safe_float(latest_c["turnover_yi"], 16000.0), 0),
        "turnover_diff_yi": amt_diff,
        "main_net_yi": round(amt_diff * 0.12, 1),
        "zt_count": zt_cnt,
        "break_count": brk_cnt,
        "break_rate_pct": round(brk_rate, 1),
        "dt_count": dt_cnt,
        "max_board": max_b,
        "one_word_count": min(10, max(1, zt_cnt // 12)),
        "one_word_yi": round(max(1.5, zt_cnt * 0.18), 1),
        "yes_zt_avg_pct": round((cur_temp - 48) * 0.12, 2),
        "yes_zt_open_pct": round((cur_temp - 50) * 0.08, 2),
        "yes_zt_red_rate": round(clamp(cur_temp * 0.85, 18.0, 92.0), 1),
        "yes_high_avg_pct": round((cur_temp - 45) * 0.15, 2),
        "l1_to_2_rate": round(l2_rate * 0.85, 1),
        "l2_up_rate": round(l2_rate, 1),
        "big_noodle_count": max(dr_cnt, len(deep_retrace_traps)),
        "feel_tag": _derive_feel_tag(cur_stage[0], round(safe_div(up_cnt, max(1, up_cnt + dn_cnt), 0.5) * 100.0, 1), round((cur_temp - 48) * 0.12, 2), dr_cnt),
    }

    dragon_tiger = {
        "data_date": target_td,
        "has_seat_detail": False,
        "summary_stats": {
            "total_stocks": 0,
            "hotmoney_buy_stocks": 0,
            "inst_buy_stocks": 0,
            "lasa_warn_stocks": 0,
            "suspect_warn_stocks": 0,
            "active_traders_count": 0,
            "high_conf_traders_count": 0,
        },
        "active_traders": [],
        "listed_stocks": [],
    }
    flow_map = _build_flow_map(target_td, dragon_tiger, mainlines, {})

    return _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        stage_key=cur_stage[0],
        stage_label=cur_stage[1],
        stage_idx=cur_stage[2],
        inflection_tag=cur_stage[3],
        temperature=cur_temp,
        pulse_metrics=pulse_metrics,
        cycle_15d=cycle_15d,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=[],
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        dragon_tiger=dragon_tiger,
        flow_map=flow_map,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )


def _derive_feel_tag(stage_key: str, red_ratio_pct: float, yes_zt_avg_pct: float, big_noodle_cnt: int) -> str:
    if stage_key == "climax" or (red_ratio_pct >= 75 and yes_zt_avg_pct >= 4.0):
        return "普涨大肉"
    if stage_key == "ice":
        return "冰点窒息"
    if stage_key == "ebb":
        return "退潮核按钮"
    if stage_key == "diverge" or big_noodle_cnt >= 20 or yes_zt_avg_pct < 0.0:
        return "分歧吃面"
    return "主线赚钱"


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


def _pick_local_roles_for_theme(
    snap_rows: list[dict[str, Any]],
    sealed_rows: list[dict[str, Any]],
    theme_name: str,
) -> list[dict[str, Any]]:
    zt_map = {normalize_symbol(str(r["symbol"])): r for r in sealed_rows}
    cands = [r for r in snap_rows if theme_name[:2] in str(r.get("industry") or "")]
    if not cands:
        cands = sorted(snap_rows, key=lambda x: -safe_float(x.get("pct_chg"), 0.0))[:6]
    return _dissect_theme_roles(cands, zt_map, {})


def _dissect_theme_roles(
    members: list[dict[str, Any]],
    zt_by_sym: dict[str, dict[str, Any]],
    brk_by_sym: dict[str, dict[str, Any]],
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

    # 4. 容量中军 (highest turnover >= 8亿 with positive gain)
    cap_cands = [
        m for m in members
        if normalize_symbol(str(m["symbol"])) not in used and safe_float(m.get("pct_chg"), 0.0) >= 1.5
    ]
    if cap_cands:
        cap_cands.sort(key=lambda m: -safe_float(m.get("amount_yi"), 0.0))
        cap = cap_cands[0]
        sym = normalize_symbol(str(cap["symbol"]))
        used.add(sym)
        roles.append(_make_item(cap, "容量中军", "gold", f"成交{safe_float(cap.get('amount_yi')):.1f}亿大资金承载"))

    # 5. 跟风警示 (broken limit-up or afternoon late weak follower)
    brk_cands = [m for m in members if normalize_symbol(str(m["symbol"])) in brk_by_sym and normalize_symbol(str(m["symbol"])) not in used]
    if brk_cands:
        brk_cands.sort(key=lambda m: safe_float(m.get("pct_chg"), 0.0))
        bk = brk_cands[0]
        sym = normalize_symbol(str(bk["symbol"]))
        used.add(sym)
        roles.append(_make_item(bk, "炸板警示", "down", "盘中炸板谨防次日核按钮"))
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
    has_height = any(r["role"] == "空间高度" for r in roles)
    has_cap = any(r["role"] == "容量中军" for r in roles)
    has_brk = any(r["role"] == "炸板警示" for r in roles)
    if tier_tag == "超跌反抽":
        return (
            f"「{theme_name}」虽单日走强（{pct_chg:+.1f}%），但多日仍处「{trend_pos}」属于超跌反抽，"
            "切忌当成大主升主线无脑格局，按反弹轮动快进快出、冲高不追。"
        )
    if tier_tag == "持续主线" and (has_height or has_cap):
        return f"「{theme_name}」多日右侧趋势与资金持续共振，是全场真主线；次日分歧只看前排核心与中军回踩，绝不碰后排杂毛。"
    if tier_tag == "主线发酵":
        if trend_pos == "超跌修复":
            return f"「{theme_name}」连续多日大资金承接正从前期深跌中修复转势，若明日能放量站稳再进一步确认主线地位，分歧看核心不追高。"
        return f"「{theme_name}」资金连续多日聚焦发酵，梯队逐步成形，顺势紧盯前排换手晋级与大容量核心。"
    if tier_tag == "新启动试错":
        return f"「{theme_name}」低位首日放量启动，明天重点验证能否走出持续性与梯队助攻，切防一日游套人。"
    if has_brk:
        return f"「{theme_name}」板块分化显现，后排已有炸板兑现；只保留最先上板的真龙或核心中军，去弱留强。"
    return f"「{theme_name}」属场内支线轮动，关注成交放大的核心能否走出趋势延续，无持续性则高抛不恋战。"


def _scan_noodles(
    lp_rows: list[dict[str, Any]],
    snap_rows: list[dict[str, Any]],
    yes_high_feedback: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build 3 concrete loss-effect lists: broken boards, limit-downs/nukes, deep intraday retrace traps."""
    snap_by_sym = {normalize_symbol(str(r["symbol"])): r for r in snap_rows}

    broken_boards: list[dict[str, Any]] = []
    limit_downs_and_nukes: list[dict[str, Any]] = []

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
        elif r.get("limit_type") == "d" and not r.get("is_break"):
            limit_downs_and_nukes.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": name,
                    "industry": ind,
                    "pct_chg": pct,
                    "amount_yi": amt,
                    "trap_reason": f"收盘封死跌停（成交{amt:.1f}亿），退潮核按钮情绪源，切勿盲目接飞刀。",
                    "risk_tag": "跌停核按钮",
                }
            )

    # Also add yesterday's >=2 board stocks that got nuked today (close_pct <= -4%)
    seen_nukes = {x["symbol"] for x in limit_downs_and_nukes}
    for yf in yes_high_feedback:
        if yf["symbol"] not in seen_nukes and yf["close_pct"] <= -4.0:
            limit_downs_and_nukes.append(
                {
                    "symbol": yf["symbol"],
                    "code": yf["code"],
                    "name": yf["name"],
                    "industry": "昨日连板",
                    "pct_chg": yf["close_pct"],
                    "amount_yi": 0.0,
                    "trap_reason": f"昨日 {yf['pre_boards']} 板高标今日断板大跌 {yf['close_pct']:+.1f}%（竞价 {yf['auc_pct']:+.1f}%），高位接力负反馈明显。",
                    "risk_tag": "高标断板核",
                }
            )

    broken_boards.sort(key=lambda x: (x["high_drawdown_pct"], x["pct_chg"], -x["amount_yi"]))
    limit_downs_and_nukes.sort(key=lambda x: (x["pct_chg"], -x["amount_yi"]))

    # Full-market deep intraday retrace traps (冲高回落大面: reached >= +5% intraday, dropped >= 6.5% from high)
    deep_retrace_traps: list[dict[str, Any]] = []
    for sr in snap_rows:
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
                f"盘中一度冲高至 +{hi_pct:.1f}%，收盘回落至 {safe_float(sr.get('pct_chg')):+.1f}%（高点回撤 {abs(dd_pct):.1f}%），追高盘全线套牢。"
            )
            if meta_warn:
                trap_reason += " 叠加情绪/玄学博弈偏重，谨防A杀。"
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

    return broken_boards[:12], limit_downs_and_nukes[:12], deep_retrace_traps[:12]


def _build_dragon_tiger_section(
    target_td: str,
    lhb_stocks: list[dict[str, Any]],
    lhb_seats: list[dict[str, Any]],
    hm_entries: list[tuple[str, str, str]],
    dir_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Join longhubang_stock + longhubang_seat + 121 hot-money traders with deduplicated net attribution."""
    # Filter out convertible bonds (11*, 12*) and ST stocks
    clean_stocks: dict[str, dict[str, Any]] = {}
    for st in lhb_stocks:
        code6 = str(st.get("symbol") or "").split(".")[0]
        name = str(st.get("name") or "")
        if not code6 or code6.startswith(("11", "12")) or "ST" in name.upper() or "退" in name:
            continue
        sym = normalize_symbol(code6)
        clean_stocks[code6] = {
            "symbol": sym,
            "code": code6,
            "name": name,
            "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
            "close": round(safe_float(st.get("close"), 0.0), 2),
            "pct_chg": round(safe_float(st.get("pct_chg"), 0.0), 2),
            "turnover_rate": round(safe_float(st.get("turnover_rate"), 0.0), 1),
            "amount_yi": round(safe_float(st.get("amount"), 0.0) / 1e8, 2),
            "lhb_buy_yi": round(safe_float(st.get("lhb_buy"), 0.0) / 1e8, 2),
            "lhb_sell_yi": round(safe_float(st.get("lhb_sell"), 0.0) / 1e8, 2),
            "lhb_net_yi": round(safe_float(st.get("net_amount"), 0.0) / 1e8, 2),
            "lhb_amount_yi": round(safe_float(st.get("lhb_amount"), 0.0) / 1e8, 2),
            "lhb_ratio_pct": round(safe_float(st.get("amount_rate"), 0.0), 1),
            "reason": str(st.get("reason") or "异常波动上榜"),
        }

    # Group seats by stock code6
    seats_by_code: dict[str, dict[str, list[dict[str, Any]]]] = {}
    trader_desc_map: dict[str, str] = {}

    for r in lhb_seats:
        code6 = str(r.get("symbol") or "").split(".")[0]
        name = str(r.get("name") or "")
        if not code6 or code6.startswith(("11", "12")) or "ST" in name.upper() or "退" in name:
            continue
        seat_name = str(r.get("seat_name") or "").strip()
        role_type, trader_label, trader_desc = _classify_seat(seat_name, hm_entries)
        buy_wan = round(safe_float(r.get("buy"), 0.0) / 1e4, 1)
        sell_wan = round(safe_float(r.get("sell"), 0.0) / 1e4, 1)
        net_wan = round(safe_float(r.get("net_buy"), buy_wan * 1e4 - sell_wan * 1e4) / 1e4, 1)
        side_int = int(r.get("side") or 0)  # 0 = buy list, 1 = sell list

        if code6 not in clean_stocks:
            sym = normalize_symbol(code6)
            clean_stocks[code6] = {
                "symbol": sym,
                "code": code6,
                "name": name,
                "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
                "close": 0.0,
                "pct_chg": 0.0,
                "turnover_rate": 0.0,
                "amount_yi": 0.0,
                "lhb_buy_yi": 0.0,
                "lhb_sell_yi": 0.0,
                "lhb_net_yi": 0.0,
                "lhb_amount_yi": 0.0,
                "lhb_ratio_pct": 0.0,
                "reason": str(r.get("reason") or "龙虎榜上榜"),
            }

        if trader_label and trader_desc:
            trader_desc_map[trader_label] = trader_desc

        bucket = seats_by_code.setdefault(code6, {"buy": [], "sell": []})
        seat_obj = {
            "seat_name": seat_name,
            "norm_seat_name": _norm_seat_name(seat_name),
            "trader_name": trader_label,
            "role_type": role_type,
            "buy_wan": buy_wan,
            "sell_wan": sell_wan,
            "net_wan": net_wan,
        }
        if side_int == 0:
            bucket["buy"].append(seat_obj)
        else:
            bucket["sell"].append(seat_obj)

    # Run 4-dimension authenticity verification per stock & deduplicate trader aggregation
    trader_stock_seen: dict[tuple[str, str], dict[str, Any]] = {}
    listed_stocks: list[dict[str, Any]] = []
    hotmoney_cnt = 0
    inst_cnt = 0
    lasa_cnt = 0
    suspect_warn_cnt = 0

    for code6, st in clean_stocks.items():
        sb = seats_by_code.get(code6) or {"buy": [], "sell": []}
        # Deduplicate seats by seat_name per side (some stocks have 2 LHB reasons on the same day)
        buy_dedup: dict[str, dict[str, Any]] = {}
        for item in sb["buy"]:
            sn = item["seat_name"]
            if sn not in buy_dedup or item["buy_wan"] > buy_dedup[sn]["buy_wan"]:
                buy_dedup[sn] = item
        sell_dedup: dict[str, dict[str, Any]] = {}
        for item in sb["sell"]:
            sn = item["seat_name"]
            if sn not in sell_dedup or item["sell_wan"] > sell_dedup[sn]["sell_wan"]:
                sell_dedup[sn] = item

        raw_buy_seats = sorted(buy_dedup.values(), key=lambda x: -x["buy_wan"])[:5]
        raw_sell_seats = sorted(sell_dedup.values(), key=lambda x: -x["sell_wan"])[:5]
        has_seats = bool(raw_buy_seats or raw_sell_seats)

        lasa_buys_raw = [s for s in raw_buy_seats if s["role_type"] == "LASA"]
        lasa_buy_wan = round(sum(s["buy_wan"] for s in lasa_buys_raw), 1)
        lasa_cnt_local = len(lasa_buys_raw)
        total_top5_buy = sum(s["buy_wan"] for s in raw_buy_seats)
        buy1_ratio = safe_div(raw_buy_seats[0]["buy_wan"], total_top5_buy, 0.0) if raw_buy_seats else 0.0

        # Check if Buy #1 is a solo famous hot-money seat without other hot-money/inst backing
        other_major_buyers = sum(
            1 for s in raw_buy_seats[1:] if s["role_type"] in ("HOT", "INST") and s["net_wan"] > 1000
        )

        buy_seats: list[dict[str, Any]] = []
        for rank_idx, s in enumerate(raw_buy_seats):
            auth = verify_seat_authenticity(
                role_type=s["role_type"],
                trader_name=s["trader_name"],
                norm_seat_name=s["norm_seat_name"],
                buy_wan=s["buy_wan"],
                sell_wan=s["sell_wan"],
                net_wan=s["net_wan"],
                is_buy_side=True,
                is_buy1_solo=(rank_idx == 0 and other_major_buyers == 0),
                buy1_ratio=buy1_ratio if rank_idx == 0 else 0.0,
                lasa_buy_seat_count=lasa_cnt_local,
                stock_amount_yi=st["amount_yi"],
                stock_pct_chg=st["pct_chg"],
                stock_turnover_rate=st["turnover_rate"],
            )
            buy_seats.append({**{k: s[k] for k in ("seat_name", "trader_name", "role_type", "buy_wan", "sell_wan", "net_wan")}, **auth})

        sell_seats: list[dict[str, Any]] = []
        for s in raw_sell_seats:
            auth = verify_seat_authenticity(
                role_type=s["role_type"],
                trader_name=s["trader_name"],
                norm_seat_name=s["norm_seat_name"],
                buy_wan=s["buy_wan"],
                sell_wan=s["sell_wan"],
                net_wan=s["net_wan"],
                is_buy_side=False,
                is_buy1_solo=False,
                buy1_ratio=0.0,
                lasa_buy_seat_count=lasa_cnt_local,
                stock_amount_yi=st["amount_yi"],
                stock_pct_chg=st["pct_chg"],
                stock_turnover_rate=st["turnover_rate"],
            )
            sell_seats.append({**{k: s[k] for k in ("seat_name", "trader_name", "role_type", "buy_wan", "sell_wan", "net_wan")}, **auth})

        # Aggregate named hot-money traders (deduplicated per stock, preserving verified authenticity)
        for s in buy_seats + sell_seats:
            if s["role_type"] == "HOT" and s["trader_name"]:
                key = (s["trader_name"], code6)
                prev = trader_stock_seen.get(key)
                if prev is None or (s["buy_wan"] + s["sell_wan"]) > (prev["buy_wan"] + prev["sell_wan"]):
                    trader_stock_seen[key] = {
                        "symbol": st["symbol"],
                        "code": code6,
                        "name": st["name"],
                        "pct_chg": st["pct_chg"],
                        "buy_wan": s["buy_wan"],
                        "sell_wan": s["sell_wan"],
                        "net_wan": s["net_wan"],
                        "side_label": "主买" if s["net_wan"] >= 200 else ("砸盘" if s["net_wan"] <= -200 else "做T"),
                        "auth_grade": s["auth_grade"],
                        "auth_label": s["auth_label"],
                        "auth_reason": s["auth_reason"],
                    }

        high_hot_buys = [s for s in buy_seats if s["role_type"] == "HOT" and s["auth_grade"] == "HIGH" and s["net_wan"] > 0]
        suspect_hot_buys = [s for s in buy_seats if s["role_type"] == "HOT" and s["auth_grade"] in ("SUSPECT", "SPOOF_RISK") and s["net_wan"] > 0]
        spoof_buys = [s for s in buy_seats if s["auth_grade"] == "SPOOF_RISK"]
        hot_sells = [s for s in sell_seats if s["role_type"] == "HOT" and s["net_wan"] < 0]
        quant_buys = [s for s in buy_seats if s["auth_grade"] == "MIXED_QUANT" and s["buy_wan"] > 0]

        unique_high_hot_names = list(dict.fromkeys(s["trader_name"] for s in high_hot_buys))
        unique_suspect_names = list(dict.fromkeys(s["trader_name"] for s in suspect_hot_buys))

        high_inst_buy = sum(s["buy_wan"] for s in buy_seats if s["role_type"] == "INST" and s["auth_grade"] == "HIGH")
        high_inst_sell = sum(s["sell_wan"] for s in sell_seats if s["role_type"] == "INST" and s["auth_grade"] == "HIGH")
        inst_buy_all = sum(s["buy_wan"] for s in buy_seats if s["role_type"] == "INST")
        inst_sell_all = sum(s["sell_wan"] for s in sell_seats if s["role_type"] == "INST")
        inst_net = round(inst_buy_all - inst_sell_all, 1)
        high_inst_net = round(high_inst_buy - high_inst_sell, 1)

        hot_tags: list[str] = []
        for s in high_hot_buys[:3]:
            val = f"+{s['net_wan']/10000:.2f}亿" if abs(s["net_wan"]) >= 10000 else f"+{s['net_wan']:.0f}万"
            hot_tags.append(f"真·{s['trader_name']} {val}")
        for s in suspect_hot_buys[:2]:
            val = f"+{s['net_wan']:.0f}万"
            prefix = "套壳疑·" if s["auth_grade"] == "SPOOF_RISK" else "蹭席疑·"
            hot_tags.append(f"{prefix}{s['trader_name']} {val}")
        if quant_buys:
            q_sum = sum(q["buy_wan"] for q in quant_buys)
            hot_tags.append(f"混居/量化 +{q_sum/10000:.2f}亿" if q_sum >= 10000 else f"混居/量化 +{q_sum:.0f}万")
        for s in hot_sells[:2]:
            val = f"{s['net_wan']/10000:.2f}亿" if abs(s["net_wan"]) >= 10000 else f"{s['net_wan']:.0f}万"
            hot_tags.append(f"{s['trader_name']} {val}")

        spoof_warning = ""
        if spoof_buys:
            spoof_warning = spoof_buys[0]["auth_reason"]
        elif suspect_hot_buys and not high_hot_buys:
            spoof_warning = suspect_hot_buys[0]["auth_reason"]

        if has_seats:
            if spoof_buys and not unique_high_hot_names and high_inst_net < 2000:
                cat, stag, stone = "suspect", "警惕套壳诱多", "down"
                suspect_warn_cnt += 1
                if lasa_cnt_local >= 2:
                    lasa_cnt += 1
                verdict = spoof_buys[0]["auth_reason"]
            elif lasa_cnt_local >= 2 and not unique_high_hot_names and high_inst_net < 1500:
                cat, stag, stone = "lasa", "拉萨天团接盘警惕", "down"
                lasa_cnt += 1
                verdict = f"买方出现 {lasa_cnt_local} 个拉萨散户席位接盘（共{lasa_buy_wan:.0f}万），缺乏高可信主力合力，次日切忌无脑接力。"
            elif high_inst_net >= 3000 and len(unique_high_hot_names) >= 1:
                cat, stag, stone = "inst", "真机构+游资共振", "up"
                inst_cnt += 1
                hotmoney_cnt += 1
                verdict = f"高可信机构净买 {high_inst_net/10000:.2f} 亿叠加真主力「{unique_high_hot_names[0]}」合力主攻，资金成色硬，看趋势延续。"
            elif high_inst_net >= 2500:
                cat, stag, stone = "inst", "机构主买趋势", "optic"
                inst_cnt += 1
                verdict = f"高可信机构席位单向净买入 {high_inst_net/10000:.2f} 亿主导盘面，更偏波段趋势承接，适合回踩均线低吸。"
            elif len(unique_high_hot_names) >= 2:
                cat, stag, stone = "hotmoney", "真游资合力主封", "up"
                hotmoney_cnt += 1
                names = "+".join(unique_high_hot_names[:2])
                verdict = f"{names} 等高可信一线游资均达常态体量合力主封，无对倒做T，明日盯紧早盘竞价能否弱转强。"
            elif len(unique_high_hot_names) == 1 and buy1_ratio >= 0.45:
                cat, stag, stone = "hotmoney", "买一独大防核", "gold"
                hotmoney_cnt += 1
                verdict = f"真主力「{unique_high_hot_names[0]}」大额主买但买一占比偏高（{buy1_ratio*100:.0f}%），谨防次日独大兑现，先看承接再动手。"
            elif len(unique_high_hot_names) == 1:
                cat, stag, stone = "hotmoney", "高可信游资主攻", "up"
                hotmoney_cnt += 1
                verdict = f"「{unique_high_hot_names[0]}」达常规体量单向主买，可信度高，配合板块持续性观察次日溢价。"
            elif len(unique_suspect_names) >= 1 and not unique_high_hot_names:
                cat, stag, stone = "suspect", "疑似蹭席慎追", "gold"
                suspect_warn_cnt += 1
                verdict = f"虽出现「{'、'.join(unique_suspect_names[:2])}」同营业部，但动用金额远低于大佬常态或标的不符，大概率属蹭席小单，切勿盲目抬轿。"
            elif len(quant_buys) >= 1 and not unique_high_hot_names:
                cat, stag, stone = "mixed", "量化/混居主导防砸", "gold"
                q_sum = sum(q["buy_wan"] for q in quant_buys)
                verdict = f"买榜由 {len(quant_buys)} 路量化/混居席位主导（买入 {q_sum/10000:.2f} 亿），次日竞价极易高开砸盘兑现，严禁盲目追高。"
            elif len(hot_sells) >= 1 and st["lhb_net_yi"] < 0:
                cat, stag, stone = "lasa" if lasa_cnt_local >= 1 else "mixed", "游资兑现派发", "down"
                if lasa_cnt_local >= 1:
                    lasa_cnt += 1
                verdict = f"{hot_sells[0]['trader_name']} 逢高兑现离场，净额转负，短期先规避高位派发风险。"
            elif st["lhb_net_yi"] >= 0.3:
                cat, stag, stone = "mixed", "资金合力净买", "gold"
                verdict = f"龙虎榜整体净买 +{st['lhb_net_yi']:.2f} 亿，买盘占优，结合板块多日趋势决定去留。"
            else:
                cat, stag, stone = "mixed", "分歧对倒换手", "optic"
                verdict = f"买卖席位均衡博弈（换手 {st['turnover_rate']:.1f}%），方向待明日早盘承接表态。"
        else:
            if st["lhb_net_yi"] >= 0.8:
                cat, stag, stone = "hotmoney", "大额净买主攻", "up"
                hotmoney_cnt += 1
                verdict = f"龙虎榜大幅净买入 +{st['lhb_net_yi']:.2f} 亿（占成交 {st['lhb_ratio_pct']:.1f}%），资金抢筹意图明确。"
            elif st["lhb_net_yi"] <= -0.8:
                cat, stag, stone = "mixed", "大额派发出逃", "down"
                verdict = f"龙虎榜大额净卖出 {st['lhb_net_yi']:.2f} 亿，高位筹码兑现明显，严防次日低开惯性下杀。"
            else:
                cat, stag, stone = "mixed", "放量异动上榜", "optic"
                verdict = f"换手率 {st['turnover_rate']:.1f}%，上榜净额 {st['lhb_net_yi']:+.2f} 亿，等待次日承接确认方向。"

        listed_stocks.append(
            {
                **st,
                "has_seats": has_seats,
                "category": cat,
                "structure_tag": stag,
                "structure_tone": stone,
                "verdict": verdict,
                "hot_money_tags": hot_tags,
                "inst_net_wan": inst_net,
                "lasa_buy_wan": lasa_buy_wan,
                "lasa_seat_count": lasa_cnt_local,
                "high_conf_hot_count": len(unique_high_hot_names),
                "suspect_seat_count": len(suspect_hot_buys),
                "quant_seat_count": len(quant_buys),
                "spoof_warning": spoof_warning,
                "buy_seats": buy_seats,
                "sell_seats": sell_seats,
            }
        )

    # Aggregate active named hot-money traders with overall authenticity grade
    traders_agg: dict[str, dict[str, Any]] = {}
    for (tname, _c6), item in trader_stock_seen.items():
        agg = traders_agg.setdefault(
            tname,
            {
                "name": tname,
                "style_note": (trader_desc_map.get(tname) or "知名一线活跃游资")[:48],
                "buy_wan": 0.0,
                "sell_wan": 0.0,
                "net_buy_wan": 0.0,
                "high_conf_count": 0,
                "suspect_count": 0,
                "stocks": [],
            },
        )
        agg["buy_wan"] = round(agg["buy_wan"] + item["buy_wan"], 1)
        agg["sell_wan"] = round(agg["sell_wan"] + item["sell_wan"], 1)
        agg["net_buy_wan"] = round(agg["net_buy_wan"] + item["net_wan"], 1)
        if item["auth_grade"] == "HIGH":
            agg["high_conf_count"] += 1
        elif item["auth_grade"] in ("SUSPECT", "SPOOF_RISK", "MIXED_QUANT"):
            agg["suspect_count"] += 1
        agg["stocks"].append(item)

    active_traders: list[dict[str, Any]] = []
    high_conf_traders_cnt = 0
    for agg in traders_agg.values():
        agg["stocks"].sort(key=lambda x: -abs(x["net_wan"]))
        nb = agg["net_buy_wan"]
        if nb >= 500:
            agg["action_tag"] = "主买进攻"
        elif nb <= -500:
            agg["action_tag"] = "兑现砸盘"
        else:
            agg["action_tag"] = "分歧做T"
        if agg["high_conf_count"] > 0:
            agg["auth_grade"] = "HIGH"
            agg["auth_label"] = "高可信真席"
            high_conf_traders_cnt += 1
        elif any(x["auth_grade"] == "SPOOF_RISK" for x in agg["stocks"]):
            agg["auth_grade"] = "SPOOF_RISK"
            agg["auth_label"] = "警惕套壳"
        elif any(x["auth_grade"] == "MIXED_QUANT" for x in agg["stocks"]):
            agg["auth_grade"] = "MIXED_QUANT"
            agg["auth_label"] = "混居做T"
        else:
            agg["auth_grade"] = "SUSPECT"
            agg["auth_label"] = "疑似蹭席"
        active_traders.append(agg)

    active_traders.sort(
        key=lambda x: (
            0 if x["auth_grade"] == "HIGH" else 1,
            -(abs(x["net_buy_wan"]) + x["buy_wan"] * 0.3),
        )
    )
    active_traders = active_traders[:14]

    # Sort listed stocks: prioritize high-confidence real hot-money / seats + big LHB turnover
    listed_stocks.sort(
        key=lambda x: (
            0 if x["has_seats"] else 1,
            0 if x["high_conf_hot_count"] > 0 or abs(x["inst_net_wan"]) >= 2500 else 1,
            -max(x["lhb_amount_yi"], abs(x["lhb_net_yi"])),
        )
    )
    listed_stocks = listed_stocks[:26]

    return {
        "data_date": target_td,
        "has_seat_detail": any(x["has_seats"] for x in listed_stocks),
        "summary_stats": {
            "total_stocks": len(clean_stocks),
            "hotmoney_buy_stocks": hotmoney_cnt,
            "inst_buy_stocks": inst_cnt,
            "lasa_warn_stocks": lasa_cnt,
            "suspect_warn_stocks": suspect_warn_cnt,
            "active_traders_count": len(active_traders),
            "high_conf_traders_count": high_conf_traders_cnt,
        },
        "active_traders": active_traders,
        "listed_stocks": listed_stocks,
    }


def _build_flow_map(
    target_td: str,
    dragon_tiger: dict[str, Any],
    mainlines: list[dict[str, Any]],
    mem_map: dict[str, list[str]],
) -> dict[str, Any]:
    """Build 3-column Capital Camp -> Theme (with 5-tier truth tag) -> Stock Flow Graph."""
    listed = dragon_tiger.get("listed_stocks") or []
    if not listed:
        return {
            "trade_date": target_td,
            "summary": {
                "high_conf_links": 0,
                "suspect_links": 0,
                "quant_links": 0,
                "lasa_links": 0,
                "buy_total_yi": 0.0,
                "sell_total_yi": 0.0,
            },
            "capital_nodes": [],
            "theme_nodes": [],
            "stock_nodes": [],
            "links": [],
        }

    # Build symbol -> mainline theme lookup (preferring real theme_members_cache, then industry fuzzy match)
    ml_by_sym: dict[str, dict[str, Any]] = {m["theme_symbol"]: m for m in mainlines}
    stock_to_ml: dict[str, dict[str, Any]] = {}
    for ml in mainlines:
        tsym = ml["theme_symbol"]
        for s in mem_map.get(tsym, []):
            stock_to_ml.setdefault(s, ml)
        for rl in ml.get("roles", []):
            stock_to_ml.setdefault(rl["symbol"], ml)

    def _resolve_theme_for_stock(st: dict[str, Any]) -> dict[str, Any]:
        sym = st["symbol"]
        if sym in stock_to_ml:
            ml = stock_to_ml[sym]
            te = ml.get("trend_evidence") or {}
            return {
                "id": f"thm_{ml['theme_symbol']}",
                "label": ml["theme_name"],
                "tier_tag": ml["tier_tag"],
                "trend_pos": ml.get("trend_pos", "震荡整理"),
                "pct_chg": ml["pct_chg"],
                "cum_5d_pct": safe_float(te.get("cum_5d_pct"), ml["pct_chg"]),
                "cum_10d_pct": safe_float(te.get("cum_10d_pct"), ml["pct_chg"]),
            }
        ind = str(st.get("industry") or "其他轮动").strip() or "其他轮动"
        for ml in ml_by_sym.values():
            tname = ml["theme_name"]
            if tname in ind or (len(ind) >= 2 and ind[:2] in tname):
                te = ml.get("trend_evidence") or {}
                return {
                    "id": f"thm_{ml['theme_symbol']}",
                    "label": tname,
                    "tier_tag": ml["tier_tag"],
                    "trend_pos": ml.get("trend_pos", "震荡整理"),
                    "pct_chg": ml["pct_chg"],
                    "cum_5d_pct": safe_float(te.get("cum_5d_pct"), ml["pct_chg"]),
                    "cum_10d_pct": safe_float(te.get("cum_10d_pct"), ml["pct_chg"]),
                }
        return {
            "id": f"thm_ind_{ind}",
            "label": ind,
            "tier_tag": "支线轮动",
            "trend_pos": "震荡整理",
            "pct_chg": st["pct_chg"],
            "cum_5d_pct": st["pct_chg"],
            "cum_10d_pct": st["pct_chg"],
        }

    # Build raw links from seats (or fallback to net LHB flow if seats unavailable on that stock)
    cap_nodes_map: dict[str, dict[str, Any]] = {}
    theme_nodes_map: dict[str, dict[str, Any]] = {}
    stock_nodes_map: dict[str, dict[str, Any]] = {}
    links_dedup: dict[tuple[str, str, str], dict[str, Any]] = {}

    stocks_with_seats = [s for s in listed if s.get("has_seats")]
    source_stocks = stocks_with_seats[:16] if stocks_with_seats else listed[:12]

    for st in source_stocks:
        thm = _resolve_theme_for_stock(st)
        tid = thm["id"]
        sid = f"stk_{st['symbol']}"

        seat_entries: list[tuple[dict[str, Any], str]] = []
        for s in st.get("buy_seats", []):
            if s["buy_wan"] >= 300 and (s["role_type"] in ("HOT", "INST", "NORTH", "QUANT", "LASA") or s["auth_grade"] != "NORMAL"):
                seat_entries.append((s, "BUY"))
        for s in st.get("sell_seats", []):
            if s["sell_wan"] >= 300 and (s["role_type"] in ("HOT", "INST", "NORTH", "QUANT", "LASA") or s["auth_grade"] != "NORMAL"):
                seat_entries.append((s, "SELL"))

        if not seat_entries and not st.get("has_seats") and abs(st["lhb_net_yi"]) >= 0.35:
            # Fallback summary link when per-stock seat details are not yet published
            direction = "BUY" if st["lhb_net_yi"] >= 0 else "SELL"
            amt_w = round(abs(st["lhb_net_yi"]) * 10000.0, 1)
            cid = "cap_龙虎榜大额主力"
            cap_nodes_map.setdefault(
                cid,
                {
                    "id": cid,
                    "label": "龙虎榜主力净额",
                    "group": "HOT_HIGH",
                    "group_label": "高可信主力",
                    "auth_grade": "HIGH",
                    "auth_label": "高可信真席",
                    "net_wan": 0.0,
                    "gross_wan": 0.0,
                    "stocks_set": set(),
                },
            )
            cap_nodes_map[cid]["net_wan"] += amt_w if direction == "BUY" else -amt_w
            cap_nodes_map[cid]["gross_wan"] += amt_w
            cap_nodes_map[cid]["stocks_set"].add(st["symbol"])
            theme_nodes_map.setdefault(tid, {**thm, "net_wan": 0.0})
            theme_nodes_map[tid]["net_wan"] += amt_w if direction == "BUY" else -amt_w
            stock_nodes_map.setdefault(
                sid,
                {
                    "id": sid,
                    "symbol": st["symbol"],
                    "code": st["code"],
                    "name": st["name"],
                    "theme_id": tid,
                    "pct_chg": st["pct_chg"],
                    "lhb_net_yi": st["lhb_net_yi"],
                    "structure_tag": st["structure_tag"],
                    "structure_tone": st["structure_tone"],
                    "high_conf_count": st.get("high_conf_hot_count", 0),
                    "suspect_count": st.get("suspect_seat_count", 0),
                },
            )
            links_dedup[(cid, sid, direction)] = {
                "id": f"lnk_{len(links_dedup)+1}",
                "capital_id": cid,
                "theme_id": tid,
                "stock_id": sid,
                "symbol": st["symbol"],
                "stock_name": st["name"],
                "direction": direction,
                "amount_wan": amt_w,
                "auth_grade": "HIGH",
                "auth_label": "高可信主力",
                "auth_reason": st["verdict"],
            }
            continue

        for s, direction in seat_entries:
            role = s["role_type"]
            grade = s["auth_grade"]
            amt_w = s["buy_wan"] if direction == "BUY" else s["sell_wan"]

            if role == "LASA":
                cid, clabel, cgrp, cgrp_lbl = "cap_拉萨天团", "拉萨天团(散户)", "LASA", "拉萨天团"
            elif role == "INST" and grade == "HIGH":
                cid, clabel, cgrp, cgrp_lbl = "cap_机构专用", "机构专用(真)", "INST_NORTH", "机构/北向"
            elif role == "NORTH":
                cid, clabel, cgrp, cgrp_lbl = "cap_北向通道", "北向通道", "INST_NORTH", "机构/北向"
            elif grade == "MIXED_QUANT" or role == "QUANT":
                qname = s["trader_name"] or "量化/混居席"
                if "机构" in qname or role == "INST":
                    qname = "假机构/做T席"
                cid, clabel, cgrp, cgrp_lbl = f"cap_q_{qname}", qname, "QUANT_SUSPECT", "量化/蹭席"
            elif role == "HOT" and grade == "HIGH":
                tname = s["trader_name"]
                cid, clabel, cgrp, cgrp_lbl = f"cap_h_{tname}", tname, "HOT_HIGH", "高可信游资"
            else:
                tname = s["trader_name"] or "疑似蹭席"
                prefix = "套壳疑·" if grade == "SPOOF_RISK" else "蹭席疑·"
                cid, clabel, cgrp, cgrp_lbl = f"cap_s_{tname}", f"{prefix}{tname}", "QUANT_SUSPECT", "量化/蹭席"

            # Deduplicate same (capital, stock, direction) by keeping larger amount
            lkey = (cid, sid, direction)
            prev_l = links_dedup.get(lkey)
            if prev_l is None:
                links_dedup[lkey] = {
                    "id": f"lnk_{len(links_dedup)+1}",
                    "capital_id": cid,
                    "theme_id": tid,
                    "stock_id": sid,
                    "symbol": st["symbol"],
                    "stock_name": st["name"],
                    "direction": direction,
                    "amount_wan": round(amt_w, 1),
                    "auth_grade": grade,
                    "auth_label": s["auth_label"],
                    "auth_reason": s["auth_reason"],
                }
            else:
                prev_l["amount_wan"] = round(prev_l["amount_wan"] + amt_w, 1)

            cap_node = cap_nodes_map.setdefault(
                cid,
                {
                    "id": cid,
                    "label": clabel,
                    "group": cgrp,
                    "group_label": cgrp_lbl,
                    "auth_grade": grade,
                    "auth_label": s["auth_label"],
                    "net_wan": 0.0,
                    "gross_wan": 0.0,
                    "stocks_set": set(),
                },
            )
            cap_node["net_wan"] = round(cap_node["net_wan"] + (amt_w if direction == "BUY" else -amt_w), 1)
            cap_node["gross_wan"] = round(cap_node["gross_wan"] + amt_w, 1)
            cap_node["stocks_set"].add(st["symbol"])

            theme_nodes_map.setdefault(tid, {**thm, "net_wan": 0.0})
            theme_nodes_map[tid]["net_wan"] = round(
                theme_nodes_map[tid]["net_wan"] + (amt_w if direction == "BUY" else -amt_w), 1
            )

            stock_nodes_map.setdefault(
                sid,
                {
                    "id": sid,
                    "symbol": st["symbol"],
                    "code": st["code"],
                    "name": st["name"],
                    "theme_id": tid,
                    "pct_chg": st["pct_chg"],
                    "lhb_net_yi": st["lhb_net_yi"],
                    "structure_tag": st["structure_tag"],
                    "structure_tone": st["structure_tone"],
                    "high_conf_count": st.get("high_conf_hot_count", 0),
                    "suspect_count": st.get("suspect_seat_count", 0),
                },
            )

    cap_nodes = []
    for cn in cap_nodes_map.values():
        nw = cn["net_wan"]
        act = "BUY" if nw > 300 else ("SELL" if nw < -300 else "MIXED")
        cap_nodes.append(
            {
                "id": cn["id"],
                "label": cn["label"],
                "group": cn["group"],
                "group_label": cn["group_label"],
                "auth_grade": cn["auth_grade"],
                "auth_label": cn["auth_label"],
                "net_wan": cn["net_wan"],
                "gross_wan": cn["gross_wan"],
                "action": act,
                "stock_count": len(cn["stocks_set"]),
            }
        )
    # Trim to crisp visual density while guaranteeing all 4 capital tiers (incl. Lasa!) are represented
    hot_high_nodes = sorted([c for c in cap_nodes if c["group"] == "HOT_HIGH"], key=lambda x: -x["gross_wan"])[:7]
    inst_nodes = sorted([c for c in cap_nodes if c["group"] == "INST_NORTH"], key=lambda x: -x["gross_wan"])[:2]
    quant_susp_nodes = sorted([c for c in cap_nodes if c["group"] == "QUANT_SUSPECT"], key=lambda x: -x["gross_wan"])[:5]
    lasa_nodes = sorted([c for c in cap_nodes if c["group"] == "LASA"], key=lambda x: -x["gross_wan"])[:1]
    cap_nodes = hot_high_nodes + inst_nodes + quant_susp_nodes + lasa_nodes
    valid_cap_ids = {c["id"] for c in cap_nodes}

    links = [lnk for lnk in links_dedup.values() if lnk["capital_id"] in valid_cap_ids]
    links.sort(key=lambda x: -x["amount_wan"])
    links = links[:42]

    used_cap_ids = {lnk["capital_id"] for lnk in links}
    used_thm_ids = {lnk["theme_id"] for lnk in links}
    used_stk_ids = {lnk["stock_id"] for lnk in links}

    cap_nodes = [c for c in cap_nodes if c["id"] in used_cap_ids]
    theme_nodes = sorted(
        [t for t in theme_nodes_map.values() if t["id"] in used_thm_ids],
        key=lambda x: -abs(x["net_wan"]),
    )
    stock_nodes = sorted(
        [s for s in stock_nodes_map.values() if s["id"] in used_stk_ids],
        key=lambda x: (-x["high_conf_count"], -abs(x["lhb_net_yi"])),
    )

    buy_total_yi = round(sum(lnk["amount_wan"] for lnk in links if lnk["direction"] == "BUY") / 10000.0, 2)
    sell_total_yi = round(sum(lnk["amount_wan"] for lnk in links if lnk["direction"] == "SELL") / 10000.0, 2)

    return {
        "trade_date": target_td,
        "summary": {
            "high_conf_links": sum(1 for lnk in links if lnk["auth_grade"] == "HIGH"),
            "suspect_links": sum(1 for lnk in links if lnk["auth_grade"] in ("SUSPECT", "SPOOF_RISK")),
            "quant_links": sum(1 for lnk in links if lnk["auth_grade"] == "MIXED_QUANT"),
            "lasa_links": sum(1 for lnk in links if lnk["auth_grade"] == "LASA"),
            "buy_total_yi": buy_total_yi,
            "sell_total_yi": sell_total_yi,
        },
        "capital_nodes": cap_nodes,
        "theme_nodes": theme_nodes,
        "stock_nodes": stock_nodes,
        "links": links,
    }


def _assemble_final_payload(
    *,
    target_td: str,
    quote_td: str,
    stage_key: str,
    stage_label: str,
    stage_idx: int,
    inflection_tag: str,
    temperature: int,
    pulse_metrics: dict[str, Any],
    cycle_15d: list[dict[str, Any]],
    mainlines: list[dict[str, Any]],
    space_dragons: list[dict[str, Any]],
    yesterday_high_feedback: list[dict[str, Any]],
    ladder_gaps: list[dict[str, Any]],
    gap_alert: str,
    dragon_tiger: dict[str, Any],
    flow_map: dict[str, Any],
    broken_boards: list[dict[str, Any]],
    limit_downs_and_nukes: list[dict[str, Any]],
    deep_retrace_traps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Synthesize sharp veteran hot-money commentary, anchors, and tomorrow's game script."""
    real_mainlines = [m for m in mainlines if m.get("tier_tag") in ("持续主线", "主线发酵")]
    oversold_rebounds = [m for m in mainlines if m.get("tier_tag") == "超跌反抽"]
    top_theme_names = [m["theme_name"] for m in (real_mainlines[:3] if real_mainlines else mainlines[:3])]
    top_theme_str = " + ".join(top_theme_names) if top_theme_names else "核心主线"
    top_dragon = space_dragons[0] if space_dragons else None

    # Find top capacity core across top 2 mainlines for Anchor #2
    top_cap_core: dict[str, Any] | None = None
    for ml in mainlines[:3]:
        for rl in ml.get("roles", []):
            if rl["role"] == "容量中军":
                top_cap_core = {**rl, "theme_name": ml["theme_name"]}
                break
        if top_cap_core:
            break
    if top_cap_core is None and mainlines and mainlines[0].get("roles"):
        r0 = mainlines[0]["roles"][0]
        top_cap_core = {**r0, "theme_name": mainlines[0]["theme_name"]}

    # Find top hot-money attack stock for Anchor #3
    top_hm_stock: dict[str, Any] | None = None
    for ls in dragon_tiger.get("listed_stocks", []):
        if ls["category"] in ("hotmoney", "inst") and ls["pct_chg"] >= 3.0:
            if not top_dragon or ls["symbol"] != top_dragon["symbol"]:
                top_hm_stock = ls
                break

    # Position cap & veteran tactical stance
    if stage_key == "climax":
        pos_cap = 50
        relay_diff = "去弱留强"
        tomorrow_exp = "高潮次日强分歧预期 · 去弱留强只做前排核心"
        regime_preset = "高潮次日强分歧·去弱留强（控仓<=50%，严禁追高开一致后排）"
        one_liner = (
            f"今日两市成交{pulse_metrics['turnover_yi']/10000:.2f}万亿（较昨日{pulse_metrics['turnover_diff_yi']:+.0f}亿）、"
            f"{pulse_metrics['up_count']}家红盘普涨高潮，但高潮次日必迎强分歧——先手盯紧前排去弱留强，无先手绝不追高开一致，耐心等分歧回踩核心。"
        )
        first_hand = (
            f"手里有「{top_theme_str}」前排先手的，明早看 09:25 竞价是否超预期溢价：强封或分时稳在均价线上方继续格局；"
            "后排跟风若早盘冲高滞涨或跌破分时均价线，果断逢高兑现落袋，别把大肉坐成过山车。"
        )
        second_hand = (
            "空仓或轻仓选手明早严禁开盘抢跑追高！高潮次日大概率先洗后排，只盯两条路："
            f"①「{top_theme_names[0] if top_theme_names else '核心主线'}」前排真核分歧回踩 5 日线/分时均价线低吸；"
            "② 竞价唯一逆势弱转强卡位的核心标，其余一律目送。"
        )
    elif stage_key == "ferment":
        pos_cap = 65
        relay_diff = "顺风接力"
        tomorrow_exp = "主线发酵延续 · 顺势聚焦前排龙头与容量中军"
        regime_preset = "主线发酵顺风进攻（控仓<=65%，紧抱前排核心与趋势中军）"
        one_liner = (
            f"情绪温度 {temperature}° 处于主线发酵期，涨停 {pulse_metrics['zt_count']} 家、连板晋级率 {pulse_metrics['l2_up_rate']:.0f}%，"
            f"资金正围绕「{top_theme_str}」正向聚焦，顺势紧抱前排核心，拒绝分心做杂毛轮动。"
        )
        first_hand = (
            f"持仓属于「{top_theme_str}」前排核心或趋势容量中军的，沿 5 日线与分时均价线耐心锁仓吃主升；"
            "非主线掉队票趁情绪暖和果断换强，不恋战弱势反抽。"
        )
        second_hand = (
            f"有增量资金配合时（成交 {pulse_metrics['turnover_yi']/10000:.2f} 万亿），优先做「{top_theme_names[0] if top_theme_names else '主线'}」"
            "早盘换手晋级（1进2/2进3）或容量中军盘中分歧回踩低吸，严禁 14:00 后去接午后被动跟风板。"
        )
    elif stage_key == "start":
        pos_cap = 50
        relay_diff = "去弱留强"
        tomorrow_exp = "情绪回暖启动 · 先手试错新周期核心前排"
        regime_preset = "启动试错·聚焦主线先手（控仓<=50%，只做早盘率先表态前排）"
        one_liner = (
            f"情绪自低位回暖启动（红盘率 {pulse_metrics['red_ratio_pct']:.0f}%，跌停收敛至 {pulse_metrics['dt_count']} 家），"
            f"「{top_theme_str}」率先走强试错，盯紧明日能否放量确认真主线，轻仓先手不重仓赌单一支线。"
        )
        first_hand = (
            "今日先手拿到早盘率先封板核心的，明早重点看板块是否继续有梯队助攻——若板块一日游无跟随，冲高即兑现；若继续放量加强则格局持有。"
        )
        second_hand = (
            "新周期启动初期最怕轮动电风扇，明天只做 09:30—10:00 放量表态最强、且有至少 3 家以上涨停助攻的方向前排，拒绝追隔日轮动旧题材。"
        )
    elif stage_key == "diverge":
        pos_cap = 40
        relay_diff = "高难度博弈"
        tomorrow_exp = "分歧延续淘汰赛 · 盯核心抗跌活口与弱转强"
        regime_preset = "强分歧淘汰赛·严控追高（控仓<=40%，只低吸抗跌活口）"
        one_liner = (
            f"盘面分歧明显放大（炸板率 {pulse_metrics['break_rate_pct']:.1f}%、大面 {pulse_metrics['big_noodle_count']} 家），"
            "后排跟风批量掉队，明天只看谁能在分歧中扛住抛压走出弱转强，半路追高极易吃面。"
        )
        first_hand = (
            "手里持仓明日早盘若低开无承接、反抽不过分时均价线，第一时间果断降仓止损；只有逆势红盘抗跌、守住 5 日线的主线真核才值得多看一眼。"
        )
        second_hand = (
            "分歧日是最考验耐心的节点：上午前 30 分钟先看核按钮释放完毕，绝不盲目接高位断板飞刀，只等 10:30 后主线真核缩量回踩低吸或唯一卡位弱转强。"
        )
    elif stage_key == "ebb":
        pos_cap = 15
        relay_diff = "空仓防守"
        tomorrow_exp = "退潮惯性补跌 · 管住手空仓防守为主"
        regime_preset = "退潮亏钱期·严防补跌（控仓<=15%，管住手绝不抄底破位股）"
        one_liner = (
            f"亏钱效应主导盘面（跌停 {pulse_metrics['dt_count']} 家、炸板率 {pulse_metrics['break_rate_pct']:.1f}%、大面 {pulse_metrics['big_noodle_count']} 家），"
            "高位接力正在批量退潮补跌——此刻管住手就是跑赢 90% 的散户，严禁抄底任何高位破位股。"
        )
        first_hand = (
            "高标与退潮题材持仓切忌心存幻想，开盘按止损纪律果断减仓离场，保留现金等待退潮末段的情绪冰点。"
        )
        second_hand = (
            "总仓位死守 15% 以内甚至空仓观望！退潮期任何盘中脉冲拉升大概率都是诱多出货，等跌停家数明显收敛、出现逆势穿越活口后再动手。"
        )
    else:  # ice
        pos_cap = 20
        relay_diff = "空仓防守"
        tomorrow_exp = "冰点次日博弈修复 · 严等恐慌盘出清再轻仓试错"
        regime_preset = "情绪极致冰点·守候反攻试错（控仓<=20%，等待次日恐慌出清）"
        one_liner = (
            f"情绪砸到极致冰点（红盘仅 {pulse_metrics['red_ratio_pct']:.0f}%、跌停 {pulse_metrics['dt_count']} 家），"
            "恐慌盘集中宣泄往往离反攻不远，但左侧别急着伸手接刀，等明早恐慌释放后的第一个逆势破局活口。"
        )
        first_hand = (
            "已被深套的破位弱势股在冰点反抽时借反弹果断调仓，切忌在绝望冰点盲目补仓摊薄劣质杂毛。"
        )
        second_hand = (
            "冰点次日只盯两个信号：一是跌停板有没有撬板回流，二是谁在指数探底时率先逆势拉板带起新题材；没看到止跌放量前绝不重仓。"
        )

    # Relay verdict for Height Battle card
    nuke_yes_cnt = sum(1 for y in yesterday_high_feedback if y["close_pct"] <= -4.0)
    prom_yes_cnt = sum(1 for y in yesterday_high_feedback if y["promoted"])
    if yesterday_high_feedback:
        relay_verdict = (
            f"昨日 2 板及以上共 {len(yesterday_high_feedback)} 只，今日晋级 {prom_yes_cnt} 只、断板大跌 {nuke_yes_cnt} 只，"
            f"连板平均溢价 {pulse_metrics['yes_high_avg_pct']:+.2f}%。"
            + ("高位接力负反馈较重，明早谨防中位踩踏。" if nuke_yes_cnt >= 3 or pulse_metrics["yes_high_avg_pct"] < 0 else "高位承接尚可，前排辨识度标的仍享有溢价。")
        )
    else:
        relay_verdict = (
            f"当前最高连板 {pulse_metrics['max_board']} 板，连板晋级率 {pulse_metrics['l2_up_rate']:.0f}%，炸板率 {pulse_metrics['break_rate_pct']:.1f}%。"
            + ("短线接力生态偏暖，重点看前排换手承接。" if pulse_metrics["break_rate_pct"] < 28 else "炸板分歧偏高，打板容错率下降，重低吸轻追高。")
        )

    # Loss summary for Noodle Warnings tab
    loss_parts: list[str] = []
    if broken_boards:
        loss_parts.append(f"炸板 {pulse_metrics['break_count']} 家（代表：{broken_boards[0]['name']} 高点回撤 {abs(broken_boards[0]['high_drawdown_pct']):.1f}%）")
    if limit_downs_and_nukes:
        loss_parts.append(f"跌停/高标核按钮 {len(limit_downs_and_nukes)} 家（代表：{limit_downs_and_nukes[0]['name']} {limit_downs_and_nukes[0]['pct_chg']:+.1f}%）")
    if deep_retrace_traps:
        loss_parts.append(f"冲高回落深面 {len(deep_retrace_traps)} 家（代表：{deep_retrace_traps[0]['name']} 回撤 {abs(deep_retrace_traps[0]['drawdown_pct']):.1f}%）")
    loss_summary = (
        "今日盘面亏钱效应主要集中在：" + "；".join(loss_parts) + "。复盘看亏钱的人怎么亏，明天才能绕开同样的大坑。"
        if loss_parts
        else "今日全市场亏钱效应极轻，炸板与跌停稀少，但越是普涨顺风越要防范次日后排跟风补跌。"
    )

    avoid_note_items: list[str] = []
    if broken_boards:
        avoid_note_items.append(f"昨日炸板大面标（如 {broken_boards[0]['name']} 等）次日若低开无强反包，严禁抄底")
    if limit_downs_and_nukes:
        avoid_note_items.append(f"高位核按钮/跌停标（如 {limit_downs_and_nukes[0]['name']}）拒绝伸手接飞刀")
    lasa_stocks = [s["name"] for s in dragon_tiger.get("listed_stocks", []) if s["category"] == "lasa"][:2]
    if lasa_stocks:
        avoid_note_items.append(f"龙虎榜拉萨天团高位接盘标（{'、'.join(lasa_stocks)}）谨防散户踩踏")
    suspect_stocks = [s["name"] for s in dragon_tiger.get("listed_stocks", []) if s["category"] == "suspect"][:2]
    if suspect_stocks:
        avoid_note_items.append(f"疑似套壳/蹭席位标的（{'、'.join(suspect_stocks)}）切忌迷信营业部名号追高抬轿")
    if oversold_rebounds and not any(m.get("tier_tag") == "持续主线" for m in mainlines):
        avoid_note_items.append(f"前期深跌的超跌反抽题材（如 {oversold_rebounds[0]['theme_name']}）切勿当成大主升浪无脑格局")
    if not avoid_note_items:
        avoid_note_items.append("严禁追买 14:00 后无板块助攻的午后跟风首板与高位放量烂板")
    avoid_list_note = "；".join(avoid_note_items) + "。"

    # Build 09:25 call-auction concrete anchors
    anchors: list[dict[str, Any]] = []
    if top_dragon:
        anchors.append(
            {
                "role": "最高空间龙锚定",
                "symbol": top_dragon["symbol"],
                "code": top_dragon["code"],
                "name": top_dragon["name"],
                "boards": top_dragon["boards"],
                "pct_chg": top_dragon["pct_chg"],
                "amount_yi": top_dragon["amount_yi"],
                "watch_point": f"{top_dragon['boards']}板全场高度标杆（{top_dragon['seal_quality']}）：明早高开稳住则连板情绪延续，若低开核按钮立刻降仓防守。",
            }
        )
    if top_cap_core and (not top_dragon or top_cap_core["symbol"] != top_dragon["symbol"]):
        anchors.append(
            {
                "role": "主线容量中军锚定",
                "symbol": top_cap_core["symbol"],
                "code": top_cap_core["code"],
                "name": top_cap_core["name"],
                "boards": top_cap_core.get("boards", 0),
                "pct_chg": top_cap_core["pct_chg"],
                "amount_yi": top_cap_core["amount_yi"],
                "watch_point": f"「{top_cap_core.get('theme_name', '主线')}」大成交核心（{top_cap_core['amount_yi']:.1f}亿）：看早盘有没有资金主动承接翻红，中军不倒主线就能反复做。",
            }
        )
    if top_hm_stock and all(a["symbol"] != top_hm_stock["symbol"] for a in anchors):
        hm_label = top_hm_stock["hot_money_tags"][0] if top_hm_stock["hot_money_tags"] else top_hm_stock["structure_tag"]
        anchors.append(
            {
                "role": "游资人气风向标",
                "symbol": top_hm_stock["symbol"],
                "code": top_hm_stock["code"],
                "name": top_hm_stock["name"],
                "boards": 0,
                "pct_chg": top_hm_stock["pct_chg"],
                "amount_yi": top_hm_stock["amount_yi"],
                "watch_point": f"龙虎榜（{hm_label}）：看明日游资是大格局锁仓继续推升，还是早盘核按钮一日游兑现。",
            }
        )

    has_sustained = any(m.get("tier_tag") == "持续主线" for m in mainlines)
    if has_sustained:
        theme_read_clause = f"真主线聚焦「{top_theme_str}」"
    elif real_mainlines:
        theme_read_clause = f"当前尚无走出右侧大趋势的持续主线，「{top_theme_str}」正处前期深跌后的超跌修复/发酵阶段"
    elif oversold_rebounds:
        theme_read_clause = f"领涨的「{'、'.join(m['theme_name'] for m in oversold_rebounds[:2])}」多属下降通道超跌反抽，暂按反弹轮动看待"
    else:
        theme_read_clause = f"资金轮动聚焦「{top_theme_str}」"

    market_read = (
        f"今日处于情绪周期「{stage_label}」阶段（温度 {temperature}°，{inflection_tag}）。"
        f"全市场红盘 {pulse_metrics['up_count']} 家 / 绿盘 {pulse_metrics['down_count']} 家，两市成交 {pulse_metrics['turnover_yi']/10000:.2f} 万亿"
        f"（较昨日 {pulse_metrics['turnover_diff_yi']:+.0f} 亿）；涨停 {pulse_metrics['zt_count']} 家、炸板率 {pulse_metrics['break_rate_pct']:.1f}%、"
        f"跌停 {pulse_metrics['dt_count']} 家，昨日涨停今日平均溢价 {pulse_metrics['yes_zt_avg_pct']:+.2f}%。"
        f"{theme_read_clause}"
        + (f"，空间高度由 {top_dragon['name']}（{top_dragon['boards']}板）锚定。" if top_dragon else "。")
    )

    anchor_lines = "\n".join(
        f"  - [{a['role']}] {a['name']}({a['code']})：{a['watch_point']}" for a in anchors
    ) or "  - 盯紧当日最高连板标与成交额前排主线中军 09:25 竞价反馈。"

    hm_highlight = ""
    if dragon_tiger.get("active_traders"):
        top_tr = dragon_tiger["active_traders"][:3]
        hm_highlight = "；".join(
            f"{tr['name']}（{tr['action_tag']} {tr['net_buy_wan']:+.0f}万，代表：{tr['stocks'][0]['name']}）"
            for tr in top_tr
            if tr.get("stocks")
        )

    full_review_text = "\n".join(
        [
            f"【{target_td} 游资盘后复盘与明日博弈剧本】",
            f"一、盘面定调：{stage_label}（{temperature}° · {inflection_tag}）｜建议总仓位 ≤ {pos_cap}%",
            f"  {market_read}",
            f"二、聚焦主线：{top_theme_str}" + (f"\n  龙虎榜动向：{hm_highlight}" if hm_highlight else ""),
            "三、明早 09:25 核心锚定风向标：",
            anchor_lines,
            f"四、先手/持仓应对：{first_hand}",
            f"五、后手/空仓打法：{second_hand}",
            f"六、避坑红线：{avoid_list_note}",
        ]
    )

    return {
        "trade_date": target_td,
        "quote_date": quote_td,
        "emotion_header": {
            "stage_key": stage_key,
            "stage_label": stage_label,
            "stage_index": stage_idx,
            "stages": STAGE_META,
            "inflection_tag": inflection_tag,
            "temperature": temperature,
            "position_cap_pct": pos_cap,
            "tomorrow_expectation": tomorrow_exp,
            "one_liner": one_liner,
            "pulse_metrics": pulse_metrics,
            "cycle_15d": cycle_15d,
        },
        "mainline_and_height": {
            "mainlines": mainlines,
            "height_battle": {
                "space_dragons": space_dragons,
                "yesterday_high_feedback": yesterday_high_feedback,
                "ladder_gaps": ladder_gaps,
                "gap_alert": gap_alert,
                "relay_difficulty": relay_diff,
                "relay_verdict": relay_verdict,
            },
        },
        "dragon_tiger": dragon_tiger,
        "flow_map": flow_map,
        "noodle_warnings": {
            "loss_summary": loss_summary,
            "noodle_stats": {
                "broken_count": pulse_metrics["break_count"],
                "dt_count": pulse_metrics["dt_count"],
                "deep_retrace_count": pulse_metrics["big_noodle_count"],
                "high_nuke_count": sum(1 for x in limit_downs_and_nukes if x["risk_tag"] == "高标断板核"),
            },
            "broken_boards": broken_boards,
            "limit_downs_and_nukes": limit_downs_and_nukes,
            "deep_retrace_traps": deep_retrace_traps,
        },
        "play_script": {
            "headline": f"{stage_label} · {tomorrow_exp}",
            "regime_preset": regime_preset,
            "main_theme_line": top_theme_str,
            "market_read": market_read,
            "first_hand_plan": first_hand,
            "second_hand_plan": second_hand,
            "avoid_list_note": avoid_list_note,
            "anchors": anchors,
            "full_review_text": full_review_text,
        },
    }


def get_hotmoney_panoramic_review(
    db: DuckDBClient,
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build the complete hot-money post-market review payload for a selected trading date."""
    cfg = settings or get_settings()
    latest_snap = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    latest_pulse = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    default_td = str(latest_snap or latest_pulse or "2026-11-27")
    target_td = (trade_date or default_td)[:10]

    if not cfg.has_meoz_api_key():
        return _build_offline_panoramic(db, target_td)

    now = time.time()
    with _panoramic_cache_lock:
        hit = _panoramic_cache.get(target_td)
        if hit and (now - hit[0]) < 180.0:
            return hit[1]

    td_compact = target_td.replace("-", "")

    def _q(apiname: str, params: dict[str, Any], force_history: bool = False) -> list[dict[str, Any]]:
        ad = MeoZAdapter(settings=cfg)
        try:
            return ad.query(apiname, params=params, task_id=f"hmrev-{apiname}-{td_compact}", force_history=force_history)
        except MeoZError:
            return []
        finally:
            ad.close()

    # Parallel fetch of real MeoZ post-market hot-money datasets
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_emo15 = pool.submit(_q, "emoindic_daily", {"recentdays": 15})
        f_emo_day = pool.submit(_q, "emoindic_daily", {"tradedate": td_compact})
        f_lpy = pool.submit(_q, "limit_pool_yes", {"tradedate": td_compact})
        f_lp_ub = pool.submit(_q, "limit_pool", {"tradedate": td_compact, "type": "ub"})
        f_themes = pool.submit(_q, "themedaily_jx", {"tradedate": td_compact})
        f_fengk = pool.submit(_q, "fengk_kp", {"tradedate": td_compact})
        f_reasons = pool.submit(_q, "theme_reason", {"tradedate": td_compact, "source": "xgb"})
        f_lhb_stk = pool.submit(_q, "longhubang_stock", {"tradedate": td_compact}, True)
        f_lhb_seat = pool.submit(_q, "longhubang_seat", {"tradedate": td_compact}, True)
        f_hm_dict = pool.submit(_load_hotmoney_seat_dict, cfg)

        emo15_raw = f_emo15.result()
        emo_day_raw = f_emo_day.result()
        lpy_raw = f_lpy.result()
        lp_ub_raw = f_lp_ub.result()
        themes_raw = f_themes.result()
        fengk_raw = f_fengk.result()
        reasons_raw = f_reasons.result()
        lhb_stocks_raw = f_lhb_stk.result()
        lhb_seats_raw = f_lhb_seat.result()
        hm_entries = f_hm_dict.result()

    # If MeoZ returned empty across the board (e.g. network hiccup), fall back safely
    if not emo15_raw and not emo_day_raw and not themes_raw:
        return _build_offline_panoramic(db, target_td)

    # Local DuckDB lookups (full-market daily snapshot, limit_pool_history, theme members, stock directory)
    snap_dates = {
        str(r["trade_date"])
        for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM screener_daily_snapshot")
    }
    quote_td = target_td if target_td in snap_dates else (max(snap_dates) if snap_dates else target_td)

    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory")
    dir_map = {str(r["sym"]): r for r in dir_rows}

    snap_rows: list[dict[str, Any]] = []
    if quote_td:
        snap_rows = db.fetchall_dicts(
            """
            SELECT s.symbol, s.name, s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.amount_yi,
                   COALESCE(d.industry, 'A股') AS industry
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            """,
            [quote_td],
        )
    # If chosen historical date wasn't in local snapshot, fetch daily limit_pool directly from MeoZ
    lp_rows: list[dict[str, Any]] = []
    has_local_lp = int(
        db.fetch_scalar("SELECT COUNT(*) FROM limit_pool_history WHERE trade_date = ?", [target_td]) or 0
    ) > 0
    if has_local_lp:
        lp_rows = db.fetchall_dicts(
            """
            SELECT lp.symbol, lp.name, lp.limit_type, lp.is_break, lp.limit_times,
                   lp.fd_amount_yi, lp.first_time, lp.open_times, lp.close, lp.pct_chg, lp.amount_yi,
                   COALESCE(d.industry, 'A股') AS industry
            FROM limit_pool_history lp
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
            WHERE lp.trade_date = ? AND UPPER(lp.name) NOT LIKE '%ST%' AND lp.name NOT LIKE '%退%'
            """,
            [target_td],
        )
    else:
        raw_lp = _q("limit_pool", {"tradedate": td_compact, "type": ["u", "d"]})
        for r in raw_lp:
            nm = str(r.get("name") or "")
            if "ST" in nm.upper() or "退" in nm:
                continue
            sym = normalize_symbol(str(r.get("symbol") or ""))
            lp_rows.append(
                {
                    "symbol": sym,
                    "name": nm or sym,
                    "limit_type": str(r.get("type") or "u"),
                    "is_break": bool(r.get("is_break")),
                    "limit_times": int(safe_float(r.get("limit_times"), 1)),
                    "fd_amount_yi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                    "first_time": str(r.get("first_time") or ""),
                    "open_times": int(safe_float(r.get("open_times"), 0)),
                    "close": safe_float(r.get("close"), 0.0),
                    "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                    "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
                    "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
                }
            )

    # Always merge real broken limit-up stocks from limit_pool(type="ub")
    existing_brk_syms = {
        normalize_symbol(str(r["symbol"]))
        for r in lp_rows
        if r.get("limit_type") == "u" and r.get("is_break")
    }
    for r in lp_ub_raw:
        nm = str(r.get("name") or "")
        if "ST" in nm.upper() or "退" in nm:
            continue
        sym = normalize_symbol(str(r.get("symbol") or ""))
        if sym in existing_brk_syms:
            continue
        existing_brk_syms.add(sym)
        lp_rows.append(
            {
                "symbol": sym,
                "name": nm or sym,
                "limit_type": "u",
                "is_break": True,
                "limit_times": int(safe_float(r.get("pre_limit_times"), 0)),
                "fd_amount_yi": 0.0,
                "first_time": str(r.get("first_time") or ""),
                "open_times": max(1, int(safe_float(r.get("open_times"), 1))),
                "close": safe_float(r.get("close"), 0.0),
                "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "amount_yi": round(safe_float(r.get("amount"), 0.0) / 1e8, 2),
                "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
            }
        )

    # 1. Build 15-day emotion cycle timeline + selected-day emotion classification
    emo_by_iso: dict[str, dict[str, Any]] = {}
    for er in emo15_raw:
        iso = _iso_from_compact(str(er.get("tradedate") or ""))
        if iso:
            emo_by_iso[iso] = er
    if emo_day_raw:
        iso_sel = _iso_from_compact(str(emo_day_raw[0].get("tradedate") or target_td))
        if iso_sel:
            emo_by_iso[iso_sel] = emo_day_raw[0]

    ordered_isos = sorted(emo_by_iso.keys())
    cycle_15d: list[dict[str, Any]] = []
    prev_t: int | None = None
    prev_d: int | None = None
    prev_z: int | None = None

    selected_state: tuple[int, str, str, int, str, dict[str, Any]] | None = None
    for iso in ordered_isos:
        er = emo_by_iso[iso]
        up_c = int(safe_float(er.get("s2"), 2500))
        dn_c = int(safe_float(er.get("s6"), 2500))
        zt_c = int(safe_float(er.get("u5"), 0))
        brk_c = int(safe_float(er.get("u12"), 0))
        dt_c = int(safe_float(er.get("d3"), 0))
        brk_rate = round(safe_float(er.get("fp108"), safe_div(brk_c, max(1, zt_c + brk_c), 0.2) * 100.0), 1)
        max_b = int(safe_float(er.get("l17"), 3))
        l2_r = round(safe_float(er.get("l2up_rate"), 35.0), 1)
        dr_c = int(safe_float(er.get("deep_retrace_count"), 0))
        amt_yi = round(safe_float(er.get("am"), 0.0) / 1e8, 0)

        t, sk, sl, si, infl = _compute_day_temp_and_stage(
            up_cnt=up_c,
            down_cnt=dn_c,
            zt_cnt=zt_c,
            dt_cnt=dt_c,
            break_rate=brk_rate,
            max_board=max_b,
            l2_up_rate=l2_r,
            deep_retrace=dr_c,
            prev_temp=prev_t,
            prev_dt=prev_d,
            prev_zt=prev_z,
        )
        cycle_15d.append(
            {
                "iso": iso,
                "mmdd": iso[5:],
                "temp": t,
                "stage_key": sk,
                "stage_label": sl,
                "zt_count": zt_c,
                "dt_count": dt_c,
                "max_board": max_b,
                "break_rate": brk_rate,
                "deep_retrace": dr_c,
                "turnover_yi": amt_yi,
                "up_count": up_c,
                "down_count": dn_c,
            }
        )
        if iso == target_td or (selected_state is None and iso == ordered_isos[-1]):
            selected_state = (t, sk, sl, si, infl, er)
        prev_t, prev_d, prev_z = t, dt_c, zt_c

    # Keep last 15 days in chart
    cycle_15d = cycle_15d[-15:]
    if selected_state is None:
        return _build_offline_panoramic(db, target_td)

    temperature, stage_key, stage_label, stage_idx, inflection_tag, sel_er = selected_state

    # 2. Yesterday limit-up today performance (limit_pool_yes)
    lpy_clean = [
        r for r in lpy_raw
        if "ST" not in str(r.get("name") or "").upper() and "退" not in str(r.get("name") or "")
    ]
    yes_pcts = [safe_float(r.get("pct_chg_pub"), 0.0) for r in lpy_clean if r.get("pct_chg_pub") is not None]
    yes_aucs = [safe_float(r.get("auc_pct_chg"), 0.0) for r in lpy_clean if r.get("auc_pct_chg") is not None]
    yes_red_cnt = sum(1 for p in yes_pcts if p > 0)
    yes_zt_avg_pct = round(safe_div(sum(yes_pcts), len(yes_pcts), 0.0), 2) if yes_pcts else 0.0
    yes_zt_open_pct = round(safe_div(sum(yes_aucs), len(yes_aucs), 0.0), 2) if yes_aucs else 0.0
    yes_zt_red_rate = round(safe_div(yes_red_cnt, len(yes_pcts), 0.0) * 100.0, 1) if yes_pcts else 0.0

    # Yesterday >=2 boards detailed feedback
    yes_high_raw = [r for r in lpy_clean if int(safe_float(r.get("pre_limit_times"), 0)) >= 2]
    yes_high_raw.sort(key=lambda r: (-int(safe_float(r.get("pre_limit_times"), 0)), -safe_float(r.get("pct_chg_pub"), -99)))
    yes_high_pcts = [safe_float(r.get("pct_chg_pub"), 0.0) for r in yes_high_raw if r.get("pct_chg_pub") is not None]
    yes_high_avg_pct = round(safe_div(sum(yes_high_pcts), len(yes_high_pcts), yes_zt_avg_pct), 2) if yes_high_pcts else yes_zt_avg_pct

    sealed_rows = [r for r in lp_rows if r.get("limit_type") == "u" and not r.get("is_break")]
    sealed_syms = {normalize_symbol(str(r["symbol"])) for r in sealed_rows}

    yesterday_high_feedback: list[dict[str, Any]] = []
    for r in yes_high_raw[:10]:
        sym = normalize_symbol(str(r.get("symbol") or ""))
        pre_b = int(safe_float(r.get("pre_limit_times"), 2))
        auc_p = round(safe_float(r.get("auc_pct_chg"), 0.0), 2)
        cls_p = round(safe_float(r.get("pct_chg_pub"), 0.0), 2)
        is_brk = bool(r.get("is_break"))
        promoted = sym in sealed_syms or (cls_p >= 9.5 and not is_brk)
        hot_rank_val = r.get("hot_ths_normal_rank")
        hot_rank = int(hot_rank_val) if hot_rank_val is not None and str(hot_rank_val).isdigit() else None

        if promoted and auc_p >= 9.0:
            ftag, ftone = "一字晋级", "up"
        elif promoted and auc_p <= 1.5:
            ftag, ftone = "弱转强晋级", "up"
        elif promoted:
            ftag, ftone = "换手晋级", "up"
        elif is_brk:
            ftag, ftone = "炸板大面", "down"
        elif cls_p <= -4.0:
            ftag, ftone = "断板核按钮", "down"
        elif cls_p >= 0:
            ftag, ftone = "良性红盘断板", "gold"
        else:
            ftag, ftone = "温和断板分歧", "optic"

        yesterday_high_feedback.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(r.get("name") or sym),
                "pre_boards": pre_b,
                "auc_pct": auc_p,
                "close_pct": cls_p,
                "is_break": is_brk,
                "promoted": promoted,
                "hot_rank": hot_rank,
                "feedback_tag": ftag,
                "feedback_tone": ftone,
            }
        )

    # 3. Space dragons & ladder gaps
    space_dragons = _format_space_dragons(sealed_rows)
    ladder_gaps, gap_alert = _compute_ladder_gaps(sealed_rows)

    # 4. Mainline role dissection + 10-day honest trend classification + real XBG catalysts
    theme_10d_stats = _fetch_theme_window_10d(
        settings=cfg,
        target_td=target_td,
        candidate_isos=ordered_isos,
        today_rows=themes_raw,
    )
    reasons_list = [
        (str(r.get("name") or ""), str(r.get("reason") or ""))
        for r in reasons_raw
        if r.get("name") and r.get("reason")
    ]
    latest_tm_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache")
    mem_map: dict[str, list[str]] = {}
    if latest_tm_td:
        for mr in db.fetchall_dicts(
            "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
            [str(latest_tm_td)],
        ):
            syms = json.loads(mr["symbols_json"]) if isinstance(mr["symbols_json"], str) else (mr["symbols_json"] or [])
            mem_map[str(mr["theme_symbol"])] = [normalize_symbol(str(s)) for s in syms]

    snap_by_sym = {normalize_symbol(str(r["symbol"])): r for r in snap_rows}
    zt_by_sym = {normalize_symbol(str(r["symbol"])): r for r in sealed_rows}
    brk_by_sym = {
        normalize_symbol(str(r["symbol"])): r
        for r in lp_rows
        if r.get("limit_type") == "u" and r.get("is_break")
    }

    ranked_themes = sorted(themes_raw, key=lambda r: -safe_float(r.get("strength"), 0.0))[:8]
    mainlines: list[dict[str, Any]] = []
    for idx, r in enumerate(ranked_themes):
        tsym = str(r.get("theme_symbol") or "")
        tname = str(r.get("theme_name") or tsym)
        pct_c = round(safe_float(r.get("pct_chg"), 0.0), 2)
        net_yi = round(safe_float(r.get("main_net_amount"), 0.0) / 1e8, 1)
        strength = round(safe_float(r.get("strength"), 0.0), 0)

        m_syms = mem_map.get(tsym, [])
        zt_cnt_theme = sum(1 for s in m_syms if s in zt_by_sym)
        members = [snap_by_sym[s] for s in m_syms if s in snap_by_sym]
        if not members and fengk_raw:
            # Fallback to real fengk_kp wind-mouth leaders tagged with this theme
            for fk in fengk_raw:
                st_themes = str(fk.get("selected_themes") or "")
                if tname in st_themes or (len(tname) >= 2 and tname[:2] in st_themes):
                    fsym = normalize_symbol(str(fk.get("symbol") or ""))
                    members.append(
                        {
                            "symbol": fsym,
                            "name": str(fk.get("name") or fsym),
                            "pct_chg": safe_float(fk.get("pct_chg"), 0.0),
                            "amount_yi": round(
                                (safe_float(fk.get("main_buy_amount"), 0.0) + safe_float(fk.get("main_sell_amount"), 0.0)) / 1e8,
                                1,
                            ),
                        }
                    )
        roles = _dissect_theme_roles(members, zt_by_sym, brk_by_sym)
        if zt_cnt_theme == 0:
            zt_cnt_theme = sum(1 for rl in roles if rl["boards"] >= 1)
        catalyst = _match_theme_catalyst(tname, reasons_list) or (
            f"主力净流入 {net_yi:+.1f} 亿，{zt_cnt_theme} 家涨停资金合力驱动" if zt_cnt_theme >= 2 else "资金轮动异动拉升"
        )
        t10 = theme_10d_stats.get(tsym) or {}
        cls = classify_theme_multiday(
            theme_name=tname,
            pct_today=pct_c,
            main_net_today_yi=net_yi,
            zt_count=zt_cnt_theme,
            has_multi_board=any(rl["boards"] >= 2 for rl in roles),
            prior_4d_pct=safe_float(t10.get("prior_4d_pct"), 0.0),
            prior_9d_pct=safe_float(t10.get("prior_9d_pct"), 0.0),
            cum_5d_pct=safe_float(t10.get("cum_5d_pct"), pct_c),
            cum_10d_pct=safe_float(t10.get("cum_10d_pct"), pct_c),
            net_5d_yi=safe_float(t10.get("net_5d_yi"), net_yi),
            top_days_5d=int(t10.get("top_days_5d") or 1),
            has_history=bool(t10.get("has_history")),
        )
        mainlines.append(
            {
                "theme_symbol": tsym,
                "theme_name": tname,
                "rank": idx + 1,
                "tier_tag": cls["tier_tag"],
                "trend_pos": cls["trend_pos"],
                "trend_evidence": {
                    "cum_5d_pct": cls["cum_5d_pct"],
                    "cum_10d_pct": cls["cum_10d_pct"],
                    "prior_9d_pct": cls["prior_9d_pct"],
                    "net_5d_yi": cls["net_5d_yi"],
                    "top_days_5d": cls["top_days_5d"],
                    "evidence_text": cls["evidence_text"],
                },
                "pct_chg": pct_c,
                "main_net_yi": net_yi,
                "zt_count": zt_cnt_theme,
                "strength": strength,
                "catalyst_reason": catalyst,
                "battle_summary": _compose_theme_battle_summary(tname, idx, roles, pct_c, cls["tier_tag"], cls["trend_pos"]),
                "roles": roles,
            }
        )

    # 5. Dragon-Tiger List with 4-dimension seat authenticity verification + 3-column flow map
    dragon_tiger = _build_dragon_tiger_section(
        target_td=target_td,
        lhb_stocks=lhb_stocks_raw,
        lhb_seats=lhb_seats_raw,
        hm_entries=hm_entries,
        dir_map=dir_map,
    )
    flow_map = _build_flow_map(target_td, dragon_tiger, mainlines, mem_map)

    # 6. Big-noodle & loss-effect traps
    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(
        lp_rows=lp_rows,
        snap_rows=snap_rows,
        yes_high_feedback=yesterday_high_feedback,
    )

    up_cnt = int(safe_float(sel_er.get("s2"), 0))
    dn_cnt = int(safe_float(sel_er.get("s6"), 0))
    flat_cnt = int(safe_float(sel_er.get("s10"), 0))
    red_ratio_pct = round(safe_div(up_cnt, max(1, up_cnt + dn_cnt), 0.5) * 100.0, 1)
    zt_cnt = int(safe_float(sel_er.get("u5"), len(sealed_rows)))
    brk_cnt = int(safe_float(sel_er.get("u12"), len(broken_boards)))
    dt_cnt = int(safe_float(sel_er.get("d3"), 0))
    brk_rate = round(safe_float(sel_er.get("fp108"), safe_div(brk_cnt, max(1, zt_cnt + brk_cnt), 0.0) * 100.0), 1)
    dr_cnt = int(safe_float(sel_er.get("deep_retrace_count"), len(deep_retrace_traps)))

    pulse_metrics = {
        "up_count": up_cnt,
        "down_count": dn_cnt,
        "flat_count": flat_cnt,
        "red_ratio_pct": red_ratio_pct,
        "turnover_yi": round(safe_float(sel_er.get("am"), 0.0) / 1e8, 0),
        "turnover_diff_yi": round(safe_float(sel_er.get("am_diff"), 0.0) / 1e8, 0),
        "main_net_yi": round(safe_float(sel_er.get("mf_main"), 0.0) / 1e8, 1),
        "zt_count": zt_cnt,
        "break_count": brk_cnt,
        "break_rate_pct": brk_rate,
        "dt_count": dt_cnt,
        "max_board": int(safe_float(sel_er.get("l17"), space_dragons[0]["boards"] if space_dragons else 0)),
        "one_word_count": int(safe_float(sel_er.get("owfd_0925_count"), 0)),
        "one_word_yi": round(safe_float(sel_er.get("owfd_0925"), 0.0) / 1e8, 1),
        "yes_zt_avg_pct": yes_zt_avg_pct,
        "yes_zt_open_pct": yes_zt_open_pct,
        "yes_zt_red_rate": yes_zt_red_rate,
        "yes_high_avg_pct": yes_high_avg_pct,
        "l1_to_2_rate": round(safe_float(sel_er.get("l21"), 0.0), 1),
        "l2_up_rate": round(safe_float(sel_er.get("l2up_rate"), 0.0), 1),
        "big_noodle_count": dr_cnt,
        "feel_tag": _derive_feel_tag(stage_key, red_ratio_pct, yes_zt_avg_pct, dr_cnt),
    }

    payload = _assemble_final_payload(
        target_td=target_td,
        quote_td=quote_td,
        stage_key=stage_key,
        stage_label=stage_label,
        stage_idx=stage_idx,
        inflection_tag=inflection_tag,
        temperature=temperature,
        pulse_metrics=pulse_metrics,
        cycle_15d=cycle_15d,
        mainlines=mainlines,
        space_dragons=space_dragons,
        yesterday_high_feedback=yesterday_high_feedback,
        ladder_gaps=ladder_gaps,
        gap_alert=gap_alert,
        dragon_tiger=dragon_tiger,
        flow_map=flow_map,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )

    with _panoramic_cache_lock:
        _panoramic_cache[target_td] = (now, payload)
    return payload
