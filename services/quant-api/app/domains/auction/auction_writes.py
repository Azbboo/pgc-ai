"""Write the analytical slices in batches and the full candidate/trace set in one transaction."""

import json
from datetime import UTC, datetime
from typing import Any

from app.utils.math_safe import safe_float

from .case_evidence import case_digest, checked_inputs, decode_routing
from .lease import lock_target_day, renew_active
from .time_rules import utc_stamp
from .v6_evidence import BatchChanged, verify_write


def write_slice(
    db, statement: str, rows: list[tuple], *, replace_day: str = "", read_merged_auction: bool = False
) -> list[dict] | None:
    # DuckDB executemany otherwise runs a transaction for each of 5,000+ stocks.
    prefix, values = statement.split("VALUES", 1)
    if not rows:
        return
    olap = getattr(db, "olap", db)
    renew_active()
    # DuckDBClient's transaction holds the connection RLock across BEGIN, all chunks and COMMIT.
    with olap.oltp_transaction():
        renew_active()
        if replace_day:
            if replace_day not in {"daily_auction", "theme_auction_daily"}:
                raise ValueError("Invalid auction slice")
            olap.execute(f"DELETE FROM {replace_day} WHERE trade_date=?", [rows[0][0]])
        for i in range(0, len(rows), 500):
            batch = rows[i : i + 500]
            olap.execute(
                prefix + "VALUES " + ",".join([values.strip()] * len(batch)),
                [value for row in batch for value in row],
            )
        merged = (
            olap.fetchall_dicts(
                "SELECT * FROM daily_auction WHERE trade_date=? ORDER BY symbol", [rows[0][0]]
            )
            if read_merged_auction
            else None
        )
        renew_active()
    return merged


def legacy_digest(row, match):
    # Case inputs are checked against the committed trace at enrichment time.
    transient = {"_diagnostics", "_original_updated_at", "ai_degraded_reason", "similar_cases"}
    return case_digest([match, {k: v for k, v in row.items() if k not in transient}])


