"""Dual-track intraday/post-market intelligence sync & background scheduler."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings, get_settings
from app.connectors.intel_sources import MeoZIntelFetcher
from app.domains.intel.baseline_seed import (
    _latest_db_trade_date,
    _sync_lock,
    _taoguba_adapter,
    ensure_intel_baseline_if_empty,
    logger,
)
from app.domains.market import sessions
from app.domains.review.panoramic.lhb_loader import paired_batch, read_batch
from app.engines.intel_crosscheck import summarize_lhb_profile
from app.storage.duckdb_client import DuckDBClient

_last_intraday_sync_ts: float = 0.0
_last_postmarket_date: str = ""


def sync_intraday_intel(
    db: DuckDBClient,
    settings: Settings | None = None,
    force: bool = False,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Sync live hot popularity ranks (MeoZ + public Taoguba) and catalyst news."""
    global _last_intraday_sync_ts
    if getattr(db, "read_only", False):
        return {"synced": False, "reason": "read_only_olap"}
    cfg = settings or get_settings()
    now_ts = time.time()
    latest = _latest_db_trade_date(db, cfg)
    td_iso = date.fromisoformat(trade_date).isoformat() if trade_date else latest
    historical = td_iso < latest
    if not force and not historical and (now_ts - _last_intraday_sync_ts) < 240.0:
        return {"synced": False, "reason": "cached_ttl"}

    with _sync_lock:
        td_obj = date.fromisoformat(td_iso)
        now = datetime.now(UTC).replace(tzinfo=None)

        fetcher = MeoZIntelFetcher(settings=cfg)
        hot_rows: list[dict[str, Any]] = []
        news_rows: list[dict[str, Any]] = []
        sources_ok: list[str] = []

        if cfg.has_meoz_api_key():
            mh = fetcher.fetch_hot_stocks(trade_date=td_iso, historical=True) if historical else fetcher.fetch_hot_stocks(td_iso)
            if mh:
                hot_rows.extend(mh)
                sources_ok.append("全网人气榜")
            nw = [] if historical else fetcher.fetch_theme_reasons_and_news(td_iso)
            if nw:
                news_rows.extend(nw)
                sources_ok.append("盘中快讯与涨停逻辑")

            # Lightweight public community adapters only when online mode is active
            tgb = [] if historical else _taoguba_adapter.fetch_hot_ranks()
            if tgb:
                hot_rows.extend(tgb)
                sources_ok.append("淘股吧人气")

        if hot_rows:
            unnamed = [r for r in hot_rows if not r.get("name") or r["name"] in (r["symbol"], r["code"])]
            if unnamed:
                symbols = sorted({r["symbol"] for r in unnamed})
                marks = ",".join("?" for _ in symbols)
                names = dict(db.fetchall_tuples(
                    f"SELECT symbol, name FROM stock_directory WHERE symbol IN ({marks})", symbols,
                ))
                for item in unnamed:
                    item["name"] = names.get(item["symbol"]) or item["code"]
            db.executemany(
                """
                INSERT OR REPLACE INTO intel_hot_ranks
                (trade_date, source, symbol, code, name, rank_num, rank_change, heat_score, heat_tag, source_label, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        td_obj,
                        r["source"],
                        r["symbol"],
                        r["code"],
                        r["name"],
                        r["rank_num"],
                        r["rank_change"],
                        r["heat_score"],
                        r["heat_tag"],
                        r["source_label"],
                        now,
                    )
                    for r in hot_rows
                ],
            )

        if news_rows:
            db.executemany(
                """
                INSERT OR REPLACE INTO intel_catalyst_news
                (news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["news_id"],
                        td_obj,
                        r["pub_time"],
                        r["source"],
                        r["title"],
                        r["summary"],
                        json.dumps(r["symbols"], ensure_ascii=False),
                        json.dumps(r["themes"], ensure_ascii=False),
                        r["sentiment_tag"],
                        now,
                    )
                    for r in news_rows
                ],
            )

        if td_iso == latest and cfg.allow_market_demo_seed():
            snap_cnt = int(
                db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ?", [td_iso]) or 0
            )
            if snap_cnt == 0:
                ensure_intel_baseline_if_empty(db, settings=cfg)
        if not historical:
            _last_intraday_sync_ts = time.time()
        hot_count = int(db.fetch_scalar(
            "SELECT COUNT(*) FROM intel_hot_ranks WHERE trade_date=? AND updated_at=?", [td_obj, now],
        ) or 0) if hot_rows else 0
        return {
            "synced": bool(hot_count or news_rows),
            "trade_date": td_iso,
            "hot_count": hot_count,
            "news_count": len(news_rows),
            "sources": sources_ok or ["本地缓存"],
        }


