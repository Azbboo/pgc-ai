"""Use the real matrix entry point, with the same auction rows as the arena."""
import pytest

from app.config import Settings
from app.domains.auction import pipeline_service as live
from app.domains.auction import sector_members_helper as helper
from app.domains.strategy.history_loader import _load_market_history_bundle_unlocked
from app.engines.strategy_arena import LEGACY_V1_PARAMS, STRATEGY_BY_ID, evaluate_strategy_on_date
from tests.test_auction_tail_guard import db as db
from tests.test_strategy_dna_v2 import DAYS, PREV, SYM, TD, market, picks
from tests.test_strategy_s50_r0 import relay

pytestmark = pytest.mark.usefixtures("legacy_auction")
H = "auction_hunter"
P = STRATEGY_BY_ID[H]["default_params"]
FADE = dict(tick_count=3, tail_60s_chg=-1, tail_pattern="MILD_FADE")


def matrix(db, monkeypatch, b, params=P, members=None):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    rows = list(b.auction_by_date[TD].values())
    prev = {r["symbol"]: dict(prev_amount_yi=10, industry="银行", prev_sector_zt=0) for r in rows}
    monkeypatch.setattr(live, "_fetch_live_auction_inputs", lambda *a, **kw: (rows, {}, members or [], [], []))
    monkeypatch.setattr(live, "load_active_auction_params", lambda *a, **kw: {H: params})
    monkeypatch.setattr(live, "_load_prev_context_map", lambda db, td: (PREV, prev))
    monkeypatch.setattr(live, "_load_or_fetch_tick_features", lambda *a, **kw: b.auction_tick_features_by_date.get(TD, {}))
    data = live.run_matrix_computation(db, Settings(), TD, is_frozen=False, run_dual_ai=False, samples=1, fetch_remote=False)
    assert data["scorer_version"] == "v5"
    return [(p["symbol"], p["hunter_score"]) for p in data["candidates"] if H in p["strategy_tags"]]


def arena(b, p=P):
    return [(r["symbol"], r["score"]) for r in evaluate_strategy_on_date(b, H, p, TD)]


@pytest.mark.parametrize("guard,score,expected", [(None, 64, 1), (FADE, 64, 0), (FADE, 56, 1), (FADE, 57, 0)])
def test_threshold_after_one_tail_adjustment(db, monkeypatch, guard, score, expected):
    b = market(H)
    b.auction_by_date[TD][SYM].update(auc_pct_chg=1.3, m_price=10.13, auc_vol_ratio=1.1, auc_amt=2e7,
                                     auc_to_pre_vol_pct=2., open_bid_pct=0)
    if guard:
        b.auction_tick_features_by_date[TD] = {SYM: guard}
    p = P | dict(min_hunter_score=score)
    assert matrix(db, monkeypatch, b, p) == arena(b, p)
    assert len(arena(b, p)) == expected


def test_31st_can_replace_top_name_after_tail_adjustment(db, monkeypatch):
    b = market(H)
    rows = b.auction_by_date[TD]
    for i in range(2, 32):
        sym = f"{600000 + i}.SH"
        rows[sym] = dict(rows[SYM], symbol=sym, auc_amt=1.5e8-i)
    b.auction_tick_features_by_date[TD] = {SYM: FADE}
    online = matrix(db, monkeypatch, b)
    assert len(online) == 30 and SYM not in dict(online)
    assert set(online) == set(arena(b))


def test_industry_is_not_a_theme_and_legacy_has_no_floor(db, monkeypatch):
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',10,10.23,9.8,10,10,0,100,10,1)",
                   [(d, SYM) for d in DAYS])
    db.execute("""INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,auc_vol_ratio,
               auc_to_pre_vol_pct,open_bid_pct) VALUES (?,?,'样本股份',10.3,3,150000000,14563100,3,5,0.5)""", [TD, SYM])
    for step in range(3):
        if step == 1:
            db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
                       VALUES (?,'INDUSTRY','IND:1','银行',?)""", [PREV, SYM])
        if step == 2:
            db.execute("""INSERT INTO theme_kpl_members(trade_date,theme_code,symbol,theme_name,source)
                       VALUES (?,'KPL:1',?,'主线','KPL')""", [PREV, SYM])
        b = _load_market_history_bundle_unlocked(db, max_days=60)
        members = helper.load_theme_members_for_date(db, PREV)
        for p in (P, LEGACY_V1_PARAMS[H]):
            assert matrix(db, monkeypatch, b, p, members) == arena(b, p)
            assert bool(arena(b, p)) == (step != 2 or p != P)


def test_relay_rejects_unknown_and_counts_across_suspension(db, monkeypatch):
    assert not relay(ret=None)
    b = market("r03_leader_relay")
    bars = b.bars_by_sym[SYM]
    days = DAYS[-12:-1]
    x = 10.
    for i, day in enumerate(days):
        if i == 1:
            bars.pop(day)
            continue
        old = x
        x = round(old*(1.1 if i >= 8 else 1.055 if i >= 2 else 1), 2)
        pct = 100*(x/old-1)
        bars[day].update(open=old, close=x, high=x, low=old*.98, prev_close=old, pct_chg=pct)
        db.execute("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',?,?,?,?,?,?,100,10,1)",
                   [day, SYM, old, x, old*.98, x, old, pct])
    monkeypatch.setattr(helper, "prior_session", lambda d: DAYS[DAYS.index(d)-1])
    _, ctx = helper.load_prev_context_map(db, TD)
    assert ctx[SYM]["ret_10d"] == 83.6
    assert not picks(b, "r03_leader_relay")
    assert picks(b, "r03_leader_relay", max_ret_10d=95)


def test_cache_fallback_then_strong_kpl_wins(db, monkeypatch):
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',10,10.23,9.8,10,10,0,100,10,1)",
                   [(d, SYM) for d in DAYS])
    db.execute("INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name) VALUES (?, 'A', '旧题材')", [PREV])
    db.execute("""INSERT INTO theme_members_cache(trade_date,theme_symbol,symbols_json)
               VALUES (?, 'A', '["600001"]')""", [PREV])
    db.execute("""INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,auc_vol_ratio,
               auc_to_pre_vol_pct,open_bid_pct) VALUES (?,?,'样本股份',10.3,3,150000000,14563100,3,5,0.5)""", [TD, SYM])
    b = _load_market_history_bundle_unlocked(db, max_days=60)
    members = helper.load_theme_members_for_date(db, PREV)
    assert members and not matrix(db, monkeypatch, b, P, members) and not arena(b)
    db.execute("UPDATE daily_auction SET m_price=10.65, auc_pct_chg=6.5 WHERE symbol=?", [SYM])
    symbols = [f"{600001+i}.SH" for i in range(6)]
    db.executemany("""INSERT INTO theme_kpl_members(trade_date,theme_code,symbol,theme_name,source)
                   VALUES (?,'KPL:1',?,'主线','KPL')""", [(PREV, sym) for sym in symbols])
    db.executemany("""INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,auc_vol_ratio,
                   auc_to_pre_vol_pct,open_bid_pct,auc_net,auc_buy,auc_sell)
                   VALUES (?,?,'同业',10.6,6,150000000,14150944,5,5,0.5,90000000,120000000,30000000)""",
                   [(TD, sym) for sym in symbols[1:]])
    b = _load_market_history_bundle_unlocked(db, max_days=60)
    members = helper.load_theme_members_for_date(db, PREV)
    assert SYM in dict(arena(b))
    assert dict(arena(b)) == dict(matrix(db, monkeypatch, b, P, members))
