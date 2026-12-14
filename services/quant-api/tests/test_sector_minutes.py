from datetime import UTC, datetime

from app.domains.sector.archive import capture_close
from app.domains.sector.history_service import get_mainlines_compare_payload, get_sector_history_payload
from app.domains.sector.minutes import aggregate, imported_returns
from tests.test_theme_history_service import _seed_theme_db

TD = "2026-11-16"
CODE = "803041k"
CLOSE = datetime(2026, 11, 16, 7, 5, tzinfo=UTC)


def test_only_covered_minutes_are_comparable_and_preserved_at_close():
    db = _seed_theme_db()
    try:
        verified = {s for s, in db.fetchall_tuples("SELECT symbol FROM stock_directory")}
        db.execute(
            """INSERT INTO theme_intraday_bars VALUES(?, '09:30', ?, '光通信', 50, 10)""",
            [TD, CODE],
        )
        for label, pct in [("09:30", 0), ("09:31", 2), ("12:00", 8), ("13:15", -2)]:
            db.execute(
                """INSERT INTO intraday_vwap_bars
                   SELECT trade_date, symbol, ?, prev_close*(1+? / 100.0), prev_close, 1, 'snapshot'
                   FROM screener_daily_snapshot WHERE trade_date=?""", [label, pct, TD],
            )
        db.execute(
            """UPDATE intraday_vwap_bars SET import_batch=NULL
               WHERE symbol='300308.SZ' AND minute_label='09:31'"""
        )
        assert not imported_returns(db, TD, now=CLOSE.replace(day=15))
        assert not imported_returns(db, TD, set(), now=CLOSE)
        early = imported_returns(db, TD, {"300308.SZ", "300502.SZ"}, now=CLOSE.replace(hour=2))
        assert early == {"300308.SZ": {"09:30": 0.0}, "300502.SZ": {"09:30": 0.0, "09:31": 2.0}}

        def check(archived):
            base = get_sector_history_payload(db, CODE, trade_date=TD)
            points = base["intraday_curve"]
            assert base["intraday_archived"] is archived
            assert [p["time"] for p in points] == ["09:30", "09:31", "13:15"]
            assert [p["pct_chg"] for p in points] == [0, None, -2.0]
            assert [p["breadth"] for p in points] == [0, None, 0]
            assert [p["observed"] for p in points] == [5, 4, 5]
            for level, name in [("CONCEPT", "光通信"), ("INDUSTRY", "通信设备")]:
                data = get_mainlines_compare_payload(db, trade_date=TD, level=level, intraday=True)
                assert data["intraday_archived"] is archived
                groups = {g["sector_name"]: g["intraday_curve"] for g in data["mainlines"]}
                assert groups[name] == points
                assert any(row[1]["pct_chg"] == 2 and row[1]["breadth"] == 100 for row in groups.values())
            assert not get_sector_history_payload(db, CODE, trade_date=TD, intraday=False)["intraday_curve"]
            assert all(not m["intraday_curve"] for m in get_mainlines_compare_payload(db)["mainlines"])

        check(False)
        assert capture_close(db, CLOSE, verified)
        db.execute("UPDATE intraday_vwap_bars SET price=3")
        db.execute("UPDATE screener_daily_snapshot SET prev_close=0 WHERE trade_date=?", [TD])
        assert not imported_returns(db, TD, now=CLOSE)
        check(True)
        db.execute("DELETE FROM sector_close_archive WHERE level='MINUTES'")
        db.execute("UPDATE screener_daily_snapshot SET prev_close=10 WHERE trade_date=?", [TD])
        assert not get_sector_history_payload(db, CODE, trade_date=TD)["intraday_curve"]
    finally:
        db.close()


def test_same_pool_only_and_real_zero():
    assert not aggregate({}, ["a"])
    assert not aggregate({"a": {"09:31": 2}}, [])
    assert aggregate({"a": {"10:10": 2}, "b": {"10:10": -2}}, ["b", "a", "a"]) == [
        {"time": "10:10", "observed": 2, "total": 2, "pct_chg": 0.0, "breadth": 50.0}
    ]
