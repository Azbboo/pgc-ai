"""Read the public hot stock pool without combining OLTP and OLAP in SQL."""

from app.connectors.kol_forum_sources import fetch_tgb_hot_stocks, fetch_ths_hot_stocks
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol


def _collect_hot_target_stocks(
    db: DuckDBClient,
    *,
    max_symbols: int = 55,
    include_live_rankings: bool = False,
) -> list[tuple[str, str]]:
    """Gather high-priority stocks using separate OLAP & OLTP queries (never cross-layer join)."""
    targets: dict[str, str] = {}

    # 1. Hot ranks (OLAP)
    latest_hot = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_hot_ranks")
    if latest_hot:
        for r in db.fetchall_dicts(
            "SELECT symbol, name FROM intel_hot_ranks WHERE trade_date = ? ORDER BY rank_num ASC LIMIT 15",
            [str(latest_hot)[:10]],
        ):
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if sym and sym not in targets:
                targets[sym] = str(r.get("name") or sym.split(".")[0])

    # 2. Latest snapshot strong/active movers (OLAP)
    latest_snap = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if latest_snap:
        for r in db.fetchall_dicts(
            """
            SELECT symbol, name FROM screener_daily_snapshot
            WHERE trade_date = ? AND pct_chg >= 7.0
            ORDER BY amount_yi DESC LIMIT 12
            """,
            [str(latest_snap)[:10]],
        ):
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if sym and sym not in targets:
                targets[sym] = str(r.get("name") or sym.split(".")[0])

    # 3. User watchlists & battle plans (OLTP — separate query)
    oltp_syms: list[str] = []
    for tbl in ("user_watchlists", "user_battle_plan_meta"):
        try:
            for r in db.fetchall_dicts(f"SELECT DISTINCT symbol FROM {tbl} LIMIT 15"):
                sym = normalize_symbol(str(r.get("symbol") or ""))
                if sym and sym not in targets and sym not in oltp_syms:
                    oltp_syms.append(sym)
        except Exception:
            continue

    if oltp_syms:
        placeholders = ", ".join("?" for _ in oltp_syms)
        dir_rows = db.fetchall_dicts(
            f"SELECT symbol, name FROM stock_directory WHERE UPPER(symbol) IN ({placeholders})",
            oltp_syms,
        )
        name_lookup = {str(r["symbol"]).upper(): str(r["name"]) for r in dir_rows}
        for sym in oltp_syms:
            if sym not in targets:
                targets[sym] = name_lookup.get(sym, sym.split(".")[0])

    # 4. External public live hot rankings (10jqka hourly hot + Taoguba 24h notice)
    if include_live_rankings and len(targets) < max_symbols:
        for sym, s_name in [*fetch_ths_hot_stocks(limit=35), *fetch_tgb_hot_stocks(limit=25)]:
            if sym and sym not in targets:
                targets[sym] = s_name
            if len(targets) >= max_symbols:
                break

    return list(targets.items())[: max(1, max_symbols)]
