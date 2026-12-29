"""Prepare both consumers under one analytical read and one read-only OLTP snapshot."""

import json
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from math import isfinite

from app.domains.market.live_enrichment_cache import CACHE_VER, safe_cache_get, validate_cached_qa
from app.domains.market.live_enrichment_validators import (
    parse_strict_cn_date,
    parse_strict_cn_datetime,
    row_matches_symbol,
)
from app.domains.trading_agent.archive_reads import dated_public_items
from app.domains.trading_agent.brief_synthesizer import _build_dual_engine_sector_spotlight, slot_context
from app.domains.trading_agent.fact_grounded_validator import compact, evidence, unsafe
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.infra.redis_client import get_redis_runtime

from . import focus_ai_store as store
from .focus_qualification import STAGES, cutoff
from .metadata import review_metadata
from .offline_fallback import _build_offline_panoramic


class MissingInputs(Exception):
    pass


class Observation:
    """Give deterministic readers only SELECT access. In particular, disable K-line seed writes."""

    read_only = True

    def __init__(self, db):
        self.snapshot_version = db.snapshot_version
        self.fetch_scalar = db.fetch_scalar
        self.fetchone_dict = db.fetchone_dict
        self.fetchall_dicts = db.fetchall_dicts
        self.fetchall_tuples = db.fetchall_tuples


@contextmanager
def read_snapshot(db):
    olap = getattr(db, "olap", db)
    with olap._lock:
        generation = olap.snapshot_version
        if store.pg(db):
            with db.oltp_transaction() as tx:
                tx.oltp.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                yield Observation(tx)
        else:
            yield Observation(db)
        if generation != olap.snapshot_version:
            raise MissingInputs("OBSERVATION_CHANGED")


