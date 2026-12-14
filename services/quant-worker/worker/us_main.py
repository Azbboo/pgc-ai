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
from datetime import date, datetime
from typing import Any

from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.us_archive import archive_us_eod_snapshot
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
from app.domains.us_options import observations  # noqa: E402
from app.domains.us_options.expirations import current_listings  # noqa: E402
from app.domains.us_options.flow_evidence import instant, snapshot_update  # noqa: E402
from app.domains.us_options.flow_service import record_flow_events  # noqa: E402
from app.domains.us_options.rules_service import evaluate_us_monitor_rules  # noqa: E402
from app.domains.us_options.universe_service import (  # noqa: E402
    ensure_us_universe_seeded,
    list_us_universe,
)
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
    on_evaluate_rules: (
        Callable[[UsQuoteSnapshot, UsOptionChainSnapshot | None, dict[str, Any] | None, UsSessionStatus], int] | None
    ) = None


def build_default_us_hooks(
    db: DuckDBClient,
    api_settings: Settings,
    redis_runtime: RedisRuntime | None = None,
) -> UsWorkerHooks:
    """Build M3 default US worker hooks for GEX structure, snapshot-delta flow, and rule evaluation."""
    rt = redis_runtime or get_redis_runtime(api_settings)
    collected: dict[str, dict[str, UsOptionChainSnapshot]] = {}

    def _on_quote(quote: UsQuoteSnapshot, session: UsSessionStatus) -> None:
        collected[quote.symbol.upper()] = {}

    def _on_chain(chain: UsOptionChainSnapshot, _session: UsSessionStatus) -> dict[str, Any] | None:
        collected.setdefault(chain.underlying.upper(), {})[chain.expiration] = chain
        raw = chain.model_dump()
        snapshot = observations.chain(raw, chain.underlying, chain.expiration)
        structure = observations.structure(snapshot)
        if not _session.is_trading_day or not snapshot["contracts"]:
            return structure
        now = _session.observed_at
        prev_key = f"pgc:us:chain:prev:{chain.underlying.upper()}:{chain.expiration}"
        prev = rt.get_json(prev_key)
        prev = prev if isinstance(prev, dict) else {}
        end = instant(chain.as_of)
        start = instant(prev.get("as_of"))
        if not end or end.date() != now.date() or end > now or (start and start >= end):
            return structure
        if (
            start
            and prev.get("source_mode") == chain.source_mode
            and prev.get("is_delayed") == chain.is_delayed
            and prev.get("delay_minutes") == chain.delay_minutes
            and prev.get("underlying") == chain.underlying
            and prev.get("expiration") == chain.expiration
        ):
            structure.update(prev_at=prev.get("as_of"), prev_spot=prev.get("spot_price"))
        events, baseline = snapshot_update(prev, raw, now)
        if events:
            record_flow_events(rt, events, source_mode=chain.source_mode)
        rt.set_json(prev_key, baseline, ttl_seconds=3600.0)
        return structure

    def _on_eval_rules(
        quote: UsQuoteSnapshot,
        chain: UsOptionChainSnapshot | None,
        structure: dict[str, Any] | None,
        checked_at: UsSessionStatus,
    ) -> int:
        if (
            checked_at.session != "REGULAR"
            or quote.historical
            or quote.source_mode not in ("advanced_live", "starter_delayed")
        ):
            return 0
        sym = quote.symbol.upper()
        quotes_map = {sym: quote.model_dump()}
        chains_map = {
            exp: c
            for exp, c in collected.get(sym, {}).items()
            if c.source_mode == quote.source_mode and c.is_delayed == quote.is_delayed
        }
        if chain and chain.source_mode == quote.source_mode and chain.is_delayed == quote.is_delayed:
            chains_map[chain.expiration] = chain
        valid_structure = structure and structure.get("expiration") in chains_map
        triggered = evaluate_us_monitor_rules(
            db,
            quotes=quotes_map,
            structures={sym: structure} if valid_structure else {},
            at=checked_at.observed_at,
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


def _archive_eod_snapshot(
    us_db: UsDuckDBClient | None,
    trade_date: str,
    quotes: list[UsQuoteSnapshot],
    chains: list[UsOptionChainSnapshot],
    *,
    api_settings: Settings | None = None,
    adapter: USMarketAdapter | None = None,
) -> dict[str, int]:
    """Delegate EOD daily/chain/IV/GEX archiving to `worker.us_archive`."""
    return archive_us_eod_snapshot(
        us_db,
        trade_date,
        quotes,
        chains,
        api_settings=api_settings,
        adapter=adapter,
    )


def _poll_error(errors: list[str], symbol: str, stage: str, error: Exception) -> None:
    code = error.status_code if isinstance(error, MassiveError) else None
    errors.append(f"{symbol}:{stage}:{code or type(error).__name__}")
    logger.warning("US poll failed for %s (%s): %s", symbol, stage, type(error).__name__)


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
            if quote.symbol.upper() != sym:
                raise ValueError("标的报价不匹配")
            quoted_at = get_us_market_session(now_utc)
            quote = quote.model_copy(update={"session": quoted_at.session})
            quotes.append(quote)

            q_payload = quote.model_dump()
            if quote.historical:
                q_payload.update(source_mode="historical", is_delayed=True)
            if not quote.prev_close or quote.prev_close <= 0:
                q_payload.update(pct_chg=None, change=None, prev_close=None)
            rt.set_json(us_quote_key(sym), q_payload, ttl_seconds=120.0)
            rt.publish_event(
                {
                    "type": "us_tick",
                    "symbol": sym,
                    "is_delayed": quote.is_delayed,
                    "delay_minutes": quote.delay_minutes,
                    "source_mode": quote.source_mode,
                    "session": quoted_at.to_dict(),
                    "payload": q_payload,
                },
                channel=US_TICK_CHANNEL,
            )

            if active_hooks.on_quote_snapshot is not None:
                active_hooks.on_quote_snapshot(quote, quoted_at)

        except MassiveUnauthorizedError as exc:
            errors.append(f"{sym}:401:{type(exc).__name__}")
            break
        except Exception as exc:
            _poll_error(errors, sym, "quote", exc)
            continue

        # An unavailable chain cannot annul a valid stock observation. Never
        # borrow the nearest wall from a different expiration or a prior poll.
        chain: UsOptionChainSnapshot | None = None
        structure: dict[str, Any] | None = None
        stop = False
        try:
            expirations = client.get_option_expirations(sym)
            upcoming = current_listings([e.model_dump() for e in expirations], date.fromisoformat(quoted_at.trade_date))
            rt.set_json(f"pgc:us:expirations:{sym}", upcoming, ttl_seconds=120.0)
            for exp_idx, exp_meta in enumerate(upcoming[:3]):
                target = exp_meta["expiration"]
                try:
                    snapshot = client.get_option_chain(sym, target)
                    if snapshot.underlying != sym or snapshot.expiration != target:
                        errors.append(f"{sym}:{target}:mismatch")
                        continue
                    chains.append(snapshot)
                    rt.set_json(us_chain_key(sym, target), snapshot.model_dump(), ttl_seconds=180.0)
                    current = (
                        active_hooks.on_chain_snapshot(snapshot, get_us_market_session(now_utc))
                        if active_hooks.on_chain_snapshot
                        else None
                    )
                    if exp_idx == 0:
                        chain = snapshot
                        structure = current
                        if isinstance(structure, dict):
                            rt.set_json(us_structure_key(sym), structure, ttl_seconds=180.0)
                except MassiveUnauthorizedError:
                    raise
                except Exception as exc:
                    _poll_error(errors, sym, target, exc)
                    if isinstance(exc, MassiveError) and exc.status_code in (403, 429):
                        break
        except MassiveUnauthorizedError as exc:
            errors.append(f"{sym}:401:{type(exc).__name__}")
            stop = True
        except Exception as exc:
            _poll_error(errors, sym, "expirations", exc)

        if active_hooks.on_evaluate_rules is not None:
            try:
                checked_at = get_us_market_session(now_utc)
                rules_triggered += int(active_hooks.on_evaluate_rules(quote, chain, structure, checked_at) or 0)
            except Exception as exc:
                _poll_error(errors, sym, "rules", exc)
        if stop:
            break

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
            adapter=client,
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
    warmed_once = False
    interval = max(5, int(poll_seconds))
    idle_interval = min(300, max(interval * 6, 120))

    try:
        logger.info("PGC-AI quant-worker-us started (poll=%ss, closed_idle=%ss).", interval, idle_interval)
        while True:
            session = get_us_market_session()
            should_archive = session.is_eod_archive_window and archived_trade_date != session.trade_date
            # Avoid burning Massive REST quota 24/7 on weekends/holidays/overnight CLOSED sessions
            if session.session == "CLOSED" and warmed_once and not should_archive:
                if stop_event.wait(timeout=idle_interval):
                    break
                continue
            try:
                summary = run_us_once(
                    db,
                    us_db,
                    api_settings,
                    worker_settings,
                    hooks=hooks,
                    force_eod_archive=should_archive,
                )
                warmed_once = True
            except Exception as exc:
                logger.warning(
                    "US worker tick failed (will retry next cycle; archived_trade_date=%s): %s",
                    archived_trade_date,
                    type(exc).__name__,
                )
                summary = {"eod_archived": False}
            if summary.get("eod_archived"):
                archived_trade_date = str(summary.get("trade_date") or session.trade_date)

            wait_sec = idle_interval if session.session == "CLOSED" else interval
            if stop_event.wait(timeout=wait_sec):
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
