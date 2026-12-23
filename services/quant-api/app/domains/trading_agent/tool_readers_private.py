"""Owner-bound prompt data. Never registered as a model tool or cached."""

from __future__ import annotations

from app.domains.account import research_notes
from app.domains.market.pulse_fields import observed
from app.domains.monitor import quota_order
from app.domains.research import memory_facade
from app.domains.review import personal_trades, today_desk_sources


def _take(row, keys):
    return {k: row[k] for k in keys.split() if row.get(k) is not None}


def load_private_stock_context(db, user_id: str, symbol: str):
    if not user_id or not user_id.strip() or user_id.strip() == "user-demo-trader":
        return {"authenticated": False}
    data = {"authenticated": True}
    if symbol:
        for account in ("actual", "paper"):
            try:
                journal = personal_trades.load_journal(db, user_id, account)
                for p in journal["positions"]:
                    if p["symbol"] != symbol:
                        continue
                    qty, cost = observed(p["quantity"], positive=True), observed(p["cost"], positive=True)
                    gain = observed(p.get("unrealized"))
                    data[account] = dict(
                        quantity=qty,
                        as_of=journal.get("as_of"),
                        cost_price=round(cost / qty, 4) if qty and cost else None,
                        profit_pct=round(100 * gain / cost, 2) if cost and gain is not None else None,
                    )
            except Exception:
                continue
        try:
            row = today_desk_sources.collect(db, user_id).get(symbol) or {}
            plan = _take(row, "tier sources note low high stop target planned_pct in_sop_picks")
            terms = (row.get("book") or {}).get("terms") or {}
            plan.update(_take(terms, "planned_pct position_pct sizing"))
            main = (terms.get("scenarios") or {}).get(terms.get("primary")) or {}
            plan.update(_take(main, "planned_pct position_pct size_pct"))
            if plan:
                data["plan"] = plan
            slots, _, _ = today_desk_sources.risk_lists(db, user_id)
            data["risk_slots"] = [
                {**_take(s, "symbol note"), **today_desk_sources.slot_levels(s)}
                for s in slots
                if isinstance(s, dict) and s.get("symbol") == symbol
            ]
            meta = db.fetchone_dict(
                "SELECT planned_pct,plan_status FROM user_battle_plan_meta WHERE user_id=? AND symbol=?",
                [user_id, symbol],
            )
            if meta and plan and meta["plan_status"] != "AI_ARCHIVED":
                plan["watch"] = meta
        except Exception:
            pass
        try:
            data["rules"] = [
                _take(r, "rule_type threshold plan_stale")
                for r in quota_order.rules(db, user_id, "CN_A", enabled_only=True)
                if r["symbol"] == symbol
            ][:8]
        except Exception:
            pass
        try:
            notes = research_notes.notebook(db, user_id, include_shared=False)["notes"]
            data["notes"] = [
                _take(n, "title thesis counter evidence state updated_at")
                for n in notes
                if n["symbol"] == symbol
            ][:3]
        except Exception:
            pass
    try:
        data["memories"] = [
            _take(m, "category content")
            for m in memory_facade.relevant(db, user_id, [symbol] if symbol else [])[:5]
        ]
        data["lessons"] = db.fetchall_dicts(
            """SELECT m.title,m.lesson_text,m.lesson_type,m.emotion_stage,m.pattern_tag
               FROM agent_episodic_memories m
               WHERE m.scope='USER' AND m.user_id=? AND m.is_active=TRUE AND m.market='CN_A'
                 AND NOT EXISTS (SELECT 1 FROM user_issued_memory_keys k
                                 WHERE k.user_id=m.user_id AND k.memory_id=m.memory_id)
                 AND (COALESCE(m.source_decision_id,'')='' OR EXISTS
                     (SELECT 1 FROM agent_decision_ledger d WHERE d.decision_id=m.source_decision_id
                      AND d.audit_status<>'INVALID_REF' AND d.user_id=m.user_id AND d.symbol=?))
               ORDER BY m.weight DESC,m.created_at DESC LIMIT 6""",
            [user_id, symbol],
        )
    except Exception:
        pass
    return data
