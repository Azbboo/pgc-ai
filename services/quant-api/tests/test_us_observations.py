from datetime import date

import duckdb

from app.domains.us_options import observations as observed
from app.domains.us_options.archived_quotes import _load_bars_from_us_db, _load_quote_from_us_db
from app.storage.us_duckdb_client import UsDuckDBClient


def leg(kind="call", strike=210, **kwargs):
    return dict(
        occ_symbol=f"O:NVDA270115{kind[0].upper()}{strike * 1000:08}",
        underlying="NVDA",
        expiration="2027-01-15",
        contract_type=kind,
        strike=strike,
        **kwargs,
    )


def normalized(call, put):
    raw = dict(
        underlying="NVDA",
        expiration="2027-01-15",
        spot_price=205,
        as_of="2026-12-13T02:01:01Z",
        calls=[call],
        puts=[put],
    )
    return observed.chain(raw, "NVDA", "2027-01-15")


def test_contract_provenance():
    raw = leg(
        last=9,
        bid=4,
        ask=2,
        mid=9,
        volume=0,
        open_interest=0,
        missing_fields=["open_interest"],
        delta=4.3,
        gamma=0,
    )
    result = normalized(raw, leg("call", 190))
    assert len(result["contracts"]) == 1 and result["trade_date"] == "2026-12-12"
    c = result["contracts"][0]
    assert [c[k] for k in ("volume", "open_interest", "delta", "gamma", "mid", "last")] == [
        0,
        None,
        None,
        0,
        None,
        9,
    ]
    assert not normalized(dict(raw, strike=55), leg("call", 190))["contracts"]
    assert not observed.structure(result)["has_walls"]
    assert normalized(dict(raw, bid=1), leg("call", 190))["snapshot_id"] != result["snapshot_id"]


def test_coverage_and_snapshot():
    put = leg("put", 190, open_interest=40, gamma=0.021)
    limited = observed.structure(normalized(leg(open_interest=10), put))
    assert limited["has_walls"] and not limited["has_gex"] and limited["unknown_gamma"] == 1
    both = normalized(leg(open_interest=10, iv=0.33), put)
    complete = observed.structure(both)
    assert complete["has_gex"] and complete["estimated_gamma"] == 1
    assert complete["snapshot_id"] == both["snapshot_id"]
    assert not observed.structure(dict(both, spot_price=0))["has_walls"]
    assert not observed.structure(dict(both, trade_date="2027-01-16"))["has_gex"]


def test_migrate_close_only(tmp_path):
    loc = tmp_path / "prior.duckdb"
    with duckdb.connect(str(loc)) as old:
        old.execute(
            "CREATE TABLE us_underlying_daily(trade_date DATE,symbol VARCHAR,open DOUBLE NOT NULL, high DOUBLE NOT NULL, low DOUBLE NOT NULL, close DOUBLE NOT NULL,prev_close DOUBLE NOT NULL,pct_chg DOUBLE NOT NULL,volume BIGINT,vwap DOUBLE,transactions INTEGER,PRIMARY KEY(trade_date,symbol))"
        )
        old.execute(
            "INSERT INTO us_underlying_daily VALUES ('2026-12-01','NVDA',141,142,141,142,141,0.71,2400,141.55,125)"
        )
    store = UsDuckDBClient(loc, tmp_path / "parquet")
    try:
        store.init_schema()
        store.execute(
            "INSERT INTO us_underlying_daily(trade_date,symbol,close) VALUES (?,'NVDA',143)",
            [date(2026, 12, 2)],
        )
        bars = _load_bars_from_us_db(store, "NVDA", "day", 50)
        assert len(bars) == 1 and bars[0].close == 142
        q = observed.quote(_load_quote_from_us_db(store, "NVDA").model_dump(), [], "day")
        assert (
            q["price"] == 143
            and q["pct_chg"] is None
            and q["updated_ts_ms"] == 0
            and q["source_mode"] == "historical"
        )
    finally:
        store.close()
