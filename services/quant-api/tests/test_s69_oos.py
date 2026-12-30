"""Explicit research runner: python -m tests.test_s69_oos SNAPSHOT_DIR OUTPUT_DIR.

The production run uses only prior-day state and same-session matches. Persist ranks
for the entire window before the separate pass that reads any outcome bars.
"""

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import input_rows, v6_pipeline
from app.domains.auction import pipeline_service as pipeline
from app.domains.auction.time_rules import next_session
from app.domains.auction.v6_settlement import _bars, observe
from app.engines.call_auction import v6_scorer as rules
from app.engines.call_auction.dual_scorer import score_candidates_dual_async
from app.storage.duckdb_client import DuckDBClient


def left_join(ranks, bars, day, due):
    result = []
    for row in ranks:
        sym = row["symbol"]
        observation = observe(row["m_price"], bars.get((day, sym)), bars.get((due, sym)))
        result.append({**row, **observation})
    return result


def test_missing_leader_never_promotes_reserve():
    ranks = [dict(symbol=str(i), main_pool_rank=i, m_price=10) for i in range(1, 32)]

    def traded(day, **prices):
        receipt = dict(day=day, symbol="2", receipt_id=day, source="full_batch")
        return dict(prices, vol=100, is_suspended=False, amount_yi=1, close_proof=receipt)

    bars = {
        ("2026-12-04", "2"): traded("2026-12-04", close=10),
        ("2026-12-07", "2"): traded("2026-12-07", open=10, close=10.2, prev_close=10, pct_chg=2, high=10.5),
    }
    result = left_join(ranks[:30], bars, "2026-12-04", "2026-12-07")
    assert result[0]["status"] == "missing_bar" and result[1]["is_big_meat"]
    assert [r["main_pool_rank"] for r in result] == list(range(1, 31))


async def controlled_channels(db, head, td, data):
    """Deterministic channel substitution to isolate hard vetoes, never actual model calls."""

    async def model(*args):
        return {"pro_score": 99, "k3_risk": 2, "veto": False}

    if not head:
        return []
    with patch("app.engines.call_auction.dual_scorer.resolve_llm_for_tier", return_value=("", "", None)):
        return await score_candidates_dual_async(
            db,
            head,
            trade_date=td,
            market_ctx=head[0]["trace_payload"]["market_ctx_json"],
            calibration_map=data["_calibration"]["adjustments"],
            samples=1,
            llm_caller=model,
        )


def _research_projection(cfg, td, rows, ambiguous, now):
    """Replicate the earlier lossy historical proxy only in this offline runner."""

    def unproven(value):
        return value if value not in (0, 1) else None

    return [
        dict(
            row,
            auc_to_pre_vol_pct=unproven(row.get("auc_to_pre_vol_pct")) if row.get("auc_pct_chg") else None,
            open_bid_pct=unproven(row.get("open_bid_pct")),
        )
        for row in rows
    ]


