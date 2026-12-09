"""Overview domain service: health checks and rolling 20~120 trading-day market pulse."""

from __future__ import annotations

from app.config import Settings
from app.domains.market.emotion_service import get_rolling_market_emotion
from app.infra.redis_client import get_redis_runtime
from app.schemas import HealthResponse, RollingDayPulse
from app.services.market_data_service import get_real_index_history
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


def _fmt_pct(val: float) -> str:
    v = safe_float(val, 0.0)
    return f"{v:+.2f}%"


def _fmt_amt_yi(yi: float) -> str:
    v = safe_float(yi, 0.0)
    if v >= 10000:
        return f"{v / 10000.0:.2f}万亿"
    return f"{v:.0f}亿"


def _latest_trade_date(db: DuckDBClient) -> str:
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td:
        return str(snap_td)
    val = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    return str(val) if val else "2026-11-27"


def get_health_status(db: DuckDBClient, settings: Settings) -> HealthResponse:
    latest = _latest_trade_date(db)
    snap_days = int(db.fetch_scalar("SELECT COUNT(DISTINCT trade_date) FROM screener_daily_snapshot") or 0)
    pulse_days = int(db.fetch_scalar("SELECT COUNT(*) FROM market_pulse_daily") or 0)
    cnt = pulse_days if pulse_days > 0 else snap_days
    last_job = db.fetchone_dict(
        "SELECT source_mode FROM sync_job_runs ORDER BY started_at DESC LIMIT 1"
    )
    if snap_days > 0 and settings.has_meoz_api_key():
        src = "meoz_live"
    elif last_job:
        src = str(last_job["source_mode"])
    else:
        src = "meoz_ready" if settings.has_meoz_api_key() else "seed_fallback"
    return HealthResponse(
        status="ok",
        window_mode="rolling_20_trading_days",
        latest_trade_date=latest,
        trading_days_count=cnt,
        meoz_configured=settings.has_meoz_api_key(),
        data_source=src,
    )


