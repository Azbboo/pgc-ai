"""Restore V6 directly from transactional evidence, independent of current rules or data."""

import json
from datetime import UTC, datetime

from .auction_writes import legacy_digest
from .case_evidence import decode_routing
from .frozen_quotes import frozen_quote
from .hot_cache import AI_MODES, QUANT, matrix_engine
from .time_rules import frozen_row_at_call
from .v6_evidence import BatchChanged, original_batch


def is_v6(rows):
    return any(r["candidate_id"].startswith("auc6_") for r in rows)


def restore(db, td, at, rows=None):
    shared, ordered = original_batch(db, td, at, rows)
    main, bells = [], []
    status = "pending" if shared["expect_ai"] else "quant_only"
    stamp, failover = None, False
    for _, row, trace, routing in ordered:
        part = routing["v6_original"]
        c = dict(part["origin"], _batch_id=routing["batch_id"])
        if not part["main_pool_eligible"]:
            bells.append(c)
            continue
        c.update(
            {
                k: row[k]
                for k in ("dual_ai_raw", "dual_ai_prob", "pro_score", "k3_risk", "dual_veto", "verdict_tier")
            }
        )
        c.update(
            band_adjust=trace["band_adjust"],
            _original_updated_at=row["updated_at"].replace(tzinfo=UTC).isoformat(),
            _original_hunter_score=row["hunter_score"],
            trace_payload={"market_ctx_json": part["market_ctx"]},
        )
        if routing["revision"]:
            failover |= bool(routing.get("failover"))
            if routing.get("decision_at_utc"):
                stamp = routing["decision_at_utc"]
                if datetime.fromisoformat(stamp) > at:
                    raise BatchChanged("Invisible degradation")
                status = "degraded"
                c["ai_degraded_reason"] = routing["ai_degraded_reason"]
            else:
                status = "ready"
                stamp = c["_original_updated_at"]
                c["engine_mode"] = routing["mode"] if routing["mode"] in AI_MODES else QUANT
                c.pop("pro_thesis", None)
                c.pop("risk_reason", None)
                for k in ("pro_thesis", "risk_reason"):
                    if isinstance(routing.get("display"), dict) and k in routing["display"]:
                        c[k] = routing["display"][k]
        main.append(c)
    return dict(
        shared,
        candidates=main,
        bellwethers=bells,
        engine_mode=matrix_engine(main),
        batch_id=ordered[0][3]["batch_id"],
        is_frozen=True,
        ai_status=status,
        failover=failover,
        ai_updated_at_utc=stamp,
        recorded_at_utc=ordered[0][1]["created_at"].replace(tzinfo=UTC).isoformat(),
    )


def _legacy_matches(db, td, at, hot):
    """A legacy key has no manifest. Verify every rank and revision in a single PG view."""
    rows = db.fetchall_dicts(
        """SELECT c.*, t.model_routing_json, t.briefs_json, t.created_at trace_at
           FROM auction_candidates_daily c LEFT JOIN auction_ai_score_traces t
             ON c.trade_date=t.trade_date AND c.symbol=t.symbol
           WHERE c.trade_date=? AND c.is_frozen""",
        [td],
    )
    cached = hot["candidates"] + hot["bellwethers"]
    if not rows or len(rows) != len(cached) or is_v6(rows):
        return False
    slots = set()
    status, revision = None, None
    for r in rows:
        route = decode_routing(r["model_routing_json"]) or {}
        rank = route.get("quant_rank")
        if (
            type(rank) is not int
            or rank in slots
            or not 0 <= rank < len(rows)
            or not frozen_row_at_call(td, r["created_at"], r["updated_at"], at)
            or r["created_at"].replace(tzinfo=UTC).isoformat() != hot["recorded_at_utc"]
            or r["updated_at"] != r["trace_at"]
        ):
            return False
        slots.add(rank)
        c = cached[rank]
        trace = dict(r, created_at=r["trace_at"])
        quote = frozen_quote(td, at, r, trace)
        for key in ("strategy_tags", "veto_reasons"):
            stored = r[key + "_json"]
            if (c.get(key) or []) != (json.loads(stored) if isinstance(stored, str) else stored):
                return False
        if (
            not quote
            or route.get("legacy_projection") != legacy_digest(c, route["frozen_match"])
            or c.get("m_price") != round(quote["m_price"], 2)
            or c.get("name") != r["name"]
            or c.get("hunter_grade", "B") != r["hunter_grade"]
            or c.get("gate_passed", True) != r["gate_passed"]
            or bool(c.get("chg_risk_flag")) != r["chg_risk_flag"]
            or (c.get("seal_state") or "none") != r["seal_state"]
            or (c.get("sector_name") or "")[:120] != r["sector_name"]
            or c.get("sector_score") != r["sector_score"]
            or c.get("peer_rank") != r["peer_rank"]
            or ("brief" in c and c["brief"] != decode_routing(r["briefs_json"]))
        ):
            return False
        if (rank >= len(hot["candidates"])) != (r["verdict_tier"] == "LOCKED_LIMIT") or any(
            c.get(k) != r[k]
            for k in (
                "symbol",
                "hunter_score",
                "dual_ai_raw",
                "dual_ai_prob",
                "dual_veto",
                "pro_score",
                "k3_risk",
                "verdict_tier",
            )
        ):
            return False
        if route.get("decision_at_utc"):
            decision = datetime.fromisoformat(route["decision_at_utc"])
            if (
                not route.get("ai_degraded_reason")
                or not r["updated_at"].replace(tzinfo=UTC) <= decision <= at
            ):
                return False
            status, revision = "degraded", route["decision_at_utc"]
        elif route.get("mode") in AI_MODES:
            status, revision = "ready", r["updated_at"].replace(tzinfo=UTC).isoformat()
        elif r["created_at"] != r["updated_at"] and not route.get("mode"):
            return False
    return hot.get("ai_updated_at_utc") == revision and (
        hot["ai_status"] == status if status else hot["ai_status"] in ("pending", "quant_only")
    )


