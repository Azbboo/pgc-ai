"""US Market Data & Options Chain Service (3-Tier Single-Flight Resolution)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.connectors.us_market import (
    MassiveError,
    UsExpirationMeta,
    UsOptionChainSnapshot,
    get_massive_adapter,
)
from app.domains.us_options import observations
from app.domains.us_options.archived_quotes import (
    _load_bars_from_us_db,
    _load_chain_from_us_db,
    _load_quote_from_us_db,
)
from app.domains.us_options.expirations import current_listings, listing_day
from app.domains.us_options.trading_clock import get_ny_session_dict
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.infra.redis_client import (
    RedisRuntime,
    get_redis_runtime,
    us_chain_key,
    us_quote_key,
    us_structure_key,
)
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient, get_us_duckdb

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INDEX_ALLOWLIST = frozenset({"VIX", "SPY", "QQQ", "IWM"})


def validate_pool_symbol(
    db: DuckDBClient, raw_symbol: str, *, allow_vix: bool = False
) -> tuple[str, dict[str, Any]]:
    """Validate that `raw_symbol` is an enabled Elite Pool underlying (or VIX strip index)."""
    sym = str(raw_symbol or "").strip().upper()
    if not sym:
        raise HTTPException(status_code=422, detail="美股标的代码不能为空")

    ensure_us_universe_seeded(db)
    row = db.fetchone_dict(
        "SELECT symbol, name_cn, sector, asset_class, enabled FROM us_universe_symbols WHERE symbol = ?",
        [sym],
    )
    if row is not None and bool(row.get("enabled", True)):
        return sym, row
    if allow_vix and sym in _INDEX_ALLOWLIST and sym == "VIX":
        return sym, {
            "symbol": "VIX",
            "name_cn": "恐慌指数",
            "sector": "波动率指数",
            "asset_class": "ETF",
            "enabled": True,
        }
    raise HTTPException(status_code=404, detail=f"标的 {sym} 不在美股精锐池中")


def validate_expiration_date(expiration: str) -> str:
    clean = str(expiration or "").strip()
    if not _DATE_RE.match(clean):
        raise HTTPException(status_code=422, detail="到期日格式须为 YYYY-MM-DD")
    try:
        date.fromisoformat(clean)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="到期日不是有效日期") from exc
    return clean


def _unavailable_quote(sym: str, reason: str) -> dict[str, Any]:
    sess = get_ny_session_dict()
    return {
        "symbol": sym,
        "price": 0.0,
        "prev_close": 0.0,
        "change": 0.0,
        "pct_chg": 0.0,
        "bid": None,
        "ask": None,
        "volume": 0,
        "timestamp_et": str(sess.get("et_time_str") or ""),
        "updated_ts_ms": 0,
        "is_delayed": False,
        "delay_minutes": 0,
        "source_mode": "unavailable",
        "unavailable_reason": reason,
        "session": str(sess.get("session") or ""),
    }


def get_us_quote_and_bars(
    db: DuckDBClient,
    symbol: str,
    *,
    period: str = "day",
    limit: int = 120,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """Resolve US underlying quote + K-line bars through Redis -> Massive -> US DuckDB (honest unavailable if empty)."""
    sym, meta = validate_pool_symbol(db, symbol, allow_vix=True)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)
    has_key = cfg.has_massive_api_key()
    fail_reason = "upstream_unavailable" if has_key else "missing_api_key"

    def _load_quote() -> dict[str, Any]:
        if has_key:
            try:
                adapter = get_massive_adapter(cfg)
                q = adapter.get_underlying_quote(sym)
                if q.price > 0:
                    dumped = q.model_dump()
                    dumped["unavailable_reason"] = None
                    return dumped
            except MassiveError:
                pass
        db_q = _load_quote_from_us_db(olap, sym)
        if db_q is not None:
            dumped = db_q.model_dump()
            dumped["unavailable_reason"] = None
            return dumped
        return _unavailable_quote(sym, fail_reason)

    quote_data = redis_rt.single_flight(
        us_quote_key(sym),
        _load_quote,
        ttl_seconds=60.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("source_mode") != "unavailable"),
    )

    def _load_bars() -> list[dict[str, Any]]:
        if has_key:
            try:
                adapter = get_massive_adapter(cfg)
                bars = adapter.get_underlying_bars(sym, period=period, limit=limit)
                if bars:
                    return [b.model_dump() for b in bars]
            except MassiveError:
                pass
        db_bars = _load_bars_from_us_db(olap, sym, period, limit)
        if db_bars:
            return [b.model_dump() for b in db_bars]
        return []

    bars_key = f"pgc:us:bars:{sym}:{period}:{limit}"
    bars_data = redis_rt.single_flight(
        bars_key,
        _load_bars,
        ttl_seconds=60.0,
        cache_predicate=bool,
    )

    return {
        **observations.quote(quote_data, bars_data, period),
        "name_cn": str(meta.get("name_cn") or sym),
        "asset_class": str(meta.get("asset_class") or "EQUITY"),
        "bars": bars_data,
    }


def get_us_expirations(
    db: DuckDBClient,
    underlying: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """List option expirations (`0DTE` / weekly / monthly) for an enabled US underlying."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)

    today_ny = date.fromisoformat(str(get_ny_session_dict().get("et_time_str") or "")[:10])

    def _load_exps() -> list[dict[str, Any]]:
        metas: list[UsExpirationMeta] = []
        if cfg.has_massive_api_key():
            try:
                metas = get_massive_adapter(cfg).get_option_expirations(sym)
            except MassiveError:
                metas = []
        if not metas and olap is not None:
            try:
                rows = olap.fetchall_dicts(
                    "SELECT DISTINCT CAST(expiration AS VARCHAR) AS exp "
                    "FROM us_option_chain_eod WHERE underlying = ? AND trade_date=(SELECT max(trade_date) FROM us_option_chain_eod WHERE underlying=?) ORDER BY exp ASC",
                    [sym, sym],
                )
                return current_listings([{"expiration":str(row["exp"])[:10]} for row in rows],today_ny)
            except Exception:
                pass
        return current_listings([m.model_dump() for m in metas], today_ny)

    items = redis_rt.single_flight(
        f"pgc:us:expirations:{sym}",
        _load_exps,
        ttl_seconds=120.0,
        cache_predicate=bool,
    )
    return {"underlying": sym, "expirations": current_listings(items or [],today_ny)}


