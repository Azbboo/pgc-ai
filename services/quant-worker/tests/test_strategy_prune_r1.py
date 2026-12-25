"""A worker restart at cutover must not prolong auction hits from the previous roster."""

from unittest.mock import Mock

from app.domains.strategy import intraday_timeline_store as store
from test_intraday_timeline_runner import TD, TREND, A, B, C, runner, when
from test_intraday_timeline_runner import db as db
from test_intraday_timeline_runner import feed as feed


def test_cutover_drops_stale_redis_and_duckdb_before_upsert_and_broadcast(db, feed, monkeypatch):
    feed.auction_picks = [A, B, C]
    assert runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("09:25"))["saved"] == 3
    db.execute("UPDATE strategy_intraday_signals SET strategy_id='auction_hunter'")
    cache = store.load_timeline_rows_db(db, TD)
    monkeypatch.setattr(store, "load_timeline_rows_redis", lambda *a: [dict(cache[0], strategy_id="r09_anti_nuke")])
    broadcast = Mock(return_value={"published": 0})
    save = Mock()
    monkeypatch.setattr(runner, "publish_intraday_strategy_signals", broadcast)
    monkeypatch.setattr(runner, "save_timeline_rows_redis", save)
    monkeypatch.setattr(runner, "in_broadcast_window", lambda *_: True)
    assert runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when("10:00"))["saved"] == 1
    assert [row["strategy_id"] for row in save.call_args.args[2]] == [TREND]
    assert not broadcast.call_args.kwargs["prev_rows"]
    assert not broadcast.call_args.kwargs["persisted_prev_rows"]
    assert [r for r in store.load_timeline_rows_db(db, TD) if r["strategy_id"] == "auction_hunter"] == cache
