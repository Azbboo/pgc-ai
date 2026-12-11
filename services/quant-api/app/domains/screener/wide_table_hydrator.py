"""Incremental 120-day wide-table hydrator for ADR-006 single-source DuckDB OLAP."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.domains.market.directory_service import normalize_symbol
from app.domains.review.panoramic.helpers import STAGE_META, _compute_day_temp_and_stage
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

logger = logging.getLogger("pgc_ai.wide_hydrator")

_STAGE_TO_REGIME = {
    "climax": "主线高潮加速·严防次日一致转分歧",
    "ferment": "主线持续发酵·紧抱前排核心",
    "start": "情绪回暖启动·先手试错前排",
    "diverge": "分歧震荡整理·去弱留强",
    "ice": "冰点退潮防守·严控仓位",
    "ebb": "冰点退潮防守·严控仓位",
}


def _to_iso_date(raw: Any) -> str:
    txt = str(raw or "").replace("-", "").strip()[:8]
    if len(txt) == 8 and txt.isdigit():
        return f"{txt[:4]}-{txt[4:6]}-{txt[6:8]}"
    return ""


def _mv_to_yi(raw_val: Any) -> float:
    v = safe_float(raw_val, 0.0)
    if v <= 0:
        return 0.0
    # MeoZ valuation returns yuan (e.g. 5e9 = 50亿); fallback cleanly if already 万元
    return round(v / 1e8, 3) if v >= 1e6 else round(v / 1e4, 3)


def _compute_index_regime_map(
    adapter: MeoZAdapter | None,
    trade_dates: list[str],
) -> dict[str, dict[str, Any]]:
    """Fetch sh/cy/kc index bars (with 20-day lookback) and compute MA10/MA20 bull-bear regime."""
    if not trade_dates:
        return {}
    idx_series: dict[str, dict[str, dict[str, float]]] = {"sh": {}, "cy": {}, "kc": {}}
    if adapter is not None:
        start_compact = trade_dates[0].replace("-", "")
        end_compact = trade_dates[-1].replace("-", "")
        for idx_sym, key in [("000001.SH", "sh"), ("399006.SZ", "cy"), ("000688.SH", "kc")]:
            try:
                rows = adapter.query(
                    "indexdaily",
                    fields="tradedate,close,pct_chg",
                    params={"symbols": idx_sym, "startdate": start_compact, "enddate": end_compact},
                    task_id=f"wide-idx-{key}",
                )
                for r in rows:
                    td_iso = _to_iso_date(r.get("tradedate"))
                    if td_iso:
                        idx_series[key][td_iso] = {
                            "close": safe_float(r.get("close"), 0.0),
                            "pct": safe_float(r.get("pct_chg"), 0.0),
                        }
            except MeoZError:
                pass

    out: dict[str, dict[str, Any]] = {}
    sh_closes: list[float] = []
    cy_closes: list[float] = []
    for td_iso in sorted(trade_dates):
        sh_row = idx_series["sh"].get(td_iso, {})
        cy_row = idx_series["cy"].get(td_iso, {})
        kc_row = idx_series["kc"].get(td_iso, {})
        sh_c = safe_float(sh_row.get("close"), 0.0)
        cy_c = safe_float(cy_row.get("close"), 0.0)
        if sh_c > 0:
            sh_closes.append(sh_c)
        if cy_c > 0:
            cy_closes.append(cy_c)
        sh_ma10 = sum(sh_closes[-10:]) / len(sh_closes[-10:]) if sh_closes else 0.0
        sh_ma20 = sum(sh_closes[-20:]) / len(sh_closes[-20:]) if sh_closes else 0.0
        cy_ma10 = sum(cy_closes[-10:]) / len(cy_closes[-10:]) if cy_closes else 0.0
        cy_ma20 = sum(cy_closes[-20:]) / len(cy_closes[-20:]) if cy_closes else 0.0

        sh_a10 = sh_c >= sh_ma10 if sh_c > 0 and sh_ma10 > 0 else True
        sh_a20 = sh_c >= sh_ma20 if sh_c > 0 and sh_ma20 > 0 else True
        cy_a10 = cy_c >= cy_ma10 if cy_c > 0 and cy_ma10 > 0 else True
        cy_a20 = cy_c >= cy_ma20 if cy_c > 0 and cy_ma20 > 0 else True

        if sh_a10 and sh_a20 and cy_a10 and cy_a20:
            regime = "BULL"
        elif (not sh_a20 and not cy_a20) or (not sh_a10 and not cy_a10):
            regime = "BEAR"
        else:
            regime = "NEUTRAL"

        out[td_iso] = {
            "sh_close": round(sh_c, 2),
            "sh_pct": round(safe_float(sh_row.get("pct"), 0.0), 2),
            "cy_pct": round(safe_float(cy_row.get("pct"), 0.0), 2),
            "kc_pct": round(safe_float(kc_row.get("pct"), 0.0), 2),
            "sh_above_ma10": sh_a10,
            "sh_above_ma20": sh_a20,
            "cy_above_ma10": cy_a10,
            "cy_above_ma20": cy_a20,
            "index_regime": regime,
        }
    return out


def hydrate_unified_emotion_daily(
    db: DuckDBClient,
    adapter: MeoZAdapter | None,
    trade_dates: list[str],
    target_dates: list[str],
) -> int:
    """Hydrate single-source `market_emotion_daily` and synchronize `market_pulse_daily`."""
    if getattr(db, "read_only", False) or not target_dates:
        return 0
    ordered_dates = sorted(set(trade_dates))
    idx_map = _compute_index_regime_map(adapter, ordered_dates)

    emo_by_date: dict[str, dict[str, Any]] = {}
    if adapter is not None:
        try:
            emo_rows = adapter.fetch_emoindic_daily(recentdays=min(130, max(20, len(ordered_dates))))
            for er in emo_rows:
                td_iso = _to_iso_date(er.get("tradedate") or er.get("trade_date"))
                if td_iso:
                    emo_by_date[td_iso] = er
        except MeoZError as exc:
            logger.warning("emoindic_daily fetch failed: %s", exc)

    emo_batch: list[tuple[Any, ...]] = []
    pulse_batch: list[tuple[Any, ...]] = []
    prev_temp: int | None = None
    prev_dt: int | None = None
    prev_zt: int | None = None
    target_set = set(target_dates)

    for td_iso in ordered_dates:
        agg = db.fetchone_dict(
            """
            SELECT COUNT(*) AS total_cnt,
                   SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_cnt,
                   SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS down_cnt,
                   SUM(amount_yi) AS total_amt
            FROM screener_daily_snapshot
            WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%'
            """,
            [td_iso],
        )
        lim = db.fetchone_dict(
            """
            SELECT SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN 1 ELSE 0 END) AS zt_cnt,
                   SUM(CASE WHEN limit_type = 'u' AND is_break = TRUE THEN 1 ELSE 0 END) AS brk_cnt,
                   SUM(CASE WHEN limit_type = 'd' THEN 1 ELSE 0 END) AS dt_cnt,
                   MAX(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN limit_times ELSE 0 END) AS max_b,
                   SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE AND limit_times >= 2 THEN 1 ELSE 0 END) AS cb_cnt
            FROM limit_pool_history
            WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%'
            """,
            [td_iso],
        )
        er = emo_by_date.get(td_iso)
        has_snap = bool(agg and int(agg.get("total_cnt") or 0) > 0)
        if not er and not has_snap:
            continue

        if er:
            up_cnt = int(safe_float(er.get("s2"), (agg or {}).get("up_cnt") or 0))
            down_cnt = int(safe_float(er.get("s6"), (agg or {}).get("down_cnt") or 0))
            zt_cnt = int(safe_float(er.get("u5"), (lim or {}).get("zt_cnt") or 0))
            broken_cnt = int(safe_float(er.get("u12"), (lim or {}).get("brk_cnt") or 0))
            dt_cnt = int(safe_float(er.get("d3"), (lim or {}).get("dt_cnt") or 0))
            break_rate = round(
                safe_float(er.get("fp108"), safe_div(broken_cnt, max(1, zt_cnt + broken_cnt), 0.28) * 100.0),
                1,
            )
            seal_rate = round(max(0.0, min(100.0, 100.0 - break_rate)), 1)
            max_board = max(1, int(safe_float(er.get("l17"), (lim or {}).get("max_b") or 1)))
            prom_rate = round(
                safe_float(
                    er.get("l21") or er.get("l2up_rate"),
                    safe_div(int((lim or {}).get("cb_cnt") or 0), max(1, prev_zt or zt_cnt), 0.25) * 100.0,
                ),
                1,
            )
            deep_retrace = int(safe_float(er.get("deep_retrace_count"), 0))
            raw_am = safe_float(er.get("am"), 0.0)
            amt_yi = round(raw_am / 1e8, 1) if raw_am > 1e6 else round(safe_float((agg or {}).get("total_amt"), 15000.0), 1)
            source_mode = "emoindic_daily"
        else:
            up_cnt = int((agg or {}).get("up_cnt") or 0)
            down_cnt = int((agg or {}).get("down_cnt") or 0)
            zt_cnt = int((lim or {}).get("zt_cnt") or 0)
            broken_cnt = int((lim or {}).get("brk_cnt") or 0)
            dt_cnt = int((lim or {}).get("dt_cnt") or 0)
            max_board = max(1, int((lim or {}).get("max_b") or 1))
            seal_rate = round(safe_div(zt_cnt, max(1, zt_cnt + broken_cnt), 0.72) * 100.0, 1)
            break_rate = round(max(0.0, 100.0 - seal_rate), 1)
            cb_cnt = int((lim or {}).get("cb_cnt") or 0)
            prom_rate = round(safe_div(cb_cnt, max(1, prev_zt or zt_cnt), 0.25) * 100.0, 1)
            deep_retrace = 0
            amt_yi = round(safe_float((agg or {}).get("total_amt"), 15000.0), 1)
            source_mode = "snapshot_st_filtered"

        temp, stage_key, stage_label, _stage_idx, _infl = _compute_day_temp_and_stage(
            up_cnt=up_cnt,
            down_cnt=down_cnt,
            zt_cnt=zt_cnt,
            dt_cnt=dt_cnt,
            break_rate=break_rate,
            max_board=max_board,
            l2_up_rate=prom_rate,
            deep_retrace=deep_retrace,
            prev_temp=prev_temp,
            prev_dt=prev_dt,
            prev_zt=prev_zt,
        )
        prev_temp, prev_dt, prev_zt = temp, dt_cnt, zt_cnt

        if td_iso not in target_set:
            continue

        idx_info = idx_map.get(td_iso, {})
        red_ratio = safe_div(up_cnt, max(1, up_cnt + down_cnt), 0.5) * 100.0
        cb_total = int((lim or {}).get("cb_cnt") or max(0, int(zt_cnt * prom_rate / 100.0)))
        d_obj = date.fromisoformat(td_iso)
        emo_batch.append(
            (
                d_obj,
                zt_cnt,
                dt_cnt,
                broken_cnt,
                up_cnt,
                down_cnt,
                seal_rate,
                break_rate,
                prom_rate,
                max_board,
                deep_retrace,
                amt_yi,
                temp,
                stage_key,
                stage_label or STAGE_META[2]["label"],
                bool(idx_info.get("sh_above_ma10", True)),
                bool(idx_info.get("sh_above_ma20", True)),
                bool(idx_info.get("cy_above_ma10", True)),
                bool(idx_info.get("cy_above_ma20", True)),
                str(idx_info.get("index_regime") or "NEUTRAL"),
                source_mode,
            )
        )
        pulse_batch.append(
            (
                d_obj,
                td_iso[5:],
                safe_float(idx_info.get("sh_close"), 3350.0) or 3350.0,
                safe_float(idx_info.get("sh_pct"), round((red_ratio - 50.0) * 0.04, 2)),
                safe_float(idx_info.get("cy_pct"), round((red_ratio - 50.0) * 0.07, 2)),
                safe_float(idx_info.get("kc_pct"), round((red_ratio - 50.0) * 0.08, 2)),
                amt_yi,
                zt_cnt,
                dt_cnt,
                seal_rate,
                max_board,
                cb_total,
                prom_rate,
                temp,
                _STAGE_TO_REGIME.get(stage_key, "分歧震荡整理·去弱留强"),
            )
        )

    if emo_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO market_emotion_daily
            (trade_date, zt_cnt, dt_cnt, broken_cnt, up_cnt, down_cnt,
             seal_rate, break_rate, promotion_rate, max_board, deep_retrace_cnt,
             market_amount_yi, emotion_score, emotion_stage, stage_label,
             sh_above_ma10, sh_above_ma20, cy_above_ma10, cy_above_ma20,
             index_regime, source_mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            emo_batch,
        )
    if pulse_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO market_pulse_daily
            (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
             limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
             promotion_rate, sentiment_temp, regime_label)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pulse_batch,
        )
    return len(emo_batch)


def hydrate_daily_valuation(db: DuckDBClient, adapter: MeoZAdapter, missing_dates: list[str]) -> int:
    if getattr(db, "read_only", False) or not missing_dates:
        return 0

    def _fetch(td_iso: str) -> tuple[str, list[dict[str, Any]]]:
        try:
            return td_iso, adapter.fetch_valuation(td_iso, task_id=f"wide-val-{td_iso}")
        except MeoZError:
            return td_iso, []

    written = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_fetch, missing_dates))
    for td_iso, rows in results:
        if not rows:
            continue
        d_obj = date.fromisoformat(td_iso)
        batch = []
        for r in rows:
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if not sym:
                continue
            batch.append(
                (
                    d_obj,
                    sym,
                    _mv_to_yi(r.get("circ_mv")),
                    _mv_to_yi(r.get("free_mv")),
                    _mv_to_yi(r.get("total_mv")),
                    round(safe_float(r.get("turnover_rate"), 0.0), 3),
                    round(safe_float(r.get("turnover_rate_f"), 0.0), 3),
                    round(safe_float(r.get("volume_ratio"), 0.0), 3),
                    round(safe_float(r.get("pe_ttm") or r.get("pe"), 0.0), 3),
                    round(safe_float(r.get("pb"), 0.0), 3),
                    round(safe_float(r.get("ps_ttm") or r.get("ps"), 0.0), 3),
                    round(safe_float(r.get("dv_ratio") or r.get("dv_ttm"), 0.0), 3),
                )
            )
        if batch:
            db.executemany(
                """
                INSERT OR REPLACE INTO daily_valuation
                (trade_date, symbol, circ_mv_yi, free_mv_yi, total_mv_yi,
                 turnover_rate, turnover_rate_f, volume_ratio,
                 pe_ttm, pb, ps_ttm, dv_ratio)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            written += len(batch)
    return written


