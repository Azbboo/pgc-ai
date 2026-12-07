"""US Market Data & Options Chain Service (3-Tier Single-Flight Resolution)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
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
from app.domains.us_options.baseline_fixtures import get_ny_session_dict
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
from app.utils.math_safe import safe_float, safe_pct_change

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INDEX_ALLOWLIST = frozenset({"VIX", "SPY", "QQQ", "IWM"})


def _trade_date_to_ms(raw_td: Any) -> int:
    try:
        d_obj = date.fromisoformat(str(raw_td)[:10])
        dt = datetime(d_obj.year, d_obj.month, d_obj.day, 21, 0, tzinfo=UTC)
        return int(dt.timestamp() * 1000)
    except Exception:
        return int(datetime.now(UTC).timestamp() * 1000)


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
            timestamp_et=f"{str(r['trade_date'])[:10]} 16:00:00",
            updated_ts_ms=_trade_date_to_ms(r.get("trade_date")),
            is_delayed=True,
            delay_minutes=15,
            source_mode="starter_delayed",
            session=str(sess["session"]),
        )
    except Exception:
        return None


def _aggregate_us_daily_to_weekly(daily_bars: list[UsBar], limit: int) -> list[UsBar]:
    buckets: dict[tuple[int, int], list[UsBar]] = {}
    for b in daily_bars:
        try:
            d_obj = date.fromisoformat(str(b.timestamp)[:10])
        except ValueError:
            continue
        iso = d_obj.isocalendar()
        buckets.setdefault((int(iso.year), int(iso.week)), []).append(b)
    out: list[UsBar] = []
    for key in sorted(buckets.keys()):
        grp = buckets[key]
        out.append(
            UsBar(
                timestamp=str(grp[-1].timestamp)[:10],
                open=grp[0].open,
                high=max(x.high for x in grp),
                low=min(x.low for x in grp),
                close=grp[-1].close,
                volume=sum(x.volume for x in grp),
                vwap=grp[-1].vwap,
                transactions=sum(x.transactions for x in grp),
            )
        )
    return out[-limit:]


def _load_bars_from_us_db(us_db: UsDuckDBClient | None, sym: str, period: str, limit: int) -> list[UsBar]:
    if us_db is None:
        return []
    p_norm = period.strip().lower()
    try:
        if p_norm in ("intraday", "5m"):
            rows = us_db.fetchall_dicts(
                "SELECT bar_ts, open, high, low, close, volume, vwap "
                "FROM us_underlying_intraday WHERE symbol = ? ORDER BY bar_ts DESC LIMIT ?",
                [sym, limit],
            )
            return [
                UsBar(
                    timestamp=str(r["bar_ts"]).replace("T", " ")[:19],
                    open=safe_float(r.get("open"), 0.0),
                    high=safe_float(r.get("high"), 0.0),
                    low=safe_float(r.get("low"), 0.0),
                    close=safe_float(r.get("close"), 0.0),
                    volume=int(safe_float(r.get("volume"), 0)),
                    vwap=safe_float(r.get("vwap"), 0.0) or None,
                )
                for r in reversed(rows)
                if safe_float(r.get("close"), 0.0) > 0
            ]

        fetch_lim = limit * 6 if p_norm in ("week", "weekly", "1w") else limit
        rows = us_db.fetchall_dicts(
            "SELECT trade_date, open, high, low, close, volume, vwap, transactions "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT ?",
            [sym, fetch_lim],
        )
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
            if safe_float(r.get("close"), 0.0) > 0
        ]
        if p_norm in ("week", "weekly", "1w"):
            return _aggregate_us_daily_to_weekly(bars, limit)
        return bars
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

    if quote_data.get("source_mode") == "unavailable" and bars_data:
        last_bar = bars_data[-1]
        c_px = safe_float(last_bar.get("close"), 0.0)
        p_px = safe_float(last_bar.get("open"), c_px)
        if c_px > 0:
            quote_data = {
                **quote_data,
                "price": round(c_px, 4),
                "prev_close": round(p_px, 4),
                "change": round(c_px - p_px, 4),
                "pct_chg": safe_pct_change(c_px, p_px, 0.0),
                "source_mode": "starter_delayed",
                "is_delayed": True,
                "delay_minutes": 15,
                "unavailable_reason": None,
            }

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
    us_db: UsDuckDBClient | None = None,
) -> dict[str, Any]:
    """List option expirations (`0DTE` / weekly / monthly) for an enabled US underlying."""
    sym, _ = validate_pool_symbol(db, underlying)
    cfg = settings or get_settings()
    redis_rt = rt or get_redis_runtime(cfg)
    olap = us_db or get_us_duckdb(cfg)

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
                    "FROM us_option_chain_eod WHERE underlying = ? ORDER BY exp ASC",
                    [sym],
                )
                today_ny = date.fromisoformat(str(get_ny_session_dict().get("et_time_str") or "")[:10])
                for r in rows:
                    exp_str = str(r["exp"])[:10]
                    dte = max(0, (date.fromisoformat(exp_str) - today_ny).days)
                    metas.append(UsExpirationMeta(expiration=exp_str, dte=dte, is_0dte=(dte == 0)))
            except Exception:
                pass
        out: list[dict[str, Any]] = []
        for m in metas:
            cycle = "0DTE" if m.is_0dte else ("MONTHLY" if m.is_monthly else "WEEKLY")
            out.append({**m.model_dump(), "cycle_type": cycle})
        return out

    items = redis_rt.single_flight(
        f"pgc:us:expirations:{sym}",
        _load_exps,
        ttl_seconds=120.0,
        cache_predicate=bool,
    )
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
                if snap.spot_price <= 0:
                    q = get_us_quote_and_bars(db, sym, settings=cfg, rt=redis_rt, us_db=olap)
                    snap = snap.model_copy(update={"spot_price": safe_float(q.get("price"), 0.0)})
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
            "unavailable_reason": None,
            "calls": calls,
            "puts": puts,
            "contracts": contracts,
        }

    return redis_rt.single_flight(
        us_chain_key(sym, target_exp),
        _load_chain,
        ttl_seconds=60.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("source_mode") != "unavailable"),
    )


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

    cache_key = us_structure_key(sym) if target_exp is None else f"{us_structure_key(sym)}:{target_exp}"

    def _compute() -> dict[str, Any]:
        chain = get_us_option_chain(db, sym, expiration=target_exp, settings=cfg, rt=redis_rt, us_db=us_db)
        spot = safe_float(chain.get("spot_price"), 0.0)
        all_contracts = [*chain.get("calls", []), *chain.get("puts", [])]
        if chain.get("source_mode") == "unavailable" or spot <= 0 or not all_contracts:
            return {
                "underlying": sym,
                "expiration": chain.get("expiration") or None,
                "spot": 0.0,
                "spot_price": 0.0,
                "per_strike": [],
                "total_net_gex": 0.0,
                "zero_gamma_flip": None,
                "call_wall": None,
                "put_wall": None,
                "max_pain": None,
                "total_call_oi": 0,
                "total_put_oi": 0,
                "is_delayed": False,
                "delay_minutes": 0,
                "source_mode": "unavailable",
                "unavailable_reason": chain.get("unavailable_reason") or "missing_api_key",
            }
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
            "unavailable_reason": None,
        }

    return redis_rt.single_flight(
        cache_key,
        _compute,
        ttl_seconds=60.0,
        cache_predicate=lambda v: bool(isinstance(v, dict) and v.get("source_mode") != "unavailable"),
    )
