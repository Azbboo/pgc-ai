import json

from fastapi.testclient import TestClient

from app.domains.strategy.intraday_timeline_schemas import StrategyArenaResponse
from app.domains.strategy.portfolio_schemas import StrategyPerformanceResponse
from app.domains.strategy.score_inputs import score_history
from app.main import create_app
from app.storage.duckdb_client import get_db
from tests.strategy_activation_samples import activate_fixture_versions
from tests.test_strategy_tracking import SID, VERSION
from tests.test_strategy_tracking import db as db


def test_arena_and_portfolio_are_optional_and_dated(db, public_workspace):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    activate_fixture_versions(db)
    days = ["2026-12-21", "2026-12-22", "2026-12-23"]
    for day, close in zip(days, [10, 10.2, 11], strict=True):
        db.execute("""INSERT INTO screener_daily_snapshot VALUES
            (?, '600001.SH','样本',10,11,9.9,?,10,0,100000,2,1)""", [day, close])
    vid = db.fetch_scalar("SELECT version_id FROM strategy_versions WHERE strategy_id='first_board' AND status='ACTIVE'")
    factors = json.dumps(dict(score_samples=[.7, .9], atr_14_pct=4, risk_themes=["电子"]))
    db.execute("""INSERT INTO strategy_daily_picks (trade_date,version_id,strategy_id,symbol,name,
                rank_idx,score,grade,entry_close,industry,factors_json)
                VALUES (?,?,?,'600001.SH','样本',1,92,'S',10,'半导体',?)""", [days[0], vid, "first_board", factors])
    assert score_history(db, days, {"first_board": {"version_id": vid}}) == {days[0]: {"first_board": [.7, .9]}}
    assert not score_history(db, days, {"first_board": {"version_id": "other"}})
    api = "/api/v1/strategy/"
    arena = client.get(api + "arena", params={"trade_date": days[1], "strategy_id": SID}).json()
    assert arena["market_regime"]["trade_date"] == days[1]
    assert arena["market_regime"]["gross_cap"] > 0
    assert "stage_key" in arena["emotion"]
    arena.pop("market_regime")
    assert StrategyArenaResponse.model_validate(arena).market_regime is None
    perf = client.get(api + "performance", params={"as_of": days[1]}).json()
    assert perf["shadow_portfolio"]["name"] == "shadow_core6"
    assert perf["global_portfolio"]["name"] == "active_4"
    curve = perf["global_portfolio"]["equity_curve"]
    assert curve[-1]["trade_date"] == days[1] and curve[0]["exposure"] > 0
    assert len(perf["leaderboard"]) == 6
    assert len(perf["shadow_portfolio"]["strategy_ids"]) == 6
    assert len(perf["global_portfolio"]["strategy_ids"]) == 4
    assert StrategyPerformanceResponse.model_validate({"leaderboard": []}).model_dump(exclude_unset=True) == {
        "leaderboard": [],
    }


def test_persisted_score_matches_one_day_arena_with_frozen_comparisons(db):
    from app.domains.strategy.query_service import _scan_strategies
    from app.domains.strategy.repository import _persist_version_picks_and_outcomes, list_strategy_versions
    from app.domains.strategy.score_inputs import with_history
    from tests.test_strategy_dna_v2 import PREV, TD, market

    b = market(SID)
    b.evaluation_days = 1
    version = next(v for v in list_strategy_versions(db, "ACTIVE") if v["strategy_id"] == SID)
    db.execute("""INSERT INTO strategy_daily_picks (trade_date,version_id,strategy_id,symbol,name,
                rank_idx,score,grade,entry_close,factors_json)
                VALUES (?,?,?,'600002.SH','前日样本',1,50,'B',10,?)""",
               [PREV, VERSION, SID, json.dumps({"score_samples": [.1] * 15})])
    _persist_version_picks_and_outcomes(db, b, version, force_rescan=True)
    item, = db.fetchall_dicts("SELECT score, grade, factors_json FROM strategy_daily_picks WHERE trade_date=?", [TD])
    versions = {SID: version}
    hit, = _scan_strategies(with_history(db, b, TD, versions), versions, TD, strategy_ids={SID})[SID]
    factors = json.loads(item["factors_json"])
    assert item["score"] == factors["percentile_score"] == hit["score"] > 90
    assert item["grade"] == hit["grade"] == "S"
    assert factors["factor_breakdown"] == hit["factors"]["factor_breakdown"]
    assert factors["raw_score"] != item["score"]
    assert len(factors["score_samples"]) == 1


def test_cross_market_requires_both_legs_strictly_overnight(db):
    from app.domains.strategy.score_inputs import cross_strength

    db.execute("""INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg,ret_5d,source)
                  VALUES ('2026-12-21','SOXX',2,1,'test'), ('2026-12-22','SOXX',20,30,'test')""")
    db.execute("""INSERT INTO subtheme_daily_pulse(trade_date, subtheme_code, stage, us_etf_symbol, us_trade_date)
                  VALUES ('2026-12-22','chip','IGNITION','SOXX','2026-12-21'),
                         ('2026-12-22','missing','FERMENTING','XLK','2026-12-21'),
                         ('2026-12-22','same_day','IGNITION','SOXX','2026-12-22'),
                         ('2026-12-23','future','FERMENTING','SOXX','2026-12-22')""")
    assert cross_strength(db, "2026-12-21", "2026-12-22") == {"2026-12-22": {"chip": 1.}}
