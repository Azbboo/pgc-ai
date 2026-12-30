"""Bind a single immutable decision to the first match, order, calibration and case inputs."""

import json
from datetime import UTC, datetime

from app.engines.call_auction.dual_scorer import _lookup_band_adjust
from app.engines.call_auction.v6_scorer import qualify_v6_verdict
from app.utils.auction_observations import has_match

from .case_evidence import case_digest, decode_routing
from .frozen_quotes import frozen_quote
from .lease import lock_target_day
from .scorer_version import RULES_VERSION
from .time_rules import in_commit_window, prior_session, utc_stamp


class BatchChanged(RuntimeError):
    pass


def rows_of(data):
    return [*data["candidates"], *data["bellwethers"]]


def freeze_inputs(data, meta, td, expect_ai):
    if (
        not meta
        or meta.get("td") != td
        or not meta.get("fresh_freeze_eligible")
        or not meta.get("fresh_matches")
        or not isinstance(meta.get("observed_matches"), dict)
    ):
        return False
    try:
        at = datetime.fromisoformat(meta["observed_at"]) if meta.get("observed_at") else None
    except (TypeError, ValueError):
        return False
    if not at or not at.tzinfo or not in_commit_window(td, at):
        return False
    originals = rows_of(data)
    if not originals:
        return False
    shared = {
        key: data[key]
        for key in (
            "trade_date",
            "emotion",
            "themes",
            "theme_members",
            "matched_auctions",
            "observation_items",
            "nuclear_warnings",
            "overheat_warnings",
            "_coverage",
            "_r08",
            "_prev_td",
            "_calibration",
            "rules_version",
            "scorer_version",
            "recoverable_original",
        )
    }
    shared.update(
        expect_ai=bool(expect_ai and data["candidates"]),
        ordered_symbols=[c["symbol"] for c in originals],
        count=len(originals),
    )
    parts = []
    for i, c in enumerate(originals):
        quote = meta["observed_matches"].get(c["symbol"])
        if (
            not quote
            or not has_match(quote)
            or quote["symbol"] != c["symbol"]
            or quote["m_price"] != c["m_price"]
            or quote["auc_pct_chg"] != c["auc_pct_chg"]
            or quote["auc_amt"] != c["auc_amt"]
            or c.get("is_observation") is not False
        ):
            return False
        match = dict(quote, trade_date=td, observed_at=meta["observed_at"], source="daily_auc")
        if c["_raw"]["raw_obp"] is None:
            match.pop("open_bid_pct", None)
        meta["observed_matches"][c["symbol"]] = match
        origin = {k: v for k, v in c.items() if k != "trace_payload"}
        parts.append(
            dict(
                origin=origin,
                frozen_match=match,
                quant_rank=i,
                main_pool_rank=c.get("main_pool_rank"),
                main_pool_eligible=c.get("main_pool_eligible", False),
                market_ctx=c.get("trace_payload", {}).get("market_ctx_json", {}),
                case_digest=case_digest(c.get("similar_cases", [])),
                proof="prev_td_risk_plus_dual_name_and_live_match",
                risk_date=c["_risk_date"],
                suspend_feed_success_known=False,
            )
        )
    shared["row_digests"] = [case_digest(p) for p in parts]
    batch = data["batch_id"] = case_digest(shared)
    for i, (c, part) in enumerate(zip(originals, parts, strict=True)):
        c["_batch_id"] = batch
        c["_evidence"] = {
            "v6_original": part,
            "batch_id": batch,
            "scorer_version": "v6",
            "rules_version": RULES_VERSION,
            "revision": 0,
        }
        if i == 0:
            c["_evidence"]["v6_batch"] = shared
    return True


def original_batch(db, td, at, rows=None):
    """Validate *all* rows before returning even one. No current-market reconstruction."""
    if rows is None:
        rows = db.fetchall_dicts(
            "SELECT * FROM auction_candidates_daily WHERE trade_date=? AND is_frozen", [td]
        )
    traces = db.fetchall_dicts("SELECT * FROM auction_ai_score_traces WHERE trade_date=?", [td])
    try:
        return _validate(td, at, rows, traces)
    except (TypeError, IndexError, AttributeError, KeyError, ValueError, OverflowError) as exc:
        raise BatchChanged("Invalid V6 frozen evidence") from exc


