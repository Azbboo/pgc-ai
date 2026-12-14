"""Offline fixtures only. No live market, messaging service or member accounts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from worker.config import ensure_quant_api_importable
from worker.research_checks import evaluate_research_tracking
from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.domains.account.research_notes import NoteDraft, TrackRequest, create_note, set_tracking  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, RedisRuntime, reset_redis_runtime  # noqa: E402
from app.services.monitor_service import create_monitor_rule  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

DAY = "2025-02-12"
CLOCK = datetime.fromisoformat(f"{DAY}T10:02:00+08:00")
META_KEY = f"pgc:screener:last_sync:{DAY}"
SYMBOL = "600410.SH"


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    rt = RedisRuntime("")
    reset_redis_runtime(rt)
    events = []
    monkeypatch.setattr(rt, "publish_event", lambda payload, channel: events.append((channel, payload)))
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            "INSERT INTO users (user_id,username,display_name,password_hash) VALUES ('qa','qa','测试','unused')"
        )
        db.execute(
            """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES (?, ?, '测试样例', 10, 11, 9, 10, 10, 0, 100)""",
            [DAY, SYMBOL],
        )
        create_monitor_rule(db, "qa", SYMBOL, "测试样例", "PRICE_ABOVE", 9.0)
        db.execute(
            "UPDATE monitor_rules SET created_at=?",
            [(CLOCK - timedelta(hours=1)).astimezone(UTC).replace(tzinfo=None)],
        )
        yield db, rt, events
    finally:
        db.close()
        reset_redis_runtime(None)


def _sync(rt: RedisRuntime, at: datetime, **overrides) -> None:
    rt.set_json(
        META_KEY,
        {
            "trade_date": DAY,
            "ts": at.timestamp(),
            "is_closed_final": False,
            "verified_symbols": [SYMBOL],
            **overrides,
        },
    )


def test_previous_close_only_updates_the_research_note(sample):
    db, rt, events = sample
    saved = create_note(db, "qa", NoteDraft(symbol=SYMBOL, title="示例", thesis="收盘后复核"))
    set_tracking(db, "qa", saved["notes"][0]["id"], TrackRequest(active=True))
    for now in (CLOCK - timedelta(days=1), CLOCK + timedelta(days=1)):
        _sync(rt, now)
        res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=now)
        assert res["users_checked"] == res["alerts_triggered"] == 0
    assert events == []
    assert evaluate_research_tracking(db) == {"as_of": DAY, "updated": 1}


def test_stale_missing_and_invalid_sync_are_never_actionable(sample):
    db, rt, events = sample

    def check_skip():
        res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
        assert res["trade_date"] == DAY
        assert res["users_checked"] == res["alerts_triggered"] == 0
        assert events == []

    check_skip()
    rt.set_json(META_KEY, {"trade_date": DAY, "ts": CLOCK.timestamp(), "is_closed_final": False})
    check_skip()
    for override in (
        {"trade_date": "2025-02-11"},
        {"is_closed_final": True},
        {"verified_symbols": []},
        {"verified_symbols": [None, ""]},
        {"verified_symbols": SYMBOL},
        {"ts": None},
        {"ts": "NaN"},
        {"ts": CLOCK.timestamp() - 181},
        {"ts": CLOCK.timestamp() + 10},
    ):
        _sync(rt, CLOCK, **override)
        check_skip()


def test_partial_refresh_only_fires_for_verified_symbols(sample):
    db, rt, events = sample
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg)
        VALUES (?, '000001.SZ', '本批未更新', 10, 11, 9, 10, 10, 0)""",
        [DAY],
    )
    create_monitor_rule(db, "qa", "000001.SZ", "本批未更新", "PRICE_ABOVE", 9.0)
    _sync(rt, CLOCK)
    res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
    assert res["alerts_triggered"] == 1
    assert [payload["symbol"] for _, payload in events] == [SYMBOL]


@pytest.mark.parametrize("local_time", ["09:25", "12:20", "15:05"])
def test_outside_session_skips_even_on_same_day(sample, local_time):
    db, rt, events = sample
    now = datetime.fromisoformat(f"{DAY}T{local_time}:00+08:00")
    _sync(rt, now)
    assert evaluate_all_active_rules_from_latest_snapshot(db, now_cn=now)["alerts_triggered"] == 0
    assert events == []


def test_opening_bell_does_not_reuse_pre_open_sync(sample):
    db, rt, events = sample
    now = CLOCK.replace(hour=9, minute=30)
    _sync(rt, now - timedelta(seconds=30))
    assert evaluate_all_active_rules_from_latest_snapshot(db, now_cn=now)["alerts_triggered"] == 0
    assert events == []


