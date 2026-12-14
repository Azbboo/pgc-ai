"""Bilateral research receipts, original forecast timing, holiday gaps, and ownership."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.domains.market import reaction, sessions, studies, world
from app.domains.monitor.discovery_review import evaluation_day
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.routes import us_research
from app.storage.duckdb_client import DuckDBClient, get_db

NOW = datetime(2026, 11, 18, 0, 2, tzinfo=UTC)
KEY = "a" * 32
CN = "601138.SH"
PATH = "/user/market-studies"
RECORD = dict(
    action="record",
    kind="filing",
    accession="0001045810-26-000088",
    us="NVDA",
    cn=CN,
    study_id=KEY,
    revision=0,
    direction="higher",
    thesis="核对交付情况",
    risk="若没有订单披露，需继续核查",
)


@pytest.fixture
def desk(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    ensure_us_universe_seeded(db)
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name) VALUES ('601138.SH','601138','工业富联'),('002475.SZ','002475','立讯精密')"
    )
    cfg = Settings(
        _env_file=None,
        AUTO_SEED_FALLBACK=False,
        US_DIRECTORY_FILE="",
        US_FILINGS_FILE="",
        WORLD_CLOSES_FILE="",
    )
    who = SimpleNamespace(user_id="first")
    monkeypatch.setattr(world, "archive", lambda _: None)
    monkeypatch.setattr(studies, "archive", lambda _: None)
    app = FastAPI()
    app.include_router(us_research.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_current_user] = lambda: who
    with TestClient(app) as c:
        yield c, db, who, cfg
    db.close()


def close(db, day):
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol)
        VALUES (?,?, '工业富联', 100,109,98,103,100,3,50)""",
        [day, CN],
    )