def replay(root, dest):
    path = root / "pgc_ai_20d.duckdb"
    assert path.stat().st_mode & 0o777 == 0o400
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True, memory_limit="2GB")
    cfg = Settings(_env_file=None)
    days = [
        str(r[0])[:10] for r in db.fetchall_tuples("SELECT DISTINCT trade_date FROM daily_auction ORDER BY 1")
    ]
    assert len(days) == 159
    original = v6_pipeline.select_v6
    diagnostic = []
    evidence = {}
    evaluate = v6_pipeline.score_stock

    def capture(*args):
        row, td, prev, ctx, risk, mv, _, stage, *_ = args
        item = evaluate(*args)
        sym = row["symbol"]
        if sym not in evidence:
            if item and item.get("main_pool_eligible"):
                evidence[sym] = item
            elif row.get("auc_amt") and row["auc_amt"] >= 15e6 and row["auc_pct_chg"] >= 0:
                raw = rules.raw_inputs(row)
                norm = row["auc_pct_chg"] / (1.25 if rules.board_limit_pct(sym) == 20 else 1)
                if (
                    not ctx
                    or not rules.normal_name(ctx.get("name"), sym)
                    or not rules.normal_name(row["name"], sym)
                ):
                    reason = "context_or_name"
                elif risk and not rules.risk_ok(risk, prev):
                    reason = "known_risk"
                elif not mv or mv < 25:
                    reason = "float_mv"
                elif item:
                    reason = "observation_or_lock"
                elif not rules.price_score(norm, stage):
                    reason = "price"
                elif rules.volume_score(raw["raw_vr"], raw["raw_pv"]) < 12:
                    reason = "volume"
                elif not rules.dna_ok(ctx):
                    reason = "dna"
                else:
                    reason = "score"
                evidence[sym] = reason
        return item

    full = {}

    def contrast(db, td, prev, contexts, valuation, stage, params, meta, pool, features, r09):
        # This diagnostic alone relaxes missing risk records. Never reuse its output as production picks.
        from app.engines.call_auction.v6_scorer import risk_ok

        args = (db, td, prev, contexts, valuation, stage, params, meta, pool, features, r09)
        evidence.clear()
        full.clear()
        with patch.object(v6_pipeline, "score_stock", capture):
            projected = original(*args)
            full["projected_order"] = [
                r["symbol"]
                for r in sorted(
                    [r for r in evidence.values() if isinstance(r, dict) and "main_pool_rank" in r],
                    key=rules.order,
                )
            ]
            assert full["projected_order"][:30] == [r["symbol"] for r in projected[0]]
            evidence.clear()
            with patch.object(rules, "risk_ok", lambda risk, p: not risk or risk_ok(risk, p)):
                diagnostic[:] = original(*args)[0]
            full["diagnostic_order"] = [
                r["symbol"]
                for r in sorted(
                    [r for r in evidence.values() if isinstance(r, dict) and "main_pool_rank" in r],
                    key=rules.order,
                )
            ]
            assert full["diagnostic_order"][:30] == [r["symbol"] for r in diagnostic]
            full["rejected"] = {k: v for k, v in evidence.items() if isinstance(v, str)}
            full["shortlist"] = len(pool)
            full["mapped"] = len(projected[3]["sym_themes"])
            full["matched"] = len(meta["raw_rows"])
            full["verified_seals"] = len(meta["frames"])
        return projected

    fields = (
        "symbol",
        "main_pool_rank",
        "m_price",
        "v6_score",
        "hunter_grade",
        "_stage",
        "_raw",
        "_micro",
        "sector_score",
        "peer_rank",
        "_parts",
        "gate_passed",
        "dual_veto",
        "dual_ai_prob",
        "verdict_tier",
        "tail_pattern",
        "tail_hard_block",
    )

    def run_day(td):
        return pipeline.run_matrix_computation(
            db,
            cfg,
            td,
            is_frozen=False,
            run_dual_ai=False,
            samples=1,
            fetch_remote=False,
            fetch_live_ticks=False,
        )

    with (dest / "ranks.jsonl").open("w") as f:
        for td in days:
            production = run_day(td)
            assert production["scorer_version"] == "v6"
            # The 0400 export contains neither private inputs nor confirmed originals.
            assert not production["candidates"]
            with (
                patch.object(input_rows, "_local_rows", _research_projection),
                patch.object(pipeline, "select_v6", contrast),
            ):
                data = run_day(td)
            assert data["scorer_version"] == "v6"
            head = data["candidates"][:15]
            dual = asyncio.run(controlled_channels(db, head, td, data))
            coverage = data["_coverage"]
            prev = data["_prev_td"]
            day = dict(
                **full,
                strict_order=[r["symbol"] for r in production["candidates"]],
                strict_coverage=production["_coverage"]["main_top30"],
                td=td,
                prev=prev,
                themes=len(data["themes"]),
                covered=len(coverage["covered"]),
                comparable=len(coverage["comparable"]),
                shadow=coverage["shadow_ambush"],
                pre=coverage["pre_top30"],
                main=coverage["main_top30"],
                seals=sum(bool(c["_frames"]) for c in head),
                prev_risk=db.fetch_scalar(
                    "SELECT COUNT(*) FROM stock_fundamental_risk WHERE as_of_date=?", [prev]
                ),
                dual=[c["symbol"] for c in dual if c["verdict_tier"] == "CORE_MEAT"],
            )
            for key, rows in (
                ("prod", production["candidates"]),
                ("projected", data["candidates"]),
                ("diagnostic", diagnostic),
            ):
                day[key] = [{k: c[k] for k in fields if k in c} for c in rows]
            print(td, len(day["prod"]), len(day["projected"]), len(diagnostic), flush=True)
            f.write(json.dumps(day, allow_nan=False) + "\n")
            f.flush()
    with (dest / "returns.jsonl").open("w") as f:
        for line in (dest / "ranks.jsonl").read_text().splitlines():
            day = json.loads(line)
            td = day["td"]
            day.pop("rejected")
            due = next_session(td)
            bars = _bars(db, td, due)
            for key in ("prod", "projected", "diagnostic"):
                day[key] = left_join(day[key], bars, td, due)
            f.write(json.dumps(day, allow_nan=False) + "\n")
    db.close()


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]))
