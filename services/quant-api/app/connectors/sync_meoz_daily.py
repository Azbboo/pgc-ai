"""Rolling 20-Trading-Day MeoZ Synchronization Pipeline & Snapshot Importer.

Primary Mode:
  Calls MeoZ live & history endpoints via MeoZAdapter, runs the 4 Quant Engines,
  and persists normalized records into DuckDB.
Fallback Mode:
  When MEOZ_API_KEY is absent or an endpoint is unauthorized (403), degrades
  gracefully to cached/seed data and records a redacted job audit entry.
"""

from __future__ import annotations

import json
import logging
import math
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import (
    MeoZAdapter,
    MeoZError,
    MeoZForbiddenError,
    MeoZUnauthorizedError,
    get_meoz_adapter,
    normalize_limit_pool_rows,
)
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.funnel_screener import run_daily_selection_funnel
from app.engines.pullback_validator import evaluate_pullback_4d
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.seed_loader import seed_database_if_empty
from app.utils.math_safe import clamp, safe_float, safe_pct_change


def _compute_daily_quote_indicators(
    hist_closes: list[float],
    close: float,
    pct_chg: float,
) -> dict[str, float]:
    """Compute real MA5/MA10/MA20, Bollinger bands & 10d/30d deviations from trailing close history."""
    c = safe_float(close, 1.0)
    pct = safe_float(pct_chg, 0.0)
    series = [x for x in hist_closes[-30:] if safe_float(x, 0.0) > 0]
    series.append(c)

    w5 = series[-5:]
    w10 = series[-10:]
    w20 = series[-20:]
    ma5 = round(sum(w5) / max(1, len(w5)), 2)
    ma10 = round(sum(w10) / max(1, len(w10)), 2)
    ma20 = round(sum(w20) / max(1, len(w20)), 2)
    std20 = math.sqrt(sum((x - ma20) ** 2 for x in w20) / max(1, len(w20)))
    boll_up = round(ma20 + 2.0 * std20, 2)
    boll_low = round(max(0.0, ma20 - 2.0 * std20), 2)

    if len(series) >= 11:
        dev_10d = round(safe_pct_change(c, series[-11], pct), 2)
    elif len(series) >= 2:
        dev_10d = round(safe_pct_change(c, series[0], pct), 2)
    else:
        dev_10d = round(pct, 2)
    dev_30d = round(safe_pct_change(c, series[0], pct), 2) if len(series) >= 2 else round(pct, 2)

    return {
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "boll_up": boll_up,
        "boll_low": boll_low,
        "dev_10d_pct": dev_10d,
        "dev_30d_pct": dev_30d,
    }

logger = logging.getLogger("pgc_ai.sync_meoz")


def _normalize_symbol(raw_symbol: str) -> str:
    s = str(raw_symbol or "").strip().upper()
    if "." in s:
        return s
    for prefix in ("SH", "SZ", "BJ"):
        if s.startswith(prefix) and len(s) == 8 and s[2:].isdigit():
            return f"{s[2:]}.{prefix}"
    if s.startswith(("92", "8", "43")):
        return f"{s}.BJ"
    if s.startswith(("6", "90")):
        return f"{s}.SH"
    if s.startswith(("0", "3", "20")):
        return f"{s}.SZ"
    return s


def _fmt_iso_date(yyyymmdd: str) -> str:
    clean = str(yyyymmdd).replace("-", "").strip()[:8]
    if len(clean) == 8 and clean.isdigit():
        return f"{clean[:4]}-{clean[4:6]}-{clean[6:8]}"
    return clean


def _safe_num_series(
    df: pd.DataFrame,
    column: str,
    default: float | pd.Series,
) -> pd.Series:
    """Safely coerce a DataFrame column to numeric Series even when the column is absent."""
    if column not in df.columns:
        if isinstance(default, pd.Series):
            return pd.to_numeric(default, errors="coerce").fillna(0.0)
        return pd.Series(float(default), index=df.index, dtype=float)
    return pd.to_numeric(df[column], errors="coerce").fillna(default)


