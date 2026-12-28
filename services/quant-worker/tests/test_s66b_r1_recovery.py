from datetime import datetime
from unittest.mock import Mock

import pytest
from app.config import Settings

from worker import auction_scheduler as scheduler


@pytest.mark.parametrize(
    "state", ["themes_only_unsettleable", "bellwethers_only_unsettleable", "frozen_candidates"]
)
def test_restart_never_runs_ai_for_zero_settleable(monkeypatch, state):
    theme = state.startswith("themes")
    result = dict(
        ok=True,
        unchanged=True,
        outcome_state=state,
        is_frozen=True,
        settleable_candidate_count=0,
        theme_count=int(theme),
        candidate_count=int(state == "frozen_candidates"),
        bellwether_count=int(not theme),
    )
    monkeypatch.setattr(scheduler, "run_0925_quant_freeze", Mock(return_value=result))
    ai = Mock(return_value={"ok": True, "ai_status": "degraded"})
    monkeypatch.setattr(scheduler, "run_0925_ai_enrichment", ai)
    sched = scheduler.CallAuctionScheduler(Mock(), Settings())
    actions = sched.tick_once(datetime(2026, 12, 4, 9, 25, 50))["actions"]
    assert scheduler.AI not in actions and ai.call_count == 0
