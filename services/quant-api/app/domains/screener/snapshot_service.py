"""100% Real Full-Market Stock Screener Engine (5,576+ A-shares):
  1. 温和放量启动选股器 (scan_volume_breakout)
  2. 今日首板精选选股器 (scan_first_boards)
  3. 近期首板后调整低吸选股器 (scan_first_board_pullback)
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter, normalize_limit_pool_rows
from app.domains.market.marks import receipt_binding
from app.domains.market.theme_observations import symbols as theme_symbols
from app.domains.screener.daily_batch import daily_batch, matching_day, save_batch
from app.domains.screener.day_batches import fetch_days
from app.domains.screener.dual_engine_hydrator import hydrate_dual_engine_wide_tables
from app.domains.screener.wide_table_hydrator import (
    hydrate_daily_auction,
    hydrate_daily_valuation,
    hydrate_theme_daily_flow,
    hydrate_theme_kpl_members,
    hydrate_unified_emotion_daily,
)
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import (
    fmt_hhmm,
    get_recent_real_trade_dates,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_matches_or_unlabelled
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.snapshot_service")
MIN_VALID_THEME_ROWS = 50
SETTLE_LIMIT_POOL_MINUTE = 17 * 60 + 20

# Worker entry points hold this across both metadata writes. Never a database writer lock.
sync_lock = threading.RLock()
_last_today_sync_meta: dict[str, Any] = {
    "trade_date": "",
    "ts": 0.0,
    "is_closed_final": False,
    "is_settled_final": False,
}


def _cst_now() -> datetime:
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + 8 * 3600, tz=UTC)


def _should_refresh_latest_td(latest_td: str, existing_daily_dates: set[str], settings: Settings) -> tuple[bool, bool]:
    """Determine if `latest_td` needs intraday/post-market refresh and whether post-market close is final."""
    if latest_td not in existing_daily_dates:
        cn_now = _cst_now()
        today_cn = cn_now.date().isoformat()
        hhmm = cn_now.hour * 60 + cn_now.minute
        is_closed_final = (latest_td < today_cn) or (latest_td == today_cn and (cn_now.weekday() >= 5 or hhmm >= 15 * 60 + 5))
        return True, is_closed_final

    cn_now = _cst_now()
    today_cn = cn_now.date().isoformat()
    if latest_td != today_cn or cn_now.weekday() >= 5:
        return False, True

    hhmm = cn_now.hour * 60 + cn_now.minute
    if hhmm < 9 * 60 + 15:
        return False, False

    rt = get_redis_runtime(settings)
    meta = rt.get_json(f"pgc:screener:last_sync:{latest_td}")
    if not isinstance(meta, dict):
        meta = _last_today_sync_meta if _last_today_sync_meta.get("trade_date") == latest_td else {}

    last_ts = safe_float(meta.get("ts"), 0.0)
    was_closed_final = bool(meta.get("is_closed_final", False))

    if hhmm >= 15 * 60 + 5:
        return (not was_closed_final), True

    # Intraday 09:15 ~ 15:05 CST: refresh every 60 seconds
    if (time.time() - last_ts) >= 60.0:
        return True, False
    return False, False


def _read_sync_meta(latest_td: str, settings: Settings) -> dict[str, Any]:
    rt = get_redis_runtime(settings)
    meta = rt.get_json(f"pgc:screener:last_sync:{latest_td}")
    if isinstance(meta, dict) and meta.get("trade_date") == latest_td:
        return dict(meta)
    if _last_today_sync_meta.get("trade_date") == latest_td:
        return dict(_last_today_sync_meta)
    return {}


def _should_settle_limit_pool(latest_td: str, existing_limit_dates: set[str], settings: Settings) -> tuple[bool, bool]:
    """Check whether official post-market `limit_pool` seal reconciliation (>= 17:20 CST) is due."""
    cn_now = _cst_now()
    today_cn = cn_now.date().isoformat()
    hhmm = cn_now.hour * 60 + cn_now.minute
    settled_window = (latest_td < today_cn) or (
        latest_td == today_cn and (cn_now.weekday() >= 5 or hhmm >= SETTLE_LIMIT_POOL_MINUTE)
    )
    if not settled_window:
        return False, False
    if latest_td not in existing_limit_dates:
        return True, True
    meta = _read_sync_meta(latest_td, settings)
    if latest_td == today_cn and cn_now.weekday() < 5:
        return (not bool(meta.get("is_settled_final", False))), True
    if meta and meta.get("is_settled_final") is False:
        return True, True
    return False, True


def refresh_limit_pool_dates(
    db: DuckDBClient,
    trade_dates: list[str],
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Safely re-fetch and atomically replace `limit_pool_history` for given trade dates.

    Preserves existing rows whenever upstream returns an error or empty response.
    """
    if getattr(db, "read_only", False) or not trade_dates:
        return {"refreshed_dates": [], "skipped_dates": list(trade_dates), "rows_written": 0}
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return {"refreshed_dates": [], "skipped_dates": list(trade_dates), "rows_written": 0}

    def _fetch_limit_day(td_iso: str) -> tuple[str, list[dict[str, Any]]]:
        ad = get_meoz_adapter(cfg)
        try:
            rows = ad.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": td_iso.replace("-", ""), "type": ["u", "d", "ub"]},
                task_id=f"scr-limit-{td_iso}",
            )
            return td_iso, normalize_limit_pool_rows([r for r in rows if matching_day(r, td_iso)])
        except MeoZError:
            return td_iso, []
        finally:
            ad.close()

    refreshed: list[str] = []
    skipped: list[str] = []
    rows_written = 0
    for td_iso, rows in fetch_days(_fetch_limit_day, list(dict.fromkeys(trade_dates))):
        if not rows:
            skipped.append(td_iso)
            continue
        d_obj = date.fromisoformat(td_iso)
        batch = []
        for r in rows:
            sym = normalize_symbol(str(r.get("symbol", "")))
            if not sym:
                continue
            raw_fd = safe_float(r.get("fd_amount"), 0.0)
            raw_amt = safe_float(r.get("amount"), 0.0)
            batch.append((
                d_obj,
                sym,
                str(r.get("name") or sym)[:32],
                str(r.get("type") or "u").lower()[:8],
                bool(r.get("is_break")),
                int(safe_float(r.get("limit_times"), 1)),
                round(raw_fd / 1e8, 2),
                fmt_hhmm(str(r.get("first_time") or "")),
                int(n) if (n := safe_float(r.get("open_times"), -1)) >= 0 else None,
                round(safe_float(r.get("close"), 0.0), 2),
                round(safe_float(r.get("pct_chg"), 0.0), 2),
                round(raw_amt / 1e8, 2),
            ))
        if not batch:
            skipped.append(td_iso)
            continue
        with getattr(db, "olap", db).oltp_transaction() as tx:
            tx.execute("DELETE FROM limit_pool_history WHERE trade_date = ?", [d_obj])
            tx.executemany(
                """
                INSERT OR REPLACE INTO limit_pool_history
                (trade_date, symbol, name, limit_type, is_break, limit_times,
                 fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
        refreshed.append(td_iso)
        rows_written += len(batch)
    return {"refreshed_dates": refreshed, "skipped_dates": skipped, "rows_written": rows_written}


def ensure_screener_window(
    db: DuckDBClient,
    days: int = 10,
    force: bool = False,
    settings: Settings | None = None,
    *,
    refresh_latest: bool = False,
) -> dict[str, Any]:
    """Hydrate up to 250 real trading days of full-market `daily` + `limit_pool` + `thememembers_jx` + `market_pulse_daily` into DuckDB."""
    if getattr(db, "read_only", False):
        return {"synced": False, "reason": "read_only_olap"}
    cfg = settings or get_settings()
    if not cfg.has_meoz_api_key():
        return {"synced": False, "reason": "offline"}

    with sync_lock:
        target_days = max(8, min(250, int(days)))
        trade_dates = get_recent_real_trade_dates(days=target_days, settings=cfg)
        if not trade_dates:
            return {"synced": False, "reason": "no_trade_dates"}

        existing_daily_dates = {
            str(r["trade_date"])
            for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM screener_daily_snapshot")
        }
        existing_limit_dates = {
            str(r["trade_date"])
            for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM limit_pool_history")
        }
        existing_pulse_dates = {
            str(r["trade_date"])
            for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM market_pulse_daily")
        }

        latest_td = trade_dates[-1]
        initial_sync_meta = _read_sync_meta(latest_td, cfg)
        was_settled_before = (not force) and bool(initial_sync_meta.get("is_settled_final", False))
        refresh_today, mark_closed_final = _should_refresh_latest_td(latest_td, existing_daily_dates, cfg)
        settle_limit_today, mark_settled_final = _should_settle_limit_pool(latest_td, existing_limit_dates, cfg)

        refresh_today = refresh_today or refresh_latest
        missing_daily = trade_dates if force else [d for d in trade_dates if d not in existing_daily_dates]
        missing_limit = trade_dates if force else [d for d in trade_dates if d not in existing_limit_dates]
        missing_pulse = trade_dates if force else [d for d in trade_dates if d not in existing_pulse_dates]
        if not force and refresh_today:
            if latest_td not in missing_daily:
                missing_daily.append(latest_td)
            if latest_td not in missing_limit:
                missing_limit.append(latest_td)
            if latest_td not in missing_pulse:
                missing_pulse.append(latest_td)
        if not force and settle_limit_today and latest_td not in missing_limit:
            missing_limit.append(latest_td)

        def _fetch_daily_day(td_iso: str) -> tuple[str, list[dict[str, Any]], float, float, bool]:
            started = time.time()
            ad = get_meoz_adapter(cfg)
            try:
                rows = ad.query(
                    "daily",
                    fields="tradedate,symbol,name,open,high,low,close,pre_close,pct_chg,vol,amount",
                    params={"tradedate": td_iso.replace("-", "")},
                    task_id=f"scr-daily-{td_iso}",
                )
                return td_iso, rows, started, time.time(), False
            except MeoZError:
                return td_iso, [], started, time.time(), True
            finally:
                ad.close()

        verified_symbols: set[str] = set()
        batch_receipt_id: str | None = None
        daily_synced = 0
        requested_at = responded_at = None
        submitted = receipt_count = 0
        shared = False
        latest_requested = latest_td in missing_daily
        reason = "history_only" if missing_daily else "not_requested"
        quotes_observed_at = None
        if missing_daily:
            # Invalidate the previous batch even if this refresh fails or returns no rows.
            if latest_td in missing_daily:
                _last_today_sync_meta.clear()
                get_redis_runtime(cfg).delete_key(f"pgc:screener:last_sync:{latest_td}")
            for td_iso, rows, started, received, failed in fetch_days(_fetch_daily_day, missing_daily):
                daily = daily_batch(td_iso, rows)
                history = getattr(db, "olap", db)
                # No other commit can intervene between save_batch and the daily receipt count.
                with history._lock if isinstance(history, DuckDBClient) else nullcontext():
                    receipt_id = save_batch(
                        db, daily, started=started, received=received,
                        is_close=mark_closed_final if td_iso == latest_td else True,
                    )
                    if td_iso == latest_td:
                        receipt_count = history.fetch_scalar(
                            "SELECT count(*) FROM market_feed_receipts WHERE trade_date=?", [latest_td]
                        )
                if td_iso == latest_td:
                    batch_receipt_id, requested_at, submitted = receipt_id, started, daily.submitted
                    responded_at = None if failed else received
                    reason = "upstream_error" if failed else "no_valid_quotes"
                    verified_symbols = daily.verified
                    if verified_symbols:
                        reason = "accepted"
                        quotes_observed_at = datetime.fromtimestamp(received, UTC).isoformat()
                if not daily.rows:
                    continue
                daily_synced += 1

        limit_summary = refresh_limit_pool_dates(db, missing_limit, settings=cfg)
        latest_limit_settled = bool(mark_settled_final and latest_td in limit_summary["refreshed_dates"])

        # Cache latest thememembers_jx (276 real themes -> symbols)
        today_cn = _cst_now().date().isoformat()
        has_members = int(
            db.fetch_scalar("SELECT COUNT(*) FROM theme_members_cache WHERE trade_date = ?", [latest_td]) or 0
        )
        if (has_members == 0 or force or refresh_latest) and latest_td <= today_cn:
            ad = get_meoz_adapter(cfg)
            try:
                m_rows = ad.query("thememembers_jx", params={"tradedate": latest_td.replace("-", "")}, task_id="tm-sync")
                if m_rows:
                    d_obj = date.fromisoformat(latest_td)
                    dedup_themes: dict[str, tuple[date, str, str]] = {}
                    for r in m_rows:
                        code = str(r.get("theme_symbol") or "").strip()
                        if code and session_matches_or_unlabelled(r, latest_td) and (members := theme_symbols(r.get("symbols"))):
                            dedup_themes[code] = (d_obj, code, json.dumps(members))
                    if len(dedup_themes) >= MIN_VALID_THEME_ROWS:
                        with getattr(db, "olap", db).oltp_transaction() as tx:
                            tx.execute("DELETE FROM theme_members_cache WHERE trade_date = ?", [d_obj])
                            tx.executemany(
                                "INSERT OR REPLACE INTO theme_members_cache (trade_date, theme_symbol, symbols_json) VALUES (?, ?, ?)",
                                list(dedup_themes.values()),
                            )
                    else:
                        logger.warning(
                            "Skipped theme_members_cache replace for %s: only %d valid themes (< %d)",
                            latest_td, len(dedup_themes), MIN_VALID_THEME_ROWS,
                        )
            except MeoZError:
                pass
            finally:
                ad.close()

        # Hydrate unified emotion & extended 250d wide tables (valuation, auction, theme flow, KPL members)
        existing_emo_dates = {
            str(r["trade_date"]) for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM market_emotion_daily")
        }
        missing_emo = sorted(set(missing_pulse) | {d for d in trade_dates if d not in existing_emo_dates})
        if refresh_today and latest_td not in missing_emo:
            missing_emo.append(latest_td)

        existing_val_dates = {
            str(r["trade_date"]) for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM daily_valuation")
        }
        missing_val = trade_dates if force else [d for d in trade_dates if d not in existing_val_dates]
        if refresh_today and latest_td not in missing_val:
            missing_val.append(latest_td)

        existing_auc_dates = {
            str(r["trade_date"]) for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM daily_auction")
        }
        missing_auc = trade_dates if force else [d for d in trade_dates if d not in existing_auc_dates]
        if refresh_latest and latest_td not in missing_auc:
            missing_auc.append(latest_td)

        existing_tflow_dates = {
            str(r["trade_date"]) for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM theme_daily_flow")
        }
        missing_tflow = trade_dates if force else [d for d in trade_dates if d not in existing_tflow_dates]
        if refresh_today and latest_td not in missing_tflow:
            missing_tflow.append(latest_td)

        ad_wide = get_meoz_adapter(cfg)
        try:
            if missing_emo:
                hydrate_unified_emotion_daily(db, ad_wide, trade_dates, missing_emo)
            if missing_val:
                hydrate_daily_valuation(db, ad_wide, missing_val)
            if missing_auc:
                hydrate_daily_auction(db, ad_wide, missing_auc, latest_td=latest_td)
            if missing_tflow:
                hydrate_theme_daily_flow(db, ad_wide, missing_tflow, trade_dates)
            hydrate_theme_kpl_members(db, ad_wide, latest_td)
            dual_summary = hydrate_dual_engine_wide_tables(
                db,
                ad_wide,
                trade_dates,
                latest_td=latest_td,
                full_history=(target_days >= 30), force=force, refresh_latest=refresh_latest,
                settings=cfg,
            )
        finally:
            ad_wide.close()

        if verified_symbols:
            sync_meta = {
                "trade_date": latest_td,
                "ts": requested_at,
                "quotes_observed_at": quotes_observed_at,
                "receipt_count": receipt_count,
                "submitted": submitted,
                "accepted": len(verified_symbols),
                "receipt_id": batch_receipt_id,
                "verified_symbols": sorted(verified_symbols),
                "is_closed_final": bool(mark_closed_final),
                "is_settled_final": latest_limit_settled or (bool(mark_settled_final) and was_settled_before),
            }
            sync_meta["receipt_binding"] = receipt_binding(sync_meta)
            _last_today_sync_meta.update(sync_meta)
            runtime = get_redis_runtime(cfg)
            stored = runtime.set_json(
                f"pgc:screener:last_sync:{latest_td}",
                sync_meta,
                ttl_seconds=86400.0,
                shared=True,
            )
            shared = stored is True and runtime.is_redis_enabled is True
        elif latest_limit_settled:
            prev_meta = {} if latest_requested else _read_sync_meta(latest_td, cfg)
            daily_closed_final = (
                False
                if latest_td in missing_daily
                else bool(prev_meta.get("is_closed_final", latest_td < today_cn))
            )
            merged_meta = {
                **prev_meta,
                "trade_date": latest_td,
                "ts": safe_float(prev_meta.get("ts"), 0.0),
                "is_closed_final": daily_closed_final,
                "is_settled_final": True,
            }
            _last_today_sync_meta.update(merged_meta)
            runtime = get_redis_runtime(cfg)
            stored = runtime.set_json(
                f"pgc:screener:last_sync:{latest_td}", merged_meta, ttl_seconds=86400.0, shared=True,
            )
            shared = stored is True and runtime.is_redis_enabled is True

        return {
            "synced": latest_td not in missing_daily or bool(verified_symbols),
            "latest_trade_date": latest_td,
            "latest_requested": latest_requested,
            "reason": reason,
            "receipt_id": batch_receipt_id,
            "receipt_count": receipt_count,
            "requested_at": requested_at,
            "responded_at": responded_at,
            "submitted": submitted,
            "accepted": len(verified_symbols),
            "is_closed_final": bool(mark_closed_final),
            "screener_shared": shared,
            "quotes_observed_at": quotes_observed_at,
            "daily_days_fetched": daily_synced,
            "limit_days_fetched": len(limit_summary["refreshed_dates"]),
            "limit_pool_settled": latest_limit_settled,
            "pulse_days_backfilled": len(missing_emo),
            "dual_engine_wide": dual_summary,
        }


def ensure_offline_screener_baseline(db: DuckDBClient) -> int:
    """Backfill observed prices only. A ratio cannot reconstruct volume or limit-pool facts."""
    existing = int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot") or 0)
    if existing or getattr(db, "read_only", False):
        return existing
    db.execute(
        """
        INSERT OR IGNORE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        SELECT trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, NULL, turnover_yi
        FROM daily_quotes
        WHERE isfinite(close) AND close > 0
        """
    )
    return int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot") or 0)
