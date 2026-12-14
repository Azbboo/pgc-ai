from unittest.mock import Mock

import pytest

from worker import main
from worker.config import WorkerSettings
from worker.research_queue import ResearchScheduler


def test_research_threads_stop_with_bounded_wait(monkeypatch):
    queue = ResearchScheduler(Mock())
    assert len(queue.threads) == 2 and all(t.daemon for t in queue.threads)
    for thread in queue.threads:
        monkeypatch.setattr(thread, "_ident", 123)
        monkeypatch.setattr(thread, "join", Mock())
    queue.close()
    assert queue.stop.is_set()
    for thread in queue.threads:
        thread.join.assert_called_once_with(timeout=10.0)


@pytest.mark.parametrize("enabled", [True, False])
def test_archive_checks_independent_of_rules(monkeypatch, enabled):
    flags = {f"WORKER_ENABLE_{name}": False for name in (
        "RULE_EVALUATOR", "MARKET_INGESTOR", "INTEL_SCHEDULER", "STRATEGY_SCHEDULER",
        "RESEARCH_QUEUE", "AGENT_SCHEDULER", "KOL_SCHEDULER",
    )}
    if not enabled:
        flags["WORKER_ENABLE_RESEARCH_CHECKS"] = False
    settings = WorkerSettings(_env_file=None, **flags)
    for name in ("repair_misclassified_bse_symbols", "repair_and_retag_local_lhb_seats",
                 "evaluate_all_active_rules_from_latest_snapshot", "check_releases",
                 "evaluate_market_shifts", "evaluate_research_tracking"):
        monkeypatch.setattr(main, name, Mock())
    db = Mock()
    main.run_once(db, Mock(), settings)
    main.evaluate_all_active_rules_from_latest_snapshot.assert_not_called()
    for check in (main.check_releases, main.evaluate_market_shifts, main.evaluate_research_tracking):
        assert check.call_count == int(enabled)
