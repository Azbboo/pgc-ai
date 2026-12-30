"""Reconstruct the original batch and scoring order without a second market fetch."""

import json
from datetime import UTC, datetime
from typing import Any

from app.engines.call_auction import apply_tail_guard_to_candidate, compute_sector_strength_v3
from app.utils.math_safe import safe_float

from .case_evidence import case_digest, decode_routing, verified_cases
from .frozen_quotes import LOCKED_DISPLAY, frozen_quote
from .hot_cache import AI_MODES, QUANT, auction_context, matrix_engine
from .pipeline_service import _load_or_fetch_tick_features
from .scorer_version import scorer_version
from .sector_members_helper import load_theme_members_for_date
from .time_rules import created_at_call, frozen_at_call, frozen_row_at_call
from .v6_evidence import guard_orphan
from .v6_recovery import is_v6, restore


def _decode(row, key, default):
    try:
        raw = row.get(key)
        data = json.loads(raw) if isinstance(raw, str) else raw
        return data if isinstance(data, type(default)) else default
    except ValueError:
        return default


def _utc(value):
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _stamp(value):
    return _utc(value).isoformat()


def committed_revision(db, td, at, batch, *, verify_inputs=False):
    """Recover a committed score using only transactional rows plus the original hot quotes."""
    if batch.get("scorer_version") == "v6":
        current = restore(db, td, at)
        if current["batch_id"] != batch["batch_id"] or current["ai_status"] != "pending":
            return current
        if verify_inputs:
            batch.update(current)
        return None
    until = at.astimezone(UTC).replace(tzinfo=None)
    rows = db.fetchall_dicts(
        """SELECT c.symbol,c.created_at,c.updated_at,c.hunter_score,c.dual_ai_prob,c.dual_ai_raw,c.pro_score,
                  c.k3_risk,c.dual_veto,c.verdict_tier,t.model_routing_json,t.fewshot_ids_json
           FROM auction_candidates_daily c JOIN auction_ai_score_traces t
             ON c.trade_date=t.trade_date AND c.symbol=t.symbol
           WHERE c.trade_date=? AND c.is_frozen=TRUE AND c.updated_at<=? AND t.created_at<=?""",
        [td, until, until],
    )
    by_symbol = {
        r["symbol"]: r for r in rows if frozen_row_at_call(td, r.get("created_at"), r.get("updated_at"), at)
    }
    result = []
    latest = None
    failure = None
    failover = False
    for c in batch["candidates"]:
        row = by_symbol.get(c["symbol"])
        if verify_inputs:
            # The cache can disappear or diverge. Never score a different set of examples.
            evidence = (
                verified_cases(td, row["fewshot_ids_json"], decode_routing(row["model_routing_json"]), db=db)
                if row
                else None
            )
            c["similar_cases"] = evidence if evidence == c.get("similar_cases") else None
        if not row:
            result.append(c)
            continue
        routing = _decode(row, "model_routing_json", {})
        failover |= bool(routing.get("failover"))
        mode = routing.get("mode")
        if mode in AI_MODES:
            latest = max(latest or row["updated_at"], row["updated_at"])
            scores = {
                key: row[key]
                for key in (
                    "dual_ai_prob",
                    "dual_ai_raw",
                    "pro_score",
                    "k3_risk",
                    "dual_veto",
                    "verdict_tier",
                )
            }
            result.append({**c, **scores, "engine_mode": mode})
        else:
            try:
                decision = datetime.fromisoformat(routing.get("decision_at_utc") or "")
            except (TypeError, ValueError):
                decision = None
            if (
                decision
                and decision.tzinfo
                and _utc(row["updated_at"]) <= decision <= at
                and routing.get("ai_degraded_reason")
            ):
                failure = routing
                c = {**c, "ai_degraded_reason": routing["ai_degraded_reason"]}
            result.append(c)
    if latest:
        return {
            **batch,
            "ai_status": "ready",
            "ai_updated_at_utc": _stamp(latest),
            "engine_mode": matrix_engine(result),
            "candidates": result,
            "failover": failover,
        }
    if failure:
        return {
            **batch,
            "ai_status": "degraded",
            "ai_updated_at_utc": failure["decision_at_utc"],
            "ai_degraded_reason": failure["ai_degraded_reason"],
            "failover": failover,
            "candidates": result,
        }
    return None


