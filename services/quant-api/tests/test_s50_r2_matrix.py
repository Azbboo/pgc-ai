"""Matrix and replay read the very same stored auction rows without bypassing the input loader."""
from datetime import date, timedelta

import pytest

from app.config import Settings
from app.domains.auction.pipeline_service import run_matrix_computation
from app.domains.strategy.history_loader import _load_market_history_bundle_unlocked
from app.engines.strategy_arena import STRATEGY_BY_ID, evaluate_strategy_on_date
from tests.test_auction_tail_guard import db as db

DAYS = [str(d) for i in range(39, -1, -1) if (d := date(2026, 11, 19) - timedelta(days=i)).weekday() < 5]
DAY, PREV = DAYS[-1], DAYS[-2]
HUNTER = "auction_hunter"
SYMBOLS = [f"{600000+i}.SH" for i in range(1, 32)]


@pytest.fixture(autouse=True)
def legacy_matrix(monkeypatch, legacy_auction):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")



def seed(db, count):
    symbols = SYMBOLS[:count]
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',10,10.23,9.8,10,10,0,100,10,1)",
                   [(d, s) for s in symbols for d in DAYS])
    db.executemany("""INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,
                    auc_vol,auc_vol_ratio,auc_to_pre_vol_pct,open_bid_pct)
                    VALUES (?,?,'样本股份',10.3,3,?,14563100,3,5,.5)""",
                   [(DAY, s, 150000000-i*10000) for i, s in enumerate(symbols)])


def compare(db):
    b = _load_market_history_bundle_unlocked(db, max_days=185, as_of=DAY)
    raw = dict(b.auction_by_date[DAY])
    live = run_matrix_computation(db, Settings(), DAY, is_frozen=False, run_dual_ai=False,
                                  samples=1, fetch_remote=False)
    expected = [(p["symbol"], p["hunter_score"]) for p in live["candidates"] if HUNTER in p["strategy_tags"]]
    for limit in (30, 3):
        ps = evaluate_strategy_on_date(b, HUNTER, STRATEGY_BY_ID[HUNTER]["default_params"], DAY, limit=limit)
        assert [(p["symbol"], p["score"]) for p in ps] == expected[:limit]
        assert [p["rank_idx"] for p in ps] == list(range(1, len(ps)+1))
    assert raw == b.auction_by_date[DAY]
    return [s for s, _ in expected]


@pytest.mark.parametrize("volume", [None, 0, -1, 14563100])
def test_observation_is_required_before_sector_and_selection(db, volume):
    seed(db, 1)
    db.execute("UPDATE daily_auction SET auc_vol=?", [volume])
    assert compare(db) == (SYMBOLS[:1] if volume and volume > 0 else [])


def test_invalid_volume_never_consumes_last_slot(db):
    seed(db, 31)
    db.execute("UPDATE daily_auction SET auc_vol=0 WHERE symbol=?", [SYMBOLS[0]])
    assert compare(db) == SYMBOLS[1:]


def test_tied_score_prefers_sector_then_exact_amount_then_symbol(db):
    seed(db, 12)
    for i, sym in enumerate(SYMBOLS[:12], 1):
        strong = i <= 6
        net = 40000000 if strong else 15000000
        price = 10.55 if strong else 10.51
        amount = (120000000 if strong else 180000000) - i*10000
        db.execute("""INSERT INTO theme_kpl_members(trade_date,theme_code,symbol,theme_name,source)
                   VALUES (?,?,?,?,'KPL')""", [PREV, "KPL:A" if strong else "KPL:B", sym, "主线甲" if strong else "主线乙"])
        db.execute("""UPDATE daily_auction SET m_price=?,auc_pct_chg=?,auc_vol=?,auc_amt=?,auc_net=?,
                   auc_buy=?,auc_sell=? WHERE symbol=?""",
                   [price, round(10*(price-10), 2), round(amount/price), amount, net, (amount+net)/2, (amount-net)/2, sym])
    assert compare(db)[:3] == SYMBOLS[:3]
    db.execute("UPDATE daily_auction SET auc_amt=120000001 WHERE symbol IN (?,?)", SYMBOLS[1:3])
    assert compare(db)[:3] == [SYMBOLS[1], SYMBOLS[2], SYMBOLS[0]]