def guard_orphan(db, td, at):
    """A visible V6 receipt cannot coexist with an empty or legacy candidate set."""
    until = at.astimezone(UTC).replace(tzinfo=None)
    traces = db.fetchall_dicts(
        """SELECT model_routing_json FROM auction_ai_score_traces
        WHERE trade_date=? AND created_at<=?""",
        [td, until],
    )
    for trace in traces:
        route = decode_routing(trace.get("model_routing_json")) or {}
        if (
            "v6_original" in route
            or "v6_batch" in route
            or (
                "frozen_match" in route
                and (
                    route.get("scorer_version") == "v6"
                    or route.get("rules_version") == RULES_VERSION
                    or (
                        isinstance(route["frozen_match"], dict)
                        and route["frozen_match"].get("source") == "daily_auc"
                    )
                )
            )
        ):
            raise BatchChanged("Orphaned V6 original")


def _check_tier(original, row, revision, eligible):
    votes = ("dual_ai_prob", "dual_ai_raw", "pro_score", "k3_risk", "dual_veto")
    current = dict(original, **{k: row[k] for k in votes})
    if (
        type(eligible) is not bool
        or original.get("main_pool_eligible", False) is not eligible
        or bool(original.get("is_locked_yizi")) == eligible
        or original.get("scorer_version") != "v6"
        or original["verdict_tier"] != qualify_v6_verdict(original)
        or row["verdict_tier"] != qualify_v6_verdict(current)
        or (not revision and any(original[k] != row[k] for k in votes))
        or (eligible and original["v6_score"] != original["hunter_score"])
    ):
        raise BatchChanged("Inconsistent frozen verdict")


def _check_calibration(shared, row, trace):
    raw = round(0.5 * row["pro_score"] + 0.5 * (100 - row["k3_risk"]), 1)
    cap = 15.0 if row["dual_veto"] else 100.0
    raw = min(raw, cap)
    adjust = round(_lookup_band_adjust(raw, shared["_calibration"]["adjustments"]), 1)
    calibrated = round(max(0, min(raw + adjust, cap)), 1)
    if (
        not 0 <= raw <= cap
        or not -18 <= adjust <= 3
        or row["dual_ai_raw"] != raw
        or trace["band_adjust"] != adjust
        or row["dual_ai_prob"] != calibrated
    ):
        raise BatchChanged("Inconsistent calibration revision")


