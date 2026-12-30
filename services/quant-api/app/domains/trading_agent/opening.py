"""09:26 rules use only matched prices and the last available pre-open decision."""

from datetime import date, datetime, time
from typing import Any

from app.domains.auction.frozen_quotes import frozen_quote
from app.domains.auction.scorer_version import scorer_version
from app.domains.auction.time_rules import frozen_row_at_call
from app.domains.auction.v6_evidence import BatchChanged, original_batch
from app.domains.market import sessions
from app.domains.trading_agent.ledger_memory_service import record_decision_ledger_entry
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import has_match


def _call_rows(db: DuckDBClient, td: str, at: datetime) -> tuple[list[dict], bool]:
    candidates = db.fetchall_dicts(
        """SELECT symbol, name, dual_veto, verdict_tier, created_at, updated_at
           FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE
           ORDER BY dual_ai_prob DESC, hunter_score DESC, symbol""",
        [td],
    )
    rows = [r for r in candidates if frozen_row_at_call(td, r.get("created_at"), r.get("updated_at"), at)]
    if rows:
        return rows[:24], True
    previous = sessions.prior_session(td)
    if not previous:
        return [], False
    return db.fetchall_dicts(
        """SELECT symbol,name FROM limit_pool_history
           WHERE trade_date=? AND limit_type='u' AND is_break=FALSE
           ORDER BY fd_amount_yi DESC NULLS LAST, symbol LIMIT 12""",
        [previous],
    ), False


def evaluate_auction_verdicts(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    market_gate: dict[str, Any],
    cutoff_cn: datetime | None = None,
) -> dict[str, Any]:
    now = sessions.now_cn()
    at = min(now, cutoff_cn) if cutoff_cn else now
    day = date.fromisoformat(trade_date)
    empty = {"confirmed": [], "aborted": [], "source": "unavailable", "recorded": False}
    if not sessions.session_day(day) or day > sessions.opening_limit(at):
        return empty
    if cutoff_cn is not None and scorer_version() == "v6":
        # Take the price and verdict from the very same verified revision. No prior-day fallback.
        try:
            _, ordered = original_batch(db, trade_date, at)
        except BatchChanged:
            return empty
        ranked = sorted(
            (entry for entry in ordered if entry[3]["v6_original"]["main_pool_eligible"]),
            key=lambda entry: (-entry[1]["dual_ai_prob"], -entry[1]["hunter_score"], entry[1]["symbol"]),
        )[:24]
        rows = [row for _, row, _, _ in ranked]
        observed = {row["symbol"].upper(): route["frozen_match"] for _, row, _, route in ranked}
        frozen = True
    else:
        rows, frozen = _call_rows(db, trade_date, at)
        if not rows or (cutoff_cn is not None and not frozen):
            return empty
        codes = [r["symbol"].upper() for r in rows]
        ph = ",".join("?" for _ in codes)
        if cutoff_cn is not None:
            traces = {
                r["symbol"].upper(): r
                for r in db.fetchall_dicts(
                    f"""SELECT symbol, created_at, model_routing_json, briefs_json FROM auction_ai_score_traces
                        WHERE trade_date=? AND UPPER(symbol) IN ({ph})""",
                    [trade_date, *codes],
                )
            }
            observed = {
                r["symbol"].upper(): quote
                for r in rows
                if (quote := frozen_quote(trade_date, at, r, traces.get(r["symbol"].upper())))
            }
        else:
            observed = {
                r["symbol"].upper(): r
                for r in db.fetchall_dicts(
                    f"""SELECT symbol, m_price, auc_pct_chg, auc_amt, auc_vol FROM daily_auction
                        WHERE trade_date=? AND UPPER(symbol) IN ({ph})""",
                    [trade_date, *codes],
                )
                if has_match(r)
            }
    if not observed:
        return empty
    # No decision may be added to the forward ledger from a late rule reconstruction.
    live_opening = day == now.date() and time(9, 25) <= now.time() < time(9, 30)
    record = frozen or live_opening
    confirmed: list[dict] = []
    aborted: list[dict] = []
    for row in rows:
        sym = row["symbol"].upper()
        tier = row.get("verdict_tier")
        if sym not in observed or tier == "LOCKED_LIMIT":
            continue
        match = observed[sym]
        price = round(match["m_price"], 2)
        pct = round(match["auc_pct_chg"], 2)
        if price <= 0:
            continue
        risk = tier == "HIGH_RISK" or bool(row.get("dual_veto")) or pct >= 6
        eligible = tier == "CORE_MEAT" if frozen else 1 <= pct <= 4.5
        if not risk and not (eligible and market_gate.get("allow_new_buy") is True):
            continue
        group = aborted if risk else confirmed
        if len(group) >= 5:
            continue
        verdict = "AUCTION_ABORT" if risk else "AUCTION_CONFIRM"
        note = (
            ("高开达到 6%，留意开盘后的承接" if pct >= 6 else "竞价记录有风险标记")
            if risk
            else ("开盘前已列入核心观察" if frozen else "前一日封板，今日竞价涨幅在 1% 至 4.5% 之间")
        )
        name = row.get("name") or sym
        group.append({"symbol": sym, "name": name, "auc_pct": pct, "verdict": verdict, "note": note})
        if record:
            record_decision_ledger_entry(
                db,
                run_id=run_id,
                trade_date=trade_date,
                symbol=sym,
                name=name,
                action_verdict=verdict,
                primary_persona="emotion_cycle",
                arbitration_rule_id="ARB_02_CLIMAX_SELL_CONSENSUS"
                if risk
                else str(market_gate.get("arbitration_rule_id") or ""),
                emotion_stage=str(market_gate.get("emotion_stage") or ""),
                ref_price=price,
            )
    return {
        "confirmed": confirmed,
        "aborted": aborted,
        "source": "frozen_0925_matrix" if frozen else "previous_limit_pool",
        "recorded": record and bool(confirmed or aborted),
    }
