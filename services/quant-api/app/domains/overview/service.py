"""Overview domain service: health checks and rolling 20~120 trading-day market pulse."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.domains.market import sessions
from app.domains.market.emotion_service import attach_cycle, get_rolling_market_emotion
from app.domains.market.pulse_fields import INDEX_KEYS, PULSE_KEYS, local_pulses, observed
from app.domains.overview.freshness import intraday_freshness
from app.domains.review.panoramic.service import intraday_emotion
from app.infra.redis_client import get_redis_runtime
from app.infra.snapshot_cache import is_ashare_intraday_session, snapshot_cache
from app.schemas import HealthResponse, RollingDayPulse
from app.services.market_data_service import get_real_index_history
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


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
    return str(val) if val else ""


def _health_market_summary(db: DuckDBClient, settings: Settings, configured: bool) -> tuple[str, int, str]:
    latest = _latest_trade_date(db)
    snap_days = int(db.fetch_scalar("SELECT COUNT(DISTINCT trade_date) FROM screener_daily_snapshot") or 0)
    pulse_days = int(db.fetch_scalar("SELECT COUNT(*) FROM market_pulse_daily") or 0)
    cnt = pulse_days if pulse_days > 0 else snap_days
    last_job = db.fetchone_dict(
        "SELECT source_mode FROM sync_job_runs ORDER BY started_at DESC LIMIT 1"
    )
    if not cnt:
        # Keep the string contract and distinguish a connected but empty store
        # from a previously recorded job whose snapshot has since been removed.
        src = "meoz_ready" if configured else "unavailable"
    elif snap_days > 0 and configured:
        src = "meoz_live"
    elif last_job and last_job.get("source_mode") in {"meoz_live", "seed_fallback", "local_snapshot"}:
        src = str(last_job["source_mode"])
    elif settings.allow_market_demo_seed():
        src = "seed_fallback"
    else:
        src = "local_snapshot"
    return latest, cnt, src


def get_health_status(db: DuckDBClient, settings: Settings) -> HealthResponse:
    configured = settings.has_meoz_api_key()
    try:
        latest, cnt, src = _health_market_summary(db, settings, configured)
    except Exception:
        # Keep liveness and the independent feed observation available during a store outage.
        latest, cnt, src = "", 0, "unavailable"
    return HealthResponse(
        status="ok",
        window_mode="rolling_20_trading_days",
        latest_trade_date=latest,
        trading_days_count=cnt,
        meoz_configured=configured,
        data_source=src,
        intraday_freshness=intraday_freshness(db, settings),
    )


def _as_pulse(row: dict[str, Any]) -> RollingDayPulse:
    missing = [key for key in PULSE_KEYS if row.get(key) is None]
    values = {key: row.get(key) or 0 for key in PULSE_KEYS}

    def change(key: str) -> str:
        return "—" if key in missing else _fmt_pct(values[key])

    return RollingDayPulse(
        d=row["d"], iso=row["iso"], missingFields=missing,
        shClose=round(values["shClose"], 2), zt=int(values["zt"]), dt=int(values["dt"]),
        ceil=int(values["ceil"]), seal=round(values["seal"], 1), consecTotal=int(values["consecTotal"]),
        promRate=round(min(100.0, values["promRate"]), 1), temp=int(values["temp"]),
        amt="—" if "amtYi" in missing else _fmt_amt_yi(values["amtYi"]), amtYi=round(values["amtYi"], 1),
        shChg=change("shPct"), cyChg=change("cyPct"), kcChg=change("kcPct"),
        shPct=round(values["shPct"], 2), cyPct=round(values["cyPct"], 2), kcPct=round(values["kcPct"], 2),
        regime=str(row.get("regime") or "待补齐") if "temp" not in missing else "待补齐",
    )


def get_rolling_market_pulse(
    db: DuckDBClient,
    settings: Settings,
    *,
    days: int = 20,
) -> list[RollingDayPulse]:
    connected = settings.has_meoz_api_key()
    live = is_ashare_intraday_session()
    version = getattr(getattr(db, "olap", db), "snapshot_version", "uncached")
    snap_tag = str(db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot") or "none")
    emo_tag = str(db.fetch_scalar("SELECT MAX(trade_date) FROM market_emotion_daily") or "none")
    # Include the publication even on same-day corrections and isolate live Redis entries from closes.
    cache_key = f"pgc:overview:rolling_pulse:v4:{days}:{snap_tag}:{emo_tag}:{version}:{live}"
    return snapshot_cache(
        db, "rolling_pulse", (cache_key, connected),
        lambda: _load_pulse(db, settings, days, cache_key if connected else None, live),
        intraday_ttl_s=60.0, postmarket_ttl_s=3600.0, swr=True, max_entries=8,
    )


def _load_pulse(
    db: DuckDBClient, settings: Settings, days: int, cache_key: str | None, live: bool,
) -> list[RollingDayPulse]:
    if cache_key:
        def _load_live() -> list[dict[str, Any]]:
            idx_hist = get_real_index_history(db, days=days, settings=settings)
            if not idx_hist:
                return []
            stored = {row["iso"]: row for row in local_pulses(db, days)}
            emo_map = get_rolling_market_emotion(db, days=max(days, 30))
            # The closed-session reader deliberately stops at yesterday during trading.
            # Share today's dated evidence with review only if today's index is actually present.
            today = sessions.now_cn().date().isoformat()
            if live and idx_hist[-1]["iso"] == today and not emo_map.get(today, {}).get("published"):
                current = intraday_emotion(db, settings, today)
                if current:
                    emo_map[today] = current
            lp_rows = db.fetchall_dicts(
                """
                SELECT trade_date,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN 1 ELSE 0 END) AS zt,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = TRUE THEN 1 ELSE 0 END) AS brk,
                       SUM(CASE WHEN limit_type = 'd' THEN 1 ELSE 0 END) AS dt,
                       MAX(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN limit_times ELSE 0 END) AS max_b,
                       SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE AND limit_times >= 2 THEN 1 ELSE 0 END) AS consec_cnt
                FROM limit_pool_history
                WHERE UPPER(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                GROUP BY trade_date
                """
            )
            lp_map = {str(r["trade_date"]): r for r in lp_rows}
            out_live = []
            prev_zt = None
            for item in idx_hist:
                iso = str(item["iso"])
                local = stored.get(iso, {})
                emo = emo_map.get(iso) or {}
                lp = lp_map.get(iso, {})
                masks = item.get("missingFields") or []
                indices = {
                    key: observed(None if key in masks else item.get(key), local.get(key), positive=key == "shClose")
                    for key in INDEX_KEYS
                }
                zt = observed(emo.get("zt_cnt"), lp.get("zt"), local.get("zt"))
                brk = observed(emo.get("broken_cnt"), lp.get("brk") or None)
                consec = observed(lp.get("consec_cnt"), local.get("consecTotal"))
                seal = observed(emo.get("seal_rate"), local.get("seal") if local.get("checked") else None)
                if seal is None and zt is not None and brk is not None and zt + brk > 0:
                    seal = 100 * zt / (zt + brk)
                prom = observed(emo.get("promotion_rate"), local.get("promRate") if local.get("checked") else None)
                if prom is None and prev_zt and prev_zt > 0 and consec is not None:
                    prom = 100 * consec / prev_zt
                prev_zt = zt
                # The upstream index amount covers Shanghai only. Neither that amount
                # nor turnover of an arbitrary sample is a market-wide observation.
                amount = observed(emo.get("market_amount_yi"), local.get("amtYi"), positive=True)
                row = {
                    **indices, "d": item.get("d") or iso[5:], "iso": iso, "zt": zt,
                    "dt": observed(emo.get("dt_cnt"), lp.get("dt"), local.get("dt")),
                    "ceil": observed(emo.get("max_board"), lp.get("max_b"), local.get("ceil")),
                    "seal": seal, "promRate": prom, "consecTotal": consec, "amtYi": amount,
                    "temp": observed(emo.get("emotion_score"), local.get("temp")),
                    "regime": emo.get("stage_label") or local.get("regime"),
                }
                out_live.append(_as_pulse(row).model_dump())
            return out_live

        cached_live = get_redis_runtime(settings).single_flight(
            cache_key, _load_live, ttl_seconds=60.0 if live else 3600.0, cache_predicate=bool,
        )
        if isinstance(cached_live, list) and cached_live:
            return [RollingDayPulse.model_validate(row) for row in cached_live]

    pulses = local_pulses(db, days)
    cycles = get_rolling_market_emotion(db, days=days)
    return [_as_pulse(attach_cycle(row, cycles.get(row["iso"]))) for row in pulses]
