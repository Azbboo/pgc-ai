"""Entrypoint service orchestrating live MeoZ fetch + DuckDB fallback for panoramic review."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.market.broken_board_rebound import build_postmarket_broken_watch
from app.domains.review.panoramic.assembler import _assemble_final_payload
from app.domains.review.panoramic.diffusion_map import build_diffusion_map, load_stock_5d_metrics
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.flow_map import _build_flow_map
from app.domains.review.panoramic.helpers import (
    _compute_day_temp_and_stage,
    _fetch_theme_window_10d,
    _iso_from_compact,
    _load_hotmoney_seat_dict,
    _match_theme_catalyst,
)
from app.domains.review.panoramic.ladder_and_noodles import (
    _compose_theme_battle_summary,
    _compute_ladder_gaps,
    _derive_feel_tag,
    _dissect_theme_roles,
    _format_space_dragons,
    _scan_noodles,
)
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.engines.seat_authenticity import classify_theme_multiday
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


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

    rt = get_redis_runtime(cfg)
    cache_key = f"pgc:review:panoramic:{target_td}"
    cached_hit = rt.get_json(cache_key)
    if isinstance(cached_hit, dict) and cached_hit.get("trade_date"):
        return cached_hit

    td_compact = target_td.replace("-", "")

    def _q(apiname: str, params: dict[str, Any], force_history: bool = False) -> list[dict[str, Any]]:
        ad = get_meoz_adapter(cfg)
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
    stock_5d_map = load_stock_5d_metrics(db, quote_td)
    diffusion_map = build_diffusion_map(
        target_td=target_td,
        mainlines=mainlines,
        all_themes_today=themes_raw,
        theme_10d_stats=theme_10d_stats,
        mem_map=mem_map,
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=stock_5d_map,
    )

    # 6. Big-noodle & loss-effect traps + Tomorrow broken-board red-open watch pool
    broken_boards, limit_downs_and_nukes, deep_retrace_traps = _scan_noodles(
        lp_rows=lp_rows,
        snap_rows=snap_rows,
        yes_high_feedback=yesterday_high_feedback,
    )
    broken_board_watch = build_postmarket_broken_watch(
        yesterday_high_feedback=yesterday_high_feedback,
        broken_boards=broken_boards,
        lpy_clean=lpy_clean,
        sealed_syms=sealed_syms,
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
        diffusion_map=diffusion_map,
        broken_board_watch=broken_board_watch,
        broken_boards=broken_boards,
        limit_downs_and_nukes=limit_downs_and_nukes,
        deep_retrace_traps=deep_retrace_traps,
    )

    rt.set_json(cache_key, payload, ttl_seconds=180.0)
    return payload
