"""Independent trigger prices, whole-market membership and pinned comparisons."""

import math

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.echelon.safety_inputs import _days, pool_symbols
from app.domains.echelon.safety_space_service import build_safety_space_matrix
from app.engines.anomaly_space_engine import compute_safety_space
from app.storage.duckdb_client import DuckDBClient
from tests.test_anomaly_space import _make_bars

DAY = "2026-12-04"


@pytest.mark.parametrize(
    ("symbol", "name", "threshold", "last", "trigger"),
    [
        ("600001.SH", "主板", 20, 11.4, 12.02),
        ("300001.SZ", "创业板", 30, 12.3, 13.02),
        ("688001.SH", "科创板", 30, 12.3, 13.02),
        ("920001.BJ", "北交所", 30, 12.3, 13.02),
        ("600002.SH", "*ST观察", 12, 10.8, 11.22),
    ],
)
def test_ordinary_threshold_by_board(symbol, name, threshold, last, trigger):
    res = compute_safety_space(symbol=symbol, name=name, history_bars=_make_bars([10.01, 10.5, last]))
    assert res["ord_3d_threshold_pct"] == threshold
    assert res["ord_t1_trigger_price"] == trigger
    assert res["ord_t1_trigger_pct"] == round((trigger / last - 1) * 100, 2)
    assert res["ord_triggers_on_limit_up"] and not res["severe_triggers_on_limit_up"]
    assert res["urgency_level"] == "IMMINENT_3D"
    assert res["effective_trigger_pct"] == res["ord_t1_trigger_pct"]


def test_ordinary_compounds_index_and_checks_every_base():
    def calc(prices, mode):
        return compute_safety_space(
            symbol="600001.SH",
            name="报价",
            mode=mode,
            history_bars=_make_bars(prices, [0, 1, 2]),
            assumed_index_pct=1,
        )

    simple = calc([10, 10.6, 11.4], "SIMPLE")
    exact = calc([10, 10.6, 11.4], "EXACT")
    assert (simple["ord_t1_trigger_price"], simple["dev_2d_pct"]) == (12, 14)
    # 10 * (0.20 + 1.01 * 1.02 * 1.01) = 12.40402
    assert (exact["ord_t1_trigger_price"], exact["dev_2d_pct"]) == (12.41, 10.98)
    assert calc([11, 10, 10.8], "EXACT")["ord_t1_trigger_price"] == 12.31
    assert calc([11, 10.5, 10], "EXACT")["ord_t1_trigger_price"] == 12.1
    empty = calc([0, float("nan")], "SIMPLE")
    assert empty["ord_t1_trigger_price"] == empty["effective_trigger_pct"] == 0
    assert not empty["ord_triggers_on_limit_up"] and not empty["severe_triggers_on_limit_up"]


@pytest.fixture
def market():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    days = _days(DAY)

    def add(sym, n, gross, name="样本", flat=0):
        moves = [min(n, max(0, i - (30 - n - flat))) for i in range(31)]
        prices = [round(10 * gross ** (i / n), 2) for i in moves]
        db.executemany(
            """INSERT INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol)
            VALUES (?,?,?, ?,?,?, ?,?,?,1000)""",
            [
                (day, sym, name, prev, max(prev, px), min(prev, px), px, prev, (px / prev - 1) * 100)
                for day, px, prev in zip(days, prices, [10, *prices[:-1]], strict=True)
            ],
        )

    add("600001.SH", 2, 1.13)
    add("600002.SH", 2, 1.17)
    add("300001.SZ", 2, 1.21)
    add("300002.SZ", 2, 1.22)
    add("600003.SH", 8, 1.45, flat=2)
    add("600004.SH", 28, 1.95, flat=2)
    add("600005.SH", 8, 1.75, flat=2)
    add("600006.SH", 2, 1.15, "*ST样本")
    add("600007.SH", 2, 1.15, "退市样本")
    add("600008.SH", 30, 1)
    add("900901.SH", 2, 1.15, "样本B")
    add("600009.SH", 7, 1.9, flat=2)
    db.executemany(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_times)
        VALUES (?,?,'样本',2)""",
        [(DAY, "600002.SH"), (DAY, "600010.SH"), ("2026-12-07", "600008.SH")],
    )
    yield db
    db.close()


def test_danger_pool_from_all_sessions_without_limit_up_or_future_leaks(market):
    syms = pool_symbols(market, DAY, "all_danger", "")
    assert len(syms) == len(set(syms))
    assert set(syms) == {
        "600001.SH",
        "600002.SH",
        "300002.SZ",
        "600003.SH",
        "600004.SH",
        "600005.SH",
        "600009.SH",
        "600010.SH",
    }


def test_danger_sort_filters_and_summary(market):
    def matrix(mode="all", pinned=""):
        return build_safety_space_matrix(
            market, trade_date=DAY, mode="SIMPLE", filter_mode=mode, extra_symbols=pinned
        )

    full = matrix()
    assert full["pool"] == "all_danger"
    rows = full["rows"]
    assert [r["urgency_level"] for r in rows] == [
        "CRITICAL_SEVERE",
        "IMMINENT_3D",
        "IMMINENT_3D",
        "IMMINENT_3D",
        "WATCH_CONTROL",
        "SAFE",
        "SAFE",
    ]
    assert [r["symbol"] for r in rows[:4]] == ["600009.SH", "600002.SH", "600001.SH", "300002.SZ"]
    assert all(math.isfinite(r["effective_trigger_pct"]) and r["urgency_reason"] for r in rows)
    assert full["summary"]["severe_tomorrow_count"] == 1
    assert full["summary"]["ord_3d_imminent_count"] == 3
    assert full["summary"]["near_redline_count"] == 5
    for mode, count in (
        ("severe_tomorrow", 1),
        ("ord_3d_imminent", 3),
        ("near_redline", 5),
        ("t1_limit_up", 6),
    ):
        result = matrix(mode, "600008.SH")
        assert result["rows"][0]["is_pinned"] and len(result["rows"]) == count + 1
        assert result["summary"]["total_count"] == count + 1
