"""Date-bound membership and quote inputs for the sector engine."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market.industry_history import revisions
from app.domains.market.pulse_fields import observed
from app.domains.sector.archive import read_universe
from app.domains.sector.catalysts import available_news
from app.domains.sector.membership import membership_timeline
from app.domains.sector.super_sectors import SUPER_SECTORS, resolve_super_sector_for_industry
from app.domains.strategy.compact_rows import SectorBarRow, SectorFlowRow, iter_olap_tuple_chunks
from app.infra.snapshot_cache import cached_read
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _industries(pool: dict[str, Any]) -> dict[str, str]:
    """Use the most recent dated assignment for each name. Ignore ambiguous revisions."""
    result: dict[str, tuple[str, str]] = {}
    for item in pool.values():
        day, label = item.get("member_date") or "", item["sector_name"]
        for symbol in item["members"]:
            known = result.get(symbol)
            if not known or day > known[0]:
                result[symbol] = day, label
            elif day == known[0] and label != known[1]:
                result[symbol] = day, ""
    return {s: label for s, (_, label) in result.items()}


def _directories(
    db: DuckDBClient, dates: list[str], projection: bool,
) -> dict[str, dict[str, dict[str, Any]]]:
    """A current directory is not a historical classification. A revision is
    observable only at the first close after the directory timestamp (UTC).
    The explicit static-cohort option is for offline research only.
    """
    events = defaultdict(list)
    for day, symbol, industry in revisions(db, dates[0], dates[-1], projection=projection):
        events[day].append((symbol, industry))
    active: dict[str, str] = {}
    current: dict[str, dict[str, Any]] = {"INDUSTRY": {}, "SUPER": {}}
    result = {}
    sessions = set(dates)
    for day in sorted(sessions | set(events)):
        if events.get(day):
            for symbol, industry in events[day]:
                if not industry or industry == "A股":
                    active.pop(symbol, None)
                else:
                    active[symbol] = industry
            current = {"INDUSTRY": {}, "SUPER": {}}
            supers = {name: resolve_super_sector_for_industry(name) for name in set(active.values())}
            labels = {spec.sector_id: spec.name for spec in SUPER_SECTORS}
            for symbol, industry in active.items():
                parent = supers[industry]
                pid = parent[0] if parent else ""
                current["INDUSTRY"].setdefault(f"IND:{industry}", {
                    "sector_name": industry, "parent_sector_id": pid, "members": set(),
                })["members"].add(symbol)
                if pid:
                    current["SUPER"].setdefault(pid, {
                        "sector_name": labels[pid], "parent_sector_id": pid, "members": set(),
                    })["members"].add(symbol)
        if day in sessions:
            result[day] = current
    return result


def _safe_fetchall(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    try:
        return db.fetchall_dicts(sql, params)
    except Exception:
        return []


@cached_read("sector_inputs", shared_inputs=True)
def _load_sector_inputs_from_db(
    db: DuckDBClient,
    *,
    days: int = 30,
    end_trade_date: str | None = None,
    directory_projection: bool = False,
) -> dict[str, Any]:
    """Load strictly causal OLAP inputs `<= end_trade_date` for resonance calculation."""
    if end_trade_date:
        date_rows = db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            WHERE trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT ?
            """,
            [end_trade_date, max(10, int(days)) + 1],
        )
    else:
        date_rows = db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            ORDER BY trade_date DESC
            LIMIT ?
            """,
            [max(10, int(days)) + 1],
        )
    str_pool: dict[str, str] = {}

    def intern(val: str) -> str:
        return str_pool.setdefault(val, val)

    dates = sorted(intern(str(r["td"])[:10]) for r in date_rows if r.get("td"))
    if not dates:
        return {"dates": []}
    # Keep one extra session for the publication lag, without extending the output window.
    prior_etf_day = dates.pop(0) if len(dates) > max(10, int(days)) else None
    min_td, max_td = dates[0], dates[-1]

    bars_by_date: dict[str, list[Any]] = {d: [] for d in dates}
    bar_amt_by_td_sym: dict[tuple[str, str], float] = {}
    for bar_chunk in iter_olap_tuple_chunks(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name, close, pct_chg, amount_yi
        FROM screener_daily_snapshot
        WHERE trade_date BETWEEN ? AND ? AND isfinite(close) AND close>0 AND isfinite(pct_chg)
        """,
        [min_td, max_td],
    ):
        for td_raw, sym_raw, name_raw, c_v, pct_v, amt_v in bar_chunk:
            td = intern(str(td_raw)[:10])
            if td in bars_by_date:
                sym = intern(str(sym_raw).upper())
                bars_by_date[td].append(
                    SectorBarRow(td, sym, intern(str(name_raw or "")), c_v, pct_v, amt_v)
                )
                bar_amt_by_td_sym[(td, sym)] = safe_float(amt_v, 0.0)

    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name, limit_type, is_break, limit_times
        FROM limit_pool_history
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        limits_by_date.setdefault(intern(str(r["td"])[:10]), {})[intern(str(r["symbol"]).upper())] = r

    capital_flow_by_date: dict[str, dict[str, Any]] = {}
    try:
        for cf_chunk in iter_olap_tuple_chunks(
            db,
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, main_net_yi
            FROM stock_capital_flow_daily
            WHERE trade_date BETWEEN ? AND ?
            """,
            [min_td, max_td],
        ):
            for td_raw, sym_raw, mf_raw in cf_chunk:
                td_s = intern(str(td_raw)[:10])
                sym_u = intern(str(sym_raw).upper())
                amt_u = bar_amt_by_td_sym.get((td_s, sym_u), 0.0)
                mf_val = sanitize_main_net_yi(mf_raw, amt_u)
                capital_flow_by_date.setdefault(td_s, {})[sym_u] = SectorFlowRow(td_s, sym_u, mf_val)
    except Exception:
        pass
    del bar_amt_by_td_sym

    etf_flow_by_date: dict[str, list[dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, etf_symbol, super_sector_id, est_net_inflow_yi
        FROM etf_daily_flow
        WHERE trade_date >= ? AND trade_date < ?
        """,
        [prior_etf_day or min_td, max_td],
    ):
        etf_flow_by_date.setdefault(str(r["td"])[:10], []).append(r)

    def _sanitize_theme_flow(raw_yi: float | None, amt_yi: float, *, fallback_cap_yi: float = 50.0) -> float | None:
        """Self-heal historical undivided RMB flows (<1e5 yuan) stored directly into *_yi columns."""
        if raw_yi is None:
            return None
        if amt_yi > 0 and abs(raw_yi) > amt_yi * 1.05:
            return round(raw_yi / 1e8, 4)
        if amt_yi <= 0 and abs(raw_yi) > fallback_cap_yi:
            return round(raw_yi / 1e8, 4)
        return round(raw_yi, 4)

    theme_flow_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name, mf_net_yi, amount_yi
        FROM theme_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        r["mf_net_yi"] = _sanitize_theme_flow(
            observed(r.get("mf_net_yi")),
            safe_float(r.get("amount_yi"), 0.0),
            fallback_cap_yi=500.0,
        )
        theme_flow_by_date.setdefault(str(r["td"])[:10], {})[str(r["theme_code"])] = r

    # Rolling 72h policy/catalyst counts per SUPER sector from OLAP `intel_catalyst_news`
    catalyst_counts_by_date: dict[str, dict[str, int]] = {}
    for td, records in available_news(db, dates).items():
        hits: Counter[str] = Counter()
        for nr in records:
            if "利空" in str(nr.get("sentiment_tag") or ""):
                continue
            text_blob = str(nr.get("title") or "") + " " + str(nr.get("themes_json") or "")
            for spec in SUPER_SECTORS:
                if any(kw in text_blob for kw in spec.theme_keywords):
                    hits[spec.sector_id] += 1
        catalyst_counts_by_date[td] = dict(hits)

    timelines = {"CONCEPT": membership_timeline(db, dates)}
    fallback = _directories(db, dates, directory_projection)
    for level in ("INDUSTRY", "SUPER"):
        dated = membership_timeline(db, dates, level)
        timelines[level] = {d: dated[d] or fallback[d][level] for d in dates}

    frozen = read_universe(db, max_td)
    if frozen is not None:
        for level in timelines:
            timelines[level][max_td] = {
                code: {**item, "members": set(item["members"])}
                for code, item in frozen.get(level, {}).items()
            }
    by_day = {d: _industries(pool)
              for d, pool in timelines["INDUSTRY"].items()}

    return {
        "dates": dates,
        "industry_map": by_day[max_td],
        "industries_by_date": by_day,
        "bars_by_date": bars_by_date,
        "limits_by_date": limits_by_date,
        "capital_flow_by_date": capital_flow_by_date,
        "prior_etf_day": prior_etf_day,
        "etf_flow_by_date": etf_flow_by_date,
        "theme_flow_by_date": theme_flow_by_date,
        "catalyst_counts_by_date": catalyst_counts_by_date,
        "defs_by_level": {level: history[max_td] for level, history in timelines.items()},
        "definitions": timelines,
    }