def test_fresh_sync_can_trigger_with_dated_evidence(sample):
    db, rt, events = sample
    observed = CLOCK - timedelta(seconds=50)
    _sync(rt, observed)
    res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK.astimezone(UTC))
    assert res == {"trade_date": DAY, "users_checked": 1, "alerts_triggered": 1}
    [(channel, payload)] = events
    assert channel == INTRADAY_EVENTS_CHANNEL
    assert payload["target_user_id"] == "qa"
    assert payload["trade_date"] == DAY
    assert payload["snapshot_synced_at"] == observed.isoformat()
    assert payload["live_price"] == 10


def test_offline_inbox_deduplicates_identical_snapshots_and_merges_repeats(sample):
    db, rt, events = sample
    _sync(rt, CLOCK)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
    assert len(events) == 1
    assert events[0][1]["priority"] == 4 and events[0][1]["interrupt"] is False
    assert events[0][1]["observed_at"].startswith("2025-02-12T02:02")
    assert db.fetch_scalar("SELECT hits FROM user_alert_history") == 1
    assert db.fetch_scalar("SELECT last_triggered_at FROM monitor_rules") is not None
    again = CLOCK + timedelta(minutes=1)
    _sync(rt, again)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=again)
    assert len(events) == 1 and db.fetch_scalar("SELECT hits FROM user_alert_history") == 2
    later = CLOCK + timedelta(minutes=31)
    _sync(rt, later)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=later)
    assert len(events) == 2
    db.execute("DELETE FROM monitor_rules")
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history") == 2


def test_sector_changes_are_quiet_verified_and_not_repeated(sample):
    from worker.discovery_checks import evaluate_market_shifts

    db, rt, events = sample
    at = CLOCK.replace(hour=15, minute=9)
    codes = [f"60010{i}.SH" for i in range(5)]
    db.execute("INSERT INTO user_watchlists (user_id,symbol) VALUES ('qa',?)", [codes[0]])
    for i, sym in enumerate(codes):
        for day, rising in (("2025-02-11", i == 0), (DAY, i != 0)):
            db.execute(
                """INSERT INTO screener_daily_snapshot
                   (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol)
                   VALUES (?,?,'测试样例',10,11,9,?,10,?,100)""",
                [day, sym, 10.2 if rising else 9.8, 2 if rising else -2],
            )
            db.execute(
                """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
                   VALUES (?,'CONCEPT','a','方向',?)""",
                [day, sym],
            )
    assert not evaluate_market_shifts(db, now_cn=at)
    meta = {"is_closed_final": True, "ts": at.timestamp(), "trade_date": DAY, "verified_symbols": codes[:-1]}
    rt.set_json(META_KEY, meta)
    assert not evaluate_market_shifts(db, now_cn=at)
    rt.set_json(META_KEY, {**meta, "verified_symbols": codes})
    assert evaluate_market_shifts(db, now_cn=at) == 1
    assert not evaluate_market_shifts(db, now_cn=at)
    late = at + timedelta(hours=1)
    rt.set_json(META_KEY, {**meta, "verified_symbols": codes, "ts": late.timestamp()})
    assert not evaluate_market_shifts(db, now_cn=late)
    assert not events
    assert db.fetchall_tuples("SELECT user_id,priority,symbol,hits FROM user_alert_history") == [
        ("qa", 3, codes[0], 1)
    ]


def test_observed_sector_requires_two_archives_and_no_exits_for_missing_quotes(sample):
    import json

    from worker.sector_follow import followed_changes

    db, _, _ = sample
    at = CLOCK.replace(hour=15, minute=10)
    days = [at.date(), at.date() - timedelta(days=1)]
    db.execute(
        """INSERT INTO user_sector_reviews
               VALUES ('alice',?,'INDUSTRY','IND:零售',1,'follow','evidence','','{}',?)""",
        [days[1], at.replace(tzinfo=None) - timedelta(days=1)],
    )
    assert not followed_changes(db, days, at)
    for i, day in enumerate(days):
        data = {
            "IND:零售": {
                "decision": {"version": "one"},
                "phase": "初现迹象",
                "sector_name": "零售",
                "observed": ["A", "B"] if i else ["A", "B", "C"],
                "trend_observed": ["C", "D"] if i else ["B", "C", "D"],
                "trend_leaders": [{"symbol": s, "name": s} for s in (["C"] if i else ["B", "D"])],
                "core_leaders": [{"symbol": s, "name": s} for s in (["A"] if i else ["B", "C"])],
            }
        }
        db.execute(
            "INSERT INTO sector_close_archive VALUES (?, 'INDUSTRY', 'one', ?, ?)",
            [day, json.dumps(data), datetime.combine(day, at.timetz()).astimezone(UTC).replace(tzinfo=None)],
        )
    assert not followed_changes(db, [days[0], days[1] - timedelta(days=1)], at)
    out = followed_changes(db, days, at)
    assert set(out) == {"alice"}
    message = out["alice"][0]
    assert message["priority"] == 3 and message["rule_type"] == "core"
    assert "C退出趋势前五" in message["message"] and "D进入趋势前五" in message["message"]
    assert "B进入趋势前五" not in message["message"]
    assert (
        "A退出" in message["message"] and "B进入" in message["message"] and "C进入" not in message["message"]
    )
    db.execute(
        """INSERT INTO user_sector_reviews
               VALUES ('alice',?,'INDUSTRY','IND:零售',2,'invalid','rotation','已停止','{}',?)""",
        [days[1], at.replace(tzinfo=None) - timedelta(hours=12)],
    )
    assert not followed_changes(db, days, at)


