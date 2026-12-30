"""Persisted plan semantics, independently of the selected display name."""

import json

import pytest
from test_auction_fast_loop import DAY, SYM

from app.config import DEFAULT_SCHEMA_PATH
from app.services import research_pool_service as pool
from app.storage.duckdb_client import DuckDBClient


@pytest.mark.parametrize("pattern", ["普通", "首板"])
def test_plan_strategy_and_defense(monkeypatch, pattern):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)

    def analyze(_, symbol, *, source_tag):
        return dict(
            symbol=symbol,
            name="样本",
            source_tag=source_tag,
            ai_grade="A",
            pattern_label=pattern,
            ai_summary=dict(trade_date=DAY, price=100, today_board=pattern == "首板"),
            strike_low=95,
            strike_high=101,
            stop_price=94,
            target_price=110,
            rr_ratio=2,
            ma5=99,
            ma10=98,
            peak_chip=98,
        )

    def add(strategy):
        pool.add_and_analyze_pool(
            db,
            "user",
            [SYM],
            source_tag="选股入池",
            source_strategy=strategy,
            emit_audit=False,
            refresh_list=False,
        )
        row = db.fetchone_dict("""SELECT r.entry_mode,r.tp1_price,r.ai_summary_json,m.source_strategy
                                  FROM user_research_pool r JOIN user_battle_plan_meta m USING(user_id,symbol)""")
        assert row["source_strategy"] == strategy
        return row["entry_mode"], row["tp1_price"], json.loads(row["ai_summary_json"])["hard_stop_price"]

    monkeypatch.setattr(pool, "analyze_pool_stock", analyze)
    try:
        fallback = ("BREAKOUT_RETEST", 108, 92.5) if pattern == "首板" else ("RIGHT_DIP", 110, 91.5)
        for key in ("other", "v6_steady_extra", "r08_weak_to_strong", "auction_hunter", "v6_steady"):
            db.execute("DELETE FROM user_research_pool")
            expected = fallback if key in ("other", "v6_steady_extra") else ("AUC_CONFIRM", 108, 92.5)
            assert add(key) == expected
        db.execute("UPDATE user_research_pool SET entry_mode='RIGHT_DIP'")
        assert add("v6_steady") == ("RIGHT_DIP", 110, 91.5)
    finally:
        db.close()
