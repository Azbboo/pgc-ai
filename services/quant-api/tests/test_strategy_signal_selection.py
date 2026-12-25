"""Regression cases for persisted hit history, delivery quotas and independent settings writes."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from app.auth.security import AuthUser
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.barrage.admin import update_barrage_settings
from app.domains.barrage.strategy_signals import publish_intraday_strategy_signals
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient

TD = "2026-12-08"
FIRST, TREND, DIP = "first_board", "trend_core_dip_v2", "consumer_dividend_rotation"
A, B, C, D, E, F, G, H = [f"60010{i}.SH" for i in range(8)]


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    client.close()


def prior(sid, symbol, grade="A", at="09:35", *, hit_count=3, status="ACTIVE"):
    return dict(
        trade_date=TD,
        strategy_id=sid,
        symbol=symbol,
        first_grade=grade,
        last_seen_at=at,
        hit_count=hit_count,
        status=status,
    )


def publish(db, observations, previous=()):
    rt = Mock()
    picks, rows, bars = {}, [], {}
    for sid, symbol, grade, score in observations:
        picks.setdefault(sid, []).append(dict(symbol=symbol, grade=grade, score=score))
        rows.append(prior(sid, symbol, grade, "10:00"))
        bars[symbol] = {"close": 10}
    result = publish_intraday_strategy_signals(
        db, rt, trade_date=TD, prev_rows=list(previous), next_rows=rows, picks_by_sid=picks, bars_map=bars
    )
    items = [call.args[0]["item"] for call in rt.publish_event.call_args_list]
    assert result["published"] == len(items)
    return items


def test_stale_mirror_merges_missing_and_newer_persisted_hits(db):
    db.executemany(
        """INSERT INTO strategy_intraday_signals
           (trade_date, strategy_id, symbol, first_seen_at, first_price, first_pct_chg,
            first_grade, hit_count, last_seen_at, last_active_at)
           VALUES (?, ?, ?, '09:31', 10, 2, ?, 3, '09:40', '09:40')""",
        [(TD, FIRST, sym, grade) for sym, grade in [(A, "A"), (B, "S"), (C, "B"), (D, "S")]],
    )
    # A and D are missing, B is stale, C is newer in the mirror.
    previous = [prior(FIRST, B, "B"), prior(FIRST, C, "S", "09:45")]
    items = publish(
        db, [(TREND, A, "A", 95), (TREND, B, "A", 94), (DIP, C, "S", 90), (FIRST, D, "S", 99)], previous
    )
    assert [item["symbol"] for item in items] == [C, A, B]
    assert all(item["is_resonance"] for item in items)


def test_cannot_downgrade_a_resonance_even_if_history_is_missing(db):
    items = publish(db, [(FIRST, A, "S", 98), (TREND, A, "A", 90)])
    assert items[0]["message_id"].startswith("sig_r_")
    assert publish(db, [(DIP, A, "A", 85)]) == []
    db.execute("UPDATE barrage_messages SET is_deleted=TRUE")
    assert publish(db, [(FIRST, A, "S", 98)]) == []
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 1


def test_one_new_strategy_can_upgrade_only_two_of_five_prior_hits(db):
    symbols = [A, B, C, D, E]
    previous = [prior(FIRST, sym) for sym in symbols]
    items = publish(db, [(TREND, sym, "S", 95 + i) for i, sym in enumerate(symbols)], previous)
    assert [item["symbol"] for item in items] == [E, D]
    assert all(item["is_resonance"] for item in items)


def test_five_two_strategy_s_hits_outrank_three_strategy_a_hit(db):
    observations = [(sid, F, "A", 70) for sid in (FIRST, TREND, DIP)]
    partners = [TREND, TREND, DIP, DIP, "r08_weak_to_strong"]
    for score, (sym, partner) in enumerate(zip([A, B, C, D, E], partners, strict=True), 95):
        observations.extend([(FIRST, sym, "S", score), (partner, sym, "S", score)])
    items = publish(db, observations)
    assert [item["symbol"] for item in items] == [E, D, C, B, A]
    assert all(item["content"].startswith("双策略共振") for item in items)


def test_score_then_strategy_count_break_resonance_ties(db):
    previous = [prior(FIRST, sym) for sym in (A, B, C)] + [prior(DIP, C)]
    items = publish(db, [(TREND, A, "S", 96), (TREND, C, "S", 96), (DIP, B, "S", 97)], previous)
    assert [item["symbol"] for item in items] == [B, C, A]


def test_conflicts_spend_neither_strategy_nor_global_quota(db):
    duplicates = [(FIRST, A, "S", 99), (FIRST, B, "S", 98)]
    assert len(publish(db, duplicates)) == 2
    fresh = [
        (FIRST, C, "S", 97),
        (FIRST, D, "S", 96),
        (TREND, E, "S", 95),
        (TREND, F, "S", 94),
        (DIP, G, "S", 93),
        (DIP, H, "S", 92),
    ]
    assert [item["symbol"] for item in publish(db, duplicates + fresh)] == [C, D, E, F, G]
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 7


def test_concurrent_settings_changes_converge_in_either_delivery_order(db):
    actor = AuthUser(user_id="test-admin", username="admin", display_name="版主", role="admin")
    rt = Mock()
    start = Barrier(2)

    def update(key):
        start.wait(timeout=5)
        return update_barrage_settings(db, rt, actor=actor, **{key: False}).model_dump()

    initial = {"enabled": True, "strategy_signals_enabled": True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, initial))
    for key, result in zip(initial, results, strict=True):
        assert result.keys() == initial.keys() and result[key] is False
    calls = rt.publish_event.call_args_list
    assert len(calls) == 2 and all(call.kwargs["channel"] == BARRAGE_EVENTS_CHANNEL for call in calls)
    changes = []
    for call in calls:
        event = call.args[0]
        assert event["type"] == "barrage_config" and len(event) == 2
        changes.append({key: value for key, value in event.items() if key != "type"})
    a, b = changes
    assert initial | a | b == initial | b | a == {"enabled": False, "strategy_signals_enabled": False}
