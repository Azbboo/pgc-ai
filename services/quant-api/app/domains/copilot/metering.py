"""Centralized AI Credits Reservation, Refund & Tiered Daily Budget Circuit Breaker."""

from __future__ import annotations

import math
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, Request, status

from app.auth.security import AuthUser
from app.config import Settings, get_settings
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.copilot.immediate_quota import claim
from app.domains.copilot.metering_policy import (
    DEFAULT_AI_METERING_POLICY,
    aggregate_usage_legs,
    estimate_cost_cny,
    extract_usage_from_response,
    get_ai_metering_policy,
    get_credit_weight,
    invalidate_ai_metering_policy_cache,
    update_ai_metering_policy,
)
from app.domains.membership.entitlement import get_user_entitlement
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.infra.redis_keys import (
    ai_fallback_spam_key,
    llm_day_quota_key,
    llm_guest_quota_key,
    llm_hour_quota_key,
)
from app.infra.research_quota import adjust
from app.services.llm_config_service import is_llm_configured
from app.storage.duckdb_client import DuckDBClient

__all__ = [
    "DEFAULT_AI_METERING_POLICY",
    "AiCreditReservation",
    "estimate_cost_cny",
    "extract_usage_from_response",
    "finalize_ai_usage",
    "get_active_ai_reservation",
    "get_ai_metering_policy",
    "get_credit_weight",
    "get_daily_budget_status",
    "invalidate_ai_metering_policy_cache",
    "is_current_request_llm_allowed",
    "record_background_llm_usage",
    "reserve_ai_credits",
    "set_active_ai_reservation",
    "should_degrade_llm_for_budget",
    "update_ai_metering_policy",
]


@dataclass
class AiCreditReservation:
    user_id: str | None
    username: str
    plan_code: str
    agent_role: str
    symbol: str
    reserved_credits: int
    llm_configured: bool
    llm_allowed: bool
    budget_degraded: bool
    degrade_reason: str = ""
    hour_key: str = ""
    day_key: str = ""
    guest_key: str = ""
    is_admin: bool = False
    remaining: int = 9999
    reset_seconds: int = 3600
    finalized: bool = False
    receipt:str=""
    deferred:bool=False
    delivery:dict[str,Any]|None=None


_ACTIVE_AI_RESERVATION: ContextVar[AiCreditReservation | None] = ContextVar(
    "pgc_active_ai_reservation", default=None
)


def get_active_ai_reservation() -> AiCreditReservation | None:
    return _ACTIVE_AI_RESERVATION.get()


def set_active_ai_reservation(res: AiCreditReservation | None) -> None:
    _ACTIVE_AI_RESERVATION.set(res)


def is_current_request_llm_allowed() -> bool:
    """Return False if the active request was soft/hard degraded by site daily budget."""
    res = _ACTIVE_AI_RESERVATION.get()
    if res is None:
        return True
    return bool(res.llm_allowed)


