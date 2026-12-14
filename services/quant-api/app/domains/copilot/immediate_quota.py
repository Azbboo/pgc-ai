"""Keep rule request limits independent from chargeable research windows."""

from uuid import uuid4

from fastapi import HTTPException

from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.infra.research_quota import adjust


def claim(
    runtime: RedisRuntime, owner: str, hour: int, day: int, weight: int, configured: bool
) -> tuple[str, int, int, str]:
    if not configured:
        # Rule-only replies have their own request counters and never consume model points.
        _, remaining, reset, issue = runtime.consume_dual_quota(
            "pgc:requests:hour:" + owner, hour or 60, "pgc:requests:day:" + owner, day or 1440, units=1
        )
        return "", remaining, reset, issue
    receipt = uuid4().hex
    status = adjust(runtime, owner, receipt, "hold", weight, hour, day)
    if status not in ("held", "hour", "day"):
        raise HTTPException(503, "暂时无法核对额度，未发起模型研究")
    h, ht = runtime.get_quota_usage(llm_hour_quota_key(owner))
    d, dt = runtime.get_quota_usage(llm_day_quota_key(owner))
    if status != "held":
        return "", 0, max(1, (ht or 3600) if status == "hour" else (dt or 86400)), status
    return receipt, max(0, min(hour - h, day - d)), min(ht or 3600, dt or 86400), ""
