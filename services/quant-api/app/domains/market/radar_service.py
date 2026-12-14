"""Real index history, 09:25 auction scanner & limit-up radar service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter, normalize_limit_pool_rows
from app.domains.market import completed
from app.domains.market.auction_strength import compute_auction_strength
from app.domains.market.directory_service import (
    fmt_hhmm,
    fmt_iso_date,
    get_latest_real_trade_date,
    normalize_symbol,
)
from app.domains.market.pulse_fields import INDEX_KEYS, local_pulses, observed
from app.domains.market.sessions import now_cn, opening_limit, session_day
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import has_match, session_symbol, value_of
from app.utils.math_safe import safe_float, safe_pct_change

_AUCTION_MAP_TTL_SECONDS = 60.0
_AUCTION_WINDOW_TTL_SECONDS = 15.0


def _current_auction_cache_ttl() -> float:
    """Use 15s TTL during CN A-share 09:15~09:27 call-auction window, 60s otherwise."""
    cn_now = now_cn()
    if session_day(cn_now.date()):
        hhmm = cn_now.hour * 60 + cn_now.minute
        if 9 * 60 + 15 <= hhmm <= 9 * 60 + 27:
            return _AUCTION_WINDOW_TTL_SECONDS
    return _AUCTION_MAP_TTL_SECONDS


def get_real_index_history(
    db: DuckDBClient, days: int = 60, settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Fetch 20/60/120+ days of REAL index history (上证 / 创业板 / 科创50) from MeoZ `indexdaily`."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        anchor_td = get_latest_real_trade_date(cfg)
        if not anchor_td:
            return [_index_payload(p) for p in local_pulses(db, days)]
        start_str = (date.fromisoformat(anchor_td) - timedelta(days=int(days * 1.65))).strftime("%Y%m%d")
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "indexdaily",
                fields="symbol,code,name,tradedate,open,high,low,close,pre_close,pct_chg,amount",
                params={"symbols": "000001.SH,399006.SZ,000688.SH", "startdate": start_str},
                task_id=f"idx-hist-{days}",
            )
            by_date: dict[str, dict[str, Any]] = {}
            for r in rows:
                iso = fmt_iso_date(str(r.get("tradedate") or ""))
                if not _in_session(iso, anchor_td):
                    continue
                entry = by_date.setdefault(
                    iso,
                    {
                        "iso": iso,
                        "d": iso[5:],
                        "shClose": None,
                        "shPct": None,
                        "cyPct": None,
                        "kcPct": None,
                        "amtYi": None,
                    },
                )
                sym = str(r.get("code") or r.get("symbol") or "")
                c = safe_float(r.get("close"), 0.0)
                pre = safe_float(r.get("pre_close"), 0.0)
                pct = observed(r.get("pct_chg"), safe_pct_change(c, pre) if c > 0 and pre > 0 else None)
                amt = safe_float(r.get("amount"), 0.0)
                if "000001" in sym:
                    entry["shClose"] = round(c, 2) if c > 0 else None
                    entry["shPct"] = round(pct, 2) if pct is not None else None
                    # Live day returns 元 (~9e11), historical days return 千元 (~6e8)
                    if amt >= 1e10:
                        entry["amtYi"] = round(amt / 1e8, 1)
                    elif amt >= 1e6:
                        entry["amtYi"] = round(amt / 1e5, 1)
                    elif amt > 0:
                        entry["amtYi"] = round(amt, 1)
                elif "399006" in sym:
                    entry["cyPct"] = round(pct, 2) if pct is not None else None
                elif "000688" in sym:
                    entry["kcPct"] = round(pct, 2) if pct is not None else None
            ordered = [by_date[k] for k in sorted(by_date.keys())][-days:]
            if ordered:
                return [_index_payload(item) for item in ordered]
        except MeoZError:
            pass
        finally:
            adapter.close()

    return [_index_payload(item) for item in local_pulses(db, days)]


def _index_payload(item: dict[str, Any]) -> dict[str, Any]:
    keys = (*INDEX_KEYS, "amtYi")
    return {
        "iso": item["iso"],
        "d": item["d"],
        **{key: item.get(key) or 0.0 for key in keys},
        "missingFields": [key for key in keys if item.get(key) is None],
    }


def _in_session(raw: str, upper: str) -> bool:
    try:
        return raw <= upper and session_day(date.fromisoformat(raw))
    except ValueError:
        return False


def _auction_mark(row: dict[str, Any], symbol: str, day: str) -> dict[str, Any] | None:
    if not has_match(row):
        return None
    primary = row.get("auc_to_pre_auc_vol_ratio")
    ratio = value_of(row.get("auc_vol_ratio") if primary is None or primary == 0 else primary)
    if ratio is None or ratio <= 0 or round(ratio, 2) <= 0:
        return None
    price = round(float(row["m_price"]), 2)
    amount = round(float(row["auc_amt"]) / 1e8, 3)
    if price <= 0 or amount <= 0:
        return None
    pct = round(float(row["auc_pct_chg"]), 2)
    prev = value_of(row.get("auc_to_pre_vol_pct"))
    order = value_of(row.get("open_bid_pct"))
    score = compute_auction_strength(
        auc_pct=pct,
        auc_amt_yi=amount,
        auc_vol_ratio=ratio,
        auc_to_pre_vol_pct=prev,
        open_bid_pct=order,
    )
    return {
        "symbol": symbol,
        "name": row.get("name") or symbol,
        "tradeDate": day,
        "matchPrice": price,
        "aucPct": pct,
        "aucAmtYi": amount,
        "aucVolRatio": round(ratio, 2),
        "aucPrevVolPct": prev,
        "aucStrength": score.score,
        "aucTone": score.tone,
        "signal": score.signal,
    }


def _fetch_remote_auction_map(cfg: Settings) -> dict[str, dict[str, Any]]:
    """Fetch & Redis-cache full-market 09:25 real call-auction map from MeoZ `daily_auc`."""
    if not cfg.has_meoz_api_key():
        return {}
    now = now_cn()
    anchor = get_latest_real_trade_date(cfg)
    if not _in_session(anchor, opening_limit(now).isoformat()) or (
        session_day(now.date()) and anchor != now.date().isoformat()
    ):
        return {}
    td_compact = anchor.replace("-", "")
    ttl = _current_auction_cache_ttl()

    def _loader() -> dict[str, dict[str, Any]]:
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "daily_auc",
                fields=(
                    "tradedate,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,"
                    "auc_vol_ratio,auc_to_pre_auc_vol_ratio,auc_to_pre_vol_pct,open_bid_pct"
                ),
                params={"tradedate": td_compact},
                task_id=f"real-auc-map-{td_compact}",
            )
        except MeoZError:
            rows = []
        finally:
            adapter.close()

        if not rows:
            return {}

        auc_map: dict[str, dict[str, Any]] = {}
        for r in rows:
            sym = session_symbol(r, anchor)
            if sym and (mark := _auction_mark(r, sym, anchor)):
                auc_map[sym] = mark
        return auc_map

    res = get_redis_runtime(cfg).single_flight(
        f"pgc:market:auction_map:v3:{td_compact}",
        _loader,
        ttl_seconds=ttl,
        cache_predicate=bool,
    )
    return res if isinstance(res, dict) else {}


def get_market_auction_map(
    db: DuckDBClient,
    symbols: list[str] | None = None,
    settings: Settings | None = None,
) -> dict[str, dict[str, Any]]:
    """Use observed auction records only. Never infer the auction from a full day bar."""
    cfg = settings or get_settings()
    now = now_cn()
    if session_day(now.date()) and opening_limit(now) < now.date():
        return {}
    remote_map = _fetch_remote_auction_map(cfg)
    if remote_map:
        if symbols is None:
            return remote_map
        want = {normalize_symbol(s).upper() for s in symbols if s}
        return {k: v for k, v in remote_map.items() if k in want}

    if symbols is not None and not symbols:
        return {}
    latest = completed.latest(db, now)
    day = completed.latest_from(db, "daily_auction", until_day=opening_limit(now))
    if (
        not day
        or (latest and str(day) < str(latest))
        or (session_day(now.date()) and str(day) != now.date().isoformat())
    ):
        return {}
    trade_date = str(day)[:10]
    return auction_map_for_day(db, trade_date, symbols)


def auction_map_for_day(
    db: DuckDBClient, trade_date: str, symbols: list[str] | None = None
) -> dict[str, dict[str, Any]]:
    day = date.fromisoformat(trade_date)
    if day > opening_limit(now_cn()) or not session_day(day):
        return {}
    params = [trade_date]
    where = ""
    if symbols is not None:
        normalized = sorted({normalize_symbol(s).upper() for s in symbols if s})
        if not normalized:
            return {}
        where = " AND symbol IN (" + ",".join("?" for _ in normalized) + ")"
        params.extend(normalized)
    rows = db.fetchall_dicts(
        """
        SELECT symbol, name, m_price, auc_pct_chg, auc_amt,
               auc_vol, auc_to_pre_auc_vol_ratio, auc_vol_ratio,
               auc_to_pre_vol_pct, open_bid_pct
        FROM daily_auction
        WHERE trade_date = ? AND m_price > 0 AND auc_amt > 0 AND auc_vol>0 AND auc_pct_chg IS NOT NULL
        """
        + where,
        params,
    )
    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        if mark := _auction_mark(r, sym, trade_date):
            result[sym] = mark
    return result


def get_auction_scan(db: DuckDBClient, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Real 09:15-09:25 Call-Auction Scanner ranked by unified 0~100 auction strength within liquid names."""
    auc_map = get_market_auction_map(db, symbols=None, settings=settings)
    if not auc_map:
        return []
    clean = [
        item
        for item in auc_map.values()
        if item["matchPrice"] > 0 and "ST" not in str(item.get("name", "")).upper()
    ]
    # Focus on active-liquidity pool (top 80 by auction turnover) then rank by auction strength DESC
    liquid_pool = sorted(clean, key=lambda r: safe_float(r.get("aucAmtYi"), 0.0), reverse=True)[:80]
    ranked = sorted(
        liquid_pool,
        key=lambda r: (
            int(r.get("aucStrength") or 0),
            safe_float(r.get("aucPct"), 0.0),
            safe_float(r.get("aucAmtYi"), 0.0),
        ),
        reverse=True,
    )[:25]
    return ranked


