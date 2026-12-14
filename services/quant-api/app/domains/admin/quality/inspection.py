"""No upstream loads, synchronization or seeding on the diagnostic read path."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.domains.market.sessions import CN
from app.domains.us_options.trading_clock import NY_TZ
from app.infra.redis_keys import us_quote_key
from app.storage.duckdb_client import DuckDBClient

from . import local, sources, us
from .models import Market, QualityCheck, QualityReport


def inspect_market(
    db: DuckDBClient, runtime: Any, history: Any, *, at: datetime | None = None
) -> QualityReport:
    instant = at or datetime.now(UTC)
    cn = instant.astimezone(CN)
    ny = instant.astimezone(NY_TZ)
    checks: list[QualityCheck] = []

    def collect(key: str, market: Market, label: str, fn: Callable[[], QualityCheck]) -> None:
        try:
            item = fn()
        except Exception:
            # Older published files may predate one source. Isolate that failure, never return its raw message.
            item = QualityCheck(
                key=key,
                market=market,
                label=label,
                state="unknown",
                summary="暂时无法读取检查依据",
                source=label,
                impact=["/admin/data"],
                facts={"读取状态": "未完成"},
                next_step="查看最近的采集与发布记录，确认该批数据可读后复查。",
            )
        checks.append(item)

    context = local.Context.read(db, cn)
    collect("timing", "CN_A", "行情时效", lambda: local.timing(context, runtime))
    collect("directory", "CN_A", "全市场覆盖", lambda: local.directory_check(context))
    collect("receipts", "CN_A", "采集批次", lambda: local.receipts(context))
    collect("consistency", "CN_A", "跨页收盘价", lambda: local.consistency(context))
    collect("auction", "CN_A", "集合竞价", lambda: sources.auction(context))
    collect("minutes", "CN_A", "分时与均价", lambda: sources.minutes(context))
    collect("members", "CN_A", "主线与成分", lambda: sources.members(context))
    collect("archives", "CN_A", "回放与策略留档", lambda: sources.archives(context))

    pool = [
        r["symbol"]
        for r in db.fetchall_dicts(
            "SELECT symbol FROM us_universe_symbols WHERE enabled=TRUE ORDER BY sort_order,symbol"
        )
    ]
    values = runtime.get_json_many(
        [key for s in pool for key in (us_quote_key(s), "pgc:us:expirations:" + s)]
    )
    collect("us_quotes", "US", "核心池报价", lambda: us.stocks(pool, ny, values))
    collect("us_chains", "US", "到期日与期权链", lambda: us.chains(pool, ny, runtime, values))
    collect("us_daily", "US", "美股收盘存档", lambda: us.daily(pool, ny, history))
    collect("sync", "platform", "同步与恢复", lambda: sources.sync(context))
    return QualityReport(captured_at=instant, checks=checks)
