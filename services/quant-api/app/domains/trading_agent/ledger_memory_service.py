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

import certifi
import httpx
from fastapi import HTTPException

from app.config import Settings
from app.domains.copilot.metering import (
    extract_usage_from_response,
    record_background_llm_usage,
    should_degrade_llm_for_budget,
)
from app.services.llm_config_service import resolve_llm_for_tier
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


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
    try:
        td_obj = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        td_obj = now.date()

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


def _load_subsequent_bars(db: DuckDBClient, symbol: str, after_trade_date: str) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT trade_date, open, high, close
        FROM screener_daily_snapshot
        WHERE UPPER(symbol) = ? AND trade_date > ?
        ORDER BY trade_date ASC
        LIMIT 4
        """,
        [symbol.upper(), after_trade_date],
    )
    if rows:
        return rows
    return db.fetchall_dicts(
        """
        SELECT trade_date, open, high, close
        FROM daily_quotes
        WHERE UPPER(symbol) = ? AND trade_date > ?
        ORDER BY trade_date ASC
        LIMIT 4
        """,
        [symbol.upper(), after_trade_date],
    )


def settle_pending_ledger_entries(db: DuckDBClient) -> dict[str, Any]:
    """Zero-LLM deterministic 15:25 settlement of T+1 / T+3 outcomes (Attack Win Rate + Alpha of Saying No)."""
    pending = db.fetchall_dicts(
        """
        SELECT * FROM agent_decision_ledger
        WHERE audit_status IN ('PENDING', 'T1_DONE')
        ORDER BY trade_date ASC
        LIMIT 200
        """
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    settled_t1 = 0
    settled_t3 = 0

    for row in pending:
        sym = str(row["symbol"]).upper()
        td_str = str(row["trade_date"])[:10]
        ref_px = safe_float(row.get("ref_price"), 0.0)
        if ref_px <= 0:
            continue
        future_bars = _load_subsequent_bars(db, sym, td_str)
        if not future_bars:
            continue

        t1 = future_bars[0]
        t1_td = str(t1["trade_date"])[:10]
        t1_open_pct = round(safe_pct_change(safe_float(t1.get("open"), ref_px), ref_px, 0.0), 2)
        t1_high_pct = round(safe_pct_change(safe_float(t1.get("high"), ref_px), ref_px, 0.0), 2)
        t1_close_pct = round(safe_pct_change(safe_float(t1.get("close"), ref_px), ref_px, 0.0), 2)

        t3_close_pct = None
        new_status = "T1_DONE"
        if len(future_bars) >= 3:
            t3_close_pct = round(safe_pct_change(safe_float(future_bars[2].get("close"), ref_px), ref_px, 0.0), 2)
            new_status = "T3_DONE"

        lp = db.fetchone_dict(
            "SELECT is_break FROM limit_pool_history WHERE UPPER(symbol) = ? AND trade_date = ? LIMIT 1",
            [sym, t1_td],
        )
        was_broken = bool(lp["is_break"]) if lp and lp.get("is_break") is not None else False

        verdict = str(row["action_verdict"]).upper()
        if verdict in ("HARD_VETO", "AUCTION_ABORT"):
            # Alpha of Saying No: saved user from big drop <= -4.5% or broken board!
            if t1_close_pct <= -4.5 or was_broken:
                outcome = "VETO_SAVED"
                note = f"成功拦截大面/炸板风险（T+1收盘 {t1_close_pct:+.2f}%）"
            elif t1_close_pct >= 5.0:
                outcome = "VETO_MISSED"
                note = f"风控否决后次日逆势走强（T+1收盘 {t1_close_pct:+.2f}%），复盘是否过严"
            else:
                outcome = "FLAT"
                note = f"风控观望，次日平稳（T+1收盘 {t1_close_pct:+.2f}%）"
        else:
            # Offensive decision (BUY_PLAN / AUCTION_CONFIRM)
            if t1_high_pct >= 3.0 or t1_close_pct >= 1.5:
                outcome = "WIN"
                note = f"次日给足溢价（T+1最高 {t1_high_pct:+.2f}% / 收盘 {t1_close_pct:+.2f}%）"
            elif t1_close_pct <= -3.5:
                outcome = "LOSS"
                note = f"次日不及预期吃面（T+1收盘 {t1_close_pct:+.2f}%），须复盘入场承接"
            else:
                outcome = "FLAT"
                note = f"次日小幅震荡（T+1收盘 {t1_close_pct:+.2f}%）"

        db.execute(
            """
            UPDATE agent_decision_ledger
            SET audit_status = ?, t1_open_pct = ?, t1_high_pct = ?, t1_close_pct = ?,
                t3_close_pct = ?, was_broken_board = ?, verdict_outcome = ?, audit_note = ?, audited_at = ?
            WHERE decision_id = ?
            """,
            [new_status, t1_open_pct, t1_high_pct, t1_close_pct, t3_close_pct, was_broken, outcome, note, now, row["decision_id"]],
        )
        if new_status == "T3_DONE":
            settled_t3 += 1
        else:
            settled_t1 += 1

    return {"checked": len(pending), "settled_t1": settled_t1, "settled_t3": settled_t3}


def extract_episodic_memories_from_settled(db: DuckDBClient) -> dict[str, Any]:
    """Distill settled extreme LOSS / VETO_SAVED / WIN cases into anti-drift episodic lesson cards."""
    rows = db.fetchall_dicts(
        """
        SELECT l.* FROM agent_decision_ledger l
        LEFT JOIN agent_episodic_memories m ON m.source_decision_id = l.decision_id
        WHERE l.audit_status IN ('T1_DONE', 'T3_DONE')
          AND m.memory_id IS NULL
          AND (
              (l.verdict_outcome = 'LOSS' AND COALESCE(l.t1_close_pct, 0) <= -4.5)
              OR l.verdict_outcome = 'VETO_SAVED'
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
        t1c = safe_float(r.get("t1_close_pct"), 0.0)

        if outcome == "LOSS":
            ltype = "MISTAKE"
            title = f"{stage}期吃面警示：{nm}({sym}) T+1 {t1c:+.1f}%"
            lesson = (
                f"在「{stage}」环境下对 {nm} 发出进攻信号后次日收跌 {t1c:+.1f}%。"
                f"复盘教训：该周期下必须更严控板块活口数与分时承接确认，避免左侧或一致接力。"
            )
            weight = 1.3
        elif outcome == "VETO_SAVED":
            ltype = "VETO_WIN"
            title = f"成功避坑案例：{nm}({sym}) 拦住大面 {t1c:+.1f}%"
            lesson = (
                f"盘面硬风控纪律成功否决 {nm}，次日验证收跌 {t1c:+.1f}%。"
                "继续坚持高拥挤/异动红线/退潮期管住手纪律。"
            )
            weight = 1.15
        else:
            ltype = "PLAYBOOK_WIN"
            title = f"高胜率战法印证：{nm}({sym}) T+1 {t1c:+.1f}%"
            lesson = (
                f"「{stage}」周期下按 {r.get('primary_persona') or '主线流派'} 选出的 {nm} 次日走强 {t1c:+.1f}%，"
                "印证强催化+均线支撑+板块共振组合的有效性。"
            )
            weight = 1.1

        db.execute(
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
    rows = db.fetchall_dicts(
        """
        SELECT * FROM agent_decision_ledger
        WHERE (user_id = '' OR user_id = ?)
        ORDER BY trade_date DESC, created_at DESC
        LIMIT ?
        """,
        [uid, max(limit, 50)],
    )

    settled = [r for r in rows if str(r.get("audit_status")) in ("T1_DONE", "T3_DONE")]
    attack = [r for r in settled if str(r.get("action_verdict")) in ("BUY_PLAN", "AUCTION_CONFIRM")]
    vetoes = [r for r in settled if str(r.get("action_verdict")) in ("HARD_VETO", "AUCTION_ABORT")]

    attack_wins = sum(1 for r in attack if str(r.get("verdict_outcome")) == "WIN")
    veto_saved = sum(1 for r in vetoes if str(r.get("verdict_outcome")) == "VETO_SAVED")
    avg_t1 = round(safe_div(sum(safe_float(r.get("t1_close_pct")) for r in attack), len(attack), 0.0), 2) if attack else 0.0
    t3_vals = [safe_float(r.get("t3_close_pct")) for r in attack if r.get("t3_close_pct") is not None]
    avg_t3 = round(safe_div(sum(t3_vals), len(t3_vals), 0.0), 2) if t3_vals else 0.0

    return {
        "total_decisions": len(rows),
        "settled_count": len(settled),
        "attack_count": len(attack),
        "attack_win_rate_pct": round(safe_div(attack_wins * 100.0, len(attack), 0.0), 1),
        "avg_t1_return_pct": avg_t1,
        "avg_t3_return_pct": avg_t3,
        "veto_count": len(vetoes),
        "veto_saved_count": veto_saved,
        "veto_avoidance_rate_pct": round(safe_div(veto_saved * 100.0, len(vetoes), 0.0), 1),
        "items": [
            {
                "decision_id": str(r["decision_id"]),
                "trade_date": str(r["trade_date"]),
                "symbol": str(r["symbol"]),
                "name": str(r.get("name") or ""),
                "action_verdict": str(r["action_verdict"]),
                "primary_persona": str(r.get("primary_persona") or ""),
                "arbitration_rule_id": str(r.get("arbitration_rule_id") or ""),
                "emotion_stage": str(r.get("emotion_stage") or ""),
                "ref_price": safe_float(r.get("ref_price"), 0.0),
                "audit_status": str(r.get("audit_status") or "PENDING"),
                "t1_open_pct": r.get("t1_open_pct"),
                "t1_high_pct": r.get("t1_high_pct"),
                "t1_close_pct": r.get("t1_close_pct"),
                "t3_close_pct": r.get("t3_close_pct"),
                "verdict_outcome": str(r.get("verdict_outcome") or "PENDING"),
                "audit_note": str(r.get("audit_note") or ""),
            }
            for r in rows[:limit]
        ],
    }


def list_episodic_memories(db: DuckDBClient, *, user_id: str = "", limit: int = 30) -> list[dict[str, Any]]:
    uid = (user_id or "").strip()
    rows = db.fetchall_dicts(
        """
        SELECT * FROM agent_episodic_memories
        WHERE (scope = 'PLATFORM' OR (scope = 'USER' AND user_id = ?))
        ORDER BY is_active DESC, weight DESC, created_at DESC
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
    if str(row["scope"]) == "PLATFORM" and not is_admin:
        raise HTTPException(status_code=403, detail="公共平台记忆仅限管理员维护")
    if str(row["scope"]) == "USER" and str(row.get("user_id") or "") != user_id.strip():
        raise HTTPException(status_code=403, detail="无权修改他人错题记忆")

    new_active = bool(row["is_active"]) if is_active is None else bool(is_active)
    new_weight = safe_float(row.get("weight"), 1.0) if weight is None else float(weight)
    db.execute(
        "UPDATE agent_episodic_memories SET is_active = ?, weight = ? WHERE memory_id = ?",
        [new_active, new_weight, memory_id],
    )
    updated = db.fetchone_dict("SELECT * FROM agent_episodic_memories WHERE memory_id = ?", [memory_id]) or row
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
    base_url, model, api_key = resolve_llm_for_tier("reasoning", settings=settings, db=db)
    if not api_key:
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
        ORDER BY m.created_at DESC
        LIMIT ?
        """,
        [max(1, min(6, limit))],
    )
    if not rows:
        return {"enriched": 0, "engine": "量化规则视图"}

    t0 = time.perf_counter()
    enriched = 0
    total_p = 0
    total_c = 0
    async with httpx.AsyncClient(timeout=20.0, verify=certifi.where()) as client:
        for r in rows:
            sym = str(r.get("symbol") or "").upper()
            td_iso = str(r.get("trade_date") or "")[:10]
            bar = db.fetchone_dict(
                "SELECT pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ? AND UPPER(symbol) = ?",
                [td_iso, sym],
            ) or {}
            emo = db.fetchone_dict(
                "SELECT emotion_stage, emotion_score, break_rate, dt_cnt FROM market_emotion_daily WHERE trade_date = ?",
                [td_iso],
            ) or {}
            facts = {
                "symbol": sym,
                "name": r.get("name"),
                "trade_date": td_iso,
                "day0_pct": bar.get("pct_chg"),
                "day0_amount_yi": bar.get("amount_yi"),
                "t1_open_pct": r.get("t1_open_pct"),
                "t1_high_pct": r.get("t1_high_pct"),
                "t1_close_pct": r.get("t1_close_pct"),
                "emotion": emo,
                "verdict": r.get("action_verdict"),
            }
            prompt = (
                "你是A股短线错题复盘教练。严格基于以下真实盈亏与情绪数据，写出不超过140字的硬核错题教训"
                "（必须说明：触发亏损的具体盘面特征 + 下次同样场景的明确失效止损条件，严禁空话）：\n"
                f"{json.dumps(facts, ensure_ascii=False)}"
            )
            try:
                resp = await client.post(
                    f"{base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"model": model, "temperature": 0.2, "max_tokens": 220, "messages": [{"role": "user", "content": prompt}]},
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                txt = str((((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
                if txt:
                    p_t, c_t, _ = extract_usage_from_response(
                        data, prompt_chars=len(prompt), completion_chars=len(txt)
                    )
                    total_p += p_t
                    total_c += c_t
                    db.execute(
                        "UPDATE agent_episodic_memories SET lesson_text = ? WHERE memory_id = ?",
                        [txt[:480], r["memory_id"]],
                    )
                    enriched += 1
            except Exception:
                continue

    if enriched > 0:
        record_background_llm_usage(
            db,
            agent_role="memory_attribution",
            engine_mode=f"大模型({model})",
            model_name=model,
            prompt_tokens=total_p,
            completion_tokens=total_c,
            status_str="OK",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=settings,
        )
    return {"enriched": enriched, "engine": f"大模型({model})" if enriched else "量化规则视图"}
