import json
from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def retrieve_similar_cases(
    db: DuckDBClient,
    brief: dict[str, Any],
    *,
    prev_trade_date: str,
    limit: int = 3,
    opening_day: str | None = None,
    v6_rows: list[dict] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve Top-K historical verified cases strictly before `prev_trade_date` (zero lookahead)."""
    if not prev_trade_date:
        return []
    from app.domains.auction.time_rules import utc_stamp
    asof=utc_stamp(opening_day,9,15) if opening_day else utc_stamp(prev_trade_date,15,5)
    rows = v6_rows if v6_rows is not None else db.fetchall_dicts(
        """
        SELECT outcome_id, CAST(trade_date AS VARCHAR) AS trade_date, symbol, entry_strategy,
               ai_prob, hunter_score, sector_score, t0_o2c_pct, t1_open_pct, t1_close_pct,
               is_t0_zt, is_big_meat, feature_vector_json
        FROM auction_ai_outcomes
        WHERE trade_date < ? AND audited_at < ?
          AND t1_close_pct IS NOT NULL AND LEFT(outcome_id,3)<>'a2_'
        ORDER BY trade_date DESC
        LIMIT 300
        """,
        [prev_trade_date[:10],asof],
    )
    if not rows:
        return []

    target_auc = safe_float((brief.get("auction_metrics") or {}).get("auc_pct_chg"), 0.0)
    target_sec = int((brief.get("theme_resonance") or {}).get("sector_score") or 10)
    target_role = str(brief.get("role_label") or "")
    target_boards = int((brief.get("prev_zt_quality_and_pos") or {}).get("prev_boards") or 0)

    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        try:
            fv = json.loads(str(r.get("feature_vector_json") or "{}"))
        except Exception:
            fv = {}
        if not isinstance(fv,dict) or fv.get("auc_pct_chg") is None:
            continue
        c_auc = safe_float(fv["auc_pct_chg"])
        c_sec = int(r.get("sector_score") or 10)
        c_role = str(fv.get("role_label") or "")
        c_boards = int(fv.get("prev_boards") or 0)

        dist = abs(c_auc - target_auc) * 2.0 + abs(c_sec - target_sec) * 0.8 + abs(c_boards - target_boards) * 3.0
        if c_role and c_role == target_role:
            dist -= 4.0
        if v6_rows is not None:
            scored.append((dist, {
                "outcome_id": r["outcome_id"], "trade_date": r["trade_date"], "symbol": r["symbol"],
                "entry_strategy": r["entry_strategy"], "record_type": "竞价成交价跟踪",
                "is_t0_zt": r["is_t0_zt"], "is_big_meat": r["is_big_meat"],
                "scorer_version": "v6", "settlement_base_version": "auc_v2",
                **{k: fv[k] for k in ("t1_open_from_auc_pct","t1_high_from_auc_pct","t1_close_from_auc_pct")},
            }))
            continue
        scored.append(
            (
                dist,
                {
                    "outcome_id": str(r["outcome_id"]),
                    "trade_date": str(r["trade_date"])[:10],
                    "record_type": "历史复算" if str(r["outcome_id"]).startswith("cs_") else "原始竞价跟踪",
                    "symbol": str(r["symbol"]),
                    "entry_strategy": str(r["entry_strategy"]),
                    "t0_o2c_pct": round(safe_float(r.get("t0_o2c_pct"), 0.0), 2),
                    "t1_open_pct": round(safe_float(r.get("t1_open_pct"), 0.0), 2),
                    "t1_close_pct": round(safe_float(r.get("t1_close_pct"), 0.0), 2),
                    "is_t0_zt": bool(r.get("is_t0_zt")),
                    "is_big_meat": bool(r.get("is_big_meat")),
                },
            )
        )
    scored.sort(key=lambda x: x[0])
    return [item for _d, item in scored[:limit]]


