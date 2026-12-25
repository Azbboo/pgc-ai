"""A stale pre-retirement database must not restart redundant minute scans."""

import pytest
from app.domains.strategy.repository import ensure_default_strategy_versions
from test_intraday_timeline_runner import db as db
from test_intraday_timeline_runner import feed as feed
from test_intraday_timeline_runner import runner, when


@pytest.mark.parametrize("minute", ["09:25", "09:31", "09:36"])
def test_only_active_live_versions_are_evaluated(db, feed, minute):
    ensure_default_strategy_versions(db)
    db.execute("UPDATE strategy_versions SET status='SHADOW' WHERE strategy_id='inst_vcp_breakout'")
    db.execute("DELETE FROM strategy_versions WHERE strategy_id='consumer_dividend_rotation'")
    # Pre-deployment rows may still be ACTIVE until the separately approved operation.
    for sid in ("auction_hunter", "broken_board_rebound", "r09_anti_nuke"):
        db.execute("""INSERT OR IGNORE INTO strategy_versions
            (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json)
            VALUES (?,?,?,'test','ACTIVE','{}','{}')""", [sid + "@stale", sid, sid])
    result = runner.run_intraday_timeline_tick(db, feed.cfg, now_cn=when(minute))
    assert not result["skipped"]
    eligible = {"r08_weak_to_strong"} if minute <= "09:35" else set()
    if minute >= "09:30":
        eligible.update({"first_board", "trend_core_dip_v2", "vol_breakout"})
    assert sorted(feed.evaluated) == sorted(eligible)
