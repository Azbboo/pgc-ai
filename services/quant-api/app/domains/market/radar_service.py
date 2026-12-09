"""Real index history, 09:25 auction scanner & limit-up radar service."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter, normalize_limit_pool_rows
from app.domains.market.auction_strength import compute_auction_strength
from app.domains.market.directory_service import (
    fmt_hhmm,
    fmt_iso_date,
    get_latest_real_trade_date,
    normalize_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

_AUCTION_MAP_TTL_SECONDS = 60.0
_AUCTION_WINDOW_TTL_SECONDS = 15.0


def _current_auction_cache_ttl() -> float:
    """Use 15s TTL during CN A-share 09:15~09:27 call-auction window, 60s otherwise."""
    cn_now = datetime.fromtimestamp(datetime.now(UTC).timestamp() + 8 * 3600, tz=UTC)
    if cn_now.weekday() < 5:
        hhmm = cn_now.hour * 60 + cn_now.minute
        if 9 * 60 + 15 <= hhmm <= 9 * 60 + 27:
            return _AUCTION_WINDOW_TTL_SECONDS
    return _AUCTION_MAP_TTL_SECONDS


def get_real_index_history(db: DuckDBClient, days: int = 60, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Fetch 20/60/120+ days of REAL index history (上证 / 创业板 / 科创50) from MeoZ `indexdaily`."""
    cfg = settings or get_settings()
    if cfg.has_meoz_api_key():
        anchor_td = get_latest_real_trade_date(cfg)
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
                if len(iso) != 10:
                    continue
                entry = by_date.setdefault(
                    iso,
                    {"iso": iso, "d": iso[5:], "shClose": 0.0, "shPct": 0.0, "cyPct": 0.0, "kcPct": 0.0, "amtYi": 0.0},
                )
                sym = str(r.get("code") or r.get("symbol") or "")
                c = safe_float(r.get("close"), 0.0)
                pre = safe_float(r.get("pre_close"), c)
                pct = safe_float(r.get("pct_chg"), safe_pct_change(c, pre))
                amt = safe_float(r.get("amount"), 0.0)
                if "000001" in sym:
                    entry["shClose"] = round(c, 2)
                    entry["shPct"] = round(pct, 2)
                    # Live day returns 元 (~9e11), historical days return 千元 (~6e8)
                    if amt >= 1e10:
                        entry["amtYi"] = round(amt / 1e8, 1)
                    elif amt >= 1e6:
                        entry["amtYi"] = round(amt / 1e5, 1)
                    else:
                        entry["amtYi"] = round(amt, 1)
                elif "399006" in sym:
                    entry["cyPct"] = round(pct, 2)
                elif "000688" in sym:
                    entry["kcPct"] = round(pct, 2)
            ordered = [by_date[k] for k in sorted(by_date.keys())][-days:]
            if ordered:
                return ordered
        except MeoZError:
            pass
        finally:
            adapter.close()

    # Fallback to DuckDB market_pulse_daily
    rows = db.fetchall_dicts(
        "SELECT trade_date AS iso, mmdd_label AS d, sh_close AS shClose, sh_pct AS shPct, cy_pct AS cyPct, kc50_pct AS kcPct, turnover_yi AS amtYi FROM market_pulse_daily ORDER BY trade_date ASC"
    )
    return [{**r, "iso": str(r["iso"])} for r in rows[-days:]]