def valid_hot(db, td, at, hot):
    if not hot:
        return None
    if hot.get("scorer_version") != "v6":
        try:
            return hot if _legacy_matches(db, td, at, hot) else None
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    try:
        current = restore(db, td, at)
    except BatchChanged:
        return None
    # Never decorate or score a cache-supplied row. Bind all public fields (including
    # bells) and the private decision inputs, then use the validated PG revision.
    if any(
        current.get(k) != hot.get(k)
        for k in current
        if k not in ("candidates", "bellwethers", "failover", "expect_ai", "count", "row_digests")
    ):
        return None
    transient = {"trace_payload", "_original_updated_at", "_diagnostics", "ai_degraded_reason"}

    def payload(rows):
        return [{k: v for k, v in row.items() if k not in transient} for row in rows]

    for key in ("candidates", "bellwethers"):
        if payload(current[key]) != payload(hot[key]):
            return None
    if hot.get("_retry_reason") == "temporary" and current["ai_status"] == "pending":
        current["_retry_reason"] = "temporary"
        for row, cached in zip(current["candidates"], hot["candidates"], strict=True):
            if "_diagnostics" in cached:
                row["_diagnostics"] = cached["_diagnostics"]
    return current


def _summary(td, data, recorded, *, missed_reason="", timings=None):
    from app.engines.call_auction.dual_scorer import observation_only
    from app.engines.call_auction.v6_scorer import qualify_v6_verdict

    cores = [
        c["symbol"]
        for c in data["candidates"]
        if c.get("verdict_tier") == "CORE_MEAT"
        and (
            qualify_v6_verdict(c) == "CORE_MEAT"
            if c.get("scorer_version") == "v6"
            else not observation_only(c)
        )
    ]
    any_data = bool(data["candidates"] or data["bellwethers"] or data["themes"])
    count = (
        sum(c.get("verdict_tier", "WATCH") not in (None, "LOCKED_LIMIT") for c in data["candidates"])
        if recorded
        else 0
    )
    if count:
        outcome_state = "frozen_candidates"
    elif recorded and data["themes"]:
        outcome_state = "themes_only_unsettleable"
    elif data["candidates"] or data["themes"]:
        outcome_state = "recomputed"
    elif data["bellwethers"]:
        outcome_state = "bellwethers_only_unsettleable"
    else:
        outcome_state = "empty"
    message = "竞价已定格" if recorded else "已按历史资料复算，保留与原始记录的区别"
    payload = {
        "ok": True,
        "trade_date": td,
        "is_frozen": recorded,
        "outcome_state": outcome_state,
        "settleable_candidate_count": count,
        "message": message if any_data else "暂无符合条件的竞价记录",
        "candidate_count": len(data["candidates"]),
        "theme_count": len(data["themes"]),
        "bellwether_count": len(data["bellwethers"]),
        "core_count": len(cores),
        "engine_mode": data["engine_mode"],
        "ai_status": data["ai_status"],
    }
    if missed_reason:
        payload["freeze_missed_reason"] = missed_reason
    if timings:
        payload["stage_timings_ms"] = timings
    return payload, cores
