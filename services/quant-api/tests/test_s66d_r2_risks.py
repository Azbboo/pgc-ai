"""R2 raw limit-downs, dated sector labels and cross-concept qualification."""

import pytest

from app.domains.review.panoramic.focus_watchlist import risk_lists
from app.domains.review.panoramic.ladder_and_noodles import _scan_noodles
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from tests.test_review_briefing_camps import db as db
from tests.test_s66d_rules import GOOD, facts, q

POOL = [dict(symbol="600002.SH", limit_type="d", pct_chg=-10, amount_yi=1.234)]
REAL = [("002388.SZ", 6.18, 5.56, 6.325), ("603206.SH", 18.47, 16.62, 5.601)]


def scan(symbol, prev, close, low, amount, name="样本", leader=True):
    pct = (close / prev - 1) * 100
    snap = dict(
        symbol=symbol,
        name=name,
        prev_close=prev,
        close=close,
        low=low,
        high=prev,
        pct_chg=pct,
        amount_yi=amount,
    )
    prior = dict(symbol=symbol, code=symbol[:6], name=name, close_pct=pct, pre_boards=2)
    _, rows, _ = _scan_noodles(POOL, [snap], [prior] if leader else [])
    hard, soft = risk_lists(
        dict(capital_traps=[]), dict(limit_downs_and_nukes=rows, broken_boards=[], deep_retrace_traps=[]), []
    )
    assert "600002.SH" in hard
    return {r["symbol"]: r for r in rows}, hard, soft


@pytest.mark.parametrize("symbol,prev,price,amount", REAL)
def test_a3_missing_in_nonempty_pool(symbol, prev, price, amount):
    rows, hard, soft = scan(symbol, prev, price, price, amount)
    assert symbol in hard and symbol not in soft
    assert rows[symbol]["is_limit_down"] is True and rows[symbol]["amount_yi"] == amount


@pytest.mark.parametrize(
    "symbol,name,lower",
    [
        ("600003.SH", "样本", 9),
        ("300002.SZ", "样本", 8),
        ("688002.SH", "样本", 8),
        ("920002.BJ", "样本", 7),
        ("600003.SH", "*ST样本", 9.50),
    ],
)
def test_a3_full_universe_and_opened_limit(symbol, name, lower):
    rows, hard, soft = scan(symbol, 10, lower, lower, None, name, False)
    assert symbol in hard and symbol not in soft
    assert rows[symbol]["is_limit_down"] is True and rows[symbol]["amount_yi"] is None
    rows, hard, soft = scan(symbol, 10, lower + 0.01, lower, 9.851, name)
    assert symbol not in hard and symbol in soft
    assert rows[symbol]["is_limit_down"] is False and rows[symbol]["amount_yi"] == 9.851


@pytest.mark.parametrize("amount", [None, 7.075])
def test_a3_ordinary_broken_board(amount):
    sym = "600003.SH"
    rows, hard, soft = scan(sym, 10, 9.60, 9.55, amount)
    assert sym in soft and sym not in hard and not rows[sym]["is_limit_down"]
    assert rows[sym]["amount_yi"] == amount


def test_a3_archive_projection_and_unknown_prices(db):
    day = "2026-12-04"
    db.execute(
        """INSERT INTO limit_pool_history (trade_date, symbol, name, limit_type, is_break)
                  VALUES (?, '600002.SH', '池内', 'd', false)""",
        [day],
    )
    for symbol, prev, price, amount in [*REAL, ("600010.SH", 10, 9.5, 8), ("600011.SH", 10, 8.9, 9)]:
        db.execute(
            """INSERT INTO screener_daily_snapshot
             (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi,vol)
             VALUES(?,?,?,?,?,?,?,?,?,?,100)""",
            [
                day,
                symbol,
                "*ST样本" if symbol == "600010.SH" else "样本",
                prev,
                prev,
                price,
                price,
                prev,
                (price / prev - 1) * 100,
                amount,
            ],
        )
    review = _build_offline_panoramic(db, day)
    assert {"600002.SH", "002388.SZ", "603206.SH", "600010.SH", "600011.SH"} <= set(
        review["focus_watchlist"]["hard_blocked_symbols"]
    )
    locked = {r["symbol"] for r in review["noodle_warnings"]["limit_downs_and_nukes"] if r["is_limit_down"]}
    assert locked == {"600002.SH", "002388.SZ", "603206.SH", "600010.SH"}


@pytest.mark.parametrize(
    "symbol,name,industry",
    [
        ("600346.SH", "恒力石化", "石油加工"),
        ("600688.SH", "上海石化", "石油加工"),
        ("600028.SH", "中国石化", "石油加工"),
    ]
    + [
        ("600003.SH", "样本", k)
        for k in (
            "石油开采 石油贸易 油服工程 煤炭开采 焦炭 焦炭加工 电力 火电 水电 新型电力 供气供热 燃气 水务 公路铁路 "
            "公路 铁路 路桥 高速 港口 航运 水运 银行 国有大型银行 股份制银行 城商行 农商行 保险 白酒 电信运营"
        ).split()
    ],
)
def test_b3_all_b_lanes_blocked(symbol, name, industry):
    f = facts(symbol=symbol, name=name, industry="新材料", static_industry=industry, turnover_rate=2.1)
    assert not q.qualifies_b1(f, "start")
    assert not {"B1", "B2", "B3"}.intersection(q.qualify(f, GOOD))


@pytest.mark.parametrize("industry", ["机械设备", "新材料", "通信设备", "电力设备", "半导体"])
def test_b3_non_defensive(industry):
    f = facts(industry="机器人", static_industry=industry, turnover_rate=2.1)
    assert {"B1", "B2", "B3"} <= set(q.qualify(f, GOOD))
