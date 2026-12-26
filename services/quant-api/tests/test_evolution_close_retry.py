"""Exercise post-close retries through the scheduler, including real proposal and receipt writes."""

import json
from datetime import date
from unittest.mock import Mock

import pytest

from app.domains.market import sessions
from app.domains.screener.daily_batch import DailyBatch, save_batch
from app.domains.strategy import impact, repository
from app.domains.strategy import lifecycle_service as life
from app.domains.strategy import verification_service as verify
from app.domains.strategy.activation import POST_CLOSE
from app.domains.trading_agent import proposal_service as agent
from tests.test_evo_startup_and_members import DAY, drive, evolve, local
from tests.test_evo_startup_and_members import clock as clock
from tests.test_evo_startup_and_members import db as db
from tests.test_evo_startup_and_members import market as market
from tests.test_post_close_evidence import MONDAY, close_feed, summaries
from tests.test_strategy_impact import proposal


def history(db, dates):
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES
           (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""",
        [(day,) for day in dates],
    )


@pytest.mark.parametrize("before,after", [(10, 45), (45, 80)])
def test_backfilled_history_invalidates_unchanged_closing_receipt(market, clock, monkeypatch, before, after):
    dates = sessions.recent_sessions(DAY, after)
    assert len(dates) == after
    history(market, dates[-before:-1])
    receipt = close_feed(market, "15:18", 10)
    clock.at = local("15:20")
    monkeypatch.setattr(
        verify, "ensure_screener_window", lambda *a, **kw: {"synced": True, "latest_trade_date": DAY}
    )
    result = verify.sync_and_verify_strategy_arena(market, days=45, hydrate_remote=True, settings=Mock())
    assert result["ok"] and result["history_days"] == before
    old = summaries(market)
    assert len(old) == 6 and all(s["history_days"] == before for s in old)
    assert not drive(market, clock, monkeypatch, local("16:00"))
    history(market, dates[:-before])
    assert market.fetchall_tuples("SELECT receipt_id FROM market_feed_receipts") == [(receipt,)]
    tick = local("17:05")
    assert drive(market, clock, monkeypatch, tick) == [tick]
    assert all(
        s[POST_CLOSE]["actual_days"] == before and s[POST_CLOSE]["start_date"] == dates[-before] for s in old
    )
    evolve(market)
    assert {s["history_days"] for s in summaries(market)} == {45, after}
    assert not drive(market, clock, monkeypatch, local("17:10"))


@pytest.mark.parametrize("field,value", [("history_days", 9), ("start_date", "2026-11-01")])
def test_changed_version_window_is_not_proof(market, clock, monkeypatch, field, value):
    evolve(market)
    vid, raw = market.fetchall_tuples(
        "SELECT version_id,summary_json FROM strategy_versions WHERE status='ACTIVE'"
    )[0]
    market.execute(
        "UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
        [json.dumps({**json.loads(raw), field: value}), vid],
    )
    tick = local("17:00")
    assert drive(market, clock, monkeypatch, tick) == [tick]


def tick_loop(db, clock, monkeypatch, times, after_tick, *, remote=True):
    settings = Mock()
    settings.has_meoz_api_key.return_value = remote
    scheduler = verify.StrategyEvolutionScheduler(db, settings)
    clock.at = times[0]
    observed = []

    def wait(seconds):
        if seconds == 60:
            observed.append((scheduler._last_run_date, sum(POST_CLOSE in s for s in summaries(db))))
            after_tick(len(observed))
            if len(observed) == len(times):
                scheduler._stop_event.set()
            else:
                clock.at = times[len(observed)]

    monkeypatch.setattr(scheduler._stop_event, "wait", wait)
    scheduler._run_loop()
    assert not verify._evo_lock.locked()
    return observed


@pytest.mark.parametrize(
    "case",
    [
        "sync_failed",
        "sync_fallback",
        "intraday",
        "changed",
        "commit_failed",
        "no_receipt",
        "lost_write",
        "changed_at_commit",
    ],
)
def test_daily_retry_requires_committed_stable_closing_evidence(market, clock, monkeypatch, case):
    if case == "intraday":
        day = date.fromisoformat(DAY)
        ts = local("14:59").timestamp()
        row = (day, "600001.SH", "样本", 10, 11, 9, 10, 10, 0, 100, 2)
        save_batch(market, DailyBatch(day, 1, [row], set(), 0), started=ts, received=ts, is_close=False)
    elif case != "no_receipt":
        close_feed(market, "15:20", 10)
    first_sync = {"synced": case != "sync_failed", "latest_trade_date": DAY}
    if case == "sync_fallback":
        first_sync = {"synced": False, "reason": "local_cache"}
    hydrate = Mock(
        side_effect=[
            first_sync,
            {"synced": True, "latest_trade_date": DAY},
        ]
    )
    monkeypatch.setattr(verify, "ensure_screener_window", hydrate)
    original = verify._run_track_verification
    tracks = []

    def track(*args, **kwargs):
        out = original(*args, **kwargs)
        tracks.append(clock.at)
        if case == "changed" and len(tracks) == 1:
            close_feed(market, "15:24", 11)
        return out

    monkeypatch.setattr(verify, "_run_track_verification", track)
    write = market.executemany

    def fail_marker(sql, rows):
        if "UPDATE strategy_versions SET summary_json" in sql:
            if case == "lost_write":
                return
            if case == "changed_at_commit":
                write(sql, rows)
                market.execute("UPDATE market_feed_receipts SET receipt_id='changed'")
                return
            write(sql, rows[:1])
            raise RuntimeError("interrupted marker write")
        return write(sql, rows)

    if case in {"commit_failed", "lost_write", "changed_at_commit"}:
        monkeypatch.setattr(market, "executemany", fail_marker)

    def recover(n):
        if n == 1:
            monkeypatch.setattr(market, "executemany", write)
            close_feed(market, "15:25:30", 11)

    times = list(map(local, ("15:25", "15:26", "15:27")))
    observed = tick_loop(market, clock, monkeypatch, times, recover)
    assert observed == [("", 6 if case == "changed_at_commit" else 0), (DAY, 6), (DAY, 6)]
    assert hydrate.call_count == 2 and tracks.count(times[1]) == 2
    if case in {"sync_failed", "sync_fallback", "intraday", "no_receipt"}:
        assert times[0] not in tracks
    assert not drive(market, clock, monkeypatch, local("17:00"))


def agent_proposal(db, params=None, risk=None):
    payload = {"strategy_id": "r08_weak_to_strong", "trade_date": MONDAY, "proposed_params": params or {}}
    db.execute(
        """INSERT INTO agent_proposals(proposal_id,proposal_type,payload_json,risk_check_json)
        VALUES ('item','STRATEGY_EVOLUTION',?,?)""",
        [json.dumps(payload), json.dumps({"passed": True, **(risk or {})})],
    )
    return agent.resolve_proposal(db, proposal_id="item", user_id="admin", role="admin", decision="ACCEPT")


@pytest.mark.parametrize("remote", [False, True])
def test_monday_retry_cannot_dismiss_approved_proposal_with_friday_data(market, clock, monkeypatch, remote):
    repository.ensure_default_strategy_versions(market)
    before = market.fetchall_tuples("SELECT * FROM strategy_versions ORDER BY version_id")
    hydrate = Mock(return_value={"synced": True, "latest_trade_date": MONDAY})
    monkeypatch.setattr(verify, "ensure_screener_window", hydrate)
    seed = Mock(wraps=verify.ensure_default_strategy_versions)
    monkeypatch.setattr(verify, "ensure_default_strategy_versions", seed)
    builder = Mock(return_value=None)
    monkeypatch.setattr(verify, "build_attribution_and_proposal", builder)
    ids = []

    def approve(n):
        if n == 1:
            ids.append(agent_proposal(market)["target_ref_id"])

    times = [local(t, MONDAY) for t in ("15:25", "15:26", "16:00")]
    assert tick_loop(market, clock, monkeypatch, times, approve, remote=remote) == [("", 0)] * 3
    assert (
        market.fetch_scalar("SELECT status FROM strategy_evolution_proposals WHERE proposal_id=?", ids)
        == "PROPOSED"
    )
    assert market.fetchall_tuples("SELECT * FROM strategy_versions ORDER BY version_id") == before
    seed.assert_not_called()
    builder.assert_not_called()
    assert hydrate.call_count == (3 if remote else 0)
    # Explicit manual verification still operates on the local data.
    evolve(market)
    assert builder.call_count == 6


@pytest.mark.parametrize("remote", [False, True])
def test_missing_close_cannot_even_seed_versions(db, clock, monkeypatch, remote):
    monkeypatch.setattr(verify, "ensure_screener_window", Mock(return_value={"synced": False}))
    times = [local("15:16"), local("15:25")]
    tick_loop(db, clock, monkeypatch, times, lambda n: None, remote=remote)
    assert db.fetch_scalar("SELECT count(*) FROM strategy_versions") == 0


DIRTY = {"extra": [{"nested": {POST_CLOSE: {"feed_receipt_id": "secret"}, "keep": 7}}]}
CLEAN = {"extra": [{"nested": {"keep": 7}}]}


@pytest.mark.parametrize("action", ["shadow", "adopt", "rollback", "public", "repository"])
def test_legacy_nested_params_neither_inherited_nor_exposed(db, monkeypatch, action):
    repository.ensure_default_strategy_versions(db)
    proposal(db)
    db.execute("UPDATE strategy_evolution_proposals SET proposed_params_json=?", [json.dumps(DIRTY)])
    monkeypatch.setattr(life, "_rescan_or_enqueue_version", lambda *a, **kw: False)
    if action == "rollback":
        vid = "vol_breakout@v1.0"
        db.execute("UPDATE strategy_versions SET params_json=? WHERE version_id=?", [json.dumps(DIRTY), vid])
        assert life.rollback_strategy_version(db, vid)["ok"]
    else:
        vid = life.act_on_proposal(db, "case", "adopt" if action == "adopt" else "shadow")["version_id"]
    if action in {"public", "repository"}:
        db.execute("UPDATE strategy_versions SET params_json=? WHERE version_id=?", [json.dumps(DIRTY), vid])
    else:
        raw = db.fetch_scalar("SELECT params_json FROM strategy_versions WHERE version_id=?", [vid])
        assert POST_CLOSE not in raw and json.loads(raw)["extra"] == CLEAN["extra"]
    if action == "repository":
        assert POST_CLOSE not in json.dumps(repository.list_strategy_versions(db))
    public = life.get_strategy_evolution_payload(db)
    assert POST_CLOSE not in json.dumps(public) and "secret" not in json.dumps(public)
    assert (
        next(v for v in public["version_tree"] if v["version_id"] == vid)["params"]["extra"] == CLEAN["extra"]
    )
    if action in {"public", "shadow"}:
        assert public["shadow_versions"][0]["params"]["extra"] == CLEAN["extra"]


def test_agent_approval_scrubs_nested_evidence_in_payload_and_risk(db):
    repository.ensure_default_strategy_versions(db)
    approved = agent_proposal(db, DIRTY, DIRTY)
    raw = db.fetch_scalar("SELECT proposed_params_json FROM strategy_evolution_proposals")
    assert json.loads(raw) == CLEAN
    assert POST_CLOSE not in json.dumps(approved)
    assert POST_CLOSE not in json.dumps(agent.list_user_proposals(db, "admin", include_admin_strategy=True))
    assert POST_CLOSE not in db.fetch_scalar("SELECT risk_check_json FROM agent_proposals")


def test_proposal_preview_does_not_render_legacy_nested_diff(db):
    repository.ensure_default_strategy_versions(db)
    proposal(db)
    db.execute(
        """UPDATE strategy_evolution_proposals SET proposed_params_json=(
            SELECT params_json FROM strategy_versions WHERE version_id=base_version_id
        ),diff_items_json=?""",
        [json.dumps([{"field": "保留", "old": CLEAN, "new": DIRTY}])],
    )
    preview = impact.preview(db, "case", "shadow")
    assert preview.changes[0].label == "保留"
    assert POST_CLOSE not in preview.model_dump_json()


def test_automatically_generated_proposal_does_not_store_internal_evidence(market, clock, monkeypatch):
    def proposal_with_legacy_data(**kw):
        return {
            "strategy_id": kw["strategy_id"],
            "strategy_name": "样本",
            "base_version_id": kw["base_version_id"],
            "proposed_version_tag": "v-new",
            "title": "测试",
            "diagnosis_text": "实测",
            "diff_items": [DIRTY],
            "proposed_params": DIRTY,
            "baseline_metrics": DIRTY,
            "proposed_metrics": DIRTY,
            "attribution": DIRTY,
        }

    monkeypatch.setattr(verify, "build_attribution_and_proposal", proposal_with_legacy_data)
    evolve(market)
    rows = market.fetchall_tuples("""SELECT proposed_params_json,baseline_metrics_json,
        proposed_metrics_json,attribution_json,diff_items_json FROM strategy_evolution_proposals""")
    assert len(rows) == 6
    assert POST_CLOSE not in str(rows)
    assert all(json.loads(r[0]) == CLEAN for r in rows)