def test_away_covers_only_real_fields_no_hit_duplicates_and_frozen_return(sample, monkeypatch):
    from app.domains.monitor import away, history, preferences

    db, rt, _ = sample
    clock = CLOCK.astimezone(UTC).replace(tzinfo=None)
    monkeypatch.setattr(preferences, "utcnow", lambda: clock - timedelta(seconds=30))
    monkeypatch.setattr(history, "utcnow", lambda: clock + timedelta(minutes=5))
    monkeypatch.setattr(away, "get_redis_runtime", lambda: rt)
    create_monitor_rule(db, "qa", SYMBOL, "样本", "VOL_SPIKE", 2.0)
    create_monitor_rule(db, "qa", SYMBOL, "样本", "PRICE_BELOW", 8.5)
    db.execute("UPDATE monitor_rules SET created_at=?", [clock - timedelta(hours=1)])

    def change(revision, action):
        return preferences.change_preferences(
            db, "qa", preferences.PreferenceChange(market="CN_A", revision=revision, action=action)
        )

    change(0, "away")
    _sync(rt, CLOCK - timedelta(seconds=45))
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)

    def summary():
        return history.inbox(db, "qa", "CN_A", "away", None)["coverage"]

    assert not sum(r["seen"] for r in summary()["rules"])
    _sync(rt, CLOCK)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
    evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)
    view = summary()
    assert view["expected"] == 2 and len(view["rules"]) == 3
    first = int(CLOCK.timestamp())
    assert view["intervals"] == [[first - 30, first + 180], [first + 180, first + 300]]
    assert {r["rule_type"]: r["checks"] for r in view["rules"]} == {
        "PRICE_ABOVE": "10", "VOL_SPIKE": "00", "PRICE_BELOW": "10",
    }
    assert {r["rule_type"]: r["seen"] for r in view["rules"]} == {
        "PRICE_ABOVE": 1,
        "VOL_SPIKE": 0,
        "PRICE_BELOW": 1,
    }
    assert all(row["first_gap"] for row in view["rules"])
    db.execute("UPDATE monitor_rules SET threshold=8 WHERE rule_type='PRICE_BELOW'")
    changed = summary()
    assert changed["additional"] == 1
    assert sum(r["changed"] for r in changed["rules"]) == 1
    assert not history.inbox(db, "other", "CN_A", "away", None)["coverage"]["rules"]
    monkeypatch.setattr(preferences, "utcnow", lambda: clock + timedelta(minutes=5))
    change(1, "return")
    rt.clear_local_state()
    db.execute("DELETE FROM monitor_rules")
    assert summary() == changed
    change(2, "clear")
    assert len(summary()["rules"]) == 0


def test_only_a_batch_after_rule_creation_or_edit_can_trigger(sample):
    db, rt, events = sample
    _sync(rt, CLOCK)
    clock = CLOCK.astimezone(UTC).replace(tzinfo=None)
    db.execute("UPDATE monitor_rules SET created_at=?", [clock + timedelta(seconds=1)])
    assert evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)["alerts_triggered"] == 0
    db.execute("UPDATE monitor_rules SET created_at=?", [clock - timedelta(minutes=1)])
    db.execute(
        """INSERT INTO audit_logs(log_id,category,action,actor_user_id,resource_type,resource_id,created_at)
        SELECT 'edit','user_action','monitor_rule_reprice','qa','monitor_rule',rule_id,? FROM monitor_rules""",
        [clock + timedelta(seconds=1)],
    )
    assert evaluate_all_active_rules_from_latest_snapshot(db, now_cn=CLOCK)["alerts_triggered"] == 0
    assert not events
    later = CLOCK + timedelta(seconds=30)
    _sync(rt, later)
    assert evaluate_all_active_rules_from_latest_snapshot(db, now_cn=later)["alerts_triggered"] == 1
