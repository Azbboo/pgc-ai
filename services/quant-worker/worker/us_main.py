"""Standalone US Market & Options Background Worker (`quant-worker-us`).

Usage:
    python -m worker.us_main --once
    python -m worker.us_main
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.us_session import UsSessionStatus, get_us_market_session

ensure_quant_api_importable()

from app.config import Settings, get_settings  # noqa: E402
from app.connectors.us_market import (  # noqa: E402
    MassiveError,
    MassiveUnauthorizedError,
    USMarketAdapter,
    UsOptionChainSnapshot,
    UsQuoteSnapshot,
    close_shared_massive_adapter,
    get_massive_adapter,
)
from app.domains.us_options.flow_service import record_flow_events  # noqa: E402
from app.domains.us_options.rules_service import evaluate_us_monitor_rules  # noqa: E402
from app.domains.us_options.universe_service import (  # noqa: E402
    ensure_us_universe_seeded,
    list_us_universe,
)
from app.engines.us_options.flow_detector import detect_flow_from_snapshot_delta  # noqa: E402
from app.engines.us_options.gex_engine import compute_gex_structure  # noqa: E402
from app.infra.redis_client import (  # noqa: E402
    US_TICK_CHANNEL,
    RedisRuntime,
    get_redis_runtime,
    reset_redis_runtime,
    us_chain_key,
    us_quote_key,
    us_structure_key,
)
from app.storage.duckdb_client import DuckDBClient, init_db_for_settings, reset_db_singleton  # noqa: E402
from app.storage.us_duckdb_client import (  # noqa: E402
    UsDuckDBClient,
    reset_us_duckdb_singleton,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pgc.worker.us")


@dataclass
class UsWorkerHooks:
    """Extension hooks wired by Phase U2/M3 quant engines & rule evaluators."""

    on_quote_snapshot: Callable[[UsQuoteSnapshot, UsSessionStatus], None] | None = None
    on_chain_snapshot: Callable[[UsOptionChainSnapshot, UsSessionStatus], dict[str, Any] | None] | None = None
    on_evaluate_rules: Callable[
        [UsQuoteSnapshot, UsOptionChainSnapshot | None, dict[str, Any] | None], int
    ] | None = None


def build_default_us_hooks(
    db: DuckDBClient,
    api_settings: Settings,
    redis_runtime: RedisRuntime | None = None,
) -> UsWorkerHooks:
    """Build M3 default US worker hooks for GEX structure, snapshot-delta flow, and rule evaluation."""
    rt = redis_runtime or get_redis_runtime(api_settings)
    sessions_by_symbol: dict[str, UsSessionStatus] = {}

    def _on_quote(quote: UsQuoteSnapshot, session: UsSessionStatus) -> None:
        sessions_by_symbol[quote.symbol.upper()] = session

    def _on_chain(chain: UsOptionChainSnapshot, _session: UsSessionStatus) -> dict[str, Any] | None:
        contracts = [*chain.calls, *chain.puts]
        structure = compute_gex_structure(
            chain.spot_price,
            contracts,
            expiration_filter=chain.expiration,
        ).model_dump()
        prev_key = f"pgc:us:chain:prev:{chain.underlying.upper()}:{chain.expiration}"
        prev_chain = rt.get_json(prev_key)
        if prev_chain is not None:
            events = detect_flow_from_snapshot_delta(
                prev_chain,
                chain,
                min_notional_usd=25_000.0,
                is_delayed=chain.is_delayed,
            )
            if events:
                record_flow_events(rt, events, source_mode=chain.source_mode)
        rt.set_json(prev_key, chain.model_dump(), ttl_seconds=3600.0)
        return structure

    def _on_eval_rules(
        quote: UsQuoteSnapshot,
        chain: UsOptionChainSnapshot | None,
        structure: dict[str, Any] | None,
    ) -> int:
        sess = sessions_by_symbol.get(quote.symbol.upper())
        if sess is not None and not sess.is_market_open:
            return 0
        sym = quote.symbol.upper()
        quotes_map = {sym: quote.model_dump()}
        chains_map = {sym: chain} if chain is not None else {}
        struct_payload = {**(structure or {}), "spot_price": quote.price}
        triggered = evaluate_us_monitor_rules(
            db,
            quotes=quotes_map,
            structures={sym: struct_payload},
            chains=chains_map,
            rt=rt,
            publish=True,
        )
        return len(triggered)

    return UsWorkerHooks(
        on_quote_snapshot=_on_quote,
        on_chain_snapshot=_on_chain,
        on_evaluate_rules=_on_eval_rules,
    )


_US_UNDERLYING_DAILY_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "prev_close",
    "pct_chg",
    "volume",
    "vwap",
    "transactions",
)

_US_OPTION_CHAIN_EOD_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "underlying",
    "expiration",
    "occ_symbol",
    "contract_type",
    "strike",
    "bid",
    "ask",
    "mid",
    "last",
    "volume",
    "open_interest",
    "implied_volatility",
    "delta",
    "gamma",
    "theta",
    "vega",
    "spot_price",
    "is_delayed",
)


def _archive_eod_snapshot(
    us_db: UsDuckDBClient | None,
    trade_date: str,
    quotes: list[UsQuoteSnapshot],
    chains: list[UsOptionChainSnapshot],
    *,
    api_settings: Settings | None = None,
) -> dict[str, int]:
    """Persist daily underlying + EOD option chain snapshots to US DuckDB & monthly Parquet."""
    daily_rows: list[tuple[Any, ...]] = []
    for q in quotes:
        if q.price <= 0:
            continue
        open_px = q.prev_close if q.prev_close > 0 else q.price
        high_px = max(q.price, open_px)
        low_px = min(q.price, open_px)
        daily_rows.append(
            (
                trade_date,
                q.symbol,
                open_px,
                high_px,
                low_px,
                q.price,
                q.prev_close,
                q.pct_chg,
                q.volume,
                q.price,
                0,
            )
        )

    chain_rows: list[tuple[Any, ...]] = []
    for ch in chains:
        for c in (*ch.calls, *ch.puts):
            chain_rows.append(
                (
                    trade_date,
                    ch.underlying,
                    c.expiration,
                    c.occ_symbol,
                    c.contract_type,
                    c.strike,
                    c.bid,
                    c.ask,
                    c.mid,
                    c.last,
                    c.volume,
                    c.open_interest,
                    c.implied_volatility,
                    c.delta,
                    c.gamma,
                    c.theta,
                    c.vega,
                    ch.spot_price,
                    c.is_delayed,
                )
            )

    owns_db = False
    target_db = us_db
    if target_db is None:
        if api_settings is None:
            raise ValueError("api_settings is required when us_db is None")
        target_db = UsDuckDBClient(
            db_path=api_settings.resolved_us_duckdb_path(),
            parquet_dir=api_settings.resolved_us_parquet_dir(),
            read_only=False,
        )
        owns_db = True

    try:
        if daily_rows:
            target_db.bulk_upsert_rows(
                "us_underlying_daily",
                _US_UNDERLYING_DAILY_COLUMNS,
                daily_rows,
            )

        if chain_rows:
            target_db.bulk_upsert_rows(
                "us_option_chain_eod",
                _US_OPTION_CHAIN_EOD_COLUMNS,
                chain_rows,
            )

        month_ym = trade_date[:7]
        if daily_rows:
            target_db.export_month_parquet("us_underlying_daily", month_ym)
        if chain_rows:
            target_db.export_month_parquet("us_option_chain_eod", month_ym)

        publish_path = WorkerSettings().us_duckdb_publish_path.strip()
        if publish_path:
            from app.storage.snapshot_publisher import publish_duckdb_snapshot

            publish_duckdb_snapshot(target_db, publish_path)

        return {"daily_rows": len(daily_rows), "chain_rows": len(chain_rows)}
    finally:
        if owns_db:
            target_db.close()


def run_us_once(
    db: DuckDBClient,
    us_db: UsDuckDBClient | None,
    api_settings: Settings,
    _worker_settings: WorkerSettings | None = None,
    *,
    adapter: USMarketAdapter | None = None,
    redis_runtime: RedisRuntime | None = None,
    hooks: UsWorkerHooks | None = None,
    now_utc: datetime | None = None,
    force_eod_archive: bool | None = None,
) -> dict[str, Any]:
    """Execute one coordinated US options poll + optional EOD DuckDB/Parquet archive."""
    ensure_us_universe_seeded(db)
    universe = list_us_universe(db, enabled_only=True)
    session = get_us_market_session(now_utc)

    if adapter is None and not api_settings.has_massive_api_key():
        logger.info("MASSIVE_API_KEY unset; skipping US live poll cleanly (zero synthetic ticks).")
        return {
            "skipped": True,
            "reason": "MASSIVE_API_KEY_UNSET",
            "session": session.session,
            "trade_date": session.trade_date,
            "universe_count": len(universe),
            "quotes_updated": 0,
            "chains_updated": 0,
            "rules_triggered": 0,
            "eod_archived": False,
        }

    client = adapter or get_massive_adapter(api_settings)
    rt = redis_runtime or get_redis_runtime(api_settings)
    active_hooks = hooks or UsWorkerHooks()

    quotes: list[UsQuoteSnapshot] = []
    chains: list[UsOptionChainSnapshot] = []
    errors: list[str] = []
    rules_triggered = 0

    for item in universe:
        sym = str(item["symbol"])
        try:
            quote = client.get_underlying_quote(sym)
            quote = quote.model_copy(update={"session": session.session})
            quotes.append(quote)

            q_payload = quote.model_dump()
            rt.set_json(us_quote_key(sym), q_payload, ttl_seconds=120.0)
            rt.publish_event(
                {
                    "type": "us_tick",
                    "symbol": sym,
                    "is_delayed": quote.is_delayed,
                    "delay_minutes": quote.delay_minutes,
                    "source_mode": quote.source_mode,
                    "session": session.to_dict(),
                    "payload": q_payload,
                },
                channel=US_TICK_CHANNEL,
            )

            if active_hooks.on_quote_snapshot is not None:
                active_hooks.on_quote_snapshot(quote, session)

            expirations = client.get_option_expirations(sym)
            upcoming = [e for e in expirations if e.dte >= 0] or expirations
            chain: UsOptionChainSnapshot | None = None
            structure: dict[str, Any] | None = None

            if upcoming:
                nearest_exp = upcoming[0].expiration
                chain = client.get_option_chain(sym, nearest_exp)
                if chain.spot_price <= 0 and quote.price > 0:
                    chain = chain.model_copy(update={"spot_price": quote.price})
                chains.append(chain)
                rt.set_json(us_chain_key(sym, nearest_exp), chain.model_dump(), ttl_seconds=180.0)

                if active_hooks.on_chain_snapshot is not None:
                    structure = active_hooks.on_chain_snapshot(chain, session)
                    if isinstance(structure, dict):
                        rt.set_json(us_structure_key(sym), structure, ttl_seconds=180.0)

            if active_hooks.on_evaluate_rules is not None:
                rules_triggered += int(active_hooks.on_evaluate_rules(quote, chain, structure) or 0)

        except MassiveUnauthorizedError as exc:
            errors.append(f"{sym}:401:{type(exc).__name__}")
            logger.error("Massive 401 circuit breaker tripped; aborting poll cycle.")
            break
        except MassiveError as exc:
            errors.append(f"{sym}:{exc.status_code or 'err'}")
            logger.warning("Massive fetch failed for %s: %s", sym, exc)
        except Exception as exc:
            errors.append(f"{sym}:{type(exc).__name__}")
            logger.warning("Unexpected US worker error for %s: %s", sym, type(exc).__name__)

    eod_archived = False
    eod_counts: dict[str, int] = {"daily_rows": 0, "chain_rows": 0}
    should_run_eod = session.is_eod_archive_window if force_eod_archive is None else bool(force_eod_archive)
    if should_run_eod and (quotes or chains):
        eod_counts = _archive_eod_snapshot(
            us_db,
            session.trade_date,
            quotes,
            chains,
            api_settings=api_settings,
        )
        eod_archived = True

    return {
        "skipped": False,
        "session": session.session,
        "trade_date": session.trade_date,
        "universe_count": len(universe),
        "quotes_updated": len(quotes),
        "chains_updated": len(chains),
        "rules_triggered": rules_triggered,
        "eod_archived": eod_archived,
        "eod_counts": eod_counts,
        "errors": errors,
    }


def run_us_daemon(
    db: DuckDBClient,
    us_db: UsDuckDBClient | None,
    api_settings: Settings,
    worker_settings: WorkerSettings,
    *,
    poll_seconds: int = 30,
    hooks: UsWorkerHooks | None = None,
) -> None:
    """Run US options polling loop until SIGINT/SIGTERM."""
    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down quant-worker-us gracefully...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    archived_trade_date: str | None = None
    interval = max(5, int(poll_seconds))

    try:
        logger.info("PGC-AI quant-worker-us started (poll=%ss).", interval)
        while True:
            session = get_us_market_session()
            should_archive = session.is_eod_archive_window and archived_trade_date != session.trade_date
            try:
                summary = run_us_once(
                    db,
                    us_db,
                    api_settings,
                    worker_settings,
                    hooks=hooks,
                    force_eod_archive=should_archive,
                )
            except Exception as exc:
                logger.warning(
                    "US worker tick failed (will retry next cycle; archived_trade_date=%s): %s",
                    archived_trade_date,
                    exc,
                )
                summary = {"eod_archived": False}
            if summary.get("eod_archived"):
                archived_trade_date = str(summary.get("trade_date") or session.trade_date)

            if stop_event.wait(timeout=interval):
                break
    finally:
        close_shared_massive_adapter()
        reset_us_duckdb_singleton(None)
        reset_redis_runtime(None)
        reset_db_singleton(None)
        logger.info("PGC-AI quant-worker-us stopped cleanly.")


def main() -> int:
    parser = argparse.ArgumentParser(description="PGC-AI standalone US options worker.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single US universe ingestion/archive cycle and exit.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=30,
        help="Daemon polling interval in seconds.",
    )
    args = parser.parse_args()

    api_settings = get_settings()
    api_settings.validate_security_posture()
    worker_settings = WorkerSettings()
    db = init_db_for_settings(api_settings)
    rt = get_redis_runtime(api_settings)
    default_hooks = build_default_us_hooks(db, api_settings, rt)

    if args.once:
        try:
            res = run_us_once(db, None, api_settings, worker_settings, redis_runtime=rt, hooks=default_hooks)
            logger.info("US Worker one-shot summary: %s", res)
            return 0
        finally:
            close_shared_massive_adapter()
            reset_us_duckdb_singleton(None)
            reset_redis_runtime(None)
            reset_db_singleton(None)

    run_us_daemon(
        db,
        None,
        api_settings,
        worker_settings,
        poll_seconds=args.poll_seconds,
        hooks=default_hooks,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
