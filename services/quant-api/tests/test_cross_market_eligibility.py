"""Use the observation day's actual trades and official status across all entry points."""

from datetime import date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.cross_market.members import constituents
from app.domains.cross_market.service import arena_clusters
from app.domains.cross_market.subtheme_pulse import compute_pulses
from app.domains.cross_market.us_trends import last_us_day, us_trends
from app.domains.market import sessions
from app.domains.monitor.discovery_review import observe
from app.domains.trading_agent.candidate_review import _evaluate_candidate_quant
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.routes.themes import router
from app.storage.duckdb_client import DuckDBClient, get_db

DAY = "2026-12-17"
S = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ", "688023.SH"]
CODE = "SUB:CYBERSEC"


@pytest.fixture
def db(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 17, 17, 30, tzinfo=sessions.CN))
    for i, sym in enumerate(S):
        db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,'样本')", [sym, sym[:6]])
        db.execute(
            """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
                    VALUES(?,'CONCEPT','A','网络安全',?)""",
            [DAY, sym],
        )
        db.executemany(
            """INSERT INTO screener_daily_snapshot
               (trade_date,symbol,name,open,high,low,close,prev_close,vol,amount_yi,pct_chg)
               VALUES(?,?,'样本',10,11,9,?,10,?,5,?)""",
            [
                (d, sym, 10.16 if d == DAY else 10, 116 if d == DAY else 100, 1.6 if d == DAY else 0)
                for d in sessions.recent_sessions(DAY, 24)
            ],
        )
        if i < 3:
            db.execute(
                """INSERT INTO strategy_daily_picks
                  (trade_date,version_id,strategy_id,symbol,name,grade,score,pct_chg,factors_json)
                  VALUES (?,'v1','trend',?,'样本','A',90,1.6,'{}')""",
                [DAY, sym],
            )
    db.execute(
        """INSERT INTO subtheme_daily_pulse(trade_date,subtheme_code,stage,rank_today,updated_at)
                  VALUES (?,?,'EARLY_IGNITION',1,'2026-12-17 09:00')""",
        [DAY, CODE],
    )
    yield db
    db.close()


@pytest.mark.parametrize(
    "name,st,susp",
    [
        ("*ST样本", True, False),
        ("样本", True, False),
        ("样本", False, True),
        ("样本退", False, False),
        ("样本", False, False),
    ],
)
def test_candidate_eligibility_applies_after_all_lanes_and_again_at_review(db, name, st, susp):
    db.execute("UPDATE screener_daily_snapshot SET name=? WHERE symbol=? AND trade_date=?", [name, S[0], DAY])
    db.executemany(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_st_official,is_suspended) VALUES(?,?,?,?)",
        [(DAY, S[0], st, susp), ("2026-12-18", S[0], True, True)],
    )
    cat = dict(
        title="重大合同中标",
        catalyst_id="example",
        direction="BULL",
        score=76,
        candidate_symbols=[S[0]],
        evidence_item_ids=["x"],
        subtheme_codes=[CODE],
    )
    rows = {r["symbol"]: r for r in build_market_candidates(db, DAY, [cat])}
    gate = evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头")
    pick = _evaluate_candidate_quant(
        db,
        S[0],
        cat,
        trade_date=DAY,
        style_mode="short_mainline",
        market_gate=gate,
        market_ctx=rows.get(S[0], dict(strategy_hit=True, early_ignition_subtheme=CODE)),
    )
    if st or susp or name != "样本":
        assert S[0] not in rows and pick is None
    else:
        assert rows[S[0]]["early_ignition_subtheme"] == CODE
        assert pick and pick["grade"] != "AVOID"


@pytest.mark.parametrize("volume", [0, None, float("nan"), float("inf")])
def test_invalid_volume_cannot_make_three_votes(db, volume):
    db.execute(
        "UPDATE screener_daily_snapshot SET vol=? WHERE trade_date=? AND symbol=?", [volume, DAY, S[0]]
    )
    assert S[0] not in constituents(db, DAY)[CODE]
    assert not any(c["cluster_code"] == CODE for c in arena_clusters(db, DAY))
    pulse = next(p for p in compute_pulses(db, DAY) if p["subtheme_code"] == CODE)
    assert pulse["member_count"] == 4 and pulse["strategy_cluster_cnt"] == 2
    assert S[0] not in [r["symbol"] for r in build_market_candidates(db, DAY, [dict(candidate_symbols=S)])]


@pytest.mark.parametrize("sector", [CODE, "A", None])
def test_rechecks_share_tradability_and_coverage(db, sector):
    evidence = dict(sector=sector, symbols=S, direction=1)
    day = date.fromisoformat(DAY)
    assert observe(db, evidence, day)["confirmed"]
    assert not observe(db, evidence, day, set(S[:3]))["confirmed"]
    db.execute("UPDATE screener_daily_snapshot SET name='ST样本',pct_chg=10 WHERE symbol=?", [S[0]])
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_suspended) VALUES(?,?,true)", [DAY, S[1]]
    )
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=-1 WHERE symbol IN (?,?)", S[2:4])
    check = observe(db, evidence, day)
    assert not check["confirmed"] and "3" in check["text"]
    db.execute("UPDATE screener_daily_snapshot SET prev_close='Infinity' WHERE symbol=?", [S[2]])
    assert "样本不足" in observe(db, evidence, day)["text"]


def test_read_route_handles_calendar_floor_and_future_date(db):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    assert last_us_day(date.min) == date.min
    assert us_trends(db, "0001-01-13") == []
    with TestClient(app) as client:
        for day in ("0001-01-01", "0001-01-13", "0001-01-14", "1990-01-01", "2026-12-18"):
            response = client.get("/api/v1/themes/cross-market", params={"trade_date": day})
            assert response.status_code == 200
            if day != "1990-01-01":
                assert not response.json()["us_trends"] and not response.json()["subthemes"]
