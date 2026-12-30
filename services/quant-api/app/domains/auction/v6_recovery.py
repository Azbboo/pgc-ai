"""Restore V6 directly from transactional evidence, independent of current rules or data."""

from datetime import UTC, datetime

from .hot_cache import AI_MODES, QUANT, matrix_engine
from .v6_evidence import BatchChanged, original_batch


def is_v6(rows):
    return any(r["candidate_id"].startswith("auc6_") for r in rows)


def restore(db, td, at, rows=None):
    shared, ordered = original_batch(db, td, at, rows)
    main, bells = [], []
    status = "pending" if shared["expect_ai"] else "quant_only"
    stamp, failover = None, False
    for _, row, _trace, routing in ordered:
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


def valid_hot(db, td, at, hot):
    if not hot:
        return None
    if hot.get("scorer_version") != "v6":
        if db.fetch_scalar(
            "SELECT 1 FROM auction_candidates_daily WHERE trade_date=? AND is_frozen AND LEFT(candidate_id,5)='auc6_'",
            [td],
        ):
            return None
        return hot
    try:
        current = restore(db, td, at)
    except BatchChanged:
        return None
    if any(
        current.get(k) != hot.get(k)
        for k in ("batch_id", "recorded_at_utc", "ai_updated_at_utc", "ai_status", "ordered_symbols")
    ):
        return None
    if len(current["candidates"]) != len(hot["candidates"]):
        return None
    for row, cached in zip(current["candidates"], hot["candidates"], strict=True):
        if any(
            row[k] != cached.get(k)
            for k in (
                "symbol",
                "dual_ai_raw",
                "dual_ai_prob",
                "verdict_tier",
                "gate_passed",
                "_parts",
                "_raw",
            )
        ):
            return None
    return hot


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
