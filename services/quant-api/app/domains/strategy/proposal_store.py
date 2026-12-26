"""Persistence helper for strategy evolution proposals emitted during track verification."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from app.domains.strategy.activation import without_post_close
from app.engines.strategy_arena import MarketHistoryBundle, build_attribution_and_proposal
from app.engines.strategy_arena.eval_cache import evolution_batch
from app.engines.strategy_arena.evolution import verification_window
from app.storage.duckdb_client import DuckDBClient


def upsert_track_proposals(
    db: DuckDBClient,
    bundle: MarketHistoryBundle,
    active_results: dict[str, dict[str, Any]],
    *,
    days: int,
    latest_td: str,
    now: datetime,
    existing_open: dict[str, list[str]],
    feedback_ctx: dict[str, Any],
    builder: Callable[..., dict[str, Any] | None] = build_attribution_and_proposal,
) -> tuple[int, int]:
    """Generate and persist/dismiss evolution proposals for one verified strategy track."""
    created = 0
    dismissed = 0
    bundle = evolution_batch(bundle, read_only=builder is build_attribution_and_proposal)
    for sid, pack in active_results.items():
        v = pack["version"]
        prop = builder(
            bundle=verification_window(bundle, sid, days),
            strategy_id=sid,
            base_version_id=v["version_id"],
            base_version_tag=v["version_tag"],
            base_params=v["params"],
            base_picks=pack["picks"],
            base_metrics=pack["metrics"],
            feedback_ctx=feedback_ctx,
        )
        if not prop:
            for stale_pid in existing_open.get(sid, []):
                db.execute(
                    "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ? AND status = 'PROPOSED'",
                    [now, stale_pid],
                )
                dismissed += 1
            continue
        prop = without_post_close(prop)
        open_ids = existing_open.get(sid, [])
        pid = open_ids[0] if open_ids else f"prop-{sid[:6]}-{uuid.uuid4().hex[:8]}"
        for dup_pid in open_ids[1:]:
            db.execute(
                "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ? AND status = 'PROPOSED'",
                [now, dup_pid],
            )
            dismissed += 1
        saved = db.execute_returning_one(
            """
            INSERT INTO strategy_evolution_proposals
            (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
             proposed_version_tag, title, diagnosis_text, diff_items_json,
             proposed_params_json, baseline_metrics_json, proposed_metrics_json,
             attribution_json, status, shadow_version_id, engine_mode, created_at, resolved_at,
             strategy_track, eval_horizon)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PROPOSED', '', '量化归因引擎', ?, NULL, ?, ?)
            ON CONFLICT (proposal_id) DO UPDATE SET
               trade_date=excluded.trade_date, strategy_name=excluded.strategy_name,
               base_version_id=excluded.base_version_id, proposed_version_tag=excluded.proposed_version_tag,
               title=excluded.title, diagnosis_text=excluded.diagnosis_text, diff_items_json=excluded.diff_items_json,
               proposed_params_json=excluded.proposed_params_json, baseline_metrics_json=excluded.baseline_metrics_json,
               proposed_metrics_json=excluded.proposed_metrics_json, attribution_json=excluded.attribution_json,
               engine_mode=excluded.engine_mode, created_at=excluded.created_at,
               strategy_track=excluded.strategy_track, eval_horizon=excluded.eval_horizon
            WHERE strategy_evolution_proposals.status='PROPOSED'
            RETURNING proposal_id
            """,
            [
                pid,
                date.fromisoformat(latest_td),
                prop["strategy_id"],
                prop["strategy_name"],
                prop["base_version_id"],
                prop["proposed_version_tag"],
                prop["title"],
                prop["diagnosis_text"],
                json.dumps(prop["diff_items"], ensure_ascii=False),
                json.dumps(prop["proposed_params"], ensure_ascii=False),
                json.dumps(prop["baseline_metrics"], ensure_ascii=False),
                json.dumps(prop["proposed_metrics"], ensure_ascii=False),
                json.dumps(prop["attribution"], ensure_ascii=False),
                now,
                str(prop.get("strategy_track") or "SHORT_TERM"),
                str(prop.get("eval_horizon") or "T1_T3"),
            ],
        )
        created += int(bool(saved))
    return created, dismissed
