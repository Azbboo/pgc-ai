"""One candidate per A-share, with independent, dated evidence for each market signal."""

from __future__ import annotations

from collections import Counter
from datetime import time
from typing import Any

import duckdb

from app.domains.cross_market.candidates import add_subtheme_candidates, is_quasi_zt_move, visible_pulses
from app.domains.cross_market.clocks import cn_time
from app.domains.cross_market.members import constituents
from app.domains.cross_market.service import pulse_rows
from app.domains.cross_market.strategy_clusters import strategy_hits
from app.domains.market.industry_history import industries_at
from app.domains.market.sessions import recent_sessions
from app.domains.market.tradability import CANDIDATE_SQL, directory_cutoff
from app.domains.sector.membership import SECTOR_CODE_SQL
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.domains.trading_agent.pick_ranking import breakout_ceiling
from app.engines.strategy_arena import RETIRED_STRATEGY_IDS
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def _rows(db: DuckDBClient, sql: str, params: list[Any]) -> list[Row]:
    try:
        return db.fetchall_dicts(sql, params)
    except duckdb.CatalogException:
        # An optional feed may not be installed in a reduced local snapshot.
        return []


def _close_pos(row: Row) -> float:
    high, low, close = (safe_float(row.get(k)) for k in ("high", "low", "close"))
    if not 0 < low <= close <= high:
        return 0.0
    if high == low:
        return float(row["pct_chg"] > 0)
    return round((close - low) / (high - low), 10)


def _quasi_zt(quotes, themes, pools, pulses, trade_date, cutoff_cn=None, continuation_codes=()):
    # The extra subthemes must never change the original breakout or pullback queues.
    strongest = {}
    for pulse in visible_pulses(trade_date, pulses, cutoff_cn):
        if pulse["subtheme_code"] not in continuation_codes and pulse["stage"] not in {"EARLY_IGNITION", "IGNITION", "FERMENTING"}:
            continue
        name = str(pulse.get("subtheme_name") or "").strip()
        if not name:
            continue
        score = safe_float(pulse.get("early_ignition_score"))
        for sym in pools.get(pulse["subtheme_code"], ()):
            if sym not in strongest or score > strongest[sym][0]:
                strongest[sym] = (score, name)

    ranked = []
    for row in quotes:
        sym = row["sym"]
        if not is_quasi_zt_move(row) or row["amount_yi"] < 5:
            continue
        if sym not in themes and sym not in strongest:
            continue
        pos = _close_pos(row)
        if pos < .65:
            continue
        score, name = strongest.get(sym, (float("-inf"), ""))
        for sector, strength in themes.get(sym, {}).items():
            if strength > score:
                score, name = strength, sector
        ranked.append((score, row["amount_yi"], sym, name, pos))
    return sorted(ranked, key=lambda x: (-x[0], -x[1], x[2]))[:4]


