"""US Market Data & Options Chain Service (3-Tier Single-Flight Resolution)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.connectors.us_market import (
    MassiveError,
    UsBar,
    UsExpirationMeta,
    UsOptionChainSnapshot,
    UsOptionContract,
    UsQuoteSnapshot,
    get_massive_adapter,
)
from app.domains.us_options.baseline_fixtures import (
    build_baseline_bars,
    build_baseline_chain,
    build_baseline_expirations,
    build_baseline_quote,
    get_ny_session_dict,
)
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.engines.us_options.gex_engine import compute_gex_structure
from app.infra.redis_client import (
    RedisRuntime,
    get_redis_runtime,
    us_chain_key,
    us_quote_key,
    us_structure_key,
)
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient, get_us_duckdb
from app.utils.math_safe import safe_float

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INDEX_ALLOWLIST = frozenset({"VIX", "SPY", "QQQ", "IWM"})


def validate_pool_symbol(db: DuckDBClient, raw_symbol: str, *, allow_vix: bool = False) -> tuple[str, dict[str, Any]]:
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
        return sym, {"symbol": "VIX", "name_cn": "恐慌指数", "sector": "波动率指数", "asset_class": "ETF", "enabled": True}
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


def _load_quote_from_us_db(us_db: UsDuckDBClient | None, sym: str) -> UsQuoteSnapshot | None:
    if us_db is None:
        return None
    try:
        rows = us_db.fetchall_dicts(
            "SELECT trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT 2",
            [sym],
        )
        if not rows:
            return None
        r = rows[0]
        close_px = safe_float(r.get("close"), 0.0)
        if close_px <= 0:
            return None
        prev_px = safe_float(r.get("prev_close"), close_px)
        chg = round(close_px - prev_px, 4)
        pct = safe_float(r.get("pct_chg"), 0.0)
        sess = get_ny_session_dict()
        return UsQuoteSnapshot(
            symbol=sym,
            price=close_px,
            prev_close=prev_px,
            change=chg,
            pct_chg=pct,
            volume=int(safe_float(r.get("volume"), 0)),
            timestamp_et=str(sess["et_time_str"]),
            updated_ts_ms=1_764_604_800_000,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
            session=str(sess["session"]),
        )
    except Exception:
        return None


def _load_bars_from_us_db(us_db: UsDuckDBClient | None, sym: str, limit: int) -> list[UsBar]:
    if us_db is None:
        return []
    try:
        rows = us_db.fetchall_dicts(
            "SELECT trade_date, open, high, low, close, volume, vwap, transactions "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT ?",
            [sym, limit],
        )
        if not rows:
            return []
        bars = [
            UsBar(
                timestamp=str(r["trade_date"])[:10],
                open=safe_float(r.get("open"), 0.0),
                high=safe_float(r.get("high"), 0.0),
                low=safe_float(r.get("low"), 0.0),
                close=safe_float(r.get("close"), 0.0),
                volume=int(safe_float(r.get("volume"), 0)),
                vwap=safe_float(r.get("vwap"), 0.0) or None,
                transactions=int(safe_float(r.get("transactions"), 0)),
            )
            for r in reversed(rows)
        ]
        return bars if len(bars) >= 3 else []
    except Exception:
        return []


def _load_chain_from_us_db(us_db: UsDuckDBClient | None, sym: str, expiration: str) -> UsOptionChainSnapshot | None:
    if us_db is None:
        return None
    try:
        rows = us_db.fetchall_dicts(
            "SELECT occ_symbol, underlying, expiration, contract_type, strike, bid, ask, mid, last, "
            "volume, open_interest, implied_volatility, delta, gamma, theta, vega, spot_price, is_delayed "
            "FROM us_option_chain_eod WHERE underlying = ? AND CAST(expiration AS VARCHAR) = ? "
            "AND trade_date = (SELECT MAX(trade_date) FROM us_option_chain_eod WHERE underlying = ?) "
            "ORDER BY strike ASC",
            [sym, expiration, sym],
        )
        if not rows:
            return None
        calls: list[UsOptionContract] = []
        puts: list[UsOptionContract] = []
        spot = safe_float(rows[0].get("spot_price"), 0.0)
        for r in rows:
            ctype = "call" if str(r.get("contract_type") or "").lower() == "call" else "put"
            c = UsOptionContract(
                occ_symbol=str(r["occ_symbol"]),
                underlying=sym,
                expiration=str(r["expiration"])[:10],
                contract_type=ctype,
                strike=safe_float(r.get("strike"), 0.0),
                bid=safe_float(r.get("bid"), 0.0),
                ask=safe_float(r.get("ask"), 0.0),
                mid=safe_float(r.get("mid"), 0.0),
                last=safe_float(r.get("last"), 0.0),
                volume=int(safe_float(r.get("volume"), 0)),
                open_interest=int(safe_float(r.get("open_interest"), 0)),
                implied_volatility=safe_float(r["implied_volatility"], 0.0) if r.get("implied_volatility") is not None else None,
                delta=safe_float(r["delta"], 0.0) if r.get("delta") is not None else None,
                gamma=safe_float(r["gamma"], 0.0) if r.get("gamma") is not None else None,
                theta=safe_float(r["theta"], 0.0) if r.get("theta") is not None else None,
                vega=safe_float(r["vega"], 0.0) if r.get("vega") is not None else None,
                is_delayed=bool(r.get("is_delayed", True)),
                delay_minutes=15 if bool(r.get("is_delayed", True)) else 0,
            )
            (calls if ctype == "call" else puts).append(c)
        return UsOptionChainSnapshot(
            underlying=sym,
            expiration=expiration,
            spot_price=spot,
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
            calls=calls,
            puts=puts,
        )
    except Exception:
        return None


def _contract_to_item(c: UsOptionContract) -> dict[str, Any]:
    d = c.model_dump()
    d["option_type"] = c.contract_type
    d["iv"] = c.implied_volatility
    return d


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
    """Resolve US underlying quote + K-line bars through Redis -> Massive -> US DuckDB -> baseline."""
    sym, meta = validate_pool_symbol(db, symbol, allow_vix=True)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)

    def _load_quote() -> dict[str, Any]:
        if cfg.has_massive_api_key():
            try:
                adapter = get_massive_adapter(cfg)
                q = adapter.get_underlying_quote(sym)
                return q.model_dump()
            except MassiveError:
                pass
        db_q = _load_quote_from_us_db(olap, sym)
        if db_q is not None:
            return db_q.model_dump()
        return build_baseline_quote(sym).model_dump()

    quote_data = redis_rt.single_flight(us_quote_key(sym), _load_quote, ttl_seconds=60.0)

    def _load_bars() -> list[dict[str, Any]]:
        if cfg.has_massive_api_key():
            try:
                adapter = get_massive_adapter(cfg)
                bars = adapter.get_underlying_bars(sym, period=period, limit=limit)
                if bars:
                    return [b.model_dump() for b in bars]
            except MassiveError:
                pass
        if period == "day":
            db_bars = _load_bars_from_us_db(olap, sym, limit)
            if db_bars:
                return [b.model_dump() for b in db_bars]
        return [b.model_dump() for b in build_baseline_bars(sym, period=period, limit=limit)]

    bars_key = f"pgc:us:bars:{sym}:{period}:{limit}"
    bars_data = redis_rt.single_flight(bars_key, _load_bars, ttl_seconds=60.0)

    return {
        **quote_data,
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
) -> dict[str, Any]:
    """List option expirations (`0DTE` / weekly / monthly) for an enabled US underlying."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)

    def _load_exps() -> list[dict[str, Any]]:
        metas: list[UsExpirationMeta] = []
        if cfg.has_massive_api_key():
            try:
                metas = get_massive_adapter(cfg).get_option_expirations(sym)
            except MassiveError:
                metas = []
        if not metas:
            metas = build_baseline_expirations(sym)
        out: list[dict[str, Any]] = []
        for m in metas:
            cycle = "0DTE" if m.is_0dte else ("MONTHLY" if m.is_monthly else "WEEKLY")
            out.append({**m.model_dump(), "cycle_type": cycle})
        return out

    items = redis_rt.single_flight(f"pgc:us:expirations:{sym}", _load_exps, ttl_seconds=120.0)
    return {"underlying": sym, "expirations": items}