def get_us_option_chain(
    db: DuckDBClient,
    underlying: str,
    *,
    expiration: str | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """Resolve option chain for `underlying` and `expiration` (honest unavailable when unconfigured/empty)."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)
    has_key = cfg.has_massive_api_key()
    fail_reason = "upstream_unavailable" if has_key else "missing_api_key"

    if expiration is not None and expiration.strip():
        target_exp = validate_expiration_date(expiration)
    else:
        exps = get_us_expirations(db, sym, settings=cfg, rt=redis_rt, us_db=olap)["expirations"]
        target_exp = str(exps[0]["expiration"]) if exps else ""

    if target_exp and not listing_day(date.fromisoformat(target_exp)):
        raise HTTPException(status_code=422, detail="该日不是股票或基金期权交易日，请重新核对合约日期")
    if not target_exp:
        return {
            "underlying": sym,
            "expiration": "",
            "spot_price": 0.0,
            "as_of": "",
            "is_delayed": False,
            "delay_minutes": 0,
            "source_mode": "unavailable",
            "unavailable_reason": fail_reason,
            "calls": [],
            "puts": [],
            "contracts": [],
        }

    def _load_chain() -> dict[str, Any]:
        snap: UsOptionChainSnapshot | None = None
        if has_key:
            try:
                snap = get_massive_adapter(cfg).get_option_chain(sym, target_exp)
            except MassiveError:
                snap = None
        if snap is None or (not snap.calls and not snap.puts):
            snap = _load_chain_from_us_db(olap, sym, target_exp)
        if snap is None or (not snap.calls and not snap.puts):
            return {
                "underlying": sym,
                "expiration": target_exp,
                "spot_price": 0.0,
                "as_of": "",
                "is_delayed": False,
                "delay_minutes": 0,
                "source_mode": "unavailable",
                "unavailable_reason": fail_reason,
                "calls": [],
                "puts": [],
                "contracts": [],
            }

        return snap.model_dump()

    raw = redis_rt.single_flight(
        us_chain_key(sym, target_exp),
        _load_chain,
        ttl_seconds=60.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("source_mode") != "unavailable"),
    )
    # Worker snapshots and direct loads must have the same contract identity and null handling.
    return observations.chain(raw, sym, target_exp)


def get_us_gex_structure(
    db: DuckDBClient,
    underlying: str,
    *,
    expiration: str | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """Compute Call/Put Wall, Zero Gamma Flip, Max Pain & strike GEX profile (zero-safe when unavailable)."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    if expiration is not None and expiration.strip():
        target_exp = validate_expiration_date(expiration)
    else:
        target_exp = None

    chain = get_us_option_chain(db, sym, expiration=target_exp, settings=cfg, rt=redis_rt, us_db=us_db)
    if not chain.get("snapshot_id"):
        return observations.structure(chain)
    cache_key = f"{us_structure_key(sym)}:observed:{chain['snapshot_id']}"

    def _compute() -> dict[str, Any]:
        return observations.structure(chain)

    return redis_rt.single_flight(
        cache_key,
        _compute,
        ttl_seconds=60.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("source_mode") != "unavailable"),
    )