def build_market_candidates(
    db: DuckDBClient, trade_date: str, catalysts: list[Row], *, cutoff_cn=None, live_only=False,
    continuation_codes=frozenset(), continuation_reasons=None, clean_members_by_code=None,
) -> list[Row]:
    """Rank each feed independently, then merge tags without counting a ticker twice."""
    now = cn_time()
    live_only = live_only or str(trade_date) == str(now.date())
    at = min(now, cn_time(cutoff_cn or now))
    live = str(trade_date) == str(at.date()) and at.time() < time(15)
    if str(trade_date) > str(at.date()) or (
        live and (at.time() < time(9, 30) or (now - at).total_seconds() > 300)
    ):
        return []
    candidates: dict[str, Row] = {}

    def add(raw: str, tag: str = "", **fields: Any) -> None:
        sym = normalize_symbol(raw)
        if not sym or sym.startswith(("200", "900")):
            return
        ctx = candidates.setdefault(
            sym,
            {
                "symbol": sym,
                "intraday": live,
                "market_sources": [],
                "boards": 0,
                "resonance_sector": "",
                "is_market_strong": False,
                "concepts": [],
                "strategy_hit": False,
                "lhb_positive": False,
            },
        )
        if tag and tag not in ctx["market_sources"]:
            ctx["market_sources"].append(tag)
            ctx["is_market_strong"] = True
        ctx.update(fields)

    limits = _rows(
        db,
        """SELECT upper(symbol) AS symbol, limit_type, is_break, greatest(limit_times,1) AS boards
           FROM limit_pool_history WHERE trade_date=? AND limit_type IN ('u','d')
             AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
           ORDER BY CASE WHEN limit_times BETWEEN 1 AND 3 THEN 0 ELSE 1 END,
                    fd_amount_yi DESC NULLS LAST, open_times, limit_times, symbol""",
        [trade_date],
    )
    up = {r["symbol"] for r in limits if r["limit_type"] == "u"}
    down = {r["symbol"] for r in limits if r["limit_type"] == "d"}
    ladder = [r for r in limits if r["limit_type"] == "u" and r["is_break"] is False]
    boards = {r["symbol"]: r["boards"] for r in ladder}
    for sym in list(boards)[:10]:
        add(sym, f"涨停梯队·{boards[sym]}板", boards=boards[sym])

    # Resolve all sector tags before limiting either channel. Membership is
    # dated, and a sealed leader may have resonance evidence without taking a breakout slot.
    map_start = recent_sessions(trade_date, 6)[0]
    themes: dict[str, dict[str, float]] = {}
    for row in _rows(
        db,
        f"""WITH sectors AS (
              SELECT level, {SECTOR_CODE_SQL} AS code, sector_name, resonance_score
              FROM sector_universe_daily
              WHERE {CAUSAL_SECTOR_SQL} AND trade_date=? AND level IN ('CONCEPT','INDUSTRY')
                AND lifecycle_stage IN ('EMERGING','FERMENTING') AND trim(sector_name)<>''
                AND isfinite(resonance_score)
              ORDER BY resonance_score DESC, level, code LIMIT 10
            ), latest_map_dates AS (
              SELECT level, MAX(trade_date) AS map_td
              FROM sector_member_map
              WHERE trade_date BETWEEN ? AND ? AND level IN ('CONCEPT','INDUSTRY')
              GROUP BY level
            ), members AS (
              SELECT m.level, {SECTOR_CODE_SQL} AS code, upper(m.symbol) AS sym
              FROM sector_member_map m
              JOIN latest_map_dates d ON d.level = m.level AND d.map_td = m.trade_date
            )
            SELECT m.sym, s.sector_name, s.resonance_score FROM sectors s JOIN members m USING (level,code)
            ORDER BY s.resonance_score DESC, s.sector_name, m.sym""",
        [trade_date, map_start, trade_date],
    ):
        themes.setdefault(row["sym"], {}).setdefault(row["sector_name"], row["resonance_score"])

    start = recent_sessions(trade_date, 6)[0]
    recent = {
        r["sym"]
        for r in _rows(
            db,
            """SELECT DISTINCT upper(symbol) AS sym FROM limit_pool_history
           WHERE trade_date>=? AND trade_date<? AND limit_type='u' AND is_break=FALSE""",
            [start, trade_date],
        )
    }
    surge = {
        r["sym"]
        for r in _rows(
            db,
            """SELECT DISTINCT upper(symbol) AS sym FROM screener_daily_snapshot
           WHERE trade_date>=? AND trade_date<? AND isfinite(pct_chg) AND pct_chg>=6""",
            [start, trade_date],
        )
    }
    daily = _rows(
        db,
        """SELECT upper(symbol) AS sym, pct_chg, CASE WHEN isfinite(amount_yi) THEN amount_yi ELSE 0 END AS amount_yi,
                  high, low, close FROM screener_daily_snapshot
           WHERE trade_date=? AND isfinite(close) AND close>0 AND isfinite(pct_chg)
             AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
           ORDER BY amount_yi DESC, pct_chg DESC, sym""",
        [trade_date],
    )
    # Direct catalysts can nominate even an illiquid stock. Classify before the ordinary pool's floor.
    unsealed = {r["sym"]: r for r in daily if r["sym"] not in boards and r["sym"] not in down and is_quasi_zt_move(r)}
    quotes = [r for r in daily if r["amount_yi"] >= 1]
    # Top three by daily turnover within each active sector, measured before
    # applying the divergence range, can qualify without an earlier surge.
    cores: set[str] = set()
    turnover_ranks: Counter[str] = Counter()
    for row in quotes:
        sym = row["sym"]
        for name in themes.get(sym, {}):
            turnover_ranks[name] += 1
            if turnover_ranks[name] <= 3:
                cores.add(sym)

    def resonance(row: Row) -> float:
        return max(themes.get(row["sym"], {}).values(), default=0.0)

    blocked = up | down
    eligible = [r for r in quotes if r["sym"] not in blocked]
    trends = [
        r
        for r in eligible
        if r["sym"] in themes and r["amount_yi"] >= 1.5 and 2.0 <= r["pct_chg"] <= breakout_ceiling(r["sym"])
    ]
    breakouts = sorted(trends, key=resonance, reverse=True)[:14]
    trend_symbols = {r["sym"] for r in breakouts}
    for row in breakouts:
        sym = row["sym"]
        for name in themes[sym]:
            add(sym, f"主线首动·{name}", resonance_sector=next(iter(themes[sym])))

    pools = constituents(db, trade_date) if clean_members_by_code is None else clean_members_by_code
    pulses = pulse_rows(db, trade_date, at, live_only=live_only)
    for _, _, sym, name, pos in _quasi_zt(unsealed.values(), themes, pools, pulses, trade_date, at, continuation_codes):
        add(sym, f"强攻未封观察·{name}", resonance_sector=name, quasi_zt_watch=True, close_pos=pos)

    dips = [
        r
        for r in eligible
        if -4.5 <= r["pct_chg"] <= 4.5
        and (r["sym"] in recent or (r["sym"] in themes and (r["sym"] in surge or r["sym"] in cores)))
    ]
    for row in sorted(dips, key=lambda r: (r["sym"] in recent, resonance(r)), reverse=True)[:14]:
        # A liquid first move can also rank as a turnover core. Preserve
        # both sources without turning every such breakout into a pullback.
        sym = row["sym"]
        pullback = sym not in trend_symbols or sym in recent or (sym in surge and row["pct_chg"] <= 3.5)
        add(sym, "强势分歧低吸", pullback_candidate=pullback)

    for sym in list(candidates):
        if sym in themes and not candidates[sym]["resonance_sector"]:
            add(sym, f"主线共振·{next(iter(themes[sym]))}", resonance_sector=next(iter(themes[sym])))

    if live:
        signals = strategy_hits(db, trade_date, at.strftime("%H:%M"), live_only=True)
        for stock in sorted(signals.values(), key=lambda r: (-r["score"], r["symbol"]))[:14]:
            add(stock["symbol"], "策略雷达", strategy_hit=True, industry=stock["industry"])
    else:
        # Filter before per-symbol ranking and the global limit so retired hits cannot consume slots.
        excluded = sorted(RETIRED_STRATEGY_IDS) if live_only else []
        for row in _rows(
            db,
            """WITH ranked AS (
                 SELECT upper(symbol) AS sym, industry, rank_idx, score,
                        CASE WHEN upper(symbol) IN (SELECT unnest(?::VARCHAR[])) THEN 2
                             WHEN regexp_matches(strategy_id, 'dip|trend|pullback|breakout') THEN 0 ELSE 1 END AS priority
                 FROM strategy_daily_picks
                 WHERE trade_date=? AND grade <> 'AVOID' AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
                   AND strategy_id NOT IN (SELECT unnest(?::VARCHAR[]))
               )
               SELECT * FROM ranked
               QUALIFY row_number() OVER (PARTITION BY sym ORDER BY priority, rank_idx, score DESC)=1
               ORDER BY priority, rank_idx, score DESC, sym LIMIT 14""",
            [sorted(up), trade_date, excluded],
        ):
            add(row["sym"], "策略雷达", strategy_hit=True, industry=row["industry"])

        for row in _rows(
            db,
            """
            SELECT symbol, net_yi, seat_profile FROM intel_lhb_summary
            WHERE trade_date=? AND net_yi>0 AND isfinite(net_yi)
              AND coalesce(seat_profile,'') NOT LIKE '%拉萨%'
              AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
            ORDER BY net_yi DESC, symbol LIMIT 8""",
            [trade_date],
        ):
            add(
                row["symbol"],
                "龙虎榜净买",
                lhb_positive=True,
                lhb_net_yi=row["net_yi"],
                lhb_profile=row["seat_profile"],
            )

    # Separate direct entity nominations from diffusible dual-proof industry evidence
    # before entering subtheme pool expansion, so entity stories never broadcast to peers.
    for cat in catalysts:
        for symbol in cat.get("candidate_symbols") or []:
            add(symbol)
    industry_catalysts = [
        cat
        for cat in catalysts
        if not cat.get("candidate_symbols") and cat.get("catalyst_scope", "INDUSTRY") == "INDUSTRY"
        and cat.get("subtheme_codes")
    ]
    add_subtheme_candidates(
        db, trade_date, industry_catalysts, candidates, add, eligible, pools=pools, pulses=pulses, cutoff_cn=at,
        unsealed=unsealed, live_only=live_only, continuation_codes=continuation_codes,
        continuation_reasons=continuation_reasons,clean_members_by_code=clean_members_by_code,
    )
    allowed = _rows(
        db,
        f"""SELECT q.symbol FROM screener_daily_snapshot q
            WHERE q.trade_date=? AND q.symbol IN (SELECT unnest(?::VARCHAR[])) AND {CANDIDATE_SQL}""",
        [trade_date, sorted(candidates), directory_cutoff(trade_date, at)],
    )
    tradable = {row["symbol"] for row in allowed}
    # A catalyst or radar overlap cannot reintroduce an unqualified surge outside the relay quota.
    candidates = {s: ctx for s, ctx in candidates.items()
                  if s in tradable and (s not in unsealed or ctx.get("quasi_zt_watch"))}
    if not candidates:
        return []

    try:
        industries = industries_at(db, trade_date)
    except duckdb.CatalogException:
        industries = {}
    # Include other same-day industry members when counting limit-up peers.
    universe = sorted(set(candidates) | {r["symbol"] for r in ladder})
    for row in _rows(
        db,
        """
        WITH latest_map_dates AS (
          SELECT level, MAX(trade_date) AS map_td
          FROM sector_member_map
          WHERE trade_date BETWEEN ? AND ? AND level IN ('CONCEPT','INDUSTRY')
          GROUP BY level
        )
        SELECT DISTINCT upper(m.symbol) AS sym, m.level, m.sector_name
        FROM sector_member_map m
        JOIN latest_map_dates d ON d.level = m.level AND d.map_td = m.trade_date
        WHERE upper(m.symbol) IN (SELECT unnest(?::VARCHAR[])) AND trim(m.sector_name)<>''
        ORDER BY sym, sector_name""",
        [map_start, trade_date, universe],
    ):
        sym = row["sym"]
        if row["level"] == "INDUSTRY":
            industries[sym] = row["sector_name"]
        elif sym in candidates:
            candidates[sym]["concepts"].append(row["sector_name"])

    counts = Counter(industries.get(sym) for sym in boards)
    for sym, ctx in candidates.items():
        ctx["boards"] = boards.get(sym, 0)
        ctx["had_recent_zt_5d"] = sym in recent
        ctx["had_surge_5d"] = sym in surge
        if sym in themes and not ctx["resonance_sector"]:
            name = next(iter(themes[sym]))
            add(sym, f"主线共振·{name}", resonance_sector=name)
        ctx["industry"] = industries.get(sym) or ctx.get("industry") or ""
        ctx["sec_zt"] = counts[ctx["industry"]] if ctx["industry"] and ladder else None
    return list(candidates.values())
