import json
from unittest.mock import Mock

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk
from test_s69_contract import PREV, compute
from test_s69_contract import market as market
from test_s69_micro import ticks

from app.config import Settings
from app.connectors import meoz_flagship as flagship
from app.domains.auction import pipeline_service as pipeline
from app.domains.auction import query_service, stage_runner
from app.domains.auction.scorer_version import short_key
from app.engines.call_auction.tail_guard import extract_auction_tick_features
from app.engines.call_auction.v6_micro import tail_evidence


def test_raw_existence_roundtrip_and_no_evidence(market, monkeypatch):
    db, cfg, clock, adapter, rt = market
    rows = adapter.fetch_daily_auc.return_value
    rows[0].pop("auc_to_pre_vol_pct")
    rows[1]["auc_to_pre_vol_pct"] = False
    rows[2]["auc_to_pre_vol_pct"] = True
    rows[3].update(auc_pct_chg=-0.004)
    rows[4].update(auc_pct_chg=0.0, auc_to_pre_vol_pct=0.0, open_bid_pct=0.0)
    rows.append(dict(rows[3], symbol="600006.SH", auc_pct_chg=-0.0004))
    for table in ("screener_daily_snapshot", "stock_fundamental_risk", "daily_valuation"):
        db.execute(
            f"INSERT INTO {table} SELECT * REPLACE ('600006.SH' AS symbol) FROM {table} WHERE symbol=?", [SYM]
        )
    clock.at = clock.at.replace(minute=27)
    first = pipeline.run_matrix_computation(db, cfg, DAY, is_frozen=True, run_dual_ai=False, samples=1)
    assert len(first["candidates"]) == 1 and first["candidates"][0]["symbol"] == rows[4]["symbol"]
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")

    def view(data):
        return [
            (c["symbol"], c["hunter_score"], c["open_bid_pct"], c["auc_to_pre_vol_pct"])
            for c in data["candidates"]
        ]

    replay = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert view(replay) == view(first)
    rt.delete_key(short_key("original_inputs", DAY))
    rt.delete_key(short_key("localmtx", DAY))
    assert not query_service.get_auction_matrix_payload(db, settings=cfg)["candidates"]


def test_missing_open_bid_stays_absent(market, monkeypatch):
    db, cfg, _, adapter, _ = market
    rows = adapter.fetch_daily_auc.return_value
    rows[0].update(auc_to_pre_vol_pct=4.49999, auc_pct_chg=4.50001)
    initial = pipeline.run_matrix_computation(db, cfg, DAY, is_frozen=True, run_dual_ai=False, samples=1)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
    replay = query_service.get_auction_matrix_payload(db, settings=cfg)

    def fields(data):
        return [
            (r["symbol"], r["hunter_score"], r["open_bid_pct"], r["auc_pct_chg"], r["auc_to_pre_vol_pct"])
            for r in data["candidates"]
        ]

    assert fields(initial) == fields(replay) and all(r["open_bid_pct"] is None for r in replay["candidates"])


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "legal,conflict", [(SYM, "SZ600001"), ("600001", "600001.SZ"), ("SH600001", "600001.SZ")]
)
def test_venue_pair_before_filtering(market, legal, conflict, reverse):
    adapter = market[3]
    seed = adapter.fetch_daily_auc.return_value[0]
    for bad in ["600001.SZ", conflict]:
        pair = [dict(seed, symbol=legal), dict(seed, symbol=bad)]
        adapter.fetch_daily_auc.return_value = pair[::-1] if reverse else pair
        assert not compute(market)["candidates"]
    adapter.fetch_daily_auc.return_value = [
        dict(seed, symbol=legal),
        dict(seed, symbol=conflict, tradedate=PREV),
    ]
    assert [c["symbol"] for c in compute(market)["candidates"]] == [SYM]


