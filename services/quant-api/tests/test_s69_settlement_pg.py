"""Run only with explicitly provisioned disposable PG16 and Redis."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from test_auction_fast_loop import DAY
from test_auction_fast_loop import desk as desk
from test_pg16_redis7_integration import pg as pg
from test_s69_contract import market as market
from test_s69_freeze import KEY, OLD, freeze, routes
from test_s69_settlement import bars

from app.domains.auction import calibration_service as cal
from app.domains.auction import hot_cache, stage_runner
from app.domains.auction.auction_writes import write_degradation
from app.domains.auction.v6_calibration import calibration_snapshot
from app.domains.auction.v6_evidence import BatchChanged
from app.domains.auction.v6_recovery import restore
from app.infra.oltp_store import DualLayerStorageClient
from app.infra.redis_client import RedisRuntime, reset_redis_runtime


def test_transaction_and_redis_reentry(pg, market, monkeypatch):
    if not os.environ.get("PGC_TEST_REDIS_URL"):
        pytest.skip("requires disposable Redis")
    olap, cfg, clock, adapter, _ = market
    db = DualLayerStorageClient(olap, pg[0].oltp)
    rt = RedisRuntime(os.environ["PGC_TEST_REDIS_URL"])
    assert rt.is_redis_enabled
    reset_redis_runtime(rt)
    rt.delete_key(OLD)
    rt.delete_key(KEY)
    try:
        data = freeze((db, cfg, clock, adapter, rt))
        assert rt.set_json(OLD, dict(scorer_version="v5"), shared=True)
        assert hot_cache.load_hot_auction_matrix(cfg, DAY)["batch_id"] == data["batch_id"]
        rt.delete_key(KEY)
        assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
        assert rt.get_json(KEY)["batch_id"] == data["batch_id"] and rt.get_json(OLD) == dict(
            scorer_version="v5"
        )
        head = restore(db, DAY, clock.at)["candidates"]
        before = routes(db)
        clock.at += timedelta(seconds=10)
        bad = [*head[:-1], dict(head[-1], _original_updated_at="2026-12-04T01:25:00+00:00")]
        with pytest.raises(BatchChanged):
            with db.oltp_transaction() as tx:
                write_degradation(tx, DAY, bad, "timeout", clock.at)
        assert routes(db) == before
        with db.oltp_transaction() as tx:
            write_degradation(tx, DAY, head, "timeout", clock.at)
        with pytest.raises(BatchChanged):
            with db.oltp_transaction() as tx:
                write_degradation(tx, DAY, head, "duplicate", clock.at)
        assert restore(db, DAY, clock.at)["ai_status"] == "degraded"
        bars(olap, clock, monkeypatch)
        assert cal.backfill_cold_start_outcomes(db) == 0
        # Two independent transactions contend with the manual cold-start scanner.
        from app.domains.auction.v6_settlement import settle_v6

        with ThreadPoolExecutor(max_workers=3) as pool:
            a = pool.submit(settle_v6, db, clock.at.date(), clock.at)
            b = pool.submit(cal.backfill_cold_start_outcomes, db)
            c = pool.submit(cal.settle_auction_outcomes, db)
            assert b.result() == 0 and a.result()["settled"] + c.result()["v6"]["settled"] == 5
        times = db.fetchall_tuples("SELECT outcome_id,audited_at FROM auction_ai_outcomes ORDER BY 1")
        assert len(times) == 5 and all(oid.startswith("a2_") for oid, _ in times)
        clock.at += timedelta(days=1)
        assert cal.settle_auction_outcomes(db)["unchanged"] == 5
        assert db.fetchall_tuples("SELECT outcome_id,audited_at FROM auction_ai_outcomes ORDER BY 1") == times
        assert calibration_snapshot(db, "2026-12-08")[0]["count"] == 5
    finally:
        rt.delete_key(OLD)
        rt.delete_key(KEY)
        reset_redis_runtime()