def hydrate_daily_auction(
    db: DuckDBClient,
    adapter: MeoZAdapter,
    missing_dates: list[str],
    *,
    latest_td: str = "",
) -> int:
    if getattr(db, "read_only", False) or not missing_dates:
        return 0

    def _fetch(td_iso: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], set[str]]:
        auc_rows: list[dict[str, Any]] = []
        kp_rows: list[dict[str, Any]] = []
        nuke_syms: set[str] = set()
        try:
            auc_rows = adapter.fetch_daily_auc(td_iso, task_id=f"wide-auc-{td_iso}")
        except MeoZError:
            pass
        try:
            kp_rows = adapter.fetch_auc_kp(td_iso, force_history=(td_iso != latest_td), task_id=f"wide-auckp-{td_iso}")
        except MeoZError:
            pass
        try:
            down_rows = adapter.fetch_auc_kp_down(td_iso, task_id=f"wide-auckpdn-{td_iso}")
            nuke_syms = {normalize_symbol(str(r.get("symbol") or "")) for r in down_rows if r.get("symbol")}
        except MeoZError:
            pass
        return td_iso, auc_rows, kp_rows, nuke_syms

    written = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_fetch, missing_dates))
    for td_iso, auc_rows, kp_rows, nuke_syms in results:
        if not auc_rows and not kp_rows:
            continue
        kp_map: dict[str, dict[str, Any]] = {}
        for kr in kp_rows:
            sym = normalize_symbol(str(kr.get("symbol") or ""))
            if sym:
                kp_map[sym] = kr
        d_obj = date.fromisoformat(td_iso)
        batch = []
        seen: set[str] = set()
        for r in auc_rows:
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if not sym:
                continue
            seen.add(sym)
            kr = kp_map.get(sym, {})
            auc_buy = safe_float(kr.get("auc_buy") or kr.get("buy_amt") or kr.get("main_buy"), 0.0)
            auc_sell = safe_float(kr.get("auc_sell") or kr.get("sell_amt") or kr.get("main_sell"), 0.0)
            auc_net = safe_float(kr.get("auc_net") or kr.get("net_amt") or kr.get("main_net"), auc_buy - auc_sell)
            batch.append(
                (
                    d_obj,
                    sym,
                    str(r.get("name") or kr.get("name") or sym)[:32],
                    safe_float(r.get("m_price") or kr.get("price"), 0.0),
                    round(safe_float(r.get("auc_pct_chg") or kr.get("pct_chg"), 0.0), 3),
                    safe_float(r.get("auc_amt"), 0.0),
                    safe_float(r.get("auc_vol"), 0.0),
                    round(safe_float(r.get("auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_vol_pct"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_turnover_rate"), 0.0), 3),
                    round(safe_float(r.get("open_bid_pct"), 0.0), 3),
                    auc_net,
                    auc_buy,
                    auc_sell,
                    sym in nuke_syms,
                )
            )
        if batch:
            db.executemany(
                """
                INSERT OR REPLACE INTO daily_auction
                (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol,
                 auc_vol_ratio, auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio,
                 auc_turnover_rate, open_bid_pct, auc_net, auc_buy, auc_sell, kp_nuke_flag)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            written += len(batch)
    return written


def hydrate_theme_daily_flow(
    db: DuckDBClient,
    adapter: MeoZAdapter,
    missing_dates: list[str],
    all_trade_dates: list[str],
) -> int:
    if getattr(db, "read_only", False) or not missing_dates:
        return 0
    written = 0
    for td_iso in sorted(missing_dates):
        try:
            t_rows = adapter.fetch_themedaily_jx(td_iso, task_id=f"wide-tflow-{td_iso}")
        except MeoZError:
            t_rows = []
        if not t_rows:
            continue
        flow_map: dict[str, float] = {}
        try:
            f_rows = adapter.fetch_themefundflow_jx(td_iso, task_id=f"wide-tff-{td_iso}")
            for fr in f_rows:
                tcode = str(fr.get("theme_symbol") or fr.get("theme_code") or fr.get("symbol") or "").strip()
                if tcode:
                    raw_net = safe_float(fr.get("main_net_amount") or fr.get("mf_net") or fr.get("net_amount"), 0.0)
                    flow_map[tcode] = round(raw_net / 1e8, 3) if abs(raw_net) > 1e5 else round(raw_net, 3)
        except MeoZError:
            pass
        d_obj = date.fromisoformat(td_iso)
        batch = []
        for tr in t_rows:
            tcode = str(tr.get("theme_symbol") or tr.get("theme_code") or tr.get("symbol") or "").strip()
            tname = str(tr.get("theme_name") or tr.get("name") or tcode).strip()
            if not tcode:
                continue
            close_idx = safe_float(tr.get("close") or tr.get("index_val") or tr.get("idx"), 0.0)
            pct = round(safe_float(tr.get("pct_chg"), 0.0), 3)
            raw_mf = safe_float(tr.get("main_net_amount") or tr.get("mf_net"), 0.0)
            mf_yi = flow_map.get(tcode, round(raw_mf / 1e8, 3) if abs(raw_mf) > 1e5 else round(raw_mf, 3))
            raw_amt = safe_float(tr.get("amount"), 0.0)
            amt_yi = round(raw_amt / 1e8, 3) if raw_amt > 1e5 else round(raw_amt, 3)
            zt_cnt = int(safe_float(tr.get("zt_cnt") or tr.get("limit_up_cnt") or tr.get("up_num"), 0))
            batch.append((d_obj, tcode, tname[:120], close_idx, pct, mf_yi, amt_yi, False, zt_cnt, pct))
        if batch:
            db.executemany(
                """
                INSERT OR REPLACE INTO theme_daily_flow
                (trade_date, theme_code, theme_name, close_idx, pct_chg,
                 mf_net_yi, amount_yi, above_ma10, zt_cnt, cum_5d_pct)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            written += len(batch)

    # Recompute synthetic close_idx (when upstream omits `close`), real rolling above_ma10 & 5D cumulative return
    if written > 0 and all_trade_dates:
        recompute_theme_daily_flow_indicators(db, target_dates=missing_dates)
    return written


def recompute_theme_daily_flow_indicators(
    db: DuckDBClient,
    *,
    target_dates: list[str] | None = None,
) -> int:
    """Synthesize compounded `close_idx` (base=1000) when upstream omits `close`, and recompute true `above_ma10` & `cum_5d_pct`."""
    if getattr(db, "read_only", False):
        return 0
    hist_rows = db.fetchall_dicts(
        """
        SELECT trade_date, theme_code, close_idx, pct_chg
        FROM theme_daily_flow
        ORDER BY theme_code ASC, trade_date ASC
        """
    )
    if not hist_rows:
        return 0
    by_code: dict[str, list[dict[str, Any]]] = {}
    for hr in hist_rows:
        by_code.setdefault(str(hr["theme_code"]), []).append(hr)
    updates: list[tuple[float, bool, float, Any, str]] = []
    target_set = set(target_dates) if target_dates else None
    for tcode, series in by_code.items():
        synth_series: list[float] = []
        running_idx = 1000.0
        for item in series:
            raw_c = safe_float(item.get("close_idx"), 0.0)
            pct_v = safe_float(item.get("pct_chg"), 0.0)
            if raw_c > 0.0:
                running_idx = raw_c
            else:
                running_idx = round(max(1.0, running_idx * (1.0 + pct_v / 100.0)), 4)
            synth_series.append(running_idx)

        for idx, cur in enumerate(series):
            td_str = str(cur["trade_date"])[:10]
            if target_set is not None and td_str not in target_set and safe_float(cur.get("close_idx"), 0.0) > 0.0:
                continue
            cur_c = synth_series[idx]
            window10 = synth_series[max(0, idx - 9) : idx + 1]
            if len(window10) >= 2:
                above_ma10 = cur_c >= (sum(window10) / len(window10))
            else:
                above_ma10 = safe_float(cur.get("pct_chg"), 0.0) >= 0.0
            win5 = series[max(0, idx - 4) : idx + 1]
            comp = 1.0
            for item in win5:
                comp *= 1.0 + safe_float(item.get("pct_chg"), 0.0) / 100.0
            cum_5d = round((comp - 1.0) * 100.0, 2)
            updates.append((cur_c, above_ma10, cum_5d, date.fromisoformat(td_str), tcode))
    if updates:
        db.executemany(
            "UPDATE theme_daily_flow SET close_idx = ?, above_ma10 = ?, cum_5d_pct = ? WHERE trade_date = ? AND theme_code = ?",
            updates,
        )
    return len(updates)


def hydrate_theme_kpl_members(db: DuckDBClient, adapter: MeoZAdapter, latest_td: str) -> int:
    """Snapshot theme -> member symbols for latest_td (history-immutable).

    Prioritizes `theme_members_cache` x `theme_daily_flow` (280+ concept themes already synced)
    and falls back to `thememembers_jx` / parameter-free `theme_lib_kp` so MeoZ 422 on
    `theme_lib_kp(tradedate=...)` never leaves `theme_kpl_members` empty.
    """
    if getattr(db, "read_only", False) or not latest_td:
        return 0
    existing = int(db.fetch_scalar("SELECT COUNT(*) FROM theme_kpl_members WHERE trade_date = ?", [latest_td]) or 0)
    if existing > 0:
        return existing

    d_obj = date.fromisoformat(latest_td)
    batch: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()

    # Build symbol suffix map from stock_directory for exact 920/SH/SZ normalization
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol FROM stock_directory")
    code_to_sym = {str(r["symbol"]).split(".")[0]: str(r["symbol"]) for r in dir_rows if r.get("symbol")}
    name_rows = db.fetchall_dicts(
        "SELECT theme_code, theme_name FROM theme_daily_flow WHERE theme_name IS NOT NULL AND theme_name != '' ORDER BY trade_date DESC"
    )
    theme_name_map: dict[str, str] = {}
    for nr in name_rows:
        tc = str(nr.get("theme_code") or "").strip()
        if tc and tc not in theme_name_map:
            theme_name_map[tc] = str(nr["theme_name"]).strip()

    # Source 1: local theme_members_cache (latest <= latest_td, strictly zero-lookahead)
    cache_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache WHERE trade_date <= ?", [latest_td])
    if cache_td:
        tmc_rows = db.fetchall_dicts(
            "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
            [str(cache_td)[:10]],
        )
        for tr in tmc_rows:
            tcode = str(tr.get("theme_symbol") or "").strip()
            tname = theme_name_map.get(tcode, "")
            if not tcode or not tname:
                continue
            try:
                raw_syms = json.loads(str(tr.get("symbols_json") or "[]"))
            except Exception:
                raw_syms = []
            for raw_sym in raw_syms:
                code6 = str(raw_sym or "").strip().upper().split(".")[0]
                sym = code_to_sym.get(code6) or normalize_symbol(str(raw_sym or ""))
                if sym and (tcode, sym) not in seen:
                    seen.add((tcode, sym))
                    batch.append((d_obj, tcode, sym, tname[:120], "jx_cache"))

    # Source 2: live thememembers_jx fallback (try latest_td then prev trading day)
    if not batch:
        prev_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot WHERE trade_date < ?", [latest_td])
        for cand_td in [latest_td, str(prev_td)[:10] if prev_td else ""]:
            if not cand_td:
                continue
            try:
                jx_rows = adapter.fetch_thememembers_jx(cand_td, task_id="wide-jx-members")
            except MeoZError:
                jx_rows = []
            if not jx_rows:
                continue
            for jr in jx_rows:
                tcode = str(jr.get("theme_symbol") or jr.get("theme_code") or "").strip()
                tname = str(jr.get("theme_name") or theme_name_map.get(tcode) or tcode).strip()
                if not tcode:
                    continue
                for raw_sym in jr.get("symbols") or jr.get("stocks") or []:
                    s_raw = raw_sym.get("symbol") if isinstance(raw_sym, dict) else raw_sym
                    code6 = str(s_raw or "").strip().upper().split(".")[0]
                    sym = code_to_sym.get(code6) or normalize_symbol(str(s_raw or ""))
                    if sym and (tcode, sym) not in seen:
                        seen.add((tcode, sym))
                        batch.append((d_obj, tcode, sym, tname[:120], "jx"))
            if batch:
                break

    # Source 3: parameter-free theme_lib_kp fallback (for offline/mocked KPL environments)
    if not batch:
        try:
            lib_rows = adapter.fetch_theme_lib_kp(None, task_id="wide-kpl-lib")
        except MeoZError:
            lib_rows = []
        themes_needing_detail: list[tuple[str, str]] = []
        for lr in lib_rows:
            tcode = str(lr.get("theme_code") or lr.get("theme_id") or lr.get("code") or lr.get("id") or "").strip()
            tname = str(lr.get("theme_name") or lr.get("name") or tcode).strip()
            if not tcode:
                continue
            embedded = lr.get("symbols") or lr.get("stocks") or []
            if isinstance(embedded, list) and embedded:
                for item in embedded:
                    raw_sym = item.get("symbol") if isinstance(item, dict) else item
                    sym = normalize_symbol(str(raw_sym or ""))
                    if sym and (tcode, sym) not in seen:
                        seen.add((tcode, sym))
                        batch.append((d_obj, tcode, sym, tname[:120], "kpl"))
            else:
                themes_needing_detail.append((tcode, tname))
        if not batch and themes_needing_detail:
            try:
                detail_rows = adapter.fetch_theme_lib_detail_kp(trade_date=latest_td, task_id="wide-kpl-detail")
                name_by_code = dict(themes_needing_detail)
                for dr in detail_rows:
                    tcode = str(dr.get("theme_code") or dr.get("code") or dr.get("plate_code") or "").strip()
                    sym = normalize_symbol(str(dr.get("symbol") or dr.get("stock_code") or ""))
                    if tcode and sym and (tcode, sym) not in seen:
                        seen.add((tcode, sym))
                        tname = str(dr.get("theme_name") or name_by_code.get(tcode) or tcode).strip()
                        batch.append((d_obj, tcode, sym, tname[:120], "kpl"))
            except MeoZError:
                pass

    if batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO theme_kpl_members
            (trade_date, theme_code, symbol, theme_name, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            batch,
        )
    return len(batch)
