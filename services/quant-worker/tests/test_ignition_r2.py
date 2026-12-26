"""Cross-check day receipts with the real inbox, public inserts and a disposable cache."""

import json

import pytest
from app.domains.admin.settings_store import set_barrage_strategy_signals_enabled
from test_cross_market_worker import db as db
from test_ignition_revision import CODES, COUNT, DAY, send
from test_ignition_revision import rt as rt

KEY = "ignition:" + DAY


@pytest.mark.parametrize("channel", ["public", "private", "both"])
@pytest.mark.parametrize("evict", [False, True])
def test_p11_missing_ledger_cannot_reset_delivered_limit(db, rt, channel, evict):
    if channel == "public":
        db.execute("UPDATE users SET status='disabled'")
    if channel == "private":
        set_barrage_strategy_signals_enabled(db, False)
    assert [send(db, rt, i, latent=(i == 0)) for i in range(3)] == [1, 1, 1]
    db.execute("DELETE FROM platform_settings WHERE setting_key=?", [KEY])
    if evict:
        rt._sync_client.flushall()
    assert not send(db, rt, 3)
    assert not send(db, rt, 4)
    if not evict:
        assert int(rt._sync_client.get(COUNT)) == 3
    for table in ("barrage_messages", "user_alert_history"):
        assert db.fetch_scalar("SELECT count(*) FROM " + table) == (
            0
            if (channel == "private" and table == "barrage_messages")
            or (channel == "public" and table == "user_alert_history")
            else 3
        )


@pytest.mark.parametrize(
    "slots",
    [
        ["SUB:CYBERSEC:upgrade"],
        [":first"],
        ["bad code:first"],
        ["SUB:X:first", "SUB:X:first"],
        ["SUB:X:upgrade", "SUB:X:first"],
        ["SUB:OTHER:first"],
        ["SUB:X:first", "SUB:Y:upgrade"],
    ],
)
def test_p11_invalid_or_conflicting_receipts_never_issue(db, rt, slots):
    assert send(db, rt)
    db.execute("UPDATE platform_settings SET value_json=? WHERE setting_key=?", [json.dumps(slots), KEY])
    rt._sync_client.flushall()
    assert not send(db, rt, 3)
    assert db.fetch_scalar("SELECT count(*) FROM barrage_messages") == 1
    assert db.fetch_scalar("SELECT count(*) FROM user_alert_history") == 1


@pytest.mark.parametrize("count", ["3", "0", "bad", "-1", "1.2"])
def test_p11_counter_conflict_cannot_be_overwritten(db, rt, count):
    assert send(db, rt)
    rt._sync_client.set(COUNT, count)
    assert not send(db, rt, 1)
    assert rt._sync_client.get(COUNT) == count
    rt._sync_client.delete(COUNT)
    assert send(db, rt, 1) and int(rt._sync_client.get(COUNT)) == 2
    assert json.loads(
        db.fetch_scalar("SELECT value_json FROM platform_settings WHERE setting_key=?", [KEY])
    ) == [
        CODES[0] + ":first",
        CODES[1] + ":first",
    ]


def test_p11_cache_alone_can_disprove_a_blank_day(db, rt):
    rt._sync_client.set(COUNT, 3)
    assert not send(db, rt)
    assert int(rt._sync_client.get(COUNT)) == 3
    assert not db.fetch_scalar("SELECT count(*) FROM barrage_messages")
    assert not db.fetch_scalar("SELECT count(*) FROM user_alert_history")