def _write_trace(db, td: str, c: dict[str, Any], now: datetime, rank: int, members=None, match=None, prior=None) -> None:
    tp = c.get("trace_payload")
    if not isinstance(tp, dict):
        if not match:
            return
        # Locked limits have no scoring payload. Their observed quote still belongs to the batch.
        tp = {
            "briefs_json": {"symbol": c["symbol"], "trade_date": td},
            "model_routing_json": {"quote_only": True},
        }
    routing = {**(tp.get("model_routing_json") or {}), "quant_rank": rank}

    if prior:
        routing["quant_rank"] = prior.get("quant_rank", rank)
        if "v6_original" in prior:
            for k in ("v6_original", "v6_batch", "scorer_version", "rules_version", "batch_id"):
                if k in prior:
                    routing[k] = prior[k]
            routing["revision"] = prior["revision"] + 1
            routing["display"] = {k:c[k] for k in ("pro_thesis","risk_reason") if k in c}
    else:
        routing.update(c.pop("_evidence", {}))
        if c.get("scorer_version") == "v6":
            routing.update(scorer_version="v6", rules_version="auction-v6.0")

    if match:
        routing["frozen_match"] = match
        if "v6_original" not in routing:
            routing["legacy_projection"] = legacy_digest(c, match)

    cases = checked_inputs(td, tp.get("fewshot_ids_json", []), c.get("similar_cases", []))
    if cases is None:
        routing["case_inputs_invalid"] = True
        c["similar_cases"] = None
    elif cases:
        routing["case_inputs"] = cases
        routing["case_inputs_sha256"] = case_digest(cases)
    if rank == 0 and members and "v6_batch" not in routing:
        routing["theme_members"] = members

    def dump(key, default):
        return json.dumps(tp.get(key) or default, ensure_ascii=False)

    tid = f"trc_{td}_{c['symbol']}"
    db.execute(
        "DELETE FROM auction_ai_score_traces WHERE trace_id = ? OR (trade_date = ? AND symbol = ?)",
        [tid, td, c["symbol"]],
    )
    db.execute(
        """
        INSERT INTO auction_ai_score_traces
        (trace_id, trade_date, symbol, briefs_json, market_ctx_json, fewshot_ids_json,
         pro_samples_json, k3_samples_json, pro_median, k3_median, band_adjust,
         ai_raw, ai_prob, model_routing_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            tid,
            td,
            c["symbol"],
            dump("briefs_json", {}),
            dump("market_ctx_json", {}),
            dump("fewshot_ids_json", []),
            dump("pro_samples_json", []),
            dump("k3_samples_json", []),
            safe_float(tp.get("pro_median")),
            safe_float(tp.get("k3_median")),
            safe_float(tp.get("band_adjust")),
            safe_float(tp.get("ai_raw")),
            safe_float(tp.get("ai_prob")),
            json.dumps(routing, ensure_ascii=False),
            now,
        ],
    )


def _version(c):
    stamp = c.get("_original_updated_at")
    if not stamp or "_original_hunter_score" not in c:
        raise BatchChanged("Missing original candidate revision")
    if isinstance(stamp, str):
        stamp = datetime.fromisoformat(stamp)
    if stamp.tzinfo:
        stamp = stamp.astimezone(UTC).replace(tzinfo=None)
    return stamp, c["_original_hunter_score"]


def write_degradation(db, td, candidates, reason, at):
    """Keep the quant inputs, samples, references and timestamps intact."""
    verify_write(db, td, candidates, at)
    for c in candidates:
        row = db.fetchone_dict(
            "SELECT model_routing_json FROM auction_ai_score_traces WHERE trade_date=? AND symbol=?",
            [td, c["symbol"]],
        )
        if not row:
            continue
        routing = decode_routing(row["model_routing_json"]) or {}
        if "v6_original" in routing:
            routing["revision"] += 1
        routing.update(
            c.get("_diagnostics", {}),
            ai_degraded_reason=reason,
            decision_at_utc=at.astimezone(UTC).isoformat(),
        )
        if not db.execute_returning_one(
            """UPDATE auction_ai_score_traces SET model_routing_json=? WHERE trade_date=? AND symbol=?
               AND EXISTS (SELECT 1 FROM auction_candidates_daily WHERE trade_date=? AND symbol=?
                 AND is_frozen=TRUE AND updated_at=? AND hunter_score=?) RETURNING symbol""",
            [json.dumps(routing, ensure_ascii=False), td, c["symbol"], td, c["symbol"], *_version(c)],
        ):
            raise BatchChanged("Frozen candidate changed during scoring")


def write_scores(db, td: str, candidates: list[dict], now: datetime, members=None) -> None:
    verify_write(db, td, candidates, now)
    for rank, c in enumerate(candidates):
        updated = db.execute_returning_one(
            """UPDATE auction_candidates_daily SET dual_ai_prob=?, dual_ai_raw=?, pro_score=?,
               k3_risk=?, dual_veto=?, verdict_tier=?, updated_at=?
               WHERE trade_date=? AND symbol=? AND is_frozen=TRUE AND updated_at>=? AND updated_at<=?
               AND updated_at=? AND hunter_score=? RETURNING symbol""",
            [
                c["dual_ai_prob"],
                c["dual_ai_raw"],
                c["pro_score"],
                c["k3_risk"],
                c["dual_veto"],
                c["verdict_tier"],
                now,
                td,
                c["symbol"],
                utc_stamp(td),
                now,
                *_version(c),
            ],
        )
        if not updated:
            raise BatchChanged("Frozen candidate changed during scoring")
        # The scoring pass replaces the trace, never the first observation.
        trace = db.fetchone_dict(
            "SELECT model_routing_json FROM auction_ai_score_traces WHERE trade_date=? AND symbol=?",
            [td, c["symbol"]],
        )
        routing = decode_routing(trace["model_routing_json"]) if trace else None
        _write_trace(db, td, c, now, rank, members, (routing or {}).get("frozen_match"), routing)


def write_candidates(db, td: str, res: dict, now: datetime, recorded: bool) -> None:
    lock_target_day(db, td)
    # Protect any existing is_frozen=TRUE rows & traces regardless of query clock visibility.
    protected = {
        str(r["symbol"]).upper()
        for r in db.fetchall_dicts(
            "SELECT symbol FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE",
            [td],
        )
    }
    if protected:
        return
    v6 = res.get("scorer_version") == "v6"
    if recorded:
        for r in db.fetchall_dicts("SELECT outcome_id, symbol FROM auction_ai_outcomes WHERE trade_date=?", [td]):
            if r["symbol"] in {c["symbol"] for c in res["candidates"] + res["bellwethers"]} and (
                v6 or r["outcome_id"].startswith("a2_")
            ):
                raise BatchChanged("Outcome conflicts with new original")
    if res.get("matched_auctions"):
        # Replace derived rows together, including symbols that left the ranked set.
        db.execute("DELETE FROM auction_candidates_daily WHERE trade_date=? AND is_frozen IS NOT TRUE", [td])
        db.execute(
            """DELETE FROM auction_ai_score_traces WHERE trade_date=? AND symbol NOT IN
               (SELECT symbol FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE)""",
            [td, td],
        )
    for rank, c in enumerate(res["candidates"] + res["bellwethers"]):
        if c.get("trace_payload"):
            c["_original_updated_at"] = now.replace(tzinfo=UTC).isoformat()
            c["_original_hunter_score"] = c["hunter_score"]
        prefix = "auc6" if v6 else "auc"
        cid = f"{prefix}_{td}_{c['symbol']}"
        db.execute(
            "DELETE FROM auction_candidates_daily WHERE (candidate_id = ? OR (trade_date = ? AND symbol = ?)) AND is_frozen IS NOT TRUE",
            [cid, td, c["symbol"]],
        )
        db.execute(
            """
            INSERT INTO auction_candidates_daily
            (candidate_id, trade_date, symbol, name, strategy_tags_json, hunter_score, hunter_grade,
             sector_name, sector_score, peer_rank, seal_state, chg_risk_flag, gate_passed,
             veto_reasons_json, dual_ai_prob, dual_ai_raw, pro_score, k3_risk, dual_veto,
             verdict_tier, is_frozen, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                cid,
                td,
                c["symbol"],
                c["name"][:64],
                json.dumps(c.get("strategy_tags") or [], ensure_ascii=False),
                safe_float(c.get("hunter_score"), 0.0),
                str(c.get("hunter_grade") or "B"),
                str(c.get("sector_name") or "")[:120],
                int(c.get("sector_score") or 10),
                int(c.get("peer_rank") or 99),
                str(c.get("seal_state") or "none"),
                bool(c.get("chg_risk_flag")),
                bool(c.get("gate_passed", True)),
                json.dumps(c.get("veto_reasons") or [], ensure_ascii=False),
                safe_float(c.get("dual_ai_prob"), 0.0),
                safe_float(c.get("dual_ai_raw"), 0.0),
                safe_float(c.get("pro_score"), 0.0),
                safe_float(c.get("k3_risk"), 0.0),
                bool(c.get("dual_veto")),
                str(c.get("verdict_tier") or "WATCH"),
                recorded,
                now,
                now,
            ],
        )
        if not recorded:
            c.pop("_evidence", None)
        match = res.get("observed_matches", {}).get(c["symbol"]) if recorded else None
        _write_trace(db, td, c, now, rank, res.get("theme_members"), match)
