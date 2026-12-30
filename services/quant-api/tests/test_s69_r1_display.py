"""Independent worker file publication and public state before filtering."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk
from test_s69_contract import PREV
from test_s69_contract import market as market
from test_s69_freeze import KEY, freeze

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import query_service, stage_runner
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot


def public(db, cfg, td=DAY, **kw):
    return query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=td, **kw)


def state(payload, expected):
    assert payload.get("display_state") == expected
    assert payload.get("is_observation_only_day") is (expected == "observation_only")
    assert payload["recoverable_original"] is (expected == "frozen")


@pytest.mark.parametrize("version", ["v5", "v6"])
@pytest.mark.parametrize("expected", ["market_closed", "pre_open", "empty", "recomputed", "frozen"])
def test_public_state_is_not_the_filtered_count(market, monkeypatch, version, expected):
    db, cfg, clock, _, _ = market
    monkeypatch.setenv("AUCTION_SCORER_VERSION", version)
    td = DAY
    if expected == "frozen":
        freeze(market)
    if expected == "market_closed":
        td = "2026-11-28"
    if expected == "pre_open":
        clock.at = clock.at.replace(hour=9, minute=10)
    if expected == "empty":
        monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
    payload = public(db, cfg, td, strategy="unmatched", sector="unmatched")
    assert not payload["candidates"]
    state(payload, expected)


def test_corrupted_day_is_not_observation_only(market):
    db, cfg, _, _, _ = market
    freeze(market)
    db.execute("DELETE FROM auction_ai_score_traces WHERE symbol=?", [SYM])
    state(public(db, cfg), "corrupted_archive")


@pytest.mark.parametrize("kind", ["theme", "bj", "r09", "overheat", "nuclear"])
@pytest.mark.parametrize("retry", [False, True])
def test_generated_readonly_is_published_without_placeholder_or_enrichment(
    market, monkeypatch, tmp_path, kind, retry
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "quant-worker"))
    from worker import auction_scheduler as scheduler

    _, cfg, clock, adapter, rt = market
    target = tmp_path / "reader.duckdb"
    writer = DuckDBClient(tmp_path / "writer.duckdb", DEFAULT_SCHEMA_PATH)
    warning = kind in ("overheat", "nuclear")
    if kind == "r09" or warning:
        from test_s69_micro import ticks

        from app.domains.auction import pipeline_service

        symbols = [SYM]
        change = {"r09": -2, "overheat": 7, "nuclear": -5}[kind]
        adapter.fetch_daily_auc.return_value = [
            dict(
                adapter.fetch_daily_auc.return_value[0],
                auc_pct_chg=change,
                m_price=10 + change / 10,
                auc_to_pre_vol_pct=3,
                open_bid_pct=0,
            )
        ]
        if kind == "nuclear":
            adapter.fetch_auc_kp_down.return_value = [dict(symbol=SYM, tradedate=DAY)]
        if kind == "r09":
            writer.execute(
                """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break)
                VALUES (?,?,'样本股','u',TRUE)""",
                [PREV, SYM],
            )
            monkeypatch.setattr(
                pipeline_service, "fetch_auction_tick_evolution_batch", lambda *a, **kw: {SYM: ticks(-4, -2)}
            )
    elif kind == "bj":
        symbols = ["920001.BJ"]
        adapter.fetch_daily_auc.return_value = [
            dict(adapter.fetch_daily_auc.return_value[0], symbol=symbols[0])
        ]
    else:
        symbols = SYMS
        for r in adapter.fetch_daily_auc.return_value:
            r.pop("auc_to_pre_vol_pct")
    for symbol in symbols:
        writer.execute(
            """INSERT INTO screener_daily_snapshot
        (trade_date, symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
        VALUES (?,?,'样本股',10,11,10,10,10,0,10)""",
            [PREV, symbol],
        )
        writer.execute("INSERT INTO stock_fundamental_risk(as_of_date,symbol) VALUES (?,?)", [PREV, symbol])
        writer.execute(
            "INSERT INTO daily_valuation(trade_date,symbol,circ_mv_yi) VALUES (?,?,50)", [PREV, symbol]
        )
        if warning:
            writer.execute("UPDATE screener_daily_snapshot SET high=10.1")
        if kind == "theme":
            writer.execute(
                "INSERT INTO theme_kpl_members(trade_date,theme_code,theme_name,symbol) VALUES (?,'T','测试板块',?)",
                [PREV, symbol],
            )
    assert publish_duckdb_snapshot(writer, target)
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert not reader.fetch_scalar("SELECT count(*) FROM daily_auction")
        ai = Mock(side_effect=AssertionError)
        monkeypatch.setattr(scheduler, "run_0925_ai_enrichment", ai)
        runner = scheduler.CallAuctionScheduler(writer, cfg, publish_path=str(target))
        if retry:
            monkeypatch.setattr(scheduler, "publish_duckdb_snapshot", lambda *a: False)
        result = runner.tick_once(clock.at)["actions"][scheduler.QUANT]
        if retry:
            assert result.get("reason") == "publish_failed"
            rt.publish_event.assert_not_called()
            monkeypatch.setattr(scheduler, "publish_duckdb_snapshot", publish_duckdb_snapshot)
            clock.at += timedelta(seconds=11)
            result = runner.tick_once(clock.at)["actions"][scheduler.QUANT]
        reader.check_published_snapshot(force=True)
        assert reader.fetch_scalar("SELECT count(*) FROM daily_auction") == len(symbols)
        expected = "warnings_only" if warning else "observation_only"
        assert result["outcome_state"] == expected and not result.get("preserved_readonly")
        assert not result["core_count"] and not rt.get_json(KEY)
        assert rt.publish_event.call_count == 1
        assert rt.publish_event.call_args.args[0]["type"] == "auction_snapshot_ready"
        monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
        payload = public(reader, cfg)
        assert bool(payload["observation_items"]) is (kind in ("bj", "r09"))
        if warning:
            assert payload[kind + "_warnings"][0]["symbol"] == SYM
        if kind == "r09":
            assert reader.fetch_scalar("SELECT tail_pattern FROM daily_auction_tick_features") == "TAIL_SURGE"
            (item,) = payload["observation_items"]
            assert item["strategy_tags"] == ["r09_anti_nuke"]
            assert item["tail_pattern"] == "DATA_MISSING" and item["tail_v6"] == 0
        assert bool(payload["sector_board"]) is (kind == "theme")
        assert not payload["candidates"] and not payload["locked_limit_bellwethers"]
        state(payload, expected)
        ai.assert_not_called()
        adapter.fetch_daily_auc.assert_called_once()
        assert not writer.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")
        assert not writer.fetch_scalar("SELECT count(*) FROM auction_ai_outcomes")
        assert stage_runner.run_0925_ai_enrichment(writer, cfg)["skipped"] == "not_frozen"
        protected = dict(ok=True, preserved_readonly=True, outcome_state="preserved_readonly")
        assert not runner._publishable(scheduler.QUANT, protected)
    finally:
        reader.close()
        writer.close()
