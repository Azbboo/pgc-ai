"""Append-only latent selections on the same OLAP commit as the public pulses."""

import json
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from statistics import fmean

import duckdb
from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.domains.cross_market.latent_selector import direction_gate
from app.domains.cross_market.members import dated_concepts
from app.domains.cross_market.schemas import LatentDirection
from app.domains.cross_market.store import upsert
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.cross_market.subtheme_pulse import catalyst_snapshot, pulse_cutoff
from app.domains.cross_market.theme_denylist import allowed_concept
from app.domains.market import sessions
from app.domains.market.tradability import TRADABLE_SQL

logger = logging.getLogger(__name__)
RULESET = "latent_pool_v1"
TTL = 14 * 86400
# Only sessions already over at the immutable S66A base can be legacy.
CUTOVER = date(2026, 12, 28)
CLOSE = time(15, 5)
_REQUIRED = {
    "screener_daily_snapshot", "market_feed_receipts", "limit_pool_history", "daily_valuation",
    "stock_capital_flow_daily", "stock_fundamental_risk", "stock_adj_factors", "stock_directory",
    "sector_member_map", "theme_members_cache", "theme_kpl_members", "sector_universe_daily",
    "intel_raw_items", "intel_release_times", "strategy_daily_picks", "us_sector_etf_daily",
}