def get_limit_radar(db: DuckDBClient, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Real Limit-Up / Break / Re-seal Radar from MeoZ `limit_pool` (426+ real stocks)."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        anchor = get_latest_real_trade_date(cfg)
        if not anchor:
            return []
        td_compact = anchor.replace("-", "")
        adapter = get_meoz_adapter(cfg)
        try:
            raw_rows = adapter.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": td_compact, "type": ["u", "d", "ub"]},
                task_id="real-limit-radar",
            )
            rows = normalize_limit_pool_rows([r for r in raw_rows if session_symbol(r, anchor)])
            if rows:
                non_st = [r for r in rows if "ST" not in str(r.get("name", "")).upper()]
                ranked = sorted(
                    non_st,
                    key=lambda r: (
                        0 if str(r.get("type", "u")) == "u" and not r.get("is_break") else 1,
                        -int(safe_float(r.get("limit_times"), 0)),
                        -safe_float(r.get("fd_amount"), 0.0),
                    ),
                )[:36]
                return [
                    {
                        "symbol": normalize_symbol(str(r.get("symbol", ""))),
                        "name": str(r.get("name") or r.get("symbol")),
                        "tradeDate": fmt_iso_date(td_compact),
                        "boards": int(safe_float(r.get("limit_times")))
                        if r.get("type") == "u" and not r.get("is_break")
                        else 0,
                        "sealTime": fmt_hhmm(str(r.get("first_time") or "")) or "—",
                        "sealAmtYi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                        "openTimes": int(safe_float(r.get("open_times"), 0)),
                        "price": round(safe_float(r.get("close")), 2)
                        if observed(r.get("close"), positive=True) is not None
                        else None,
                        "pctChg": round(safe_float(r.get("pct_chg")), 2)
                        if observed(r.get("pct_chg")) is not None
                        else None,
                        "tag": (
                            "炸板警示"
                            if r.get("is_break")
                            else (
                                "跌停"
                                if str(r.get("type", "")).lower() == "d"
                                else ("换手回封" if int(safe_float(r.get("open_times"), 0)) > 0 else "封板")
                            )
                        ),
                    }
                    for r in ranked
                ]
        except MeoZError:
            pass
        finally:
            adapter.close()

    # A board snapshot supplies status and seal metrics only. Prefer the same
    # trading day's daily quotes for price and change, matching the main chart.
    latest_td = completed.latest_from(db, "limit_pool_history")
    if not latest_td:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT lp.symbol, lp.name, lp.limit_times, lp.first_time, lp.fd_amount_yi,
               lp.open_times, lp.is_break,
               CASE WHEN s.close > 0 THEN s.close ELSE lp.close END AS price,
               CASE WHEN s.close > 0 AND s.prev_close > 0
                    THEN (s.close / s.prev_close - 1) * 100
                    ELSE COALESCE(s.pct_chg, lp.pct_chg) END AS pct_chg
        FROM limit_pool_history lp
        LEFT JOIN screener_daily_snapshot s ON lp.trade_date = s.trade_date AND lp.symbol = s.symbol
        WHERE lp.trade_date = ? AND lp.limit_type IN ('u','ub') AND UPPER(lp.name) NOT LIKE '%ST%'
        ORDER BY lp.is_break, lp.limit_times DESC, lp.fd_amount_yi DESC, lp.symbol
        LIMIT 36
        """,
        [str(latest_td)],
    )
    return [
        {
            "symbol": str(r["symbol"]),
            "name": str(r["name"]),
            "tradeDate": str(latest_td),
            "boards": int(r["limit_times"] or 0) if not r["is_break"] else 0,
            "sealTime": fmt_hhmm(str(r["first_time"] or "")) or "—",
            "sealAmtYi": round(safe_float(r["fd_amount_yi"]), 2),
            "openTimes": int(r["open_times"] or 0),
            "price": round(safe_float(r["price"]), 2) if safe_float(r["price"]) > 0 else None,
            "pctChg": round(safe_float(r["pct_chg"]), 2) if observed(r["pct_chg"]) is not None else None,
            "tag": "炸板警示" if r["is_break"] else ("换手回封" if r["open_times"] else "封板"),
        }
        for r in rows
    ]
