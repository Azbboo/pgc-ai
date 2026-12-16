"""Operations checks run on the worker's existing daemon loop."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.admin.ops_alerts import (  # noqa: E402
    OpsAlertConfig,
    disk_usage,
    load_ops_alert_config,
    record_alert_event,
    send_ops_webhook,
)
from app.domains.overview.freshness import intraday_freshness  # noqa: E402
from app.infra.redis_client import get_redis_runtime  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

logger = logging.getLogger("pgc.worker.ops_watchdog")


def _alert(
    db: DuckDBClient,
    settings: Settings,
    config: OpsAlertConfig,
    key: str,
    title: str,
    message: str,
) -> None:
    runtime = get_redis_runtime(settings)
    slot = f"pgc:ops:alert:cooldown:{key}"
    # Reserve a short retry window atomically. Only confirmed delivery earns the full cooldown.
    if not runtime.acquire_throttle_slot(slot, ttl_seconds=min(3, config.cooldown_minutes) * 60):
        return
    result = send_ops_webhook(
        config,
        title=title,
        message=message,
        severity="warning",
        alert_key=key,
        settings=settings,
    )
    if result.ok:
        runtime.set_json(slot, 1, ttl_seconds=config.cooldown_minutes * 60)
        record_alert_event(db, title)
    else:
        logger.warning("Alert delivery failed for %s (status=%s)", key, result.status_code)


def run_ops_watchdog(
    db: DuckDBClient,
    api_settings: Settings,
    *,
    consecutive_ingest_failures: int,
) -> None:
    config = load_ops_alert_config(db)
    if not config.enabled or not config.webhook_url_enc:
        return

    used, _ = disk_usage(api_settings)
    if used is not None and used >= config.disk_threshold_pct:
        _alert(
            db,
            api_settings,
            config,
            "disk_high",
            "磁盘空间不足",
            f"数据盘已使用 {used:.1f}%，达到 {config.disk_threshold_pct}% 告警线。",
        )

    fresh = intraday_freshness(db, api_settings)
    age = fresh.stale_seconds
    if (
        fresh.is_trading_session
        and fresh.status == "stale"
        and (age is None or age >= config.stale_threshold_minutes * 60)
    ):
        message = (
            "交易时段内尚未收到当日行情。" if age is None else f"盘中行情已连续 {age // 60} 分钟未更新。"
        )
        _alert(db, api_settings, config, "intraday_stale", "盘中行情停滞", message)

    if consecutive_ingest_failures >= 3:
        _alert(
            db,
            api_settings,
            config,
            "ingest_failures",
            "行情采集连续失败",
            f"行情采集已连续失败 {consecutive_ingest_failures} 次，请检查行情源和网络。",
        )


class OpsWatchdog:
    def __init__(self, ingest_once: Callable[..., dict[str, Any]]) -> None:
        self._ingest_once = ingest_once
        self.consecutive_ingest_failures = 0
        self._next_check = 0.0

    def ingest(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            result = self._ingest_once(*args, **kwargs) or {"ok": False}
        except Exception:
            # Do not terminate the daemon or log third-party exception details.
            logger.warning("Market ingestion failed, retrying on the next poll")
            result = {"ok": False}
        window = result.get("window") or result
        if result.get("skipped") or window.get("reason") in {"offline", "read_only_olap", "cached_ttl"}:
            return result
        failed = (
            result.get("ok") is False
            or result.get("error")
            or window.get("synced") is False
            or result.get("status") in ("failed", "error")
        )
        self.consecutive_ingest_failures = self.consecutive_ingest_failures + 1 if failed else 0
        return result

    def tick(self, db: DuckDBClient, api_settings: Settings, now: float) -> None:
        if now < self._next_check:
            return
        self._next_check = now + 300
        try:
            run_ops_watchdog(db, api_settings, consecutive_ingest_failures=self.consecutive_ingest_failures)
        except Exception:
            logger.warning("Operations checks unavailable, retrying in five minutes")
