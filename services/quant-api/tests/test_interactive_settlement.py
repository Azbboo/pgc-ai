"""Exercise successful, discarded, partial and rule-only answers using local transports."""

from uuid import uuid4

import pytest

from app.config import get_settings
from app.domains.copilot.delivery import AnswerSettlement, attach
from app.domains.copilot.immediate_quota import claim
from app.domains.copilot.metering import AiCreditReservation, finalize_ai_usage
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from tests.test_ai_metering_and_budget import metering_env as metering_env


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["ok", "unreported", "disconnect", "no_final", "error", "rules"])
async def test_count_only_after_successful_eof(metering_env, case):
    _, db, rt = metering_env
    owner = str(uuid4())
    hk = llm_hour_quota_key(owner)
    dk = llm_day_quota_key(owner)
    receipt, _, _, issue = claim(rt, owner, 10, 50, 3, True)
    assert receipt and not issue
    entry = AiCreditReservation(
        owner, "account", "free", "analyst", "", 3, True, True, False, receipt=receipt
    )

    async def app(scope, receive, send):
        attach(scope, entry, db, get_settings())
        if case != "unreported":
            for _ in range(2):
                finalize_ai_usage(db, entry, llm_used=case != "rules", model_name="test")
        assert not entry.finalized
        await send({"type": "http.response.start", "status": 400 if case == "error" else 200})
        await send({"type": "http.response.body", "more_body": True, "body": b"first"})
        if case != "no_final":
            await send({"type": "http.response.body", "body": b"last", "more_body": False})

    async def send(message):
        assert not entry.finalized
        assert rt.get_quota_usage(hk)[0] == 3
        if case == "disconnect" and message.get("body") == b"last":
            raise BrokenPipeError()

    async def receive():
        return {"type": "http.disconnect"}

    try:
        await AnswerSettlement(app)({"type": "http"}, receive, send)
    except BrokenPipeError:
        assert case == "disconnect"
    assert entry.finalized
    finalize_ai_usage(db, entry, llm_used=True, model_name="test")
    total = 3 if case == "ok" else 0
    assert rt.get_quota_usage(hk)[0] == rt.get_quota_usage(dk)[0] == total
    assert db.fetchall_dicts("SELECT credits_charged FROM ai_usage_events WHERE user_id=?", [owner]) == [
        {"credits_charged": total}
    ]


def test_shared_windows_do_not_pay_for_rule_fallback(metering_env):
    _, _, rt = metering_env
    owner = str(uuid4())
    assert claim(rt, owner, 1, 1, 1, True)[0]
    assert claim(rt, owner, 1, 1, 1, False)[3] == ""
    assert claim(rt, owner, 1, 1, 1, False)[3] == "hour"
    assert rt.get_quota_usage(llm_hour_quota_key(owner))[0] == 1