def _fetch_remote_auction_map(cfg: Settings) -> dict[str, dict[str, Any]]:
    """Fetch & Redis-cache full-market 09:25 real call-auction map from MeoZ `daily_auc`."""
    if not cfg.has_meoz_api_key():
        return {}
    td_compact = get_latest_real_trade_date(cfg).replace("-", "")
    ttl = _current_auction_cache_ttl()

    def _loader() -> dict[str, dict[str, Any]]:
        adapter = get_meoz_adapter(cfg)
        try:
            rows = adapter.query(
                "daily_auc",
                fields=(
                    "tradedate,symbol,name,m_price,auc_pct_chg,auc_amt,"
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
            m_price = safe_float(r.get("m_price"), 0.0)
            if m_price <= 0:
                continue
            sym = normalize_symbol(str(r.get("symbol") or "")).upper()
            if not sym:
                continue
            name = str(r.get("name") or sym)
            auc_pct = round(safe_float(r.get("auc_pct_chg"), 0.0), 2)
            auc_amt_yi = round(safe_float(r.get("auc_amt"), 0.0) / 1e8, 3)
            raw_vr = r.get("auc_to_pre_auc_vol_ratio")
            if raw_vr is None:
                raw_vr = r.get("auc_vol_ratio")
            auc_vol_ratio = round(safe_float(raw_vr, 1.0), 2)
            raw_pv = r.get("auc_to_pre_vol_pct")
            auc_prev_vol_pct = round(safe_float(raw_pv, 0.0), 2) if raw_pv is not None else None
            raw_ob = r.get("open_bid_pct")
            open_bid_pct = round(safe_float(raw_ob, 0.0), 2) if raw_ob is not None else None

            res = compute_auction_strength(
                auc_pct=auc_pct,
                auc_amt_yi=auc_amt_yi,
                auc_vol_ratio=auc_vol_ratio,
                auc_to_pre_vol_pct=auc_prev_vol_pct,
                open_bid_pct=open_bid_pct,
            )
            auc_map[sym] = {
                "symbol": sym,
                "name": name,
                "matchPrice": round(m_price, 2),
                "aucPct": auc_pct,
                "aucAmtYi": round(auc_amt_yi, 2),
                "aucVolRatio": auc_vol_ratio,
                "aucPrevVolPct": auc_prev_vol_pct,
                "aucStrength": res.score,
                "aucTone": res.tone,
                "signal": res.signal,
            }
        return auc_map

    res = get_redis_runtime(cfg).single_flight(
        f"pgc:market:auction_map:{td_compact}",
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
    """Return full-market (or subset) call-auction metrics + unified 0~100 strength score.

    Uses live MeoZ `daily_auc` (60s TTL cache) when configured; falls back cleanly to local
    `screener_daily_snapshot` / `daily_quotes` opening gap when offline or in unit tests.
    """
    cfg = settings or get_settings()
    remote_map = _fetch_remote_auction_map(cfg)
    if remote_map:
        if symbols is None:
            return remote_map
        want = {normalize_symbol(s).upper() for s in symbols if s}
        return {k: v for k, v in remote_map.items() if k in want}

    # Offline / test fallback using real opening gap (open vs prev_close) from DuckDB
    sym_filter_set = {normalize_symbol(s).upper() for s in symbols if s} if symbols is not None else None

    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    rows: list[dict[str, Any]] = []
    if snap_td is not None:
        if sym_filter_set:
            placeholders = ",".join(["?"] * len(sym_filter_set))
            rows = db.fetchall_dicts(
                f"""
                SELECT symbol, name, open, prev_close, amount_yi AS turnover_yi, 1.0 AS vol_mult_5d
                FROM screener_daily_snapshot
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [str(snap_td), *sorted(sym_filter_set)],
            )
        else:
            rows = db.fetchall_dicts(
                """
                SELECT symbol, name, open, prev_close, amount_yi AS turnover_yi, 1.0 AS vol_mult_5d
                FROM screener_daily_snapshot
                WHERE trade_date = ?
                ORDER BY amount_yi DESC
                LIMIT 80
                """,
                [str(snap_td)],
            )
    else:
        latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
        if latest_td is None:
            return {}
        if sym_filter_set:
            placeholders = ",".join(["?"] * len(sym_filter_set))
            rows = db.fetchall_dicts(
                f"""
                SELECT symbol, name, open, prev_close, turnover_yi, vol_mult_5d
                FROM daily_quotes
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [str(latest_td), *sorted(sym_filter_set)],
            )
        else:
            rows = db.fetchall_dicts(
                """
                SELECT symbol, name, open, prev_close, turnover_yi, vol_mult_5d
                FROM daily_quotes
                WHERE trade_date = ?
                ORDER BY turnover_yi DESC
                LIMIT 40
                """,
                [str(latest_td)],
            )

    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        open_px = safe_float(r.get("open"), 0.0)
        pre_px = safe_float(r.get("prev_close"), 0.0)
        if open_px <= 0:
            continue
        sym = normalize_symbol(str(r.get("symbol") or "")).upper()
        if not sym:
            continue
        auc_pct = round(safe_pct_change(open_px, pre_px, 0.0), 2) if pre_px > 0 else 0.0
        auc_amt_yi = round(max(0.0, safe_float(r.get("turnover_yi"), 0.0)) * 0.06, 2)
        auc_vol_ratio = round(max(0.1, safe_float(r.get("vol_mult_5d"), 1.0)), 2)
        res = compute_auction_strength(
            auc_pct=auc_pct,
            auc_amt_yi=auc_amt_yi,
            auc_vol_ratio=auc_vol_ratio,
        )
        out[sym] = {
            "symbol": sym,
            "name": str(r.get("name") or sym),
            "matchPrice": round(open_px, 2),
            "aucPct": auc_pct,
            "aucAmtYi": auc_amt_yi,
            "aucVolRatio": auc_vol_ratio,
            "aucPrevVolPct": None,
            "aucStrength": res.score,
            "aucTone": res.tone,
            "signal": res.signal,
        }
    return out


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
        td_compact = get_latest_real_trade_date(cfg).replace("-", "")
        adapter = get_meoz_adapter(cfg)
        try:
            raw_rows = adapter.query(
                "limit_pool",
                fields="tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
                params={"tradedate": td_compact, "type": ["u", "d", "ub"]},
                task_id="real-limit-radar",
            )
            rows = normalize_limit_pool_rows(raw_rows)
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
                        "boards": int(safe_float(r.get("limit_times"), 1)),
                        "sealTime": fmt_hhmm(str(r.get("first_time") or "")) or "—",
                        "sealAmtYi": round(safe_float(r.get("fd_amount"), 0.0) / 1e8, 2),
                        "openTimes": int(safe_float(r.get("open_times"), 0)),
                        "price": round(safe_float(r.get("close"), 0.0), 2),
                        "pctChg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                        "tag": (
                            "炸板警示"
                            if r.get("is_break")
                            else (
                                "跌停"
                                if str(r.get("type", "")).lower() == "d"
                                else ("换手回封" if int(safe_float(r.get("open_times"), 0)) > 0 else "早盘封死")
                            )
                        ),
                    }
                    for r in ranked
                ]
        except MeoZError:
            pass
        finally:
            adapter.close()

    # Offline / pytest fallback using DuckDB tables when no MEOZ_API_KEY
    latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM echelon_ladder_daily")
    if not latest_td:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT symbol, name, board_count, seal_time, seal_amount_yi, pct_chg, promotion_status
        FROM echelon_ladder_daily
        WHERE trade_date = ?
        ORDER BY board_count DESC, pct_chg DESC
        LIMIT 15
        """,
        [str(latest_td)],
    )
    return [
        {
            "symbol": str(r["symbol"]),
            "name": str(r["name"]),
            "boards": int(r.get("board_count") or 0),
            "sealTime": fmt_hhmm(str(r.get("seal_time") or "")) or "—",
            "sealAmtYi": round(safe_float(r.get("seal_amount_yi"), 0.0), 2),
            "openTimes": 1 if r.get("promotion_status") == "BROKEN" else 0,
            "price": 0.0,
            "pctChg": round(safe_float(r.get("pct_chg"), 0.0), 2),
            "tag": "炸板警示" if r.get("promotion_status") in ("BROKEN", "ELIMINATED") else "早盘封死",
        }
        for r in rows
    ]
