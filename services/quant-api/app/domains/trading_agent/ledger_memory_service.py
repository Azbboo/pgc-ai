"""Reverse Verification Decision Ledger (T+1/T+3) & Anti-Drift Episodic Memory Service (ADR-005).

Anti-Drift Hard Invariants:
1. Episodic memories are strictly structured reference case cards (`agent_episodic_memories`).
2. NO automated flow may ever modify `SYSTEM_PROMPT`, `ARB_01~05` arbitration rules, or hard vetoes.
3. PLATFORM memories (`scope='PLATFORM'`) and USER memories (`scope='USER'`) are strictly isolated.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any

import httpx  # noqa: F401 - shared transport compatibility
from fastapi import HTTPException

from app.config import Settings
from app.domains.copilot.llm_gateway import call_openai_chat_metered, llm_timeout
from app.domains.copilot.metering import (
    record_background_llm_usage,
    should_degrade_llm_for_budget,
)
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.decision_settlement import (
    settle_pending_ledger_entries as settle_pending_ledger_entries,
)
from app.domains.trading_agent.funnel_synthesis import parse_report
from app.domains.trading_agent.ledger_cleanup import (
    invalidate_anomalous_ledger_entries as invalidate_anomalous_ledger_entries,
)
from app.infra.oltp_store import PostgresOLTPStore
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.llm_route import route_metadata
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


def record_decision_ledger_entry(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    symbol: str,
    name: str,
    action_verdict: str,  # BUY_PLAN | AUCTION_CONFIRM | AUCTION_ABORT | HARD_VETO | TAKE_PROFIT
    primary_persona: str = "emotion_cycle",
    arbitration_rule_id: str = "",
    emotion_stage: str = "",
    ref_price: float = 0.0,
    stop_price: float = 0.0,
    user_id: str = "",
    proposal_id: str = "",
    pick_id: str = "",
    market: str = "CN_A",
) -> str:
    """Append an immutable decision snapshot to `agent_decision_ledger` for T+1/T+3 settlement."""
    did = f"dec_{uuid.uuid4().hex[:12]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    td_obj = date.fromisoformat(str(trade_date)[:10])

    db.execute(
        """
        INSERT INTO agent_decision_ledger (
            decision_id, run_id, proposal_id, pick_id, user_id, market, trade_date,
            symbol, name, action_verdict, primary_persona, arbitration_rule_id,
            emotion_stage, ref_price, stop_price, audit_status, verdict_outcome, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 'PENDING', ?)
        """,
        [
            did,
            run_id,
            proposal_id,
            pick_id,
            user_id.strip(),
            market,
            td_obj,
            symbol.upper(),
            name[:32],
            action_verdict.upper(),
            primary_persona[:32],
            arbitration_rule_id[:48],
            emotion_stage[:24],
            round(safe_float(ref_price), 2),
            round(safe_float(stop_price), 2),
            now,
        ],
    )
    return did


def _valid_source(tx, decision_id: str, *, settled: bool = False) -> bool:
    if not decision_id:
        return not settled
    lock = " FOR UPDATE" if isinstance(getattr(tx, "oltp", tx), PostgresOLTPStore) else ""
    row = tx.fetchone_dict(
        "SELECT audit_status FROM agent_decision_ledger WHERE decision_id=?" + lock, [decision_id]
    )
    return bool(row and (row["audit_status"] in ("T1_DONE", "T3_DONE") if settled else row["audit_status"] != "INVALID_REF"))


def extract_episodic_memories_from_settled(db: DuckDBClient) -> dict[str, Any]:
    """Distill settled extreme LOSS / VETO_SAVED / WIN cases into anti-drift episodic lesson cards."""
    rows = db.fetchall_dicts(
        """
        SELECT l.* FROM agent_decision_ledger l
        LEFT JOIN agent_episodic_memories m ON m.source_decision_id = l.decision_id
        WHERE l.audit_status IN ('T1_DONE', 'T3_DONE')
          AND m.memory_id IS NULL AND l.market='CN_A' AND ABS(l.t1_close_pct) <= 85
          AND (
              (l.verdict_outcome = 'LOSS' AND COALESCE(l.t1_close_pct, 0) <= -4.5)
              OR (l.verdict_outcome = 'VETO_SAVED' AND l.t1_close_pct < 0)
              OR (l.verdict_outcome = 'WIN' AND COALESCE(l.t1_close_pct, 0) >= 5.0)
          )
        ORDER BY l.trade_date DESC
        LIMIT 20
        """
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    created = 0
    for r in rows:
        uid = str(r.get("user_id") or "")
        scope = "USER" if uid else "PLATFORM"
        outcome = str(r["verdict_outcome"])
        sym = str(r["symbol"])
        nm = str(r.get("name") or sym)
        stage = str(r.get("emotion_stage") or "混沌")
        t1c = observed(r.get("t1_close_pct"))
        if t1c is None:
            continue
        if outcome == "LOSS":
            ltype = "MISTAKE"
            title = f"入选后回落 · {nm}（{sym}）次日 {t1c:+.1f}%"
            lesson = f"入选时市场处于「{stage}」。可对照次日板块强度与分时承接，核对原判断忽略了什么。"
            weight = 1.3
        elif outcome == "VETO_SAVED":
            ltype = "VETO_WIN"
            title = f"排除后回落 · {nm}（{sym}）次日 {t1c:+.1f}%"
            lesson = f"当时市场处于「{stage}」。回看原排除理由，区分个股风险与市场整体回落。"
            weight = 1.15
        else:
            ltype = "PLAYBOOK_WIN"
            title = f"入选后走强 · {nm}（{sym}）次日 {t1c:+.1f}%"
            lesson = f"入选时市场处于「{stage}」。单个样本无法验证策略是否有效，可与同期未入选股票对照。"
            weight = 1.1

        with db.oltp_transaction() as tx:
            if not _valid_source(tx, r["decision_id"], settled=True):
                continue
            if tx.fetch_scalar("SELECT 1 FROM agent_episodic_memories WHERE source_decision_id=?", [r["decision_id"]]):
                continue
            tx.execute(
                """
                INSERT INTO agent_episodic_memories (
                    memory_id, scope, user_id, market, source_decision_id, lesson_type,
                    emotion_stage, index_regime, persona_id, pattern_tag, title, lesson_text,
                    weight, is_active, trade_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, TRUE, ?, ?)
                """,
                [
                    f"mem_{uuid.uuid4().hex[:12]}",
                    scope,
                    uid,
                    str(r.get("market") or "CN_A"),
                    str(r["decision_id"]),
                    ltype,
                    stage,
                    str(r.get("primary_persona") or "emotion_cycle"),
                    str(r.get("action_verdict") or ""),
                    title[:120],
                    lesson[:480],
                    weight,
                    r["trade_date"],
                    now,
                ],
            )
        created += 1

    return {"memories_created": created}


def get_ledger_scorecard(
    db: DuckDBClient,
    *,
    user_id: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    """Compute Attack Win Rate, Avg T+1/T+3 Return & Alpha of Saying No (避坑率)."""
    uid = (user_id or "").strip()
    if uid == "user-demo-trader":
        uid = ""
    rows = db.fetchall_dicts(
        """
        SELECT * FROM agent_decision_ledger
        WHERE market='CN_A' AND (user_id = '' OR user_id = ?)
          AND audit_status <> 'INVALID_REF' AND (t1_close_pct IS NULL OR ABS(t1_close_pct) <= 85)
        ORDER BY trade_date DESC, created_at DESC
        LIMIT ?
        """,
        [uid, max(limit, 50)],
    )

    settled = [
        r
        for r in rows
        if str(r.get("audit_status")) in ("T1_DONE", "T3_DONE")
        and observed(r.get("t1_close_pct")) is not None
    ]
    attack = [r for r in settled if str(r.get("action_verdict")) in ("BUY_PLAN", "AUCTION_CONFIRM")]
    vetoes = [r for r in settled if str(r.get("action_verdict")) in ("HARD_VETO", "AUCTION_ABORT")]

    attack_wins = sum(1 for r in attack if str(r.get("verdict_outcome")) == "WIN")
    veto_saved = sum(1 for r in vetoes if str(r.get("verdict_outcome")) == "VETO_SAVED")
    avg_t1 = (
        round(safe_div(sum(safe_float(r.get("t1_close_pct")) for r in attack), len(attack), 0.0), 2)
        if attack
        else None
    )
    t3_vals = [
        safe_float(r.get("t3_close_pct"))
        for r in attack
        if r.get("audit_status") == "T3_DONE" and observed(r.get("t3_close_pct")) is not None
    ]
    avg_t3 = round(safe_div(sum(t3_vals), len(t3_vals), 0.0), 2) if t3_vals else None

    return {
        "total_decisions": len(rows),
        "settled_count": len(settled),
        "attack_count": len(attack),
        "attack_win_rate_pct": round(safe_div(attack_wins * 100.0, len(attack), 0.0), 1) if attack else None,
        "avg_t1_return_pct": avg_t1,
        "avg_t3_return_pct": avg_t3,
        "t3_count": len(t3_vals),
        "veto_count": len(vetoes),
        "veto_saved_count": veto_saved,
        "veto_avoidance_rate_pct": round(safe_div(veto_saved * 100.0, len(vetoes), 0.0), 1)
        if vetoes
        else None,
        "items": [
            {
                "decision_id": str(r["decision_id"]),
                "scope": "USER" if r.get("user_id") else "PLATFORM",
                "trade_date": str(r["trade_date"]),
                "symbol": str(r["symbol"]),
                "name": str(r.get("name") or ""),
                "action_verdict": str(r["action_verdict"]),
                "primary_persona": str(r.get("primary_persona") or ""),
                "arbitration_rule_id": str(r.get("arbitration_rule_id") or ""),
                "emotion_stage": str(r.get("emotion_stage") or ""),
                "ref_price": safe_float(r.get("ref_price"), 0.0),
                "audit_status": str(r.get("audit_status") or "PENDING"),
                "t1_open_pct": observed(r.get("t1_open_pct")),
                "t1_high_pct": observed(r.get("t1_high_pct")),
                "t1_close_pct": observed(r.get("t1_close_pct")),
                "t3_close_pct": observed(r.get("t3_close_pct")),
                "verdict_outcome": str(r.get("verdict_outcome") or "PENDING"),
                "audit_note": str(r.get("audit_note") or ""),
            }
            for r in rows[:limit]
        ],
    }


def list_episodic_memories(db: DuckDBClient, *, user_id: str = "", limit: int = 30) -> list[dict[str, Any]]:
    uid = (user_id or "").strip()
    if uid == "user-demo-trader":
        uid = ""
    rows = db.fetchall_dicts(
        """
        SELECT * FROM agent_episodic_memories m
        WHERE NOT EXISTS (SELECT 1 FROM agent_decision_ledger d
                  WHERE d.decision_id=m.source_decision_id AND d.audit_status='INVALID_REF')
          AND market='CN_A' AND ((scope='PLATFORM' AND user_id='')
            OR (scope='USER' AND user_id<>'' AND user_id=?))
        ORDER BY (scope='USER') DESC, is_active DESC, weight DESC, created_at DESC
        LIMIT ?
        """,
        [uid, limit],
    )
    return [
        {
            "memory_id": str(r["memory_id"]),
            "scope": str(r["scope"]),
            "lesson_type": str(r["lesson_type"]),
            "emotion_stage": str(r.get("emotion_stage") or ""),
            "persona_id": str(r.get("persona_id") or ""),
            "pattern_tag": str(r.get("pattern_tag") or ""),
            "title": str(r.get("title") or ""),
            "lesson_text": str(r.get("lesson_text") or ""),
            "weight": safe_float(r.get("weight"), 1.0),
            "is_active": bool(r.get("is_active", True)),
            "trade_date": str(r["trade_date"]) if r.get("trade_date") else None,
        }
        for r in rows
    ]


def update_episodic_memory_status(
    db: DuckDBClient,
    *,
    memory_id: str,
    user_id: str,
    is_admin: bool,
    is_active: bool | None = None,
    weight: float | None = None,
) -> dict[str, Any]:
    row = db.fetchone_dict("SELECT * FROM agent_episodic_memories WHERE memory_id = ?", [memory_id])
    if not row:
        raise HTTPException(status_code=404, detail="未找到该复盘错题记忆")
    if row["scope"] not in ("USER", "PLATFORM") or (row["scope"] == "PLATFORM" and not is_admin):
        raise HTTPException(status_code=403, detail="公共平台记忆仅限管理员维护")
    if str(row["scope"]) == "USER" and str(row.get("user_id") or "") != user_id.strip():
        raise HTTPException(status_code=403, detail="无权修改他人错题记忆")

    new_active = bool(row["is_active"]) if is_active is None else bool(is_active)
    new_weight = safe_float(row.get("weight"), 1.0) if weight is None else float(weight)
    with db.oltp_transaction() as tx:
        if new_active and not _valid_source(tx, row.get("source_decision_id")):
            raise HTTPException(status_code=409, detail="来源决策已失效，无法启用该记忆")
        tx.execute(
            "UPDATE agent_episodic_memories SET is_active = ?, weight = ? WHERE memory_id = ? AND scope=? AND user_id=?",
            [new_active, new_weight, memory_id, row["scope"], row["user_id"]],
        )
    updated = (
        db.fetchone_dict("SELECT * FROM agent_episodic_memories WHERE memory_id = ?", [memory_id]) or row
    )
    return {
        "memory_id": str(updated["memory_id"]),
        "is_active": bool(updated["is_active"]),
        "weight": safe_float(updated["weight"], 1.0),
    }


async def enrich_postmarket_memories_with_llm(
    db: DuckDBClient,
    *,
    settings: Settings | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    """Use reasoning model to turn real settled T+1 loss outcomes into concrete lesson cards."""
    chain = resolve_llm_route_chain("reasoning", settings=settings, db=db)
    if not chain or not any(key for _, _, key in chain):
        return {"enriched": 0, "engine": "量化规则视图"}
    degraded, _ = should_degrade_llm_for_budget(db, plan_code="vip", is_background=True, settings=settings)
    if degraded:
        return {"enriched": 0, "engine": "量化规则视图"}

    rows = db.fetchall_dicts(
        """
        SELECT m.memory_id, m.title, m.emotion_stage, m.trade_date, m.lesson_text,
               l.symbol, l.name, l.t1_open_pct, l.t1_high_pct, l.t1_close_pct, l.t3_close_pct, l.action_verdict
        FROM agent_episodic_memories m
        JOIN agent_decision_ledger l ON l.decision_id = m.source_decision_id
        WHERE m.is_active = TRUE AND m.lesson_type = 'MISTAKE'
          AND m.scope='PLATFORM' AND m.user_id='' AND l.user_id=''
          AND m.market='CN_A' AND l.market='CN_A' AND m.trade_date=l.trade_date
          AND l.audit_status IN ('T1_DONE','T3_DONE') AND ABS(l.t1_close_pct) <= 85
        ORDER BY m.created_at DESC
        LIMIT ?
        """,
        [max(1, min(6, limit))],
    )
    if not rows:
        return {"enriched": 0, "engine": "量化规则视图"}

    t0 = time.perf_counter()
    enriched = 0
    totals: dict[str, list[int]] = {}
    base_url, model, api_key = chain[0]
    for r in rows:
        sym = str(r.get("symbol") or "").upper()
        td_iso = str(r.get("trade_date") or "")[:10]
        bar = (
            db.fetchone_dict(
                "SELECT pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ? AND UPPER(symbol) = ?",
                [td_iso, sym],
            )
            or {}
        )
        emo = (
            db.fetchone_dict(
                "SELECT emotion_stage, emotion_score, break_rate, dt_cnt FROM market_emotion_daily WHERE trade_date = ?",
                [td_iso],
            )
            or {}
        )
        facts = {
            "symbol": sym,
            "name": r.get("name"),
            "trade_date": td_iso,
            "day0_pct": bar.get("pct_chg"),
            "day0_amount_yi": bar.get("amount_yi"),
            "t1_open_pct": observed(r.get("t1_open_pct")),
            "t1_high_pct": observed(r.get("t1_high_pct")),
            "t1_close_pct": observed(r.get("t1_close_pct")),
            "emotion": emo,
            "verdict": r.get("action_verdict"),
        }
        prompt = (
            "请用中文复核以下公开观察样本。涨跌幅只表示股价变化，不能据此推定成员持仓、成交或盈亏。"
            "仅输出含lesson_text字段的对象，限140字，列出可核验事实和仍缺的证据，避免因果推断和交易指令。\n"
            f"{json.dumps(facts, ensure_ascii=False)}"
        )
        try:
            usage = {}
            txt, p_t, c_t = await call_openai_chat_metered(
                usage_out=usage,
                **route_metadata(chain[0]),
                base_url=base_url,
                model=model,
                api_key=api_key,
                messages=[dict(role="user", content=prompt)],
                temperature=0.2,
                timeout=llm_timeout(),
                bypass_request_guard=True,
                fallback_routes=chain[1:],
            )
            lesson = parse_report(txt).get("lesson_text")
            if isinstance(lesson, str) and lesson.strip():
                txt = lesson.strip()
                counts = totals.setdefault(usage.get("model") or model, [0, 0])
                counts[0] += p_t
                counts[1] += c_t
                db.execute(
                    """UPDATE agent_episodic_memories SET lesson_text=? WHERE memory_id=?
                       AND scope='PLATFORM' AND user_id='' AND market='CN_A' AND is_active=TRUE""",
                    [txt[:480], r["memory_id"]],
                )
                enriched += 1
        except Exception:
            continue

    for actual_model, (total_p, total_c) in totals.items():
        record_background_llm_usage(
            db,
            agent_role="memory_attribution",
            engine_mode=f"大模型({actual_model})",
            model_name=actual_model,
            prompt_tokens=total_p,
            completion_tokens=total_c,
            status_str="OK",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=settings,
        )
    return {"enriched": enriched, "engine": f"大模型({'、'.join(totals)})" if enriched else "量化规则视图"}


def save_memory(db, owner, draft):
    from app.domains.market.sessions import now_cn

    request_id = draft.client_request_id
    identity = (
        uuid.uuid5(uuid.NAMESPACE_URL, f"{owner}:{request_id}") if request_id is not None else uuid.uuid4()
    )
    memory_id = "hab_" + identity.hex

    def saved():
        row = db.fetchone_dict(
            """SELECT memory_id,scope,is_active,title,lesson_text,lesson_type,emotion_stage,pattern_tag,weight
               FROM agent_episodic_memories WHERE memory_id=? AND scope='USER' AND user_id=?""",
            [memory_id, owner],
        )
        return dict(row, client_request_id=request_id) if row else None

    if request_id is not None and (original := saved()):
        return original
    db.execute(
        """INSERT INTO agent_episodic_memories
        (memory_id,scope,user_id,market,lesson_type,emotion_stage,pattern_tag,title,lesson_text,weight,is_active,trade_date)
        VALUES (?,'USER',?,'CN_A',?,?,?,?,?,?,TRUE,?)
        ON CONFLICT (memory_id) DO NOTHING""",
        [
            memory_id,
            owner,
            draft.lesson_type,
            draft.emotion_stage,
            draft.pattern_tag,
            draft.title,
            draft.lesson_text,
            draft.weight,
            now_cn().date(),
        ],
    )
    result = saved()
    if not result:
        raise HTTPException(409, "未能确认保存结果，请重试")
    return result


def delete_memory(db, owner, memory_id):
    deleted = db.execute_returning_one(
        "DELETE FROM agent_episodic_memories WHERE memory_id=? AND scope='USER' AND user_id=? RETURNING memory_id",
        [memory_id, owner],
    )
    if not deleted:
        raise HTTPException(404, "未找到这条个人记忆")
    return {"memory_id": memory_id, "deleted": True}