def coverage(db, day, at):
    receipt = db.fetchone_dict(
        """SELECT receipt_id,accepted,submitted,rejected,missing_fields,conflicts,
       requested_at,received_at,is_close FROM market_feed_receipts
       WHERE trade_date=? ORDER BY received_at DESC,receipt_id DESC LIMIT 1""",
        [day],
    )
    if (
        not receipt
        or not receipt["is_close"]
        or not receipt["receipt_id"]
        or receipt["conflicts"]
        or not datetime.combine(at.date(), time(15, 5), at.tzinfo)
        <= receipt["requested_at"]
        <= receipt["received_at"]
        <= at
        or not 0 <= receipt["rejected"] * 200 <= receipt["submitted"]
        or receipt["submitted"] - receipt["rejected"] != receipt["accepted"]
        or not receipt["accepted"]
    ):
        raise MissingInputs("CLOSE_RECEIPT")
    coverage = db.fetchone_dict(
        """SELECT count(*) AS n,
       count(*) FILTER (WHERE q.vol>0 AND q.amount_yi>0 AND least(q.open,q.high,q.low,q.close,q.prev_close)>0
         AND isfinite(q.close) AND isfinite(q.pct_chg) AND isfinite(q.vol) AND isfinite(q.amount_yi)) AS active,
       count(*) FILTER (WHERE q.vol=0 AND q.amount_yi=0) AS halted,
       count(v.symbol) AS valuations,count(f.symbol) AS flows
       FROM screener_daily_snapshot q LEFT JOIN daily_valuation v USING(trade_date,symbol)
       LEFT JOIN stock_capital_flow_daily f USING(trade_date,symbol) WHERE trade_date=?""",
        [day],
    )
    if (
        coverage["active"] != receipt["accepted"] - receipt["missing_fields"]
        or not 0 < receipt["accepted"] <= coverage["n"] <= receipt["submitted"]
        or not 0 <= receipt["missing_fields"] <= coverage["halted"]
        or coverage["active"] + coverage["halted"] != coverage["n"]
        or not coverage["active"]
        or not coverage["valuations"]
        or not coverage["flows"]
        or not db.fetch_scalar("SELECT count(*) FROM market_emotion_daily WHERE trade_date=?", [day])
        or not db.fetch_scalar("SELECT count(*) FROM limit_pool_history WHERE trade_date=?", [day])
    ):
        raise MissingInputs("CORE_COVERAGE")
    summary = db.fetchall_dicts(
        """SELECT symbol,buy_yi,sell_yi,updated_at FROM intel_lhb_summary
         WHERE trade_date=? ORDER BY symbol""",
        [day],
    )
    seats = db.fetchall_dicts(
        """SELECT symbol,side,seat_idx,seat_name,buy_yi,sell_yi,net_yi FROM intel_lhb_seats
         WHERE trade_date=? ORDER BY symbol,side,seat_idx""",
        [day],
    )
    by_sym = defaultdict(lambda: defaultdict(list))
    for r in seats:
        by_sym[r["symbol"]][r["side"]].append(r)
    if not summary or set(by_sym) != {r["symbol"] for r in summary}:
        raise MissingInputs("LHB_MISSING")
    for row in summary:
        sides = by_sym[row["symbol"]]
        if not row["updated_at"] or row["updated_at"] > at.astimezone(UTC).replace(tzinfo=None):
            raise MissingInputs("LHB_LATE")
        # Both lists include purchases and sales. Shared seats can appear twice,
        # so their combined amounts are an upper bound, not an exact sum.
        if set(sides) != {"BUY", "SELL"}:
            raise MissingInputs("LHB_PARTIAL")
        for key in ("BUY", "SELL"):
            parts = sides.get(key, [])
            if (
                len(parts) < 5
                or [p["seat_idx"] for p in parts[:5]] != list(range(1, 6))
                or any(
                    not (p["seat_name"] or "").strip()
                    or any(p[k] is None or not isfinite(p[k]) for k in ("net_yi", "buy_yi", "sell_yi"))
                    for p in parts
                )
            ):
                raise MissingInputs("LHB_PARTIAL")
        combined = sides["BUY"] + sides["SELL"]
        for field in ("buy_yi", "sell_yi"):
            if (
                row[field] is None
                or not isfinite(row[field])
                or row[field] < 0
                or any(p[field] < 0 for p in combined)
                or sum(p[field] for p in combined) + 0.0001 * (1 + len(combined)) < row[field]
            ):
                raise MissingInputs("LHB_PARTIAL")
    return dict(receipt=receipt, counts=coverage, summary=summary, seats=seats)


def frozen_names(db, day, at):
    names = defaultdict(set)
    for r in db.fetchall_dicts(
        """SELECT symbol,name FROM stock_directory WHERE updated_at<=?
           UNION SELECT symbol,name FROM screener_daily_snapshot WHERE trade_date=?""",
        [at, day],
    ):
        name = compact(r["name"])
        if len(name) >= 2:
            names[name].add(r["symbol"])
            for suffix in ("-U", "-UW", "-WD", "-UWD"):
                if name.endswith(suffix):
                    names[name.removesuffix(suffix)].add(r["symbol"])
    return names


def archived_answers(pool, day, at, settings):
    """Only already cached answers. The observation itself proves presence by the cutoff."""
    result = {}
    if not pool:
        return result
    try:
        rt = get_redis_runtime(settings)
        for stock in pool:
            sym = stock["symbol"]
            raw = validate_cached_qa(safe_cache_get(rt, f"pgc:meoz:enrich:{CACHE_VER}:qa:{sym}:live:{day}"))
            for item in (raw or {}).get("raw_items", []):
                answered = parse_strict_cn_datetime(item.get("answer_time"))
                question = parse_strict_cn_datetime(item.get("question_time"))
                event_day = parse_strict_cn_date(item.get("event_date"))
                if item.get("question_time") and (not question or not answered or question > answered):
                    continue
                if item.get("event_date") and (not event_day or event_day > at.date()):
                    continue
                answer = item["answer"].strip()
                if (
                    not answered
                    or answered > at
                    or not answer
                    or unsafe(answer)
                    or item.get("version_ambiguous")
                    or item.get("event_date_invalid")
                    or not row_matches_symbol(item, sym)
                ):
                    continue
                result.setdefault(sym, []).append(
                    dict(
                        answer=answer,
                        answered_at=answered.isoformat(),
                        qa_id=item["qa_id"],
                        revision=item.get("revision_no"),
                    )
                )
    except Exception:
        return {}
    return result