def sync_postmarket_intel(
    db: DuckDBClient,
    settings: Settings | None = None,
    trade_date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Archive daily LHB (seats + hot money), anomaly redlines, theme reasons & hot ranks."""
    global _last_postmarket_date
    if getattr(db, "read_only", False):
        return {"synced": False, "reason": "read_only_olap", "trade_date": trade_date or ""}
    cfg = settings or get_settings()
    td_iso = date.fromisoformat(trade_date).isoformat() if trade_date else _latest_db_trade_date(db, cfg)
    has_hot = db.fetch_scalar("SELECT COUNT(*) FROM intel_hot_ranks WHERE trade_date = ?", [td_iso])
    if not force and _last_postmarket_date == td_iso:
        if paired_batch(*read_batch(db, td_iso)) and has_hot:
            return {"synced": False, "reason": "already_archived", "trade_date": td_iso}

    intraday_res = sync_intraday_intel(db, settings=cfg, force=force or not has_hot, trade_date=td_iso)
    with _sync_lock:
        td_obj = date.fromisoformat(td_iso)
        now = datetime.now(UTC).replace(tzinfo=None)
        fetcher = MeoZIntelFetcher(settings=cfg)

        lhb_summary: list[dict[str, Any]] = []
        lhb_seats: list[dict[str, Any]] = []
        anom_rows: list[dict[str, Any]] = []

        if cfg.has_meoz_api_key():
            from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
            from app.domains.review.seat_registry import ensure_seed_seat_aliases, list_seat_aliases
            from app.infra.redis_client import get_redis_runtime

            ensure_seed_seat_aliases(db)
            alias_rows = list_seat_aliases(db, active_only=True)
            hm_entries = _load_hotmoney_seat_dict(cfg)
            stock_ctx_map: dict[str, dict[str, Any]] = {}
            for sr in db.fetchall_dicts(
                """
                SELECT s.symbol, s.pct_chg, s.amount_yi, COALESCE(v.turnover_rate, 0.0) AS turnover_rate
                FROM screener_daily_snapshot s
                LEFT JOIN daily_valuation v ON v.trade_date = s.trade_date AND v.symbol = s.symbol
                WHERE s.trade_date = ?
                """,
                [td_iso],
            ):
                stock_ctx_map[str(sr["symbol"]).upper()] = sr
            lhb_summary, lhb_seats = fetcher.fetch_lhb_bundle(
                td_iso,
                alias_rows=alias_rows,
                hm_entries=hm_entries,
                stock_ctx_map=stock_ctx_map,
            )
            anom_rows = fetcher.fetch_anomaly_forecasts(td_iso)
            if lhb_seats:
                get_redis_runtime(cfg).delete_key("pgc:lhb:seat_winrate:30d")

        seats_by_sym: dict[str, list[dict[str, Any]]] = {}
        for s in lhb_seats:
            seats_by_sym.setdefault(s["symbol"], []).append(s)

        complete = paired_batch(lhb_summary, lhb_seats)
        now = sessions.now_cn().astimezone(UTC).replace(tzinfo=None)
        if complete:
            with getattr(db, "olap", db).oltp_transaction() as tx:
                tx.execute("DELETE FROM intel_lhb_seats WHERE trade_date=?", [td_obj])
                tx.execute("DELETE FROM intel_lhb_summary WHERE trade_date=?", [td_obj])
                tx.executemany(
                    """
                    INSERT OR REPLACE INTO intel_lhb_seats
                    (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            td_obj,
                            s["symbol"],
                            s["side"],
                            s["seat_idx"],
                            s["seat_name"],
                            s["hot_money_tag"],
                            s["seat_category"],
                            s["buy_yi"],
                            s["sell_yi"],
                            s["net_yi"],
                        )
                        for s in lhb_seats
                    ],
                )

                summary_batch = []
                for item in lhb_summary:
                    verdict = summarize_lhb_profile(seats_by_sym.get(item["symbol"], []), item["net_yi"])
                    summary_batch.append(
                        (
                            td_obj,
                            item["symbol"],
                            item["name"],
                            item["reason"],
                            item["close"],
                            item["pct_chg"],
                            item["buy_yi"],
                            item["sell_yi"],
                            item["net_yi"],
                            verdict.seat_profile,
                            verdict.profile_note,
                            now,
                        )
                    )
                tx.executemany(
                    """
                    INSERT OR REPLACE INTO intel_lhb_summary
                    (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    summary_batch,
                )

        if anom_rows:
            db.executemany(
                """
                INSERT OR REPLACE INTO intel_anomaly_watch
                (trade_date, symbol, name, anomaly_type, dev_10d_pct, dev_30d_pct, room_to_trigger_pct, risk_level, forecast_note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        td_obj,
                        a["symbol"],
                        a["name"],
                        a["anomaly_type"],
                        a["dev_10d_pct"],
                        a["dev_30d_pct"],
                        a["room_to_trigger_pct"],
                        a["risk_level"],
                        a["forecast_note"],
                        now,
                    )
                    for a in anom_rows
                ],
            )

        if cfg.allow_market_demo_seed() and td_iso == _latest_db_trade_date(db, cfg):
            snap_cnt = int(
                db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ?", [td_iso]) or 0
            )
            if snap_cnt == 0:
                ensure_intel_baseline_if_empty(db, settings=cfg)
        if complete:
            _last_postmarket_date = td_iso
        return {
            "lhb_complete": complete,
            "synced": bool(intraday_res.get("synced") or complete or anom_rows),
            "trade_date": td_iso,
            "hot_count": intraday_res.get("hot_count", 0),
            "lhb_count": len(lhb_summary) if complete else 0,
            "seat_count": len(lhb_seats) if complete else 0,
            "anomaly_count": len(anom_rows),
            "intraday": intraday_res,
        }


