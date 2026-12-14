import threading
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domains.copilot import delivery
from app.domains.market import replay, sessions
from app.domains.trading_agent.schemas import AdvisorChatRequest, MissionRunRequest
from app.domains.us_options.lab_service import simulate_us_lab
from app.domains.us_options.schemas import UsLabSimulateRequest, UsLabSimulateResponse


@pytest.mark.parametrize("minute, day", [(0, 3), (4, 3), (5, 4)])
def test_replay_waits_for_session_settlement(monkeypatch, minute, day):
    now = datetime(2027, 1, 4, 15, minute, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    assert replay._latest_closed_day() == date(2027, 1, day)


@pytest.mark.parametrize("dte", [7, 14])
def test_cross_expiry_limits_are_not_grid_extrema(dte):
    leg = dict(option_type="call", strike=100, dte=7, iv=0.3, entry_price=3)
    req = UsLabSimulateRequest(
        underlying="AAPL",
        spot_price=100,
        legs=[leg, dict(leg, strike=110, side="SELL", dte=dte, entry_price=1)],
    )
    result = UsLabSimulateResponse(**simulate_us_lab(None, req))
    assert result.mixed_expiry == (dte != 7)
    if result.mixed_expiry:
        assert result.max_profit is result.max_loss is None
        assert "跨期" in result.note and result.grid_max_profit is not None
    else:
        assert result.max_profit is not None and result.max_loss is not None


async def test_settlement_is_off_event_loop(monkeypatch):
    calls = []

    async def app(scope, receive, send):
        reservation = SimpleNamespace(finalized=False, delivery={"status_str": "SUCCESS"})
        delivery.attach(scope, reservation, None, None)
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body"})

    async def send(message):
        pass

    def finalize(*args, **kwargs):
        calls.append((threading.get_ident(), kwargs["status_str"]))

    monkeypatch.setattr(delivery, "finalize_ai_usage", finalize)
    await delivery.AnswerSettlement(app)({"type": "http"}, None, send)
    assert len(calls) == 1 and calls[0][0] != threading.get_ident() and calls[0][1] == "SUCCESS"


def test_domestic_agent_contract_is_separate_from_us_copilot():
    for model, payload in [(MissionRunRequest, {"query": "观察"}), (AdvisorChatRequest, {"message": "观察"})]:
        assert model(**payload).market == "CN_A"
        with pytest.raises(ValidationError):
            model(**payload, market="US")