def _today_utc_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def get_daily_budget_status(
    db: DuckDBClient | None,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    runtime = rt or get_redis_runtime(settings)
    policy = get_ai_metering_policy(db)
    budget_cny = max(0.0, float(policy.get("daily_budget_cny", 50.0)))
    warn_ratio = max(0.1, min(0.99, float(policy.get("soft_warn_ratio", 0.80))))
    day_iso = _today_utc_iso()

    spent_cny, spent_tokens = runtime.get_ai_budget_spend(day_iso)
    if db is not None and spent_cny == 0.0 and spent_tokens == 0:
        today_start = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
        try:
            row = db.fetchone_dict(
                "SELECT COALESCE(SUM(est_cost_cny), 0.0) AS cny, COALESCE(SUM(total_tokens), 0) AS toks "
                "FROM ai_usage_events WHERE created_at >= ?",
                [today_start],
            )
            if row and (float(row.get("cny") or 0.0) > 0 or int(row.get("toks") or 0) > 0):
                spent_cny, spent_tokens = runtime.record_ai_budget_spend(
                    day_iso, cost_cny=float(row.get("cny") or 0.0), total_tokens=int(row.get("toks") or 0)
                )
        except Exception:
            pass

    ratio = (spent_cny / budget_cny) if budget_cny > 0 else 0.0
    if not math.isfinite(ratio):
        ratio = 0.0

    if budget_cny <= 0:
        state = "NORMAL"
    elif ratio >= 1.0:
        state = "HARD_STOP"
    elif ratio >= warn_ratio:
        state = "SOFT_WARN"
    else:
        state = "NORMAL"

    return {
        "date": day_iso,
        "spent_cny": round(spent_cny, 4),
        "spent_tokens": int(spent_tokens),
        "daily_budget_cny": round(budget_cny, 2),
        "soft_warn_ratio": warn_ratio,
        "usage_ratio": round(ratio, 4),
        "state": state,
    }


def should_degrade_llm_for_budget(
    db: DuckDBClient | None,
    *,
    plan_code: str,
    is_admin: bool = False,
    is_background: bool = False,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> tuple[bool, str]:
    status_obj = get_daily_budget_status(db, settings=settings, rt=rt)
    state = status_obj["state"]
    if state == "HARD_STOP":
        return True, "今日全站大模型预算已达上限，已自动切换为内置量化规则引擎（管理员调高预算后即恢复）"
    if state == "SOFT_WARN" and not is_admin and not is_background:
        clean_plan = (plan_code or "free").strip().lower()
        if clean_plan in ("guest", "free", ""):
            return True, "当前全站算力进入高峰预警期，已为免费体验自动切换至内置量化规则引擎（升级专业版/旗舰版享优先通道）"
    return False, ""


def _enforce_degraded_anti_spam(rt: RedisRuntime, *, identity: str, limit: int = 60) -> None:
    allowed, _rem, reset_s = rt.consume_quota(
        ai_fallback_spam_key(identity), limit=limit, window_seconds=3600, units=1
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="请求过于频繁，请稍后再试",
            headers={"Retry-After": str(reset_s)},
        )


def _log_429(
    db: DuckDBClient | None,
    *,
    user_id: str | None,
    username: str,
    symbol: str,
    ip_address: str,
    role_name: str,
    detail: dict[str, Any],
) -> None:
    if db is None:
        return
    write_audit_log(
        db, category="user_action", action="ai_quota_exceeded", actor_user_id=user_id,
        actor_username=username, resource_type="copilot", resource_id="",
        outcome="RATE_LIMITED", ip_address=ip_address, detail=detail,
    )
    record_ai_usage_event(db, user_id=user_id, agent_role=role_name, symbol=symbol, status="RATE_LIMITED", credits_charged=0)


def reserve_ai_credits(
    request: Request | None,
    user: AuthUser | None,
    settings: Settings | None,
    *,
    db: DuckDBClient | None = None,
    agent_role: str = "",
    symbol: str = "",
    resolved_role: str = "",
) -> AiCreditReservation:
    """Reserve weighted AI credits (or gracefully degrade under site budget circuit breaker)."""
    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    ctx = extract_client_context(request, settings=cfg) if request is not None else {"ip_address": "internal"}
    role_name = (resolved_role or agent_role or "copilot").strip().lower() or "copilot"

    llm_configured = is_llm_configured(cfg, db=db)

    if user is not None and user.role == "admin":
        degraded, reason = should_degrade_llm_for_budget(
            db, plan_code="vip", is_admin=True, settings=cfg, rt=rt
        )
        return AiCreditReservation(
            user_id=user.user_id,
            username=user.username,
            plan_code="admin",
            agent_role=role_name,
            symbol=symbol,
            reserved_credits=0,
            llm_configured=llm_configured,
            llm_allowed=not degraded,
            budget_degraded=degraded,
            degrade_reason=reason,
            is_admin=True,
        )

    policy = get_ai_metering_policy(db)
    weight = get_credit_weight(policy, role_name)

    if user is not None:
        if db is not None:
            ent = get_user_entitlement(db, user.user_id, role=user.role, rt=rt)
            quotas = ent.get("quotas") or {}
            plan_code = str(ent.get("plan_code") or "free").strip().lower()
            hour_limit = max(0, int(quotas.get("ai_calls_per_hour", 15)))
            day_limit = max(0, int(quotas.get("ai_calls_per_day", 60)))
        else:
            plan_code = "free"
            hour_limit = cfg.llm_quota_per_hour_user
            day_limit = max(hour_limit, cfg.llm_quota_per_hour_user * 10)

        degraded, reason = should_degrade_llm_for_budget(
            db, plan_code=plan_code, is_admin=False, settings=cfg, rt=rt
        )
        if degraded:
            _enforce_degraded_anti_spam(rt, identity=f"u:{user.user_id}")
            return AiCreditReservation(
                user_id=user.user_id,
                username=user.username,
                plan_code=plan_code,
                agent_role=role_name,
                symbol=symbol,
                reserved_credits=0,
                llm_configured=llm_configured,
                llm_allowed=False,
                budget_degraded=True,
                degrade_reason=reason,
            )

        hk = llm_hour_quota_key(user.user_id)
        dk = llm_day_quota_key(user.user_id)
        receipt, rem, reset_s, exceeded = claim(rt,user.user_id,hour_limit,day_limit,weight,llm_configured)
        if exceeded:
            _log_429(
                db,
                user_id=user.user_id,
                username=user.username,
                symbol=symbol,
                ip_address=ctx["ip_address"],
                role_name=role_name,
                detail={
                    "window": exceeded,
                    "hour_limit": hour_limit,
                    "day_limit": day_limit,
                    "credits_required": weight,
                    "reset_seconds": reset_s,
                    "agent_role": role_name,
                },
            )
            window="本日" if exceeded=="day" else "本小时"
            msg = (f"{window}可用研究额度不足，本次需 {weight} 点。可查看用量或改用规则核验"
                   if llm_configured else "本期规则请求过于频繁，请稍后再试")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=msg,
                headers={"Retry-After": str(reset_s)},
            )
        return AiCreditReservation(
            user_id=user.user_id,
            username=user.username,
            plan_code=plan_code,
            agent_role=role_name,
            symbol=symbol,
            receipt=receipt,
            reserved_credits=weight if llm_configured else 0,
            llm_configured=llm_configured,
            llm_allowed=True,
            budget_degraded=False,
            hour_key=hk,
            day_key=dk,
            remaining=rem,
            reset_seconds=reset_s,
        )

    client_ip = ctx["ip_address"] or "unknown"
    degraded, reason = should_degrade_llm_for_budget(
        db, plan_code="guest", is_admin=False, settings=cfg, rt=rt
    )
    if degraded:
        _enforce_degraded_anti_spam(rt, identity=f"g:{client_ip}", limit=30)
        return AiCreditReservation(
            user_id=None,
            username="guest",
            plan_code="guest",
            agent_role=role_name,
            symbol=symbol,
            reserved_credits=0,
            llm_configured=llm_configured,
            llm_allowed=False,
            budget_degraded=True,
            degrade_reason=reason,
        )

    bucket = llm_guest_quota_key(client_ip)
    limit = cfg.llm_quota_per_hour_guest
    allowed, rem, reset_s = rt.consume_quota(bucket, limit=limit, window_seconds=3600, units=weight)
    if not allowed:
        _log_429(
            db, user_id=None, username="guest", symbol=symbol, ip_address=ctx["ip_address"], role_name=role_name,
            detail={"window": "guest_hour", "limit": limit, "credits_required": weight, "reset_seconds": reset_s, "agent_role": role_name},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"访客当前小时 AI 算力点不足（本次需 {weight} 点），请稍后再试或登录解锁更多额度",
            headers={"Retry-After": str(reset_s)},
        )
    return AiCreditReservation(
        user_id=None, username="guest", plan_code="guest", agent_role=role_name, symbol=symbol,
        reserved_credits=weight if llm_configured else 0, llm_configured=llm_configured, llm_allowed=True, budget_degraded=False,
        guest_key=bucket, remaining=rem, reset_seconds=reset_s,
    )


def _refund_reservation(rt: RedisRuntime, res: AiCreditReservation) -> None:
    if res.reserved_credits <= 0:
        return
    if res.receipt and res.user_id:
        adjust(rt,res.user_id,res.receipt,"release",res.reserved_credits)
    elif res.hour_key and res.day_key:
        rt.refund_dual_quota(res.hour_key, res.day_key, units=res.reserved_credits)
    elif res.guest_key:
        rt.refund_quota(res.guest_key, units=res.reserved_credits)


def finalize_ai_usage(
    db: DuckDBClient | None,
    reservation: AiCreditReservation | None = None,
    *,
    agent_role: str = "",
    user_id: str | None = None,
    symbol: str = "",
    llm_used: bool = False,
    model_name: str = "",
    engine_mode: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    status_str: str = "OK",
    latency_ms: int | None = None,
    settings: Settings | None = None,
    usage_legs: list[tuple[str, int, int]] | None = None,
) -> None:
    """Idempotently settle credits (refund on configured LLM failure/degradation), compute cost & log telemetry."""
    res = reservation or get_active_ai_reservation()
    if res and res.deferred:
        if res.delivery is None:
            res.delivery=dict(agent_role=agent_role,user_id=user_id,symbol=symbol,llm_used=llm_used,
                model_name=model_name,engine_mode=engine_mode,prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,status_str=status_str,latency_ms=latency_ms,
                usage_legs=usage_legs)
        return
    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    policy = get_ai_metering_policy(db)

    eff_role = (res.agent_role if res else agent_role) or "copilot"
    eff_uid = res.user_id if res else ((user_id or "").strip() or None)
    eff_sym = (res.symbol if res else symbol) or symbol

    credits_charged = 0

    if res is not None:
        if res.finalized:
            return
        res.finalized = True
        if res.budget_degraded:
            credits_charged = 0
        elif llm_used and status_str == "OK":
            credits_charged = res.reserved_credits
        else:
            _refund_reservation(rt, res)

    main = model_name if llm_used else ""
    legs = usage_legs if llm_used and usage_legs else [(main, prompt_tokens, completion_tokens)]
    totals = aggregate_usage_legs(legs)
    charged_model = main if main in totals else next(iter(totals))
    success = llm_used and status_str == "OK"
    costs = {name: estimate_cost_cny(name, p, c, policy) if success else 0.0
             for name, (p, c) in totals.items()}
    total_tokens = sum(p + c for p, c in totals.values())
    if success and total_tokens:
        rt.record_ai_budget_spend(_today_utc_iso(), cost_cny=math.fsum(costs.values()), total_tokens=total_tokens)
    for name, (p, c) in totals.items():
        record_ai_usage_event(
            db, user_id=eff_uid, agent_role=eff_role, symbol=eff_sym, engine_mode=engine_mode,
            model_name=name, status=status_str, latency_ms=latency_ms,
            prompt_tokens=p, completion_tokens=c, total_tokens=p + c,
            credits_charged=credits_charged if name == charged_model else 0, est_cost_cny=costs[name],
        )


def record_background_llm_usage(
    db: DuckDBClient | None, *, agent_role: str, symbol: str = "", engine_mode: str = "大模型",
    model_name: str = "", prompt_tokens: int = 0, completion_tokens: int = 0,
    status_str: str = "OK", latency_ms: int | None = None, settings: Settings | None = None,
    total_tokens: int | None = None, usage_legs: list[dict] | None = None,
) -> bool:
    """Track platform/background LLM tokens & cost against daily budget without charging user credits."""
    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    policy = get_ai_metering_policy(db)
    p_tok = max(0, int(prompt_tokens))
    c_tok = max(0, int(completion_tokens))
    t_tok = max(p_tok + c_tok, int(total_tokens or 0))
    if usage_legs:
        est_cost = math.fsum(estimate_cost_cny(str(leg.get("model") or model_name),
                            max(0, int(leg.get("prompt_tokens") or 0)),
                            max(0, int(leg.get("completion_tokens") or 0)), policy) for leg in usage_legs)
    else:
        est_cost = estimate_cost_cny(model_name, p_tok, c_tok, policy) if status_str == "OK" else 0.0
    if est_cost > 0 or t_tok > 0:
        rt.record_ai_budget_spend(_today_utc_iso(), cost_cny=est_cost, total_tokens=t_tok)
    receipt = record_ai_usage_event(
        db, user_id=None, agent_role=agent_role, symbol=symbol, engine_mode=engine_mode,
        model_name=model_name, status=status_str, latency_ms=latency_ms,
        prompt_tokens=p_tok, completion_tokens=c_tok, total_tokens=t_tok,
        credits_charged=0, est_cost_cny=est_cost,
    )
    return bool(receipt)
