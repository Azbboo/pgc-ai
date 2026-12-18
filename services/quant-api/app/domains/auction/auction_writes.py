"""Write the analytical slices in batches and the full candidate/trace set in one transaction."""

import json
from datetime import datetime
from typing import Any

from app.utils.math_safe import safe_float

from .time_rules import utc_stamp


def write_slice(db, statement: str, rows: list[tuple]) -> None:
    # DuckDB executemany otherwise runs a transaction for each of 5,000+ stocks.
    prefix, values = statement.split("VALUES", 1)
    for i in range(0, len(rows), 500):
        batch = rows[i : i + 500]
        db.execute(
            prefix + "VALUES " + ",".join([values.strip()] * len(batch)),
            [value for row in batch for value in row],
        )


def _write_trace(db, td: str, c: dict[str, Any], now: datetime, rank: int) -> None:
    tp = c.get("trace_payload")
    if not isinstance(tp, dict):
        return
    routing = {**(tp.get("model_routing_json") or {}), "quant_rank": rank}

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


def write_scores(db, td: str, candidates: list[dict], now: datetime) -> None:
    for rank, c in enumerate(candidates):
        updated = db.execute_returning_one(
            """UPDATE auction_candidates_daily SET dual_ai_prob=?, dual_ai_raw=?, pro_score=?,
               k3_risk=?, dual_veto=?, verdict_tier=?, updated_at=?
               WHERE trade_date=? AND symbol=? AND is_frozen=TRUE AND updated_at>=? AND updated_at<=? RETURNING symbol""",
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
            ],
        )
        if not updated:
            raise RuntimeError("Frozen candidate changed during scoring")
        _write_trace(db, td, c, now, rank)


def write_candidates(db, td: str, res: dict, now: datetime, recorded: bool) -> None:
    for rank, c in enumerate(res["candidates"] + res["bellwethers"]):
        cid = f"auc_{td}_{c['symbol']}"
        db.execute(
            "DELETE FROM auction_candidates_daily WHERE candidate_id = ? OR (trade_date = ? AND symbol = ?)",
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
        _write_trace(db, td, c, now, rank)