async def freeze(db, run, at, latent_snapshot, settings):
    day = str(run["trade_date"])
    stamp = at.astimezone(UTC).replace(tzinfo=None)
    if stamp > cutoff(day):
        raise MissingInputs("PAST_CUTOFF")
    sources = coverage(db, day, at)
    metadata = review_metadata(db, day, stamp + timedelta(microseconds=1))
    if not metadata.aliases_available:
        raise MissingInputs("LHB_IDENTITIES")
    latent, version = latent_snapshot(db, at)
    cap = dict(latent=latent)
    review = _build_offline_panoramic(db, day, metadata, capture=cap, at=at)
    if cap["base"]["quota_policy"]["stage_key"] not in STAGES:
        raise MissingInputs("EMOTION")
    names = frozen_names(db, day, stamp)
    news = [r for r in dated_public_items(db, day, at) if not unsafe(r.title + r.summary)]
    events = evidence(news, names)
    gate = get_current_market_gate(db, trade_date=day)
    camps = review["capital_camps"]
    context = slot_context(
        db,
        day,
        "POSTMARKET_1730",
        gate,
        _build_dual_engine_sector_spotlight(db, day),
        camps,
        False,
        live_only=True,
        cutoff_cn=at,
    )
    context["cutoff_cn"] = at.isoformat()
    agent = await run_hybrid_funnel(
        db,
        run_id=run["agent_run_id"],
        trade_date=day,
        raw_items=news,
        settings=settings,
        camps=camps,
        context=context,
        max_picks=8,
        live_only=True,
        prepare_only=True,
        nomination=cap["inputs"],
    )
    hard = [r["symbol"] for r in agent["picks"] if r["grade"] == "AVOID"]
    if hard:
        cap["hard_veto"] = hard
        review = _build_offline_panoramic(db, day, metadata, capture=cap, at=at)
    catalysts = {c["catalyst_id"]: c for c in agent["catalysts"]}
    linked = {
        p["symbol"]: catalysts.get(p.get("catalyst_id"))
        for p in agent["picks"]
        if p["quant_facts"].get("has_catalyst_resonance")
    }
    for item in cap["pool"]:
        symbol = item["symbol"]
        cat = linked.get(symbol) or {}
        item["quant_facts"]["catalyst_mismatch"] = bool(
            cat.get("catalyst_scope") == "ENTITY"
            and cat.get("candidate_symbols")
            and symbol not in cat["candidate_symbols"]
        )
    answers = archived_answers(cap["pool"], day, at, settings)
    for items in answers.values():
        for item in items:
            item["observed_at"] = store.iso(stamp)
    gaps = []
    if not version:
        gaps.append("LATENT_UNAVAILABLE")
    if not answers:
        gaps.append("NO_VERIFIED_ANSWERS")
    if not cap["pulses"]:
        gaps.append("PULSE_UNAVAILABLE")
    if not metadata.versions_available:
        gaps.append("STRATEGY_UNAVAILABLE")
    manifest = dict(
        **cap,
        trade_date=day,
        observed_at=store.iso(stamp),
        rules=store.RULES,
        prompt=store.PROMPT,
        sources=sources,
        latent_version=version,
        gaps=gaps,
        aliases=metadata.alias_rows,
        versions=metadata.versions,
        names={k: sorted(v) for k, v in names.items()},
        events=events,
        answers=answers,
        agent=agent,
        lines=review["mainline_and_height"]["mainlines"],
        review=review,
        news=[
            dict(
                item_id=r.item_id,
                content_hash=r.content_hash,
                first_seen=r.observed_utc,
                release=r.release_utc,
                title=r.title,
                summary=r.summary,
            )
            for r in news
        ],
    )
    return json.loads(store.json_text(manifest))
