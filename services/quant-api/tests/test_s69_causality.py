"""Switch only the T0 burst record. All four shared slices must match the baseline."""

import json
from contextlib import nullcontext
from datetime import UTC, datetime
from hashlib import sha256

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk

from app.domains.auction import input_rows, pipeline_service

TABLES = ("daily_auction", "daily_auction_fd_frames", "daily_auction_tick_features", "theme_auction_daily")
SYMS = [f"60{i:04}.SH" for i in range(1, 66)]
BASE = {
    2: [
        "77ce3f46efcf5e596f1c0f5bfb2ea4bff06601a441599d429d7560351e235d47",
        "49470bece7585a99a782dbf85dbc52909dac2fa7580b0a78e123157319d6ccf7",
    ],
    5: [
        "77ce3f46efcf5e596f1c0f5bfb2ea4bff06601a441599d429d7560351e235d47",
        "3eed601c75b3f38402c90036aa8d85200f3a611b8a3501b19ba653eb5feb8b4c",
    ],
}


class Fixed(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 4, 1, 25, 5, tzinfo=UTC)


def setup(desk, monkeypatch, first):
    db, cfg, clock, adapter, _ = desk
    db.execute("DELETE FROM screener_daily_snapshot")
    symbols = [(s,) for s in SYMS]
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
        VALUES ('2026-12-03',?,'样本股',10,10.1,10,10,10,0,10)""",
        symbols,
    )
    db.executemany("INSERT INTO stock_fundamental_risk(as_of_date,symbol) VALUES ('2026-12-03',?)", symbols)
    db.executemany(
        "INSERT INTO daily_valuation(trade_date,symbol,circ_mv_yi) VALUES ('2026-12-03',?,30)", symbols
    )
    seed = adapter.fetch_daily_auc.return_value[0]
    adapter.fetch_daily_auc.return_value = [
        dict(
            seed,
            symbol=s,
            auc_amt=5e7 if s == SYM else 1.5e8,
            auc_vol_ratio=3 if i < 61 else 0,
            auc_to_pre_vol_pct=2,
            open_bid_pct=0,
        )
        for i, s in enumerate(SYMS)
    ]
    adapter.fetch_daily_auc_fd.return_value = [
        dict(tradedate=DAY, symbol=s, fa_0920f=0, fa_0925l=0) for s in SYMS
    ]
    members = [dict(theme_code="T", theme_name="昨日板块", symbol=s) for s in [SYM, *SYMS[-4:]]]
    monkeypatch.setattr(input_rows, "load_theme_members_for_date", lambda *a: members)
    monkeypatch.setattr(pipeline_service, "datetime", Fixed)
    calls = []

    def fetch(symbols, *a, **kw):
        calls.append(symbols)
        return {
            s: [
                dict(time="09:24:00", auc_pct_chg=first if s == SYM else 3),
                dict(time="09:25:00", auc_pct_chg=3),
            ]
            for s in symbols
        }

    monkeypatch.setattr(pipeline_service, "fetch_auction_tick_evolution_batch", fetch)

    def run(version, burst):
        if version:
            monkeypatch.setenv("AUCTION_SCORER_VERSION", version)
        else:
            monkeypatch.delenv("AUCTION_SCORER_VERSION", raising=False)
        for table in TABLES:
            db.execute("DELETE FROM " + table)
        calls.clear()
        adapter.fetch_theme_auc_kp.return_value = (
            [dict(tradedate=DAY, theme_code="T", theme_name="昨日板块", bid_volume_burst=3)] if burst else []
        )
        data = pipeline_service.run_matrix_computation(
            db, cfg, DAY, is_frozen=True, run_dual_ai=False, samples=1
        )
        assert len(calls) == 1 and len(calls[0]) == 60
        slices = [db.fetchall_tuples("SELECT * FROM " + t + " ORDER BY 1,2") for t in TABLES]
        assert [len(r) for r in slices] == [65, 65, 60, 1]
        # The engine sets tick updated_at using DuckDB CURRENT_TIMESTAMP, fixed
        # within the outer transaction. Compare every byte including it in the same run.
        raw = json.dumps([calls[0], *slices], default=str, ensure_ascii=False).encode()
        return raw, calls[0], data

    return run


@pytest.mark.parametrize("first", [2, 5])
def test_shared_slices_and_only_permitted_mediation(desk, monkeypatch, first):
    with desk[0].oltp_transaction():
        monkeypatch.setattr(desk[0], "oltp_transaction", lambda: nullcontext(desk[0]))
        check_slices(desk, monkeypatch, first)


def digest(raw):
    # Across processes normalise just the DB wall clock. FD capture clock is already fixed.
    slices = json.loads(raw)
    assert len({r[-1] for r in slices[3]}) == 1
    for row in slices[3]:
        row[-1] = "DB_CURRENT_TIMESTAMP"
    return sha256(json.dumps(slices, ensure_ascii=False).encode()).hexdigest()


def check_slices(desk, monkeypatch, first):
    run = setup(desk, monkeypatch, first)
    baseline = [run("v5", b)[:2] for b in (False, True)]
    print(first, [digest(b) for b, _ in baseline], [SYM in syms for _, syms in baseline])
    assert [SYM in syms for _, syms in baseline] == [False, True]
    assert [digest(b) for b, _ in baseline] == BASE[first]
    from app.domains.auction import v6_pipeline

    original = v6_pipeline.score_stock
    scores = {}

    def capture(*a):
        item = original(*a)
        if item:
            scores.setdefault(item["symbol"], item)
        return item

    monkeypatch.setattr(v6_pipeline, "score_stock", capture)
    for version in (None, "v6"):
        for burst in (False, True):
            scores.clear()
            raw, syms, data = run(version, burst)
            assert (raw, syms) == baseline[int(burst)]
            row = scores[SYM]
            assert row["sector_score"] == 10 and row["sector_bonus_v6"] == 0
            assert data["_r08"]["symbols"] == []
            assert row["v6_score"] == (80 if not burst else 85 if first == 2 else 62)
            assert row["tail_hard_block"] is (burst and first == 5)
            assert row["tail_pattern"] == (
                "DATA_MISSING" if not burst else "TAIL_SURGE" if first == 2 else "SEVERE_DUMP"
            )
            assert (row["main_pool_rank"] <= 30) is (burst and first == 2)
            coverage = data["_coverage"]
            assert coverage["covered"] == sorted(syms)
            assert coverage["missing_reason"].get(SYM) == (None if burst else "outside_shared_60")
            assert coverage["frame_range"] == ["09:24:00", "09:25:00"]
            assert coverage["pre_top30"]["count"] == 30 and coverage["main_top30"]["count"] == 30


def test_r08_boundary_25_26_keeps_inputs():
    from copy import deepcopy
    from unittest.mock import Mock

    from app.domains.auction.active_params import load_active_auction_params
    from app.domains.auction.v6_pipeline import select_v6

    db = Mock()
    previous = "2026-12-03"
    db.fetch_scalar.return_value = None
    names = SYMS[:26]
    db.fetchall_dicts.return_value = [
        dict(symbol=s, as_of_date=previous, is_st_official=False, is_suspended=False, major_risk_flag=False)
        for s in names
    ]
    ctx = {s: dict(name="昨日样本", prev_is_broken=True, prev_amount_yi=10, dna={"depth": 1}) for s in names}
    params = load_active_auction_params(db, archived=True)["r08_weak_to_strong"]
    rows = [
        dict(
            symbol=s,
            trade_date=DAY,
            name="今日样本",
            m_price=10.3,
            auc_pct_chg=3,
            auc_amt=1.5e8,
            auc_vol_ratio=3,
            auc_vol=10000,
            auc_to_pre_vol_pct=5,
            open_bid_pct=0.5,
        )
        for s in names
    ]
    saved = deepcopy((rows, ctx, params))
    for inputs in (rows, rows[::-1]):
        main, _, aux, _ = select_v6(
            db,
            DAY,
            previous,
            ctx,
            {s: dict(circ_mv_yi=50) for s in names},
            "start",
            params,
            dict(raw_rows=inputs),
            [],
            {},
            [],
        )
        assert aux["_r08"]["symbols"] == names[:25]
        assert len(main) == 26 and main[-1]["symbol"] == names[-1]
        assert [r["_parts"]["resonance_v6"] for r in main] == [6] * 25 + [0]
        assert (rows, ctx, params) == saved
