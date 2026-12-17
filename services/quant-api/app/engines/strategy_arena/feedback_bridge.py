"""Three-Island Evolution Feedback Bridge (R3).

Connects Island B (`auction_calibration_bands` + `auction_ai_outcomes`) and Island C
(`agent_decision_ledger` + `agent_episodic_memories`) into `strategy_arena/evolution.py`
to drive grounded candidate mutations and pure-Chinese failure attribution.

Hard Invariant:
- Strictly read-only OLTP aggregation; NEVER mutates ACTIVE strategy versions or hard risk vetoes.
- All generated mutations go through historical A/B backtesting and land ONLY as `PROPOSED` / `SHADOW`.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from app.engines.strategy_arena.models import EMOTION_LABEL_MAP
from app.engines.strategy_arena.mutation_space import MAX_BLOCKED_STAGES, cap_blocked_stages
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float

AUCTION_STRATEGY_IDS: frozenset[str] = frozenset(
    {
        "r08_weak_to_strong",
        "auction_hunter",
        "r03_leader_relay",
        "r09_anti_nuke",
    }
)

_STAGE_ALIAS_TO_KEY: dict[str, str] = {
    "ice": "ice",
    "冰点": "ice",
    "冰点期": "ice",
    "start": "start",
    "启动": "start",
    "启动期": "start",
    "ferment": "ferment",
    "发酵": "ferment",
    "发酵期": "ferment",
    "主升": "ferment",
    "主升期": "ferment",
    "climax": "climax",
    "高潮": "climax",
    "高潮期": "climax",
    "diverge": "diverge",
    "分歧": "diverge",
    "分歧期": "diverge",
    "混沌": "diverge",
    "混沌期": "diverge",
    "ebb": "ebb",
    "退潮": "ebb",
    "退潮期": "ebb",
}


def normalize_stage_key(raw: str | None) -> str:
    clean = str(raw or "").strip().lower()
    if not clean:
        return ""
    if clean in _STAGE_ALIAS_TO_KEY:
        return _STAGE_ALIAS_TO_KEY[clean]
    for alias, key in _STAGE_ALIAS_TO_KEY.items():
        if alias in clean:
            return key
    return ""


def load_evolution_feedback_context(db: DuckDBClient) -> dict[str, Any]:
    """Load strictly OLTP calibration bands, auction outcomes, decision ledger & active mistakes."""
    ctx: dict[str, Any] = {
        "calibration_as_of": "",
        "calibration_bands": [],
        "negative_high_bands": [],
        "sector_edge_pct": 0.0,
        "auction_outcomes_by_strategy": {},
        "auction_outcomes_total": 0,
        "ledger_loss_stages": {},
        "ledger_auction_loss_rate": 0.0,
        "ledger_auction_count": 0,
        "ledger_veto_saved": 0,
        "mistake_memories_by_stage": {},
    }

    # 1. Island B: auction_calibration_bands (OLTP)
    try:
        latest_cal = db.fetch_scalar("SELECT MAX(as_of_date) FROM auction_calibration_bands")
        if latest_cal:
            cal_td = str(latest_cal)[:10]
            ctx["calibration_as_of"] = cal_td
            band_rows = db.fetchall_dicts(
                """
                SELECT band_key, sample_count, empirical_win_rate, band_adjust, dynamic_factor_weights_json
                FROM auction_calibration_bands
                WHERE as_of_date = ?
                """,
                [cal_td],
            )
            bands_out: list[dict[str, Any]] = []
            neg_high: list[dict[str, Any]] = []
            for r in band_rows:
                bkey = str(r.get("band_key") or "")
                scnt = int(r.get("sample_count") or 0)
                ewr = safe_float(r.get("empirical_win_rate"), 0.0)
                badj = safe_float(r.get("band_adjust"), 0.0)
                item = {
                    "band_key": bkey,
                    "sample_count": scnt,
                    "empirical_win_rate": round(ewr, 1),
                    "band_adjust": round(badj, 1),
                }
                bands_out.append(item)
                if bkey in ("60_70", "70_80", "80_100") and scnt >= 20 and badj <= -3.0:
                    neg_high.append(item)
                raw_dyn = r.get("dynamic_factor_weights_json")
                if raw_dyn and ctx["sector_edge_pct"] == 0.0:
                    try:
                        dyn = json.loads(raw_dyn) if isinstance(raw_dyn, str) else raw_dyn
                        if isinstance(dyn, dict):
                            ctx["sector_edge_pct"] = round(safe_float(dyn.get("sector_edge_pct"), 0.0), 2)
                    except Exception:
                        pass
            ctx["calibration_bands"] = bands_out
            ctx["negative_high_bands"] = neg_high
    except Exception:
        pass

    # 2. Island B: settled auction_ai_outcomes (OLTP)
    try:
        out_rows = db.fetchall_dicts(
            """
            SELECT entry_strategy, t0_o2c_pct, t1_close_pct, is_big_meat, sector_score
            FROM auction_ai_outcomes
            WHERE t1_close_pct IS NOT NULL
            ORDER BY trade_date DESC
            LIMIT 300
            """
        )
        ctx["auction_outcomes_total"] = len(out_rows)
        by_s: dict[str, list[dict[str, Any]]] = {}
        for r in out_rows:
            s_key = str(r.get("entry_strategy") or "auction_hunter").strip()
            by_s.setdefault(s_key, []).append(r)
        stats_by_s: dict[str, dict[str, Any]] = {}
        for s_key, items in by_s.items():
            cnt = len(items)
            meat_rate = round(safe_div(sum(1 for x in items if x.get("is_big_meat")) * 100.0, cnt, 0.0), 1)
            t0_noodle = round(
                safe_div(sum(1 for x in items if safe_float(x.get("t0_o2c_pct"), 0.0) <= -4.0) * 100.0, cnt, 0.0),
                1,
            )
            avg_t1 = round(safe_div(sum(safe_float(x.get("t1_close_pct"), 0.0) for x in items), cnt, 0.0), 2)
            stats_by_s[s_key] = {
                "count": cnt,
                "meat_rate": meat_rate,
                "t0_noodle_rate": t0_noodle,
                "avg_t1_pct": avg_t1,
            }
        ctx["auction_outcomes_by_strategy"] = stats_by_s
    except Exception:
        pass

    # 3. Island C: settled agent_decision_ledger (OLTP)
    try:
        led_rows = db.fetchall_dicts(
            """
            SELECT action_verdict, emotion_stage, verdict_outcome, t1_close_pct
            FROM agent_decision_ledger
            WHERE audit_status IN ('T1_DONE', 'T3_DONE') AND user_id='' AND market='CN_A'
              AND t1_close_pct IS NOT NULL
            ORDER BY trade_date DESC
            LIMIT 200
            """
        )
        stage_losses: dict[str, list[float]] = {}
        auc_total = 0
        auc_losses = 0
        veto_saved = 0
        for r in led_rows:
            verdict = str(r.get("action_verdict") or "").upper()
            outcome = str(r.get("verdict_outcome") or "").upper()
            t1c = safe_float(r.get("t1_close_pct"), 0.0)
            s_key = normalize_stage_key(r.get("emotion_stage"))
            if outcome == "VETO_SAVED":
                veto_saved += 1
            if verdict == "AUCTION_CONFIRM":
                auc_total += 1
                if outcome == "LOSS" or t1c <= -3.5:
                    auc_losses += 1
            if outcome == "LOSS" and s_key:
                stage_losses.setdefault(s_key, []).append(t1c)

        ctx["ledger_veto_saved"] = veto_saved
        ctx["ledger_auction_count"] = auc_total
        ctx["ledger_auction_loss_rate"] = round(safe_div(auc_losses * 100.0, auc_total, 0.0), 1)
        ctx["ledger_loss_stages"] = {
            sk: {"count": len(vals), "avg_t1_pct": round(safe_div(sum(vals), len(vals), 0.0), 2)}
            for sk, vals in stage_losses.items()
        }
    except Exception:
        pass

    # 4. Island C: active MISTAKE episodic memories (OLTP)
    try:
        mem_rows = db.fetchall_dicts(
            """
            SELECT emotion_stage, COUNT(*) AS cnt
            FROM agent_episodic_memories
            WHERE is_active = TRUE AND lesson_type = 'MISTAKE'
              AND market='CN_A' AND scope='PLATFORM' AND user_id=''
            GROUP BY emotion_stage
            """
        )
        m_map: dict[str, int] = {}
        for r in mem_rows:
            sk = normalize_stage_key(r.get("emotion_stage"))
            if sk:
                m_map[sk] = m_map.get(sk, 0) + int(r.get("cnt") or 0)
        ctx["mistake_memories_by_stage"] = m_map
    except Exception:
        pass

    return ctx


def build_feedback_driven_mutations(
    strategy_id: str,
    base_params: dict[str, Any],
    feedback_ctx: dict[str, Any] | None,
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    """Generate extra data-grounded candidate mutations from auction calibration & decision ledger."""
    cands: list[tuple[str, dict[str, Any], list[dict[str, str]]]] = []
    ctx = feedback_ctx or {}
    cur_blocked = set(base_params.get("blocked_stages") or [])

    # 1. Decision-ledger & mistake-memory driven stage block (applies across all strategies)
    loss_stages: dict[str, dict[str, Any]] = ctx.get("ledger_loss_stages") or {}
    mem_stages: dict[str, int] = ctx.get("mistake_memories_by_stage") or {}
    ledger_bad = [
        sk
        for sk in ("ebb", "ice", "diverge", "climax")
        if (
            (loss_stages.get(sk, {}).get("count", 0) >= 2 and safe_float(loss_stages.get(sk, {}).get("avg_t1_pct"), 0.0) <= -3.0)
            or mem_stages.get(sk, 0) >= 2
        )
        and sk not in cur_blocked
    ]
    if ledger_bad and len(cur_blocked) < MAX_BLOCKED_STAGES:
        p_led = copy.deepcopy(base_params)
        capped = cap_blocked_stages(cur_blocked | set(ledger_bad), max_stages=MAX_BLOCKED_STAGES)
        added = [x for x in capped if x not in cur_blocked]
        if added:
            p_led["blocked_stages"] = capped
            lbls = "、".join(EMOTION_LABEL_MAP.get(x, x) for x in added)
            cands.append(
                (
                    f"依据实盘错题账本屏蔽高危周期（{lbls}期停止出手）",
                    p_led,
                    [
                        {
                            "field": "错题账本周期闸门",
                            "old": "允许出手",
                            "new": f"新增屏蔽 {lbls}期（基于实盘吃面归因）",
                        }
                    ],
                )
            )

    elif ledger_bad and strategy_id == "r03_leader_relay":
        # Do not displace an existing veto when the two-stage budget is exhausted.
        old_pv = safe_float(base_params.get("min_pv_pct"))
        new_pv = min(6.0, old_pv + 0.5)
        if new_pv > old_pv:
            cands.append((
                "依据实盘错题账本提高龙头接力竞价占昨量下限",
                {**base_params, "min_pv_pct": new_pv},
                [{"field": "竞价占昨量", "old": f"{old_pv:g}%", "new": f"{new_pv:g}%"}],
            ))

    # 2. Calibration-driven & defensive mutations for all 4 call-auction strategies
    if strategy_id not in AUCTION_STRATEGY_IDS:
        return cands

    neg_bands = ctx.get("negative_high_bands") or []
    sec_edge = safe_float(ctx.get("sector_edge_pct"), 0.0)
    auc_stat = (ctx.get("auction_outcomes_by_strategy") or {}).get(strategy_id) or {}
    t0_noodle = safe_float(auc_stat.get("t0_noodle_rate"), 0.0)
    cal_tight = bool(neg_bands or sec_edge >= 4.0 or t0_noodle >= 22.0 or safe_float(ctx.get("ledger_auction_loss_rate"), 0.0) >= 35.0)
    reason_suffix = "（竞价校准偏移收紧）" if cal_tight else "（防高开兑现收紧）"

    if strategy_id == "r08_weak_to_strong":
        p = copy.deepcopy(base_params)
        old_max = safe_float(base_params.get("max_norm_auc"), 5.0)
        old_sec = int(base_params.get("min_sector_score", 14))
        p["max_norm_auc"] = round(min(old_max, 4.2 if cal_tight else 4.5), 1)
        p["min_sector_score"] = max(old_sec + (2 if sec_edge >= 4.0 else 1), 16)
        p["blocked_stages"] = cap_blocked_stages(cur_blocked | {"ebb", "ice"})
        cands.append(
            (
                f"压低弱转强高开上限防早盘接盘 + 抬升主线强度{reason_suffix}",
                p,
                [
                    {"field": "高开幅度上限", "old": f"+{old_max:.1f}%", "new": f"+{p['max_norm_auc']:.1f}%"},
                    {"field": "主线题材强度", "old": f"≥{old_sec}", "new": f"≥{p['min_sector_score']}"},
                ],
            )
        )
    elif strategy_id == "auction_hunter":
        p = copy.deepcopy(base_params)
        old_hs = int(base_params.get("min_hunter_score", 64))
        old_sec = int(base_params.get("min_sector_score", 12))
        p["min_hunter_score"] = min(84, old_hs + (8 if neg_bands else 4))
        p["min_sector_score"] = max(old_sec + 2, 15)
        p["blocked_stages"] = cap_blocked_stages(cur_blocked | {"ebb"})
        cands.append(
            (
                f"结合竞价概率校准抬高猎手起评线与主线强度{reason_suffix}",
                p,
                [
                    {"field": "猎手综合门槛", "old": f"≥{old_hs}分", "new": f"≥{p['min_hunter_score']}分"},
                    {"field": "主线题材强度", "old": f"≥{old_sec}", "new": f"≥{p['min_sector_score']}"},
                ],
            )
        )
    elif strategy_id == "r03_leader_relay":
        p = copy.deepcopy(base_params)
        old_max = safe_float(base_params.get("max_norm_auc"), 6.0)
        old_sec = int(base_params.get("min_sector_score", 14))
        p["max_norm_auc"] = round(min(old_max, 5.5 if cal_tight else 6.0), 1)
        p["min_sector_score"] = max(old_sec + 2, 16)
        p["blocked_stages"] = cap_blocked_stages(cur_blocked | {"ebb", "climax"})
        cands.append(
            (
                f"收敛连板接力高开甜区并收严主线活口保护{reason_suffix}",
                p,
                [
                    {"field": "接力高开上限", "old": f"+{old_max:.1f}%", "new": f"+{p['max_norm_auc']:.1f}%"},
                    {"field": "主线题材强度", "old": f"≥{old_sec}", "new": f"≥{p['min_sector_score']}"},
                ],
            )
        )
    elif strategy_id == "r09_anti_nuke":
        old_min = safe_float(base_params.get("min_norm_auc"), -6.0)
        old_pv = safe_float(base_params.get("min_pv_pct"), 2.0)
        new_min = min(-2.0, old_min + (0.5 if cal_tight else 0.25))
        new_pv = min(4.0, old_pv + 0.5)
        if new_min > old_min or new_pv > old_pv:
            p = {**base_params, "min_norm_auc": max(old_min, new_min), "min_pv_pct": max(old_pv, new_pv)}
            cands.append((
                f"回避深水低开并提高竞价承接要求{reason_suffix}",
                p,
                [
                    {"field": "折算低开底线", "old": f"{old_min:+g}%", "new": f"{p['min_norm_auc']:+g}%"},
                    {"field": "竞价占昨量", "old": f"{old_pv:g}%", "new": f"{p['min_pv_pct']:g}%"},
                ],
            ))

    return cands


def summarize_feedback_attribution(
    strategy_id: str,
    feedback_ctx: dict[str, Any] | None,
) -> dict[str, Any]:
    """Produce pure-Chinese attribution notes from calibration bands & decision ledger."""
    ctx = feedback_ctx or {}
    extra_win: list[str] = []
    extra_loss: list[str] = []
    cal_note = ""
    ledger_note = ""

    neg_bands = ctx.get("negative_high_bands") or []
    sec_edge = safe_float(ctx.get("sector_edge_pct"), 0.0)
    if strategy_id in AUCTION_STRATEGY_IDS:
        if neg_bands:
            b0 = neg_bands[0]
            cal_note = (
                f"竞价历史校准显示高分段（样本 {b0['sample_count']} 笔）实际大肉率 {b0['empirical_win_rate']:.1f}%，"
                f"存在高估偏移 {b0['band_adjust']:+.1f}%，建议收紧入选门槛"
            )
            extra_loss.append(cal_note)
        if sec_edge >= 3.0:
            edge_txt = f"竞价实证统计显示主线强题材标的较均值大肉率高出 {sec_edge:+.1f}%"
            extra_win.append(edge_txt)
            if not cal_note:
                cal_note = edge_txt

    loss_stages: dict[str, dict[str, Any]] = ctx.get("ledger_loss_stages") or {}
    worst_led = max(
        ((sk, st) for sk, st in loss_stages.items() if st.get("count", 0) >= 1),
        key=lambda kv: (kv[1]["count"], -kv[1]["avg_t1_pct"]),
        default=None,
    )
    if worst_led:
        sk, st = worst_led
        lbl = EMOTION_LABEL_MAP.get(sk, sk)
        ledger_note = (
            f"交易参谋实盘账本在「{lbl}」阶段累计出现 {st['count']} 笔亏损（次日均益 {st['avg_t1_pct']:+.2f}%）"
        )
        extra_loss.append(ledger_note)
    elif int(ctx.get("ledger_veto_saved") or 0) > 0:
        ledger_note = f"交易参谋风控闸门近期已累计成功拦截 {int(ctx['ledger_veto_saved'])} 笔大面/炸板风险"
        extra_win.append(ledger_note)

    return {
        "auction_calibration_note": cal_note,
        "ledger_mistake_note": ledger_note,
        "evidence_counts": {
            "calibration_bands": len(ctx.get("calibration_bands") or []),
            "auction_outcomes": int(ctx.get("auction_outcomes_total") or 0),
            "ledger_loss_stages": len(loss_stages),
            "active_mistake_memories": sum((ctx.get("mistake_memories_by_stage") or {}).values()),
        },
        "extra_win_traits": extra_win,
        "extra_loss_traits": extra_loss,
    }
