"""Preserve the identity known on the leaderboard day even when the daily tag was absent."""
from datetime import UTC, datetime

import pytest
from duckdb import CatalogException, connect

from app.domains.admin.settings_store import get_setting
from app.domains.review import seat_registry as registry
from app.domains.review import seat_revisions
from app.domains.strategy import seat_profiles
from tests.test_hotmoney_resonance_v2 import BRANCH, SID, SYM, TD, joint, market, picks
from tests.test_strategy_tracking import db as db


def test_untagged_archive_keeps_identity_across_edits_disable_and_delete(db, monkeypatch):
    for row in joint():
        db.execute("""INSERT INTO intel_lhb_seats(trade_date,symbol,side,seat_idx,seat_name,buy_yi,sell_yi,net_yi)
                   VALUES (?,?,?,?,?,?,?,?)""",
                   [row[k] for k in ("td", "symbol", "side", "seat_idx", "seat_name", "buy_yi", "sell_yi", "net_yi")])
    b = market()
    real = seat_profiles.resolve_seat_identity
    names = []

    def identify(name, **kw):
        result = real(name, **kw)
        if name == BRANCH:
            names.append(result[1])
        return result

    def verify():
        b.seat_profiles_by_date = seat_profiles.load_seat_profiles(db, b)
        assert b.seat_profiles_by_date[TD][SYM]["high_hot_cnt"] == 1
        assert len(picks(b, SID)) == 1 and names[-1] == "陈小群"

    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 1, tzinfo=UTC)

    monkeypatch.setattr(registry, "datetime", Future)
    monkeypatch.setattr(seat_profiles, "resolve_seat_identity", identify)
    first = registry.upsert_seat_alias(db, seat_pattern=BRANCH, trader_name="陈小群")
    db.execute("UPDATE lhb_seat_aliases SET created_at='2026-01-01',updated_at='2026-01-01' WHERE alias_id=?",
               [first["alias_id"]])
    db.execute("DELETE FROM platform_settings WHERE setting_key='seat_alias_revisions_v1'")  # Pre-journal alias.
    verify()
    for name, active in [("陈小群", True), ("后来的名字", True), ("后来的名字", False)]:
        registry.upsert_seat_alias(db, seat_pattern=BRANCH, trader_name=name, note="仅补充备注", is_active=active)
        verify()
    tag = (registry.normalize_seat_pattern(BRANCH), "陈小群", "")
    assert real(BRANCH, alias_rows=registry.list_seat_aliases(db, as_of=TD), hm_entries=[tag])[0] == "NORMAL"
    assert registry.delete_seat_alias(db, first["alias_id"])
    verify()
    registry.upsert_seat_alias(db, seat_pattern=BRANCH, trader_name="后来新增")
    verify()
    rows = get_setting(db, "seat_alias_revisions_v1")
    assert len([r for r in rows if r["alias_id"] == first["alias_id"]]) == 5
    assert rows[-2]["is_active"] is False


def test_settings_missing_or_failure_is_atomic(db, monkeypatch):
    def missing(*_):
        raise CatalogException("platform_settings missing")

    with monkeypatch.context() as patch:
        patch.setattr(seat_revisions, "get_setting", missing)
        alias = registry.upsert_seat_alias(db, seat_pattern=BRANCH, trader_name="原名")
        assert seat_revisions.read_revisions(db) is None

    def unavailable(*_):
        raise RuntimeError("写入失败")

    monkeypatch.setattr(seat_revisions, "set_setting", unavailable)
    with pytest.raises(RuntimeError, match="写入失败"):
        registry.upsert_seat_alias(db, seat_pattern=BRANCH, trader_name="新名")
    assert registry.get_seat_alias(db, alias["alias_id"])["trader_name"] == "原名"


def test_revisions_observe_shanghai_midnight_and_tied_timestamps():
    base = dict(alias_id="seat", trader_name="最初", effective_at=TD+" 15:59:59", is_active=True)
    revisions = [base, dict(base, trader_name="当日修改"), dict(base, effective_at=TD+" 16:00:00", is_active=False)]
    known = seat_revisions.identities_at([base], revisions, str(registry.review_day_cutoff(TD)))
    assert len(known) == 1 and known[0]["trader_name"] == "当日修改"


@pytest.mark.parametrize("writing", [False, True])
def test_absent_settings_table_does_not_abort_the_alias_transaction(writing):
    class EmptySnapshot:
        def fetchone_dict(self, sql, params):
            return conn.execute(sql, params).fetchone()

    with connect(":memory:") as conn:
        conn.execute("BEGIN TRANSACTION")
        assert seat_revisions.read_revisions(EmptySnapshot(), writing=writing) is None
        assert conn.execute("SELECT 1").fetchone() == (1,)
        conn.execute("ROLLBACK")