@pytest.mark.parametrize("source,bad", [("cache", "600001.SZ"), ("kpl", "SZ600001")])
def test_historical_member_must_not_be_overwritten(market, source, bad):
    db = market[0]
    if source == "cache":
        db.execute(
            "INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name) VALUES (?,'T','测试')", [PREV]
        )
        db.execute("INSERT INTO theme_members_cache VALUES (?,?,?)", [PREV, "T", json.dumps(["600001", bad])])
    else:
        db.execute(
            "INSERT INTO theme_kpl_members(trade_date,theme_code,theme_name,symbol) VALUES (?,'T','测试',?)",
            [PREV, bad],
        )
    assert SYM not in {r["symbol"] for r in compute(market)["candidates"]}


@pytest.mark.parametrize(
    "start,end,pattern,score",
    [(1, 2.499, "TAIL_SURGE", 5), (1, 2.799, "STEADY", 0), (2.004, 2.596, "STEADY", 0)],
)
def test_detail_precision_survives_cache_without_changing_projection(
    market, monkeypatch, start, end, pattern, score
):
    _, cfg, _, _, rt = market
    raw = [dict(t, symbol=SYM, tradedate=DAY, m_price=10) for t in ticks(start, end)]
    query = Mock(return_value=(raw, True))
    monkeypatch.setattr(flagship, "_safe_flagship_query", query)
    fresh = flagship.fetch_auction_tick_evolution_batch([SYM], DAY, settings=cfg)[SYM]
    cached = flagship.fetch_auction_tick_evolution_batch([SYM], DAY, settings=cfg)[SYM]
    public = flagship.fetch_auction_tick_evolution(SYM, DAY, cfg)
    query.assert_called_once()
    assert not any(k.startswith("_") for t in public for k in t)
    assert [r["auc_pct_chg"] for r in public] == [round(start, 2), round(end, 2)]
    for batch in (fresh, cached):
        assert extract_auction_tick_features(SYM, batch) == extract_auction_tick_features(SYM, public)
        tail = tail_evidence(SYM, batch)
        assert (tail["tail_pattern"], tail["tail_v6"]) == (pattern, score)
    rt.set_json(f"pgc:meoz:aucdetail:v3:{SYM}:20261204", public)
    old = flagship.fetch_auction_tick_evolution_batch([SYM], DAY, settings=cfg)[SYM]
    assert tail_evidence(SYM, old)["tail_pattern"] == "DATA_MISSING"
    query.assert_called_once()


@pytest.mark.parametrize("summary_only", [True, False])
def test_r09_projection_of_old_surge(market, monkeypatch, summary_only):
    db, cfg, _, adapter, _ = market
    rows = adapter.fetch_daily_auc.return_value
    rows[0].update(auc_pct_chg=-2, m_price=9.8, auc_to_pre_vol_pct=3, open_bid_pct=0)
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break)
                  VALUES (?,?,'样本股','u',TRUE)""",
        [PREV, SYM],
    )
    path = ticks(-4, -2)
    monkeypatch.setattr(pipeline, "fetch_auction_tick_evolution_batch", lambda *a, **kw: {SYM: path})
    if summary_only:
        pipeline._load_or_fetch_tick_features(
            db, cfg, DAY, [SYM], persist_olap=True, fetch_live_ticks=True, is_live_today=True
        )
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    assert (
        db.fetch_scalar("SELECT tail_pattern FROM daily_auction_tick_features WHERE symbol=?", [SYM])
        == "TAIL_SURGE"
    )
    payload = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert SYM not in [r["symbol"] for r in payload["candidates"]]
    rows = [r for r in payload["observation_items"] if r["symbol"] == SYM]
    assert len(rows) == 1
    r = rows[0]
    assert r["tail_pattern"] == ("DATA_MISSING" if summary_only else "TAIL_AMBUSH")
    assert r["tail_v6"] == 0 and r["score"] == r["hunter_score"] == 72.7
    assert r["tail_label"] == ("尾段缺测" if summary_only else "尾段暴拉警示") and not r["tail_summary"]
    assert "shadow_ambush_adj" not in json.dumps(r)