def _status(directions):
    if not isinstance(directions, list) or len(directions) > 2:
        raise ValueError("invalid directions")
    codes, used = set(), set()
    for item in directions:
        direction = LatentDirection.model_validate(item, strict=True)
        members = item["members"]
        if (not direction.code.strip() or not direction.name.strip() or direction.code in codes
                or direction.wave_label != {"WAVE1": "一浪初动", "WAVE2": "二波重启"}[direction.wave]
                or (direction.source == "SUBTHEME_18") != (direction.code in BY_CODE)
                or not isinstance(members, list) or not members or len(members) != len(set(members))
                or not all(isinstance(s, str) and re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", s) for s in members)
                or len(direction.picks) > 3):
            raise ValueError("invalid membership")
        codes.add(direction.code)
        for pick in direction.picks:
            if (pick.symbol not in members or pick.symbol in used or not pick.latent_selected
                    or pick.latent_wave != direction.wave or pick.latent_score is None
                    or not pick.name.strip() or not pick.latent_reason):
                raise ValueError("invalid selection")
            used.add(pick.symbol)
    if len(used) > 5:
        raise ValueError("invalid pick count")
    return "ok" if used else "valid_empty"


def _latest(db, day):
    return db.fetchone_dict(
        """SELECT level,ruleset,published_at,payload FROM sector_close_archive
           WHERE trade_date=? AND level LIKE 'LP:%'
           ORDER BY try_cast(substr(level,4) AS INTEGER) DESC NULLS FIRST LIMIT 1""",
        [day],
    )


def _decode(row, day):
    raw = json.loads(row["payload"])
    published = row["published_at"].replace(tzinfo=UTC)
    cutoff = datetime.fromisoformat(raw["cutoff_cn"])
    first = datetime.combine(day, CLOSE, sessions.CN)
    if (not re.fullmatch(r"LP:[0-9]{6}", row["level"]) or row["level"] == "LP:000000"
            or row["ruleset"] != RULESET or raw["trade_date"] != str(day) or not sessions.session_day(day)
            or raw["published_at"] != published.isoformat() or published.astimezone(sessions.CN).date() != day
            or not first <= cutoff <= published
            or not isinstance(raw["receipt_id"], str) or not raw["receipt_id"].strip()
            or type(raw["receipt_count"]) is not int or raw["receipt_count"] < 1
            or raw["pool_status"] != _status(raw["directions"])):
        raise ValueError("invalid latent version")
    return raw["directions"]


def archived(db, day):
    """Only None authorizes a legacy lookup. Corruption, query failure and valid empties stop here."""
    try:
        row = _latest(db, day)
        if not row:
            return None if day < CUTOVER else []
        return [d for d in _decode(row, day) if d["picks"]]
    except (duckdb.Error, ValueError, TypeError, KeyError, OverflowError):
        logger.warning("Latent pool unavailable or invalid for %s", day)
        return []


_HALTED = """vol=0 AND amount_yi=0 AND isfinite(close) AND close>0 AND close=prev_close AND pct_chg=0
              AND ((open=0 AND high=0 AND low=0) OR (open=close AND high=close AND low=close))"""


def _receipt(db, day, at):
    # save_batch upserts one row per accepted symbol. Every accepted complete
    # quote is active and present, and every accepted halt counts as incomplete.
    # Partition every stored row, then prove there is no extra active symbol.
    receipt = db.fetchone_dict(
        f"""WITH quotes AS (
              SELECT count(*) AS total, count(*) FILTER (WHERE {_HALTED}) AS halted,
                     count(*) FILTER (WHERE vol>0 AND amount_yi>0 AND least(open,high,low,prev_close,close)>0
                        AND isfinite(vol) AND isfinite(amount_yi) AND isfinite(open) AND isfinite(high)
                        AND isfinite(low) AND isfinite(prev_close) AND isfinite(close) AND isfinite(pct_chg)) AS active
              FROM screener_daily_snapshot WHERE trade_date=?
           )
           SELECT receipt_id,requested_at,received_at,is_close,submitted,accepted,rejected,conflicts,missing_fields,
                  count(*) OVER () n, total, halted, active
           FROM market_feed_receipts r CROSS JOIN quotes WHERE trade_date=? ORDER BY r.rowid DESC LIMIT 1""",
        [day, day],
    )
    if (not receipt or not receipt["is_close"] or not receipt["receipt_id"].strip()
            or not 0 < receipt["accepted"] <= receipt["total"] <= receipt["submitted"]
            or receipt["submitted"] - receipt["rejected"] != receipt["accepted"]
            or not 0 <= receipt["rejected"] * 200 <= receipt["submitted"]
            or not 0 <= receipt["missing_fields"] <= receipt["halted"]
            or receipt["active"] + receipt["halted"] != receipt["total"]
            or receipt["active"] != receipt["accepted"] - receipt["missing_fields"] or receipt["conflicts"]
            or not datetime.combine(day, CLOSE, sessions.CN) <= receipt["requested_at"]
            <= receipt["received_at"] <= at):
        return None
    return receipt


def _history_complete(db, dates, participants, candidates=None, prior_picks=()):
    # New listings can have a shorter prefix. Once observed, every session must
    # be accounted for, including explicit zero-volume suspensions.
    return not db.fetch_scalar(
        f"""WITH sessions AS (SELECT unnest(?::DATE[]) AS trade_date, unnest(range(20)) AS idx),
           members AS (SELECT unnest(?::VARCHAR[]) AS symbol),
           history AS (
              SELECT s.*,idx,coalesce(a.adj_factor,s.adj_factor) AS factor,a.adj_factor IS NOT NULL AS official
              FROM screener_daily_snapshot s JOIN members USING(symbol) JOIN sessions USING(trade_date)
              LEFT JOIN stock_adj_factors a USING(trade_date,symbol)
           ), stats AS (
              SELECT symbol,min(idx) AS first_idx,count(*) AS n,
                     count(*) FILTER (WHERE isfinite(close) AND close>0 AND isfinite(prev_close) AND prev_close>0
                       AND isfinite(factor) AND factor>0 AND isfinite(pct_chg)
                       AND ((({_HALTED}) AND idx<19)
                         OR (vol>0 AND isfinite(vol) AND amount_yi>0 AND isfinite(amount_yi)
                             AND isfinite(open) AND isfinite(high) AND isfinite(low) AND open>0 AND low>0
                             AND high>=greatest(open,close) AND low<=least(open,close)))) AS usable
              FROM history GROUP BY symbol
           )
           SELECT 1 FROM stats WHERE n<>usable OR n+first_idx<>20 OR (first_idx>0 AND EXISTS (
               SELECT 1 FROM screener_daily_snapshot s WHERE s.symbol=stats.symbol AND s.trade_date<?))
               OR (n<7 AND symbol IN (SELECT unnest(?::VARCHAR[])))
           UNION ALL
           SELECT 1 FROM (
              SELECT symbol,prev_close,factor,official,close*factor AS adjusted,
                     lag(close*factor) OVER (PARTITION BY symbol ORDER BY idx) AS prior
              FROM history WHERE vol>0 AND symbol IN (SELECT unnest(?::VARCHAR[]))
           ) bars GROUP BY symbol
           HAVING bool_or(NOT isfinite(adjusted) OR adjusted<=0 OR round(abs(prior/factor-prev_close),10)>0.01)
               OR (bool_or(factor<>1) AND NOT bool_and(official) AND bool_or(official OR factor=1))
           LIMIT 1""", [dates, sorted(participants), dates[0], sorted(prior_picks),
                        sorted(participants if candidates is None else candidates)],
    )


def _market_window(db, day):
    # _bars ages stocks by *all* table dates. _directions uses active volume
    # dates. Check both against the calendar before trusting an empty result.
    rows = db.fetchall_tuples(
        """SELECT trade_date, sum(vol) FILTER (WHERE isfinite(vol) AND vol>0 AND close>0 AND isfinite(close)
               AND amount_yi>0 AND isfinite(amount_yi) AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%')
           FROM screener_daily_snapshot WHERE trade_date<=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT 41""",
        [day],
    )
    dates = sessions.recent_sessions(str(day), len(rows))
    if (len(rows) < 20 or [str(r[0]) for r in reversed(rows)] != dates
            or not all(r[1] for r in rows[:20])):
        return None
    return dates[-20:], rows[0][1] / fmean(r[1] for r in rows[1:6])


def _selectable(symbol):
    return not symbol.endswith(".BJ") and not symbol.startswith(("4", "8", "92", "200", "900"))


def _sources(db, day, pulses, directions, *, previous=None):
    if len(pulses) != len(BY_CODE) or {p["subtheme_code"] for p in pulses} != BY_CODE.keys():
        return False
    tables = {name for name, in db.fetchall_tuples("SELECT table_name FROM information_schema.tables")}
    if not _REQUIRED <= tables:
        return False
    window = _market_window(db, day)
    if not window:
        return False
    dates, market = window
    concepts = dated_concepts(db, str(day), dates[-2])
    if not concepts:
        return False
    quotes = db.fetchall_tuples(
        f"""SELECT q.symbol, upper(q.name) NOT LIKE '%ST%' AND q.name NOT LIKE '%退%', ({TRADABLE_SQL}),
                   isfinite(circ_mv_yi) AND circ_mv_yi>0, main_net_yi IS NOT NULL, ({CLEAN_MAIN_NET_SQL}) IS NOT NULL
            FROM screener_daily_snapshot q LEFT JOIN daily_valuation USING(trade_date,symbol)
            LEFT JOIN stock_capital_flow_daily USING(trade_date,symbol) WHERE trade_date=?""", [day],
    )
    # Sector counts exclude ST/delisting names but include halted and newly
    # flagged names. Only apply the selector's narrower universe after matching.
    mapped = {row[0] for row in quotes if row[1]}
    eligible = {row[0] for row in quotes if row[2]}
    selectable = {s for s in eligible if _selectable(s)}
    valued = {row[0] for row in quotes if row[3]}
    flows = {row[0] for row in quotes if row[5]}

    def covered(pool):
        return all(len(pool & source) * 100 >= len(pool) * 98 for source in (valued, flows))

    participants, candidates = set(), set()
    for concept in concepts:
        if not allowed_concept(concept["sector_name"], concept["member_count"]):
            continue
        if len(mapped.intersection(concept["members"])) < concept["member_count"]:
            return False
        active = selectable.intersection(concept["members"])
        participants.update(active)
        # Test eligibility *before* the inflow gate. Never change the actual
        # selector input, score or ranking. Cold concepts use global coverage.
        if active - flows:
            gate = direction_gate(dict(concept, mf_net_yi=1), market)
            if gate and gate[1] >= 62 and concept["rs_1d_pct"] >= 1.5:
                if not covered(active) or (concept["mf_net_yi"] or 0) <= 0:
                    return False
    for pulse in pulses:
        active = {m["symbol"] for m in json.loads(pulse["top_members_json"])}
        if len(active) != pulse["member_count"] or not active <= eligible or not covered(active & selectable):
            return False
        participants.update(active & selectable)
    if not participants or not covered(participants):
        return False
    if any(s in participants and present and not clean for s, _, _, _, present, clean in quotes):
        return False
    for direction in directions:
        active = selectable.intersection(direction["members"])
        if not active <= participants or not covered(active):
            return False
        candidates.update(active)
    # A prior same-day pick proves the minimum history existed even if
    # backfill lost the entire prefix. Also protect a now absent direction.
    if previous is None:
        latest = _latest(db, day)
        previous = _decode(latest, date.fromisoformat(str(day))) if latest else []
    prior_picks = {p["symbol"] for d in previous for p in d["picks"]} & selectable
    if prior_picks - flows or any(not covered(selectable.intersection(d["members"])) for d in previous):
        return False
    return _history_complete(db, dates, participants, candidates, prior_picks)


@dataclass(frozen=True)
class Inputs:
    olap: int
    oltp: int | None
    stories: list[dict] | None


def inputs_at(db, day, at):
    history = getattr(db, "olap", db)
    generation = history.publish_generation
    oltp = getattr(db, "oltp_write_gen", None)
    stories = None
    if oltp is not None:
        stories = catalyst_snapshot(db, str(day), pulse_cutoff(day, at), required=True)
    return Inputs(generation, oltp, stories)


class _Changed(Exception):
    pass


@contextmanager
def _stable_transaction(db, version):
    history = getattr(db, "olap", db)
    with history.oltp_transaction() as tx:
        if history.publish_generation != version.olap or getattr(db, "oltp_write_gen", None) != version.oltp:
            raise _Changed
        yield tx
        if getattr(db, "oltp_write_gen", None) != version.oltp:
            raise _Changed


def commit_pulses(db, day, at, version, pulses, directions):
    """Compare visible external versions outside the source lock, then guard local commits."""
    try:
        if version.stories is not None and inputs_at(db, day, at) != version:
            raise _Changed
        return _commit(db, day, at, version, pulses, directions)
    except _Changed:
        logger.warning("Latent inputs changed for %s, deferring publication", day)
        return None


def _commit(db, day, at, version, pulses, directions):
    with _stable_transaction(db, version) as tx:
        now = sessions.now_cn()
        eligible = day == at.date() == now.date() and at <= now and at.time() >= CLOSE and sessions.session_day(day)
        receipt = _receipt(tx, day, at) if eligible else None
        latest = _latest(tx, day) if receipt else None
        previous = _decode(latest, day) if latest else []
        if not receipt or not _sources(tx, day, pulses, directions, previous=previous):
            upsert(tx, "subtheme_daily_pulse", pulses)
            return None
        status = _status(directions)
        upsert(tx, "subtheme_daily_pulse", pulses)
        if latest and previous == directions:
            return previous
        sequence = int(latest["level"][3:]) + 1 if latest else 1
        published = sessions.now_cn().astimezone(UTC)
        if sequence > 999999 or published < at or published.astimezone(sessions.CN).date() != day:
            raise ValueError("invalid latent publication boundary")
        payload = dict(
            trade_date=str(day), cutoff_cn=at.isoformat(), published_at=published.isoformat(),
            receipt_id=receipt["receipt_id"], receipt_count=receipt["n"], pool_status=status, directions=directions,
        )
        tx.execute(
            """INSERT INTO sector_close_archive (trade_date,level,ruleset,payload,published_at)
               VALUES (?,?,?,?,?)""",
            [day, f"LP:{sequence:06d}", RULESET, json.dumps(payload, ensure_ascii=False, allow_nan=False),
             published.replace(tzinfo=None)],
        )
        return directions


def cache_pool(runtime, day, directions):
    logger.info("Latent pool %s directions=%d picks=%s", day, len(directions),
                [(d["source"], len(d["picks"])) for d in directions])
    try:
        if runtime.set_json(f"pgc:cross_market:latent_pool:{day}", directions, ttl_seconds=TTL,
                            shared=True) is True and runtime.is_redis_enabled is True:
            return
    except Exception:
        pass
    logger.warning("Latent pool shared write unconfirmed for %s, retry from archive", day)