def _compute_regime_label(temp: int, zt_cnt: int, dt_cnt: int) -> str:
    if temp >= 88:
        return "全市场主线高潮·次日强分歧只低吸前排真核，严禁追午后补涨"
    if temp >= 72:
        return "主线主升加速·去弱留强紧抱核心龙一，回踩 MA5 低吸"
    if temp >= 55:
        return "良性分歧修复·关注 1.5~3.0x 温和放量与缩量击球带标的"
    if temp >= 40:
        return "分化退潮警示·严守止损剔除后排，仅观察高辨识度抗跌活口"
    return f"情绪冰点防守（涨停{zt_cnt}/跌停{dt_cnt}）·控仓等待新周期破局标"


def sync_rolling_20d_from_meoz(
    db: DuckDBClient,
    adapter: MeoZAdapter | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute a full rolling 20-trading-day sync from MeoZ into DuckDB."""
    cfg = settings or get_settings()
    client = adapter or get_meoz_adapter(cfg)
    job_id = str(uuid.uuid4())
    task_id = f"sync20d-{job_id[:8]}"
    started = datetime.now(UTC)

    if not cfg.has_meoz_api_key():
        seed_res = seed_database_if_empty(db, force=False)
        summary = {
            "mode": "seed_fallback",
            "reason": "MEOZ_API_KEY 未配置，已自动保持本地 20 日实证数据集",
            "seed_result": seed_res,
        }
        _record_sync_run(db, job_id, "seed_fallback", None, None, "partial", summary, started)
        return {"job_id": job_id, "status": "partial", **summary}

    manifest_info = client.sync_manifest()
    manifest_rev = manifest_info.get("revision")
    warnings: list[str] = []

    try:
        # Step 1: Resolve rolling 20 trading days via tradecal
        cal_rows = client.query(
            "tradecal",
            params={"recentdays": 20},
            task_id=task_id,
        )
        trade_dates = sorted(
            {_fmt_iso_date(r.get("tradedate") or r.get("cal_date") or "") for r in cal_rows if r}
        )[-20:]
        if not trade_dates:
            raise MeoZError("tradecal 返回空交易日列表", apiname="tradecal")

        latest_td = trade_dates[-1]
        synced_pulse = 0
        synced_quotes = 0

        # Step 2: Sync market pulse (indexdaily + emoindic_daily) for 20 days
        for td in trade_dates:
            td_compact = td.replace("-", "")
            sh_close, sh_pct, cy_pct, kc_pct = 3300.0, 0.0, 0.0, 0.0
            amt_yi, zt_cnt, dt_cnt, seal_rate, max_board, cb_total, prom_rate = 15000.0, 80, 10, 72.0, 4, 15, 35.0

            try:
                idx_rows = client.query(
                    "indexdaily",
                    params={"tradedate": td_compact, "symbols": "000001.SH,399006.SZ,000688.SH"},
                    fields="tradedate,symbol,close,pct_chg,amount",
                    task_id=task_id,
                )
                for ir in idx_rows:
                    sym = str(ir.get("symbol", ""))
                    if "000001" in sym:
                        sh_close = safe_float(ir.get("close"), sh_close)
                        sh_pct = safe_float(ir.get("pct_chg"), 0.0)
                    elif "399006" in sym:
                        cy_pct = safe_float(ir.get("pct_chg"), 0.0)
                    elif "000688" in sym:
                        kc_pct = safe_float(ir.get("pct_chg"), 0.0)
            except MeoZForbiddenError as e:
                warnings.append(str(e))
            except MeoZError as e:
                warnings.append(f"indexdaily({td}): {e}")

            try:
                emo_rows = client.query(
                    "emoindic_daily",
                    params={"tradedate": td_compact},
                    task_id=task_id,
                )
                if emo_rows:
                    er = emo_rows[0]
                    zt_cnt = int(safe_float(er.get("u5") or er.get("limit_up_cnt") or er.get("zt_count"), zt_cnt))
                    dt_cnt = int(safe_float(er.get("d3") or er.get("limit_down_cnt") or er.get("dt_count"), dt_cnt))
                    brk_rate = safe_float(er.get("fp108"), 100.0 - seal_rate)
                    seal_rate = round(max(0.0, min(100.0, safe_float(er.get("seal_rate"), 100.0 - brk_rate))), 1)
                    max_board = int(safe_float(er.get("l17") or er.get("max_board") or er.get("highest_board"), max_board))
                    raw_am = safe_float(er.get("am"), 0.0)
                    amt_yi = round(raw_am / 1e8, 1) if raw_am > 1e6 else safe_float(er.get("turnover_yi") or er.get("total_amount_yi"), amt_yi)
                    prom_rate = round(safe_float(er.get("l21") or er.get("l2up_rate") or er.get("promotion_rate"), prom_rate), 1)
            except MeoZForbiddenError as e:
                warnings.append(str(e))
            except MeoZError as e:
                warnings.append(f"emoindic_daily({td}): {e}")

            temp = int(
                clamp(
                    35.0
                    + min(35.0, zt_cnt * 0.14)
                    - min(25.0, dt_cnt * 0.8)
                    + (seal_rate - 65.0) * 0.45
                    + max_board * 2.2,
                    8.0,
                    98.0,
                )
            )
            regime = _compute_regime_label(temp, zt_cnt, dt_cnt)
            db.execute(
                """
                INSERT OR REPLACE INTO market_pulse_daily
                (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
                 limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
                 promotion_rate, sentiment_temp, regime_label)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    date.fromisoformat(td),
                    td[5:],
                    sh_close,
                    sh_pct,
                    cy_pct,
                    kc_pct,
                    amt_yi,
                    zt_cnt,
                    dt_cnt,
                    seal_rate,
                    max_board,
                    cb_total,
                    prom_rate,
                    temp,
                    regime,
                ],
            )
            synced_pulse += 1

        # Step 3: Fetch latest trading day daily quotes + limit_pool + longhubang (history isolated)
        latest_compact = latest_td.replace("-", "")
        daily_rows = client.query(
            "daily",
            fields="tradedate,symbol,name,open,high,low,close,pre_close,pct_chg,amount,vol",
            params={"tradedate": latest_compact},
            task_id=task_id,
        )
        limit_rows: list[dict[str, Any]] = []
        try:
            raw_limit_rows = client.query(
                "limit_pool",
                params={"tradedate": latest_compact, "type": ["u", "d", "ub"]},
                task_id=task_id,
            )
            limit_rows = normalize_limit_pool_rows(raw_limit_rows)
        except MeoZError as e:
            warnings.append(f"limit_pool: {e}")

        lhb_net_map: dict[str, float] = {}
        try:
            # Physically isolated history endpoint
            lhb_rows = client.query(
                "longhubang_stock",
                params={"tradedate": latest_compact},
                task_id=task_id,
                force_history=True,
            )
            for lr in lhb_rows:
                s = _normalize_symbol(lr.get("symbol", ""))
                lhb_net_map[s] = safe_float(lr.get("net_buy_amount") or lr.get("net_amount"), 0.0) / 1e8
        except MeoZError as e:
            warnings.append(f"longhubang_stock(history): {e}")

        limit_board_map: dict[str, int] = {}
        for lr in limit_rows:
            if lr.get("limit_type") == "u" and not lr.get("is_break"):
                s = _normalize_symbol(lr.get("symbol", ""))
                limit_board_map[s] = int(safe_float(lr.get("consec_boards") or lr.get("limit_times") or lr.get("boards"), 1))

        if daily_rows:
            df_q = pd.DataFrame(daily_rows)
            if "symbol" not in df_q.columns:
                df_q["symbol"] = ""
            df_q["symbol"] = df_q["symbol"].apply(_normalize_symbol)
            df_q = df_q[df_q["symbol"].astype(str).str.len() >= 6].copy()
            df_q["close"] = _safe_num_series(df_q, "close", 0.0)
            df_q["open"] = _safe_num_series(df_q, "open", df_q["close"])
            df_q["high"] = _safe_num_series(df_q, "high", df_q["close"])
            df_q["low"] = _safe_num_series(df_q, "low", df_q["close"])
            pre_col = "pre_close" if "pre_close" in df_q.columns else "preclose"
            df_q["prev_close"] = _safe_num_series(df_q, pre_col, df_q["close"])
            df_q["pct_chg"] = _safe_num_series(df_q, "pct_chg", 0.0)
            df_q["amount"] = _safe_num_series(df_q, "amount", 0.0)
            df_q["turnover_yi"] = (df_q["amount"] / 1e8).round(2)
            df_q["vol_mult_5d"] = _safe_num_series(df_q, "vol_mult_5d", 1.0)
            df_q["turnover_rate"] = _safe_num_series(df_q, "turnover_rate", 0.0)
            df_q["consec_boards"] = df_q["symbol"].map(limit_board_map).fillna(0).astype(int)
            df_q["theme_id"] = ""
            df_q["tier_bucket"] = df_q["consec_boards"].apply(lambda b: "LEADER" if b >= 2 else "CORE")
            df_q["net_buy_yi"] = df_q["symbol"].map(lhb_net_map).fillna(0.0)

            # Persist top active quotes into DuckDB with real trailing MA / Bollinger / Deviation metrics
            top_q = df_q.sort_values(by=["consec_boards", "turnover_yi"], ascending=[False, False]).head(200)
            top_syms = [str(r["symbol"]).upper() for r in top_q.to_dict(orient="records") if r.get("symbol")]
            hist_closes_by_sym: dict[str, list[float]] = {}
            if top_syms:
                sym_ph = ",".join(["?"] * len(top_syms))
                hist_rows = db.fetchall_dicts(
                    f"""
                    SELECT UPPER(symbol) AS sym, close
                    FROM screener_daily_snapshot
                    WHERE trade_date < ? AND UPPER(symbol) IN ({sym_ph})
                    ORDER BY trade_date ASC
                    """,
                    [latest_td, *top_syms],
                )
                for hr in hist_rows:
                    c_val = safe_float(hr.get("close"), 0.0)
                    if c_val > 0:
                        hist_closes_by_sym.setdefault(str(hr["sym"]), []).append(c_val)

            ind_by_sym: dict[str, dict[str, float]] = {}
            q_batch = []
            for row in top_q.to_dict(orient="records"):
                c = safe_float(row["close"], 1.0)
                pct_v = safe_float(row["pct_chg"], 0.0)
                sym_u = str(row["symbol"]).upper()
                ind = _compute_daily_quote_indicators(hist_closes_by_sym.get(sym_u, []), c, pct_v)
                ind_by_sym[sym_u] = ind

                raw_name = row.get("name")
                clean_name = (
                    str(raw_name).strip()
                    if raw_name is not None and not (isinstance(raw_name, float) and pd.isna(raw_name)) and str(raw_name).strip()
                    else row["symbol"]
                )
                q_batch.append((
                    date.fromisoformat(latest_td),
                    row["symbol"],
                    clean_name[:32],
                    safe_float(row["open"], c),
                    safe_float(row["high"], c),
                    safe_float(row["low"], c),
                    c,
                    safe_float(row["prev_close"], c),
                    pct_v,
                    safe_float(row["turnover_yi"], 0.0),
                    safe_float(row["turnover_rate"], 0.0),
                    safe_float(row["vol_mult_5d"], 1.0),
                    ind["ma5"],
                    ind["ma10"],
                    ind["ma20"],
                    ind["boll_up"],
                    ind["boll_low"],
                    ind["dev_10d_pct"],
                    ind["dev_30d_pct"],
                    int(row["consec_boards"]),
                ))
            db.executemany(
                """
                INSERT OR REPLACE INTO daily_quotes
                (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg,
                 turnover_yi, turnover_rate, vol_mult_5d, ma5, ma10, ma20, boll_up, boll_low,
                 dev_10d_pct, dev_30d_pct, consec_boards)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                q_batch,
            )
            synced_quotes = len(q_batch)

            # Run Funnel + Pullback + Driver Attribution on synced universe
            sec_df = pd.DataFrame([{"theme_id": "CHIP", "sector_zt_count": max(3, len(limit_rows)), "sector_net_inflow_yi": 50.0}])
            funnel = run_daily_selection_funnel(top_q, sec_df)
            for pick in funnel.picks[:10]:
                c = safe_float(pick.get("close"), 1.0)
                sym_ind = ind_by_sym.get(str(pick.get("symbol") or "").upper(), {})
                pb = evaluate_pullback_4d(
                    close=c,
                    ma5=safe_float(sym_ind.get("ma5"), round(c * 0.985, 2)),
                    ma10=safe_float(sym_ind.get("ma10"), round(c * 0.96, 2)),
                    vol_mult_5d=safe_float(pick.get("vol_mult_5d"), 1.8),
                    turnover_rate=safe_float(pick.get("turnover_rate"), 6.0),
                    pct_chg=safe_float(pick.get("pct_chg"), 0.0),
                    sector_zt_count=max(3, len(limit_rows)),
                    dev_10d_pct=safe_float(sym_ind.get("dev_10d_pct"), 0.0),
                    dev_30d_pct=safe_float(sym_ind.get("dev_30d_pct"), 0.0),
                )
                attr = attribute_stock_drivers(
                    symbol=pick["symbol"],
                    name=str(pick.get("name", "")),
                    inst_net_buy_yi=safe_float(pick.get("net_buy_yi"), 0.0),
                    has_hard_tech_orders=True,
                    consec_boards=int(pick.get("consec_boards", 0)),
                )
                trig = round((pb.strike_low + pb.strike_high) / 2.0, 2)
                db.execute(
                    """
                    INSERT OR REPLACE INTO stock_selection_pool
                    (trade_date, symbol, name, pool_role, lenses_json, niche_desc, drv_tag, short_tag,
                     drv_class, strike_low, strike_high, trig_price, stop_price, target_price, ref_cost_price,
                     pb_checks_json, fund_pct, pos_pct, meta_pct, meta_note, why_pick, play_note,
                     intraday_note, source_url)
                    VALUES (?, ?, ?, 'PICK', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        date.fromisoformat(latest_td),
                        pick["symbol"],
                        str(pick.get("name", pick["symbol"]))[:32],
                        json.dumps(["LEADER", "PULLBACK"] if pb.is_actionable_pullback else ["LEADER"]),
                        "MeoZ 实盘漏斗严选前排核心",
                        attr.drv_tag,
                        "实盘主线",
                        attr.drv_class,
                        pb.strike_low,
                        pb.strike_high,
                        trig,
                        round(pb.strike_low * 0.945, 2),
                        round(c * 1.18, 2),
                        round(c * 0.94, 2),
                        json.dumps([{"ok": ch.ok, "txt": ch.txt} for ch in pb.checks], ensure_ascii=False),
                        attr.fund_pct,
                        attr.pos_pct,
                        attr.meta_pct,
                        attr.meta_note,
                        f"MeoZ 实时同步四级漏斗甄选（量比 {safe_float(pick.get('vol_mult_5d')):.2f}x）",
                        "严守 MA5 黄金击球带低吸，禁止次日高开追涨。",
                        "已接入 MeoZ 日内/盘后行情截面。",
                        f"https://meoz.cn/docs/stock/{pick['symbol'].split('.')[0]}",
                    ],
                )

        summary = {
            "mode": "meoz_live",
            "synced_pulse_days": synced_pulse,
            "synced_quotes": synced_quotes,
            "latest_trade_date": latest_td,
            "warnings": warnings[:10],
        }
        status = "success" if not warnings else "partial"
        _record_sync_run(db, job_id, "meoz_live", latest_td, manifest_rev, status, summary, started)
        return {"job_id": job_id, "status": status, **summary}

    except MeoZUnauthorizedError as exc:
        summary = {"mode": "meoz_live", "error": str(exc)}
        _record_sync_run(db, job_id, "meoz_live", None, manifest_rev, "failed", summary, started)
        return {"job_id": job_id, "status": "failed", **summary}
    except Exception as exc:
        seed_database_if_empty(db, force=False)
        summary = {"mode": "meoz_live", "error": f"{type(exc).__name__}: {exc}", "fallback": "保留本地 DuckDB 快照"}
        _record_sync_run(db, job_id, "meoz_live", None, manifest_rev, "failed", summary, started)
        return {"job_id": job_id, "status": "failed", **summary}