def get_us_option_chain(
    db: DuckDBClient,
    underlying: str,
    *,
    expiration: str | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """Resolve option chain for `underlying` and `expiration` (defaults to nearest expiration)."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)

    if expiration is not None and expiration.strip():
        target_exp = validate_expiration_date(expiration)
    else:
        exps = get_us_expirations(db, sym, settings=cfg, rt=redis_rt)["expirations"]
        target_exp = str(exps[0]["expiration"]) if exps else build_baseline_expirations(sym)[0].expiration

    def _load_chain() -> dict[str, Any]:
        snap: UsOptionChainSnapshot | None = None
        if cfg.has_massive_api_key():
            try:
                snap = get_massive_adapter(cfg).get_option_chain(sym, target_exp)
                if snap.spot_price <= 0:
                    q = get_us_quote_and_bars(db, sym, settings=cfg, rt=redis_rt, us_db=olap)
                    snap = snap.model_copy(update={"spot_price": safe_float(q.get("price"), 0.0)})
            except MassiveError:
                snap = None
        if snap is None or (not snap.calls and not snap.puts):
            snap = _load_chain_from_us_db(olap, sym, target_exp)
        if snap is None or (not snap.calls and not snap.puts):
            snap = build_baseline_chain(sym, target_exp)

        calls = [_contract_to_item(c) for c in snap.calls]
        puts = [_contract_to_item(p) for p in snap.puts]
        contracts = sorted([*calls, *puts], key=lambda item: (float(item["strike"]), item["contract_type"]))
        return {
            "underlying": sym,
            "expiration": target_exp,
            "spot_price": round(safe_float(snap.spot_price, 0.0), 4),
            "as_of": snap.as_of,
            "is_delayed": snap.is_delayed,
            "delay_minutes": snap.delay_minutes,
            "source_mode": snap.source_mode,
            "calls": calls,
            "puts": puts,
            "contracts": contracts,
        }

    return redis_rt.single_flight(us_chain_key(sym, target_exp), _load_chain, ttl_seconds=60.0)


def get_us_gex_structure(
    db: DuckDBClient,
    underlying: str,
    *,
    expiration: str | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """Compute Call/Put Wall, Zero Gamma Flip, Max Pain & strike GEX profile."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    if expiration is not None and expiration.strip():
        target_exp = validate_expiration_date(expiration)
    else:
        target_exp = None

    cache_key = us_structure_key(sym) if target_exp is None else f"{us_structure_key(sym)}:{target_exp}"

    def _compute() -> dict[str, Any]:
        chain = get_us_option_chain(db, sym, expiration=target_exp, settings=cfg, rt=redis_rt, us_db=us_db)
        spot = safe_float(chain.get("spot_price"), 0.0)
        all_contracts = [*chain.get("calls", []), *chain.get("puts", [])]
        gex = compute_gex_structure(spot, all_contracts, expiration_filter=chain["expiration"])
        dumped = gex.model_dump()
        return {
            "underlying": sym,
            "expiration": chain["expiration"],
            "spot": dumped["spot"],
            "spot_price": dumped["spot"],
            "per_strike": dumped["per_strike"],
            "total_net_gex": dumped["total_net_gex"],
            "zero_gamma_flip": dumped["zero_gamma_flip"],
            "call_wall": dumped["call_wall"],
            "put_wall": dumped["put_wall"],
            "max_pain": dumped["max_pain"],
            "total_call_oi": dumped["total_call_oi"],
            "total_put_oi": dumped["total_put_oi"],
            "is_delayed": bool(chain.get("is_delayed", True)),
            "delay_minutes": int(chain.get("delay_minutes", 15)),
            "source_mode": str(chain.get("source_mode") or "starter_delayed"),
        }

    return redis_rt.single_flight(cache_key, _compute, ttl_seconds=60.0)
