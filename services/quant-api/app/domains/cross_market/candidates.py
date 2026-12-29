"""Merge independent evidence onto existing selections before adding new leaders."""

from __future__ import annotations

from datetime import UTC, datetime, time

from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.engines.strategy_arena.board_scale import board_scale_for_symbol
from app.utils.math_safe import safe_float

from .clocks import cn_time, observation_time
from .members import constituents
from .service import arena_clusters, pulse_rows, resolve_pulses
from .store import rows
from .subtheme_catalog import BY_CODE


def visible_pulses(day, pulses, cutoff_cn=None):
    """Replays stop at the earlier of the observation and the end of the Shanghai session date."""
    at = observation_time(cutoff_cn)
    visible = []
    for pulse in pulses:
        if str(pulse.get("trade_date", day))[:10] != str(day):
            continue
        updated = pulse.get("updated_at")
        if isinstance(updated, datetime):
            local = cn_time(updated if updated.tzinfo else updated.replace(tzinfo=UTC))
            if local > at or str(local.date()) > str(day):
                continue
        visible.append(pulse)
    return visible


def is_quasi_zt_move(row):
    return 14.5 < safe_float(row.get("pct_chg")) < 19.5 and board_scale_for_symbol(row.get("sym") or row["symbol"]) == 2


def add_subtheme_candidates(
    db, day, catalysts, candidates, add, eligible, *, cutoff_cn=None, pools=None, pulses=None, unsealed=(),
    live_only=False, continuation_codes=frozenset(), continuation_reasons=None, clean_members_by_code=None,
):
    pools = constituents(db, day) if pools is None else pools
    if pulses is not None:
        pulses = visible_pulses(day, pulses, cutoff_cn)
    if not pulses:
        pulses = pulse_rows(db, day, cutoff_cn, live_only=live_only)
    evidence = {k for cat in catalysts for k in cat.get("subtheme_codes", []) if k in BY_CODE}
    index = {p["subtheme_code"]: p for p in pulses}
    clusters = arena_clusters(db, day, cutoff_cn=cutoff_cn, pulses=pulses, live_only=live_only)
    grouped = {c["cluster_code"]: set(c["symbols"]) for c in clusters if c["cluster_kind"] == "SUBTHEME"}
    active = (
        evidence
        | grouped.keys()
        | {k for k, p in index.items() if p["stage"] in ("EARLY_IGNITION", "FERMENTING")}
    )
    if clean_members_by_code is not None:
        pools = clean_members_by_code
    continuing = set(continuation_codes) & index.keys() & BY_CODE.keys()
    active |= continuing
    # An unsealed surge must first win a watch slot. Never nominate it as a trend leader.
    quotes = {q["sym"]: q for q in eligible if q["amount_yi"] >= 1.5 and not is_quasi_zt_move(q)}
    # The independent selector already excludes sealed stocks. A broken board can still qualify.
    _, selected = resolve_pulses(db, day, cutoff_cn, live_only=live_only, published=pulses)
    for direction in selected:
        for pick in direction["picks"]:
            sym = pick["symbol"]
            if pick["amount_yi"] >= 1.0 and sym not in unsealed:
                add(sym, direction["wave_label"] + "·" + direction["name"],
                    early_ignition_subtheme=direction["code"], resonance_sector=direction["name"],
                    latent_wave=direction["wave"], latent_reason=pick["latent_reason"])
    if not active:
        return
    # Prior volumes exclude the day being compared.
    symbols = list(set().union(*(set(pools.get(k, ())) for k in active)) & quotes.keys())
    at = observation_time(cutoff_cn)
    closed = str(day) < str(at.date()) or (str(day) == str(at.date()) and at.time() >= time(15))
    inflow = {
        r["symbol"]
        for r in rows(
            db,
            f"""WITH history AS (
       SELECT symbol,trade_date,amount_yi,vol,avg(vol) OVER w AS avg_vol,count(vol) OVER w AS samples
       FROM screener_daily_snapshot WHERE trade_date<=? AND symbol IN (SELECT unnest(?::VARCHAR[]))
       WINDOW w AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING))
       SELECT symbol FROM history JOIN stock_capital_flow_daily USING(symbol,trade_date)
       WHERE trade_date=? AND samples=5 AND avg_vol>0 AND vol>=1.15*avg_vol AND ({CLEAN_MAIN_NET_SQL})>0""",
            [day, symbols, day],
        )
    } if closed else set()
    for code in sorted(active):
        members = set(pools.get(code, ()))
        strong = [s for s in members & quotes.keys() if quotes[s]["pct_chg"] >= 1.2 or s in inflow]
        leaders = sorted(strong, key=lambda s: (-quotes[s]["pct_chg"], -quotes[s]["amount_yi"], s))[:3]
        cores = sorted(strong, key=lambda s: (-quotes[s]["amount_yi"], s))[:2]
        cluster = grouped.get(code, set())
        p = index.get(code, {})
        name = BY_CODE[code].name
        for sym in sorted(set(leaders + cores) | (cluster & set(strong))):
            if code in continuing:
                add(sym,(continuation_reasons or {}).get(code,"主升延续·"+name),source="MAINLINE_CONTINUATION")
            if code in evidence:
                add(sym, "消息催化·" + name)
            if p.get("stage") in ("EARLY_IGNITION", "FERMENTING"):
                add(sym, ("细分初动·" if p["stage"] == "EARLY_IGNITION" else "主线发酵·") + name)
            if sym in cluster:
                add(sym, "策略集群·" + name, strategy_hit=True)
    # Second pass covers a stock first selected in any other lane, including another subtheme.
    for code in sorted(active):
        p = index.get(code, {})
        for sym in set(pools.get(code, ())) & candidates.keys():
            ctx = candidates[sym]
            if not ctx.get("quasi_zt_watch") and (sym in unsealed or is_quasi_zt_move(ctx)):
                continue
            ctx.setdefault("subtheme_codes", []).append(code)
            name = BY_CODE[code].name
            if code in continuing:
                add(sym,(continuation_reasons or {}).get(code,"主升延续·"+name),source="MAINLINE_CONTINUATION")
            if code in evidence:
                add(sym, "消息催化·" + name)
            if p.get("stage") == "EARLY_IGNITION":
                add(sym, "细分初动·" + name)
                ctx.setdefault("early_ignition_subtheme", code)
            elif p.get("stage") == "FERMENTING":
                add(sym, "主线发酵·" + name)
            if sym in grouped.get(code, set()):
                add(sym, "策略集群·" + name, strategy_hit=True)
                ctx["strategy_cluster"] = True
                if p.get("rank_today") is not None:
                    ctx["cluster_rank"] = min(ctx.get("cluster_rank", 99), p["rank_today"])
            if p.get("stage") in ("EARLY_IGNITION", "FERMENTING"):
                if (p.get("us_etf_ret_1d") or 0) >= 2 or (p.get("us_etf_ret_5d") or 0) >= 4:
                    ctx["us_confirmation"] = True
                if not ctx["resonance_sector"]:
                    ctx["resonance_sector"] = BY_CODE[code].name
