"""Cross-sectional account-free style facts use only aligned closes."""
from datetime import UTC, date, datetime

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market import sessions
from app.domains.sector.style import Observation, above_average, split
from app.domains.sector.style_market import market_style, style_at_close
from app.storage.duckdb_client import DuckDBClient


def test_trend_requires_nineteen_valid_changes_and_a_strict_average():
    assert above_average([1.02]*19) is True
    assert above_average([1.0]*19) is False
    assert above_average([1.02]*18) is None
    for invalid in [None, 0, -1, float("inf"), float("nan")]:
        assert above_average([1.02]*18+[invalid]) is None


def test_groups_keep_ties_and_do_not_infer_net_flow_from_activity():
    def item(n):
        return Observation(0, 10 if n>1 else 30, 10, None, n, None, 0 if n<4 else None)

    mixed = [item(i) for i in (1,1,2,3,3,4)]
    report = split(mixed,"turnover")
    high, middle, low = report.groups
    assert (high.size, middle.size, low.size) == (3,1,2)
    assert high.flow == 0 and high.flow_pct is None and high.flow_count == 2
    assert low.share > low.prior_share and low.flow_pct == 0
    assert not split(mixed,"capitalization").groups
    assert not split([item(1)]*9, "turnover").groups


@pytest.fixture
def quotes(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    at = datetime(2026,12,4,7,5,tzinfo=UTC)
    monkeypatch.setattr(sessions,"now_cn",lambda:at.astimezone(sessions.CN))
    days = sessions.recent_sessions("2026-12-04", 30)
    batch = []
    for i, day in enumerate(days):
        for s in range(9):
            if s == 0 and i == 12:
                continue
            close = 9.9 if i == 29 else 10.3
            amount = 110-s*10 if i == 29 else 10+s*10
            batch.append((day,str(600410+s)+".SH", close, (close/10-1)*100, amount))
    db.executemany("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,'历史测试',10,11,9,?,10,?,100,?)""",batch)
    try:
        yield db,at,days
    finally:
        db.close()


def test_current_trade_does_not_set_yesterdays_group_or_overwrite_a_publication(quotes):
    import json

    db, at, days = quotes
    d = days[-1]
    point = style_at_close(db, at.astimezone(sessions.CN))
    assert point["size"] == 9 and point["declining"] == 9 and point["tested"] == point["above"] == 8
    assert not point["capitalization"]["groups"]
    high, _, low = point["turnover"]["groups"]
    assert low["share"] > high["share"] and low["prior_share"] < high["prior_share"]
    db.execute("INSERT INTO sector_close_archive VALUES (?, 'STYLE','test',?,?)",
               [d, json.dumps(point), at.replace(tzinfo=None)])
    db.execute("UPDATE screener_daily_snapshot SET close=11 WHERE trade_date=?", [d])
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [days[-4]])
    study = market_style(db, date.fromisoformat(d))
    assert study.state=="ready" and study.days==days[-10:]
    assert study.points[-1].model_dump() == point
    assert study.points[-4] is None
    assert study.points[-2].tested == 0 and not study.points[-2].turnover.groups
    assert market_style(db,date(2026,12,5)).state == "closed"
    assert market_style(db,date(2026,12,7)).state == "pending"
    assert market_style(db,date(2027,1,1)).state == "closed"
    assert market_style(db,date(2028,1,1)).state == "unknown"
    assert market_style(db,date(2026,1,5)).state == "missing"