def import_local_snapshot(db: DuckDBClient, payload: dict[str, Any]) -> dict[str, Any]:
    """Import offline/post-market JSON snapshot safely into DuckDB."""
    job_id = str(uuid.uuid4())
    started = datetime.now(UTC)
    inserted = {"market_pulse_daily": 0, "sector_anomalies": 0, "intraday_vwap_bars": 0}

    for row in payload.get("market_pulse_daily", []):
        td = _fmt_iso_date(str(row.get("trade_date", "")))
        if not td:
            continue
        db.execute(
            """
            INSERT OR REPLACE INTO market_pulse_daily
            (trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
             limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
             promotion_rate, sentiment_temp, regime_label)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                date.fromisoformat(td),
                row.get("mmdd_label") or td[5:],
                safe_float(row.get("sh_close"), 3300.0),
                safe_float(row.get("sh_pct"), 0.0),
                safe_float(row.get("cy_pct"), 0.0),
                safe_float(row.get("kc50_pct"), 0.0),
                safe_float(row.get("turnover_yi"), 15000.0),
                int(safe_float(row.get("limit_up_cnt"), 0)),
                int(safe_float(row.get("limit_down_cnt"), 0)),
                safe_float(row.get("seal_rate"), 0.0),
                int(safe_float(row.get("max_board"), 1)),
                int(safe_float(row.get("consec_board_total"), 0)),
                safe_float(row.get("promotion_rate"), 0.0),
                int(safe_float(row.get("sentiment_temp"), 50)),
                str(row.get("regime_label") or "盘后快照导入")[:128],
            ],
        )
        inserted["market_pulse_daily"] += 1

    for row in payload.get("sector_anomalies", []):
        td = _fmt_iso_date(str(row.get("trade_date", "")))
        if not td or not row.get("event_id"):
            continue
        db.execute(
            """
            INSERT OR REPLACE INTO sector_anomalies
            (trade_date, event_id, event_time, theme_id, sector_name, anomaly_kind,
             sector_gain_pct, zt_count, igniter_symbol, headline, detail_note, source_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                date.fromisoformat(td),
                str(row["event_id"])[:32],
                str(row.get("event_time", "09:30"))[:8],
                str(row.get("theme_id", "CHIP"))[:24],
                str(row.get("sector_name", "主线板块"))[:64],
                str(row.get("anomaly_kind", "IGNITE"))[:16],
                safe_float(row.get("sector_gain_pct"), 0.0),
                int(safe_float(row.get("zt_count"), 0)),
                str(row.get("igniter_symbol") or "")[:12] or None,
                str(row.get("headline", "快照异动"))[:256],
                str(row.get("detail_note", ""))[:512],
                str(row.get("source_url", ""))[:512],
            ],
        )
        inserted["sector_anomalies"] += 1

    for row in payload.get("intraday_vwap_bars", []):
        td = _fmt_iso_date(str(row.get("trade_date", "")))
        if not td or not row.get("symbol") or not row.get("minute_label"):
            continue
        db.execute(
            """
            INSERT OR REPLACE INTO intraday_vwap_bars
            (trade_date, symbol, minute_label, price, vwap_price, vol_ratio)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                date.fromisoformat(td),
                _normalize_symbol(row["symbol"]),
                str(row["minute_label"])[:8],
                safe_float(row.get("price"), 0.0),
                safe_float(row.get("vwap_price"), 0.0),
                safe_float(row.get("vol_ratio"), 1.0),
            ],
        )
        inserted["intraday_vwap_bars"] += 1

    _record_sync_run(db, job_id, "snapshot_import", None, None, "success", inserted, started)
    return {"job_id": job_id, "status": "success", "inserted": inserted}


def _record_sync_run(
    db: DuckDBClient,
    job_id: str,
    source_mode: str,
    target_td: str | None,
    manifest_rev: str | None,
    status: str,
    summary: dict[str, Any],
    started: datetime,
) -> None:
    db.execute(
        """
        INSERT OR REPLACE INTO sync_job_runs
        (job_id, source_mode, target_trade_date, manifest_revision, status, summary_json, started_at, finished_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            job_id,
            source_mode,
            date.fromisoformat(target_td) if target_td else None,
            manifest_rev,
            status,
            json.dumps(summary, ensure_ascii=False),
            started.replace(tzinfo=None),
            datetime.now(UTC).replace(tzinfo=None),
        ],
    )


if __name__ == "__main__":
    database = get_db()
    result = sync_rolling_20d_from_meoz(database)
    print(json.dumps(result, ensure_ascii=False, indent=2))
