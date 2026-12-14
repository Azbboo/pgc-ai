from datetime import UTC, date, datetime

import pytest
from fastapi import HTTPException

from app.domains.sector.archive import capture_close
from app.domains.sector.peers import peer_history
from tests.test_theme_history_service import _seed_theme_db

A, B = "300308.SZ", "300502.SZ"
TD = date(2026, 11, 16)
PREVIOUS = date(2026, 11, 13)
CODE = "803041k"


@pytest.fixture
def db():
    market = _seed_theme_db()
    try:
        yield market
    finally:
        market.close()


def sample(db, window=5, symbols=(A, B), day=TD):
    return peer_history(db, "CONCEPT", CODE, day, list(symbols), window).observations


def test_fixed_pool_no_replacement_for_a_suspension_or_missing_quote(db):
    db.execute("UPDATE screener_daily_snapshot SET vol=0 WHERE trade_date='2026-11-12' AND symbol=?", [A])
    observations = sample(db)
    assert [row.label[-2:] for row in observations] == ["10", "11", "12", "13", "16"]
    assert observations[0].prices[A].cumulative == 0
    assert observations[2].prices[A].change is None
    assert observations[-1].prices[A].change == 4.2
    assert observations[-1].prices[A].cumulative is None
    assert observations[-1].prices[B].cumulative == round((1.042**4-1)*100, 2)
    for symbols in [(A, B, A), (A, "688981.SH"), (A,)]:
        with pytest.raises(HTTPException):
            sample(db, symbols=symbols)
    with pytest.raises(HTTPException):
        sample(db, day=date(2026, 11, 14))


def test_original_values_survive_revisions_and_event_timing_is_causal(db):
    symbols = {s for s, in db.fetchall_tuples("SELECT symbol FROM stock_directory")}
    for day in [PREVIOUS, TD]:
        assert capture_close(db, datetime(2026, 11, day.day, 7, 5, tzinfo=UTC), symbols)
    for key, released, seen in [
        ("early", "13 06:30", "13 06:59"), ("late", "13 06:30", "13 07:01"),
        ("weekend", "14 06:00", "14 08:00"), ("future", "16 06:30", "16 07:02"),
    ]:
        db.execute(
            """INSERT INTO intel_raw_items (item_id,title,trade_date,content_hash,symbols_json)
               VALUES(?,?,?,'1','["300308.SZ"]')""", [key, key, PREVIOUS],
        )
        db.execute(
            "INSERT INTO intel_release_times VALUES(?,'1',?,?)",
            [key, "2026-11-"+released+":00", "2026-11-"+seen+":00"],
        )
    db.execute("UPDATE screener_daily_snapshot SET close=0 WHERE trade_date IN (?,?)", [PREVIOUS, TD])
    out = sample(db)
    assert [x.title for x in out[-2].bulletins] == ["early"]
    assert [x.title for x in out[-1].bulletins] == ["weekend", "late"]
    assert out[-1].changes_known and not out[-2].changes_known
    assert out[-1].archived and out[-1].prices[A].change == 4.2
    assert out[-2].archived and out[-2].prices[B].change == 4.2


def test_intraday_prices_do_not_include_end_of_day_roles_or_missing_prices(db):
    db.execute(
        """INSERT INTO intraday_vwap_bars
           SELECT trade_date,symbol,'10:05',prev_close,prev_close,1,'quote' FROM screener_daily_snapshot
           WHERE trade_date=? AND symbol=?""", [TD, A],
    )
    point, = sample(db, window=0)
    assert point.prices[A].change == 0 and point.prices[B].change is None
    assert not point.changes_known and not point.bulletins