class IntelBackgroundScheduler:
    """Lightweight daemon scheduler:
      - CN trading hours (09:25~15:00 Mon-Fri): refresh hot ranks & news every 5 min
      - Post-market: retry incomplete batches each minute from 17:05. Late archives never enter the freeze.
      Cleanly stops via threading.Event on server shutdown.
    """

    def __init__(self, db: DuckDBClient, settings: Settings) -> None:
        self._completed = None
        self._db = db
        self._settings = settings
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="pgc-intel-scheduler",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def tick_once(self, now=None):
        now = now or sessions.now_cn()
        day = now.date().isoformat()
        if not self._settings.has_meoz_api_key() or not sessions.session_day(now.date()):
            return
        minute = now.hour * 60 + now.minute
        if 9 * 60 + 25 <= minute <= 15 * 60 + 5:
            return sync_intraday_intel(self._db, settings=self._settings, force=False)
        if 17 * 60 + 5 <= minute <= 20 * 60 and self._completed != day:
            result = sync_postmarket_intel(self._db, settings=self._settings, trade_date=day)
            if result.get("lhb_complete") or result.get("reason") == "already_archived":
                self._completed = day
            return result

    def _run_loop(self) -> None:
        if not self._settings.has_meoz_api_key() and self._settings.allow_market_demo_seed():
            ensure_intel_baseline_if_empty(self._db, settings=self._settings)
        while not self._stop_event.is_set():
            try:
                self.tick_once()
            except Exception:
                logger.warning("Scheduled intel cycle incomplete, retrying next minute")
            self._stop_event.wait(timeout=60.0)
