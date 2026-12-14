"""Incremental 120-day wide-table hydrator for ADR-006 single-source DuckDB OLAP."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.emotion_cycle import _compute_day_temp_and_stage
from app.domains.market.pulse_fields import local_pulses, observed
from app.domains.screener.theme_hydrator import (
    hydrate_theme_daily_flow as hydrate_theme_daily_flow,
)
from app.domains.screener.theme_hydrator import (
    hydrate_theme_kpl_members as hydrate_theme_kpl_members,
)
from app.domains.screener.theme_hydrator import (
    recompute_theme_daily_flow_indicators as recompute_theme_daily_flow_indicators,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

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
    idx_series: dict[str, dict[str, dict[str, float | None]]] = {"sh": {}, "cy": {}, "kc": {}}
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
                            "pct": observed(r.get("pct_chg")),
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

        sh_a10 = sh_c >= sh_ma10 if sh_c > 0 and sh_ma10 > 0 else None
        sh_a20 = sh_c >= sh_ma20 if sh_c > 0 and sh_ma20 > 0 else None
        cy_a10 = cy_c >= cy_ma10 if cy_c > 0 and cy_ma10 > 0 else None
        cy_a20 = cy_c >= cy_ma20 if cy_c > 0 and cy_ma20 > 0 else None

        if sh_c <= 0 or cy_c <= 0:
            regime = "NEUTRAL"
        elif sh_a10 and sh_a20 and cy_a10 and cy_a20:
            regime = "BULL"
        elif (not sh_a20 and not cy_a20) or (not sh_a10 and not cy_a10):
            regime = "BEAR"
        else:
            regime = "NEUTRAL"

        out[td_iso] = {
            "sh_close": round(sh_c, 2) if sh_c > 0 else None,
            "sh_pct": round(sh_row["pct"], 2) if sh_row.get("pct") is not None else None,
            "cy_pct": round(cy_row["pct"], 2) if cy_row.get("pct") is not None else None,
            "kc_pct": round(kc_row["pct"], 2) if kc_row.get("pct") is not None else None,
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
    # Refreshes can be partial. Keep same-day observations if a feed drops a column.
    prior = {
        row["iso"]: row for row in local_pulses(
            db, (date.fromisoformat(max(target_dates)) - date.fromisoformat(min(target_dates))).days + 1,
            until=max(target_dates),
        )
    }

    for td_iso in ordered_dates:
        agg = db.fetchone_dict(
            """
            SELECT COUNT(*) AS total_cnt,
                   SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_cnt,
                   SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS down_cnt,
                   SUM(CASE WHEN high >= 1.05 * prev_close AND close <= 0.94 * high
                          AND amount_yi >= 1.5 THEN 1 ELSE 0 END) AS drawdown_cnt
            FROM screener_daily_snapshot
            WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
              AND prev_close > 0 AND close > 0 AND isfinite(pct_chg)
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
            WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
            """,
            [td_iso],
        )
        er = emo_by_date.get(td_iso)
        has_snap = bool(agg and int(agg.get("total_cnt") or 0) > 0)
        existing = prior.get(td_iso, {})
        if not er and not has_snap:
            prev_temp = prev_dt = prev_zt = None
            continue

        source_mode = "emoindic_daily" if er else "snapshot_st_filtered"
        er = er or {}
        lim = lim or {}
        up = observed(er.get("s2"), (agg or {}).get("up_cnt"))
        down = observed(er.get("s6"), (agg or {}).get("down_cnt"))
        zt = observed(er.get("u5"), er.get("limit_up_cnt"), lim.get("zt_cnt"), existing.get("zt"))
        dt = observed(er.get("d3"), er.get("limit_down_cnt"), lim.get("dt_cnt"), existing.get("dt"))
        broken = observed(er.get("u12"), lim.get("brk_cnt") or None)
        ceil = observed(er.get("l17"), er.get("max_board"), lim.get("max_b"), existing.get("ceil"))
        consec = observed(er.get("consec_board_total"), lim.get("cb_cnt"), existing.get("consecTotal"))
        seal = observed(er.get("seal_rate"))
        if seal is None:
            brk_rate = observed(er.get("fp108"))
            if brk_rate is not None:
                seal = 100 - brk_rate
            elif zt is not None and broken is not None and zt + broken > 0:
                seal = 100 * zt / (zt + broken)
        seal = round(seal, 1) if seal is not None and 0 <= seal <= 100 else (existing.get("seal") if existing.get("checked") else None)
        break_rate = round(100 - seal, 1) if seal is not None else None
        prom = observed(er.get("l21"), er.get("l2up_rate"), er.get("promotion_rate"))
        if prom is None and prev_zt and prev_zt > 0 and consec is not None:
            prom = 100 * consec / prev_zt
        prom = round(prom, 1) if prom is not None and 0 <= prom <= 100 else (existing.get("promRate") if existing.get("checked") else None)
        raw_am = observed(er.get("am"))
        amount = observed(er.get("turnover_yi"), er.get("total_amount_yi"), er.get("market_amount_yi"), positive=True)
        if raw_am is not None and raw_am > 1e6:
            amount = raw_am / 1e8
        amount = round(amount, 1) if amount is not None else existing.get("amtYi")
        deep_retrace = observed(er.get("deep_retrace_count"), (agg or {}).get("drawdown_cnt"))
        temp, stage_key, stage_label = None, "", "待补齐"
        if None not in (up, down, zt, dt, ceil, break_rate, prom) and up + down > 0:
            temp, stage_key, stage_label, _, _ = _compute_day_temp_and_stage(
                up_cnt=int(up), down_cnt=int(down), zt_cnt=int(zt), dt_cnt=int(dt),
                break_rate=break_rate, max_board=int(ceil), l2_up_rate=prom,
                deep_retrace=deep_retrace, prev_temp=prev_temp, prev_dt=prev_dt, prev_zt=prev_zt,
            )
        prev_temp, prev_dt, prev_zt = temp, dt, zt
        if td_iso not in target_set:
            continue

        idx_info = idx_map.get(td_iso, {})
        d_obj = date.fromisoformat(td_iso)
        emo_batch.append(
            (
                d_obj, zt, dt, broken, up, down, seal, break_rate, prom, ceil, deep_retrace,
                amount, temp, stage_key, stage_label,
                idx_info.get("sh_above_ma10"), idx_info.get("sh_above_ma20"),
                idx_info.get("cy_above_ma10"), idx_info.get("cy_above_ma20"),
                idx_info.get("index_regime") or "NEUTRAL", source_mode,
            )
        )
        fields = {
            "shClose": idx_info.get("sh_close"), "shPct": idx_info.get("sh_pct"),
            "cyPct": idx_info.get("cy_pct"), "kcPct": idx_info.get("kc_pct"),
            "amtYi": amount, "zt": zt, "dt": dt, "seal": seal, "ceil": ceil,
            "consecTotal": consec, "promRate": prom, "temp": temp,
        }
        for key, value in fields.items():
            if value is None:
                fields[key] = existing.get(key)
        pulse_batch.append((
            d_obj, td_iso[5:], *(value or 0 for value in fields.values()),
            _STAGE_TO_REGIME.get(stage_key, existing.get("regime") or "待补齐"),
            json.dumps([key for key, value in fields.items() if value is None]),
        ))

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
             promotion_rate, sentiment_temp, regime_label, missing_fields_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
