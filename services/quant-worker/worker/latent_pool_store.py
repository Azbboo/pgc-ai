"""Append-only latent selections on the same OLAP commit as the public pulses."""

import json
import logging
import re
from datetime import UTC, date, datetime, time

import duckdb
from app.domains.cross_market.schemas import LatentDirection
from app.domains.cross_market.store import upsert
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.market import sessions
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL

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


def _receipt(db, day, at):
    # save_batch appends a receipt in the same transaction as its symbol upserts.
    # With one writer and no deletion, full coverage proves the entire day is this batch.
    # Use insertion order only within this query, never persist a physical row id.
    receipt = db.fetchone_dict(
        """SELECT receipt_id,requested_at,received_at,is_close,accepted,conflicts,missing_fields,
                  count(*) OVER () n,
                  (SELECT count(*) FROM screener_daily_snapshot WHERE trade_date=?) AS total
           FROM market_feed_receipts WHERE trade_date=? ORDER BY rowid DESC LIMIT 1""",
        [day, day],
    )
    if (not receipt or not receipt["is_close"] or not receipt["receipt_id"]
            or receipt["accepted"] <= 0 or receipt["accepted"] != receipt["total"]
            or receipt["missing_fields"] or receipt["conflicts"]
            or not datetime.combine(day, CLOSE, sessions.CN) <= receipt["requested_at"]
            <= receipt["received_at"] <= at):
        return None
    return receipt


def _sources(db, day, pulses, directions):
    if len(pulses) != len(BY_CODE) or {p["subtheme_code"] for p in pulses} != BY_CODE.keys():
        return False
    tables = {name for name, in db.fetchall_tuples("SELECT table_name FROM information_schema.tables")}
    if not _REQUIRED <= tables:
        return False
    dates = sessions.recent_sessions(str(day), 20)
    if len(dates) != 20:
        return False
    # Other sectors having data cannot establish an empty result for this direction.
    for direction in directions:
        if not direction["picks"] and not db.fetch_scalar(
            """SELECT EXISTS (SELECT 1 FROM daily_valuation JOIN stock_capital_flow_daily USING(trade_date,symbol)
               JOIN screener_daily_snapshot USING(trade_date,symbol)
               WHERE trade_date=? AND symbol IN (SELECT unnest(?::VARCHAR[]))
               AND isfinite(circ_mv_yi) AND isfinite(main_net_yi))""",
            [day, direction["members"]],
        ):
            return False
    return db.fetch_scalar(
        f"""WITH concepts AS (
            SELECT trade_date, sector_code FROM sector_universe_daily
            WHERE level='CONCEPT' AND {CAUSAL_SECTOR_SQL}
        )
        SELECT
        (SELECT count(DISTINCT trade_date) FROM screener_daily_snapshot
           WHERE trade_date IN (SELECT unnest(?::DATE[])) AND isfinite(vol) AND vol>0
           AND isfinite(close) AND close>0 AND isfinite(amount_yi) AND amount_yi>0 AND isfinite(pct_chg)
           AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%')=20
        AND EXISTS (SELECT 1 FROM daily_valuation v JOIN stock_capital_flow_daily USING(trade_date,symbol)
            JOIN screener_daily_snapshot USING(trade_date,symbol)
            WHERE trade_date=? AND isfinite(v.circ_mv_yi) AND isfinite(main_net_yi))
        AND EXISTS (SELECT 1 FROM concepts a JOIN concepts b USING(sector_code)
            WHERE a.trade_date=? AND b.trade_date=?)
        AND (EXISTS (SELECT 1 FROM sector_member_map WHERE trade_date<=? AND level='CONCEPT')
             OR EXISTS (SELECT 1 FROM theme_members_cache WHERE trade_date<=?))""",
        [dates, day, day, dates[-2], day, day],
    )


def commit_pulses(db, day, at, version, pulses, directions):
    """Compute externally, then verify the exact dependency generation before any local write."""
    history = getattr(db, "olap", db)
    with history.oltp_transaction() as tx:
        if history.publish_generation != version:
            logger.warning("Latent inputs changed for %s, deferring publication", day)
            return None
        now = sessions.now_cn()
        eligible = day == at.date() == now.date() and at <= now and at.time() >= CLOSE and sessions.session_day(day)
        receipt = _receipt(tx, day, at) if eligible else None
        if not receipt or not _sources(tx, day, pulses, directions):
            upsert(tx, "subtheme_daily_pulse", pulses)
            return None
        latest = _latest(tx, day)
        previous = _decode(latest, day) if latest else None
        status = _status(directions)
        upsert(tx, "subtheme_daily_pulse", pulses)
        if previous == directions:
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