def test_two_directions_only_match_identity_and_prior_source(desk):
    c, db, _, cfg = desk
    db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol) VALUES
        ('2026-11-17','CONCEPT','A','同名','601138.SH'),('2026-11-17','CONCEPT','B','同名','601138.SH'),
        ('2026-11-18','CONCEPT','C','同名','601138.SH')""")
    left = reaction.mapping(db, cfg, NOW, cn=CN)
    assert left == reaction.mapping(db, cfg, NOW, us="NVDA")
    assert {r.code for r in left[0].related} == {"A", "B"}
    assert left[0].catalyst.response.status == "pending"
    close(db, "2026-11-18")
    close(db, "2026-11-20")
    assert not reaction.mapping(db, cfg, NOW, cn=CN)[0].catalyst.series
    chart = reaction.mapping(db, cfg, NOW + timedelta(days=3), cn=CN)[0].catalyst.series
    assert [p.close_pct for p in chart[-3:]] == [3, None, 3]
    assert [p.sh_pct for p in chart[-3:]] == [None] * 3
    assert not reaction.mapping(db, cfg, datetime(2026, 4, 29, 14, tzinfo=UTC), cn=CN)
    assert c.get("/markets/links?cn=601138").status_code == 422
    db.execute("UPDATE stock_directory SET name='新名' WHERE symbol=?", [CN])
    assert not reaction.mapping(db, cfg, NOW, cn=CN)


def test_missing_day_reaction_never_substituted_and_sealed_review(desk):
    _, db, _, cfg = desk
    owner = "first"
    plan = studies.Plan(**RECORD)
    studies.save(db, owner, cfg, plan, now=NOW)
    close(db, "2026-11-19")
    after = NOW + timedelta(days=2)

    def current():
        return studies.list_studies(db, owner, cfg, now=after)["rows"][0]

    assert current()["observation"]["cn"]["status"] == "gap"
    assert evaluation_day(db, NOW.replace(tzinfo=None), after) is None
    review = studies.Review(action="review", revision=1, study_id=KEY, result="consistent", note="核验收盘")
    with pytest.raises(HTTPException, match="资料不足"):
        studies.save(db, owner, cfg, review, now=after)
    close(db, "2026-11-18")
    receipt = current()["observation"]["cn"]
    assert not receipt["retrospective"] and receipt["day"] == "2026-11-18" and receipt["close_pct"] == 3
    studies.save(db, owner, cfg, review, now=after)
    db.execute("UPDATE screener_daily_snapshot SET vol=0")
    updated = current()
    assert updated["trail"][0]["data"]["observation"]["cn"] == receipt
    assert updated["observation"]["cn"]["status"] == "gap"
    assert updated["original"]["baseline"]["cn"]["status"] == "pending"
    assert updated["original"]["thesis"] == RECORD["thesis"]
    assert updated["original"]["relation"]["relation"] == "cooperation"


def test_review_owner_revisions_retroactive_and_archive(desk):
    c, db, who, cfg = desk

    def q():
        return c.get(PATH).json()["rows"]

    assert c.post(PATH, json=RECORD).status_code == 200
    assert c.post(PATH, json=RECORD).status_code == 409
    assert q()[0]["observation"]["cn"]["retrospective"]
    assert c.get(PATH + "?us=AAPL").json()["rows"] == []
    assert c.get(PATH + "?cn=601138.SH").json()["rows"] == q()
    hide = dict(action="archive", study_id=KEY, revision=1)
    who.user_id = "second"
    assert not q() and c.post(PATH, json=hide).status_code == 404
    who.user_id = "user-demo-trader"
    assert c.get(PATH).status_code == 403
    who.user_id = "first"
    assert c.post(PATH, json=hide).status_code == 200 and q()[0]["archived"]
    assert c.post(PATH, json=hide).status_code == 409
    show = {**hide, "revision": 2, "action": "restore"}
    assert c.post(PATH, json=show).status_code == 200 and not q()[0]["archived"]
    assert c.get(PATH).headers["cache-control"] == "private, no-store"


def test_private_hypotheses_require_event_and_path(desk):
    c, _, _, _ = desk
    event = {
        **RECORD,
        "kind": "event",
        "caption": "手机发布",
        "us": "AAPL",
        "accession": "",
        "at": "2026-09-30T11:00:00Z",
        "url": "https://example.org/statement",
    }
    assert c.post(PATH, json=event).status_code == 422
    event["propagation"] = "制造环节待核查"
    for value in [
        "http://foo.tld",
        "https://example.org/a?token=access",
        "javascript:void()",
        "https://user@host/",
    ]:
        assert c.post(PATH, json={**event, "url": value}).status_code == 422
    assert c.post(PATH, json=event).status_code == 200
    row = c.get(PATH).json()["rows"][0]
    assert not row["original"]["relation"] and row["observation"]["cn"]["day"] == "2026-10-08"
    assert sessions.after_overnight(datetime(2028, 1, 1, tzinfo=UTC)) is None
    assert sessions.after_overnight(datetime(2026, 2, 13, 9, 15, tzinfo=sessions.CN)) == date(2026, 2, 24)


def test_world_proxy_dates_sources_and_gaps(desk, tmp_path):
    c, db, _, cfg = desk
    assert len(c.get("/markets/world").json()) >= 12
    file = tmp_path / "external.csv"
    file.write_text(
        "symbol,day,reported,price,previous,source,url\n"
        "HSI,2026-11-17,2026-11-17T16:30:00+08:00,210,200,测试,https://example.org/x\n"
        "HSI,2026-11-18,2026-11-18T16:30:00+08:00,220,210,测试,https://example.org/x\n"
        "N225,2026-11-17,2026-11-17T16:30:00+09:00,NaN,130,测试,https://example.org/x\n"
        "DXY,2026-11-17,2026-11-17T16:30:00-05:00,10,10,测试,https://user@host/"
    )
    cfg.world_closes_file = str(file)
    data = {r.symbol: r for r in world.world(db, cfg, NOW)}
    assert data["HSI"].pct == 5 and data["HSI"].day == date(2026, 11, 17)
    assert not data["N225"].price and data["DXY"].price is None
    assert data["GLD"].proxy and data["SPY"].pct is None