def any_frozen_rows(db, td: str) -> list[dict]:
    return db.fetchall_dicts(
        "SELECT * FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE",
        [td],
    )


def frozen_rows(db, td: str, at: datetime) -> list[dict]:
    rows = db.fetchall_dicts(
        "SELECT * FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE AND updated_at<=?",
        [td, at.astimezone(UTC).replace(tzinfo=None)],
    )
    return [r for r in rows if frozen_row_at_call(td, r.get("created_at"), r.get("updated_at"), at)]


def read_archive(db, cfg, td: str, at: datetime, *, is_live_today: bool, originals=None) -> dict:
    until = at.astimezone(UTC).replace(tzinfo=None)
    cand_rows = []
    if originals is None:
        cand_rows = db.fetchall_dicts(
            """SELECT * FROM auction_candidates_daily WHERE trade_date=?
            AND (updated_at<=? OR (is_frozen AND LEFT(candidate_id,5)='auc6_'))
            ORDER BY dual_ai_prob DESC,hunter_score DESC""",
            [td, until],
        )
        # A newer revision can have replaced every visible row after the request clock.
        # Validate the full V6 group, never substitute recalculated or partial rows.
        frozen = [r for r in cand_rows if r.get("is_frozen")]
        if is_v6(frozen):
            return restore(db,td,at,frozen)
        originals = [
            r
            for r in cand_rows
            if r.get("is_frozen") and frozen_row_at_call(td, r.get("created_at"), r.get("updated_at"), at)
        ]
    if not originals or not is_v6(originals):
        guard_orphan(db, td, at)
    if originals:
        if is_v6(originals):
            return restore(db, td, at, originals)
        cand_rows = originals
    elif is_v6(cand_rows) or scorer_version() == "v6":
        cand_rows = []
    themes = db.fetchall_dicts(
        "SELECT * FROM theme_auction_daily WHERE trade_date = ? ORDER BY sector_score DESC, auc_net DESC, strong_cnt DESC",
        [td],
    )
    auc_map = {
        str(r["symbol"]).upper(): r
        for r in db.fetchall_dicts(
            "SELECT * FROM daily_auction WHERE trade_date=? AND m_price>0 AND auc_vol>0 AND auc_amt>0 AND auc_pct_chg IS NOT NULL",
            [td],
        )
    }
    trace_map = {}
    if cand_rows:
        for trace in db.fetchall_dicts("SELECT * FROM auction_ai_score_traces WHERE trade_date=?", [td]):
            sym = trace["symbol"].upper()
            stamp = trace.get("created_at")
            if originals and not frozen_at_call(td, stamp, at):
                auc_map.pop(sym, None)
            elif stamp and _utc(stamp) <= at:
                trace_map[sym] = trace

    # The daily slice can have been replaced or removed since the auction.
    # Restore the observed copy before filtering, ranking or producing cache metadata.
    if originals:
        for row in originals:
            sym = row["symbol"].upper()
            trace = trace_map.get(sym)
            if quote := frozen_quote(td, at, row, trace):
                auc_map[sym] = quote
            elif trace and "frozen_match" in _decode(trace, "model_routing_json", {}):
                auc_map.pop(sym, None)
    cand_rows = [r for r in cand_rows if str(r["symbol"]).upper() in auc_map]
    is_frozen = bool(originals and cand_rows)

    candidates: list[dict[str, Any]] = []
    bellwethers: list[dict[str, Any]] = []
    tick_features = (
        _load_or_fetch_tick_features(
            db,
            cfg,
            td,
            [],
            persist_olap=False,
            fetch_live_ticks=False,
            is_live_today=is_live_today,
        )
        if cand_rows
        else {}
    )
    ranks = {}
    members_at_call = []
    for r in cand_rows:
        sym = str(r["symbol"]).upper()
        auc = auc_map[sym]
        trc = trace_map.get(sym, {})
        tags = _decode(r, "strategy_tags_json", [])
        vetos = _decode(r, "veto_reasons_json", [])
        brief = _decode(trc, "briefs_json", {})
        routing = _decode(trc, "model_routing_json", {})
        if is_live_today and routing.get("theme_members"):
            members_at_call = routing["theme_members"]
        ranks[sym] = safe_float(routing.get("quant_rank"), 99)
        mode = routing.get("mode")
        engine_mode = mode if mode in AI_MODES else QUANT
        row_out = {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(r.get("name") or sym),
            "strategy_tags": tags,
            "hunter_score": round(safe_float(r.get("hunter_score"), 0.0), 1),
            "hunter_grade": str(r.get("hunter_grade") or "B"),
            "sector_name": str(r.get("sector_name") or ""),
            "sector_score": int(r.get("sector_score") or 10),
            "peer_rank": int(r.get("peer_rank") or 99),
            "seal_state": str(r.get("seal_state") or "none"),
            "chg_risk_flag": bool(r.get("chg_risk_flag")),
            "gate_passed": bool(r.get("gate_passed", True)),
            "veto_reasons": vetos,
            "dual_ai_prob": round(safe_float(r.get("dual_ai_prob"), 0.0), 1),
            "dual_ai_raw": round(safe_float(r.get("dual_ai_raw"), 0.0), 1),
            "pro_score": round(safe_float(r.get("pro_score"), 0.0), 1),
            "k3_risk": round(safe_float(r.get("k3_risk"), 0.0), 1),
            "dual_veto": bool(r.get("dual_veto")),
            "verdict_tier": str(r.get("verdict_tier") or "WATCH"),
            "engine_mode": engine_mode,
            "m_price": round(safe_float(auc.get("m_price"), 0.0), 2),
            "open_bid_pct": round(safe_float(auc.get("open_bid_pct")), 2),
            "auc_pct_chg": round(safe_float(auc.get("auc_pct_chg"), 0.0), 2),
            "auc_amt_yi": round(safe_float(auc.get("auc_amt"), 0.0) / 1e8, 3),
            "auc_vol_ratio": round(safe_float(auc.get("auc_vol_ratio"), 0.0), 2),
            "auc_to_pre_vol_pct": round(safe_float(auc.get("auc_to_pre_vol_pct"), 0.0), 2),
            "auc_net_wan": round(safe_float(auc.get("auc_net"), 0.0) / 1e4, 1),
            "brief": brief,
            "trace_payload": {"market_ctx_json": _decode(trc, "market_ctx_json", {})},
        }
        if row_out["verdict_tier"] == "LOCKED_LIMIT":
            row_out.pop("trace_payload")
            row_out.update(LOCKED_DISPLAY)
            bellwethers.append(row_out)
        else:
            # The archived score already incorporates the one-time adjustment.
            row_out["similar_cases"] = verified_cases(
                td, trc.get("fewshot_ids_json"), decode_routing(trc.get("model_routing_json")), db=db
            )
            row_out["_original_updated_at"] = _stamp(r["updated_at"])
            row_out["_original_hunter_score"] = r["hunter_score"]
            row_out["_tail_guard_applied"] = True
            candidates.append(apply_tail_guard_to_candidate(row_out, tick_features.get(sym)))

    if not themes and cand_rows:
        members = load_theme_members_for_date(db, td)
        if members:
            themes = compute_sector_strength_v3(list(auc_map.values()), members, is_live_today=False)[
                "themes"
            ]
    if originals:
        candidates.sort(key=lambda c: ranks[c["symbol"]])
        bellwethers.sort(key=lambda c: ranks[c["symbol"]])
    result = {
        "trade_date": td,
        "theme_members": members_at_call,
        "scorer_version": "v5" if originals else scorer_version(),
        "is_frozen": is_frozen,
        "themes": themes if auc_map else [],
        "candidates": candidates,
        "bellwethers": bellwethers,
        "engine_mode": matrix_engine(candidates),
        **auction_context(list(auc_map.values())),
    }
    if not is_frozen and result["scorer_version"] == "v6" and auc_map:
        from .input_rows import _projection

        result["_projection"] = case_digest([_projection(auc_map[key]) for key in sorted(auc_map)])
    if is_frozen:
        latest = max(r["updated_at"] for r in cand_rows)
        originals_created = [
            r["created_at"]
            for r in cand_rows
            if created_at_call(td, r.get("created_at"), at) and r["created_at"] <= r["updated_at"]
        ]
        if not originals_created:
            result["is_frozen"] = False
        else:
            result["recorded_at_utc"] = _stamp(max(originals_created))
            if result["engine_mode"] in AI_MODES:
                result["ai_updated_at_utc"] = _stamp(latest)
    return result