def _validate(td, at, rows, traces):
    trace_map = {t["symbol"]: t for t in traces}
    if not rows or len(trace_map) != len(traces) or len(rows) != len(traces):
        raise BatchChanged("Missing or duplicate originals")
    ordered = []
    for row in rows:
        sym = row["symbol"]
        trace = trace_map[sym]
        routing = decode_routing(trace["model_routing_json"])
        rank = routing["quant_rank"]
        if (
            type(rank) is not int
            or row["candidate_id"] != f"auc6_{td}_{sym}"
            or str(row["trade_date"])[:10] != td
            or row["is_frozen"] is not True
            or routing["scorer_version"] != "v6"
            or routing["rules_version"] != RULES_VERSION
            or trace["created_at"] != row["updated_at"]
            or not frozen_quote(td, at, row, trace)
        ):
            raise BatchChanged("Mismatched candidate")
        ordered.append((rank, row, trace, routing))
    ordered.sort(key=lambda x: x[0])
    shared = ordered[0][3]["v6_batch"]
    batch = case_digest(shared)
    if (
        shared["trade_date"] != td
        or shared["_prev_td"] != prior_session(td)
        or shared["scorer_version"] != "v6"
        or shared["rules_version"] != RULES_VERSION
        or shared["count"] != len(rows)
        or len(shared["row_digests"]) != len(rows)
        or shared["ordered_symbols"] != [row["symbol"] for _, row, _, _ in ordered]
        or len({r["created_at"] for r in rows}) != 1
    ):
        raise BatchChanged("Mismatched batch")
    locked = False
    revisions = set()
    for i, (rank, row, trace, routing) in enumerate(ordered):
        part = routing["v6_original"]
        original = part["origin"]
        match = routing["frozen_match"]
        eligible = part["main_pool_eligible"]
        locked |= not eligible
        if (
            type(routing["revision"]) is not int
            or routing["revision"] not in (0, 1)
            or (routing["revision"] and not (eligible and i < 15 and shared["expect_ai"]))
            or (not routing["revision"] and row["updated_at"] != row["created_at"])
            or match["source"] != "daily_auc"
            or row["created_at"] >= utc_stamp(td, 9, 27).replace(second=30)
            or not in_commit_window(td, datetime.fromisoformat(match["observed_at"]))
            or datetime.fromisoformat(match["observed_at"]).astimezone(UTC).replace(tzinfo=None)
            > row["created_at"]
        ):
            raise BatchChanged("Invalid revision or observation clock")
        _check_tier(original, row, routing["revision"], eligible)
        if eligible:
            _check_calibration(shared, row, trace)
            if (
                any(
                    row[k] != trace[v]
                    for k, v in (
                        ("dual_ai_raw", "ai_raw"),
                        ("dual_ai_prob", "ai_prob"),
                        ("pro_score", "pro_median"),
                        ("k3_risk", "k3_median"),
                    )
                )
                or routing.get("case_inputs_invalid")
                or (original["similar_cases"] and routing.get("case_inputs_sha256") != part["case_digest"])
            ):
                raise BatchChanged("Score or case evidence differs from candidate")
        decision = routing.get("decision_at_utc")
        if decision:
            instant = datetime.fromisoformat(decision)
            if (
                not instant.tzinfo
                or instant > at
                or instant.astimezone(UTC).replace(tzinfo=None) < row["created_at"]
                or not routing["revision"]
                or not routing.get("ai_degraded_reason")
            ):
                raise BatchChanged("Invalid degradation clock")
        elif routing["revision"] and not routing.get("mode"):
            raise BatchChanged("Missing revision mode")
        if eligible and i < 15:
            revisions.add((routing["revision"], row["updated_at"], routing.get("decision_at_utc")))
        if (
            rank != i
            or part["quant_rank"] != i
            or routing["batch_id"] != batch
            or case_digest(part) != shared["row_digests"][i]
            or part["frozen_match"] != match
            or match["trade_date"] != td
            or match["symbol"] != row["symbol"]
            or original["symbol"] != row["symbol"]
            or original["m_price"] != match["m_price"]
            or part["risk_date"] != shared["_prev_td"]
            or original["hunter_score"] != row["hunter_score"]
            or original["gate_passed"] != row["gate_passed"]
            or original["sector_score"] != row["sector_score"]
            or (eligible and locked)
            or (not eligible) != (row["verdict_tier"] == "LOCKED_LIMIT")
            or part["main_pool_rank"] != (i + 1 if eligible else None)
            or original.get("main_pool_rank") != part["main_pool_rank"]
            or original.get("is_observation") is not False
            or (
                eligible
                and (
                    decode_routing(trace["briefs_json"]) != original["brief"]
                    or decode_routing(trace["market_ctx_json"]) != part["market_ctx"]
                    or case_digest(routing.get("case_inputs", [])) != part["case_digest"]
                    or json.loads(trace["fewshot_ids_json"])
                    != [c["outcome_id"] for c in original["similar_cases"]]
                )
            )
        ):
            raise BatchChanged("Changed origin, input or order")
    if len(revisions) > 1:
        raise BatchChanged("Mixed revisions")
    return shared, ordered


def verify_write(tx, td, candidates, at):
    lock_target_day(tx, td)
    if not candidates:
        raise BatchChanged("Empty update")
    if candidates[0].get("scorer_version") != "v6":
        if tx.fetch_scalar(
            "SELECT 1 FROM auction_candidates_daily WHERE trade_date=? AND is_frozen AND LEFT(candidate_id,5)='auc6_'",
            [td],
        ):
            raise BatchChanged("Wrong scorer")
        return
    _, rows = original_batch(tx, td, at.replace(tzinfo=UTC) if at.tzinfo is None else at)
    head = [r for r in rows if r[3]["v6_original"]["main_pool_eligible"]][:15]
    if not head or len(head) != len(candidates):
        raise BatchChanged("Wrong score count")
    for i, (_, row, _, routing) in enumerate(head):
        c = candidates[i]
        original = routing["v6_original"]["origin"]
        if (
            c["symbol"] != row["symbol"]
            or c.get("_batch_id") != routing["batch_id"]
            or c["main_pool_rank"] != i + 1
            or routing["revision"] != 0
            or c["brief"] != original["brief"]
            or c["similar_cases"] != original["similar_cases"]
            or c["_original_hunter_score"] != row["hunter_score"]
        ):
            raise BatchChanged("Stale score write")