def get_rolling_market_pulse(
    db: DuckDBClient,
    settings: Settings,
    *,
    days: int = 20,
) -> list[RollingDayPulse]:
    if settings.has_meoz_api_key():
        snap_tag = str(db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot") or "none")
        emo_tag = str(db.fetch_scalar("SELECT MAX(trade_date) FROM market_emotion_daily") or "none")
        cache_key = f"pgc:overview:rolling_pulse:{days}:{snap_tag}:{emo_tag}"

        def _load_live() -> list[dict[str, object]]:
            idx_hist = get_real_index_history(db, days=days, settings=settings)
            if not idx_hist:
                return []
            emo_map = get_rolling_market_emotion(db, days=max(days, 30))
            lp_rows = db.fetchall_dicts(
                """
                SELECT trade_date,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN 1 ELSE 0 END) AS zt,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = TRUE THEN 1 ELSE 0 END) AS brk,
                       SUM(CASE WHEN limit_type = 'd' THEN 1 ELSE 0 END) AS dt,
                       MAX(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN limit_times ELSE 0 END) AS max_b,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE AND limit_times >= 2 THEN 1 ELSE 0 END) AS consec_cnt
                FROM limit_pool_history
                WHERE UPPER(name) NOT LIKE '%ST%'
                GROUP BY trade_date
                """
            )
            lp_map = {str(r["trade_date"]): r for r in lp_rows}
            amt_rows = db.fetchall_dicts(
                "SELECT trade_date, SUM(amount_yi) AS mkt_amt FROM screener_daily_snapshot WHERE UPPER(name) NOT LIKE '%ST%' GROUP BY trade_date"
            )
            amt_map = {str(r["trade_date"]): safe_float(r["mkt_amt"], 0.0) for r in amt_rows}

            out_live: list[dict[str, object]] = []
            prev_zt = 0
            for item in idx_hist:
                iso = str(item["iso"])
                emo = emo_map.get(iso)
                lp = lp_map.get(iso)
                sh_p = safe_float(item.get("shPct"), 0.0)
                cy_p = safe_float(item.get("cyPct"), 0.0)
                kc_p = safe_float(item.get("kcPct"), 0.0)
                if emo:
                    zt = int(emo.get("zt_cnt") or 0)
                    dt = int(emo.get("dt_cnt") or 0)
                    ceil_b = int(emo.get("max_board") or 0)
                    seal = round(safe_float(emo.get("seal_rate"), 72.0), 1)
                    prom = round(safe_float(emo.get("promotion_rate"), 25.0), 1)
                    consec = int(lp["consec_cnt"] or 0) if lp else max(0, int(zt * prom / 100.0))
                    temp = int(emo.get("emotion_score") or 50)
                    mkt_amt = safe_float(emo.get("market_amount_yi"), 0.0) or amt_map.get(iso) or (safe_float(item.get("amtYi"), 0.0) * 2.2)
                    stage_label = str(emo.get("stage_label") or "")
                    regime = (
                        "强势主升"
                        if str(emo.get("emotion_stage")) in ("ferment", "climax")
                        else (
                            "分歧轮动"
                            if str(emo.get("emotion_stage")) == "diverge"
                            else ("震荡整理" if str(emo.get("emotion_stage")) == "start" else ("冰点防守" if stage_label else "分歧轮动"))
                        )
                    )
                else:
                    zt = int(lp["zt"] or 0) if lp else 0
                    brk = int(lp["brk"] or 0) if lp else 0
                    dt = int(lp["dt"] or 0) if lp else 0
                    ceil_b = int(lp["max_b"] or 0) if lp else 0
                    consec = int(lp["consec_cnt"] or 0) if lp else 0
                    seal = round(safe_div(zt, zt + brk, 0.72) * 100.0, 1) if (zt + brk) > 0 else 72.0
                    prom = round(safe_div(consec, max(prev_zt, 1), 0.25) * 100.0, 1) if prev_zt > 0 and consec > 0 else 28.0
                    mkt_amt = amt_map.get(iso) or (safe_float(item.get("amtYi"), 0.0) * 2.2)
                    temp = int(min(98, max(12, 48 + sh_p * 12 + (zt - 60) * 0.18 - dt * 1.2))) if zt > 0 else int(min(90, max(20, 52 + sh_p * 15 + cy_p * 5)))
                    regime = "强势主升" if temp >= 72 else ("分歧轮动" if temp >= 52 else ("震荡整理" if temp >= 36 else "冰点防守"))
                if zt > 0:
                    prev_zt = zt

                out_live.append(
                    RollingDayPulse(
                        d=str(item.get("d") or iso[5:]),
                        iso=iso,
                        shClose=round(safe_float(item.get("shClose"), 3300.0), 2),
                        zt=zt,
                        dt=dt,
                        ceil=ceil_b,
                        seal=seal,
                        consecTotal=consec,
                        promRate=min(100.0, prom),
                        temp=temp,
                        amt=_fmt_amt_yi(mkt_amt),
                        amtYi=round(mkt_amt, 1),
                        shChg=_fmt_pct(sh_p),
                        cyChg=_fmt_pct(cy_p),
                        kcChg=_fmt_pct(kc_p),
                        shPct=round(sh_p, 2),
                        cyPct=round(cy_p, 2),
                        kcPct=round(kc_p, 2),
                        regime=regime,
                    ).model_dump()
                )
            return out_live

        cached_live = get_redis_runtime(settings).single_flight(
            cache_key,
            _load_live,
            ttl_seconds=180.0,
            cache_predicate=bool,
        )
        if isinstance(cached_live, list) and cached_live:
            return [RollingDayPulse(**row) if isinstance(row, dict) else row for row in cached_live]

    rows = db.fetchall_dicts(
        """
        SELECT * FROM (
            SELECT trade_date, mmdd_label, sh_close, sh_pct, cy_pct, kc50_pct, turnover_yi,
                   limit_up_cnt, limit_down_cnt, seal_rate, max_board, consec_board_total,
                   promotion_rate, sentiment_temp, regime_label
            FROM market_pulse_daily
            ORDER BY trade_date DESC
            LIMIT ?
        ) sub
        ORDER BY trade_date ASC
        """,
        [days],
    )
    out: list[RollingDayPulse] = []
    for r in rows:
        iso = str(r["trade_date"])
        amt_yi = safe_float(r["turnover_yi"], 0.0)
        sh_p = safe_float(r["sh_pct"], 0.0)
        cy_p = safe_float(r["cy_pct"], 0.0)
        kc_p = safe_float(r["kc50_pct"], 0.0)
        out.append(
            RollingDayPulse(
                d=str(r["mmdd_label"] or iso[5:]),
                iso=iso,
                shClose=round(safe_float(r["sh_close"], 3300.0), 2),
                zt=int(r["limit_up_cnt"]),
                dt=int(r["limit_down_cnt"]),
                ceil=int(r["max_board"]),
                seal=round(safe_float(r["seal_rate"], 0.0), 1),
                consecTotal=int(r.get("consec_board_total") or 0),
                promRate=round(safe_float(r.get("promotion_rate"), 0.0), 1),
                temp=int(r["sentiment_temp"]),
                amt=_fmt_amt_yi(amt_yi),
                amtYi=round(amt_yi, 1),
                shChg=_fmt_pct(sh_p),
                cyChg=_fmt_pct(cy_p),
                kcChg=_fmt_pct(kc_p),
                shPct=round(sh_p, 2),
                cyPct=round(cy_p, 2),
                kcPct=round(kc_p, 2),
                regime=str(r["regime_label"]),
            )
        )
    return out
