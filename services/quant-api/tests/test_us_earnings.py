from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors.us_market import financial_records, us_events_calendar
from app.domains.us_options import directory, earnings, earnings_window, filings
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.routes import us_research
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.us_duckdb_client import UsDuckDBClient


@pytest.fixture
def research(tmp_path, monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    ensure_us_universe_seeded(db)
    who = SimpleNamespace(user_id="member")
    cfg = Settings(_env_file=None, US_DIRECTORY_FILE="", US_RESEARCH_EOD="", US_FILINGS_FILE="")
    us = UsDuckDBClient(":memory:", tmp_path / "archive")
    monkeypatch.setattr(directory, "archive", lambda *_: us)
    monkeypatch.setattr(earnings, "archive", lambda *_: us)
    monkeypatch.setattr(
        earnings, "fetch_us_financials", lambda *a, **k: pytest.fail("no current statements in replay")
    )
    monkeypatch.setattr(
        earnings, "fetch_us_earnings_calendar", lambda *a, **k: pytest.fail("no current estimates in replay")
    )
    app = FastAPI()
    app.include_router(us_research.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_current_user] = lambda: who
    with TestClient(app) as c:
        yield c, db, who, cfg, us
    us.close()
    db.close()


def test_directory_distinguishes_securities_from_issuers(research):
    c, db, who, _, _ = research

    def search(q):
        return c.get("/us/directory", params={"q": q}).json()

    assert search("苹果")["rows"][0]["symbol"] == "AAPL"
    assert search("NVDA")["size"] == 9713
    assert {r["symbol"] for r in search("0001067983")["rows"]} >= {"BRK-B", "BRK-A"}
    assert search("Taiwan semiconductor")["rows"][0]["access"] == "directory"
    assert search("msft")["rows"][0]["access"] == "core"
    db.execute("UPDATE us_universe_symbols SET enabled=false WHERE symbol='NVDA'")
    assert search("NVDA")["rows"][0]["access"] == "directory"
    assert c.get("/us/earnings/NVDA").status_code == 403
    who.user_id = "user-demo-trader"
    assert c.get("/us/directory/TSM/history?cik=0001046179").status_code == 403


def test_authorized_eod_only_identity(research, tmp_path):
    c, db, who, cfg, us = research
    url = "/us/directory/TSM/history?cik="
    assert c.get(url + "0001046179").status_code == 403
    cfg.us_research_eod = "TSM@0001046179"
    us.execute(
        "INSERT INTO us_underlying_daily(trade_date,symbol,close) VALUES ('2024-07-03','TSM',150),('2024-07-04','TSM',40), ('2099-01-02','TSM',60)"
    )
    assert c.get(url + "0001045810").status_code == 403
    r = c.get(url + "0001046179")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.json()["history"] == [{"day": "2024-07-03", "close": 150}]
    assert c.get("/us/earnings/TSM").status_code == 403
    cfg.us_directory_as_of = "2023-05-16"
    cfg.us_directory_file = str(tmp_path / "partial.csv")
    assert directory.search(db, cfg, "TSM").source == "fallback"
    (tmp_path / "partial.csv").write_text("Ticker,CIK,Exchange,Name\nTSM,0000000321,NYSE,Other\n")
    assert directory.search(db, cfg, "TSM").source == "configured"
    assert c.get(url + "0001046179").status_code == 403


def test_after_close_does_not_leak(research):
    c, _, _, _, us = research
    us.execute(
        "INSERT INTO us_underlying_daily(trade_date,symbol,close) VALUES ('2025-11-19','NVDA',200),('2025-11-20','NVDA',210)"
    )
    for day, iv in ((19, 0.5), (20, 0.36)):
        for typ in ["call", "put"]:
            us.execute(
                """INSERT INTO us_option_chain_eod (trade_date,underlying,expiration,occ_symbol,contract_type,strike,bid,ask,implied_volatility)
                VALUES (?, 'NVDA','2025-11-21', ?, ?, 200, 3, 5, ?)""",
                [f"2025-11-{day}", f"O:NVDA251121{typ[0].upper()}00200000", typ, iv],
            )

    def on(at):
        r = c.get("/us/earnings/NVDA", params={"at": at + "-05:00"})
        assert r.status_code == 200, r.text
        return r.json()["releases"]

    assert not on("2025-11-19T16:20:43")
    single = on("2025-11-19T16:20:44")[0]
    assert single["window"]["session"] == "after"
    assert single["window"]["prior"] == 200 and single["window"]["after"] is None
    assert single["window"]["before_options"]["premium_pct"] == 4
    assert not on("2025-11-20T15:59:59")[0]["window"]["settled"]
    after = on("2025-11-20T16:00:00")[0]["window"]
    assert after["after_options"]["iv_pct"] == 36 and after["pct"] == 5
    us.execute("UPDATE us_option_chain_eod SET bid=10 WHERE trade_date='2025-11-19'")
    assert on("2025-11-21T09:30:00")[0]["window"]["before_options"] is None
    assert c.get("/us/earnings/NVDA?at=2025-11-19T19:15:00").status_code == 422
    assert c.get("/us/earnings/NVDA?at=2099-01-01T00:00:00Z").status_code == 422


def test_filing_provenance_and_yoy(research):
    _, db, _, cfg, _ = research
    result = earnings.read_earnings(db, cfg, "AAPL", datetime.fromisoformat("2026-11-03T20:00:00Z"))
    curr, prior = result.releases
    assert curr.previous_id == prior.release.accession
    assert curr.earnings_change == 0.25 and curr.revenue_yoy == round((114477 / 102466 - 1) * 100, 3)
    assert "/320193/000032019326000024/" in curr.source_url
    for bad in [dict(document="../invalid.htm"), dict(accepted_et="2026-11-02T16:30:23-04:00")]:
        with pytest.raises(ValueError):
            filings.Filing.model_validate({**curr.release.model_dump(), **bad})


def test_early_end_and_holiday():
    def window(t):
        at = datetime.fromisoformat(t)
        return earnings_window.adjacent(at, at)

    assert window("2026-11-27T13:00:00-05:00").reaction_day == date(2026, 11, 30)
    assert window("2026-11-27T10:00:00-05:00").prior_day == date(2026, 11, 25)
    assert window("2026-12-25T16:00:00-05:00").session == "closed"


def test_current_restatements(monkeypatch):
    monkeypatch.setattr(financial_records, "today_et", lambda: date(2025, 11, 19))
    row = dict(
        tickers=["NVDA"],
        timeframe="quarterly",
        cik="1045810",
        fiscal_year=2026,
        fiscal_quarter=3,
        period_end="2025-10-26",
        filing_date="2025-11-18",
        diluted_earnings_per_share=0,
        revenue="NaN",
        consolidated_net_income_loss=23,
    )
    check = financial_records.statement
    assert not check("AAPL", row)
    assert not check("NVDA", {**row, "timeframe": "annual"})
    assert not check("NVDA", {**row, "filing_date": "2025-11-19"})
    assert check("NVDA", row)["eps_diluted"] == 0 and check("NVDA", row)["revenue"] is None
    monkeypatch.setattr(us_events_calendar, "today_et", financial_records.today_et)
    calendar = us_events_calendar._parse_earnings_rows(
        "NVDA",
        [
            dict(date="2025-11-30", symbol="TSM"),
            dict(date="2025-11-90"),
            dict(date="2025-11-20", symbol="NVDA", epsEstimated="bad"),
        ],
        "fmp",
    )
    assert len(calendar["upcoming"]) == 1 and calendar["next_earnings"]["eps_estimate"] is None


def test_explicit_filing_cannot_skip_the_cutoff_and_can_reopen_older_reports(research, monkeypatch):
    c, db, _, cfg, _ = research
    path = "/us/earnings/NVDA"
    key = "0001045810-26-000088"
    before = "2026-11-17T16:20:50-05:00"
    accepted = "2026-11-17T16:20:51-05:00"
    assert c.get(path, params={"at": before, "accession": "oops"}).status_code == 422
    rows = c.get(path, params={"at": before, "accession": key}).json()["releases"]
    assert len(rows) == 1 and rows[0]["release"]["accession"] != key
    current = c.get(path, params={"at": accepted, "accession": key}).json()
    assert current["releases"][0]["release"]["accession"] == key and not current["forecast"]
    issuer = directory.find(db, cfg, "NVDA")
    latest, older = earnings.public_reports(issuer, cfg, datetime.fromisoformat(accepted))[0]
    recent = [latest.model_copy(update={"accession": f"0001045810-26-{i:06d}"}) for i in range(12)]
    monkeypatch.setattr(earnings, "public_reports", lambda *_: (recent + [older], False))
    assert len(c.get(path, params={"at": accepted}).json()["releases"]) == 12
    page = c.get(path, params={"at": accepted, "accession": older.accession}).json()
    assert len(page["releases"]) == 13
    assert page["releases"][-1]["release"]["accession"] == older.accession
