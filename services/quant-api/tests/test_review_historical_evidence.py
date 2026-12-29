"""Archive reconciliation, historical strategy activations and dated alias evidence."""
from datetime import datetime
from unittest.mock import Mock

import pytest

from app.config import Settings
from app.connectors import intel_sources
from app.domains.review import seat_history_sync, seat_registry, seat_revisions
from app.domains.review.panoramic import capital_camps, service
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.lhb_loader import aliases, local_lhb
from app.domains.review.panoramic.metadata import review_metadata
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic as offline
from app.domains.strategy import activation, impact, lifecycle_service, repository, verification_service
from app.engines.strategy_arena.models import MarketHistoryBundle
from tests.test_review_briefing_camps import DAY, SYM, seat, summary
from tests.test_review_briefing_camps import db as db
from tests.test_s66d_r2_lhb import complete_archive

SID = "trend_core_dip_v2"
BRANCH = "星辰测试路营业部"
BUILTIN = "华泰证券深圳彩田路证券营业部"


def clock(day):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, day, 4, 30, tzinfo=tz)

    return Fixed


def archive(db, monkeypatch, stocks, rows):
    adapter = Mock()
    adapter.query.side_effect = lambda name, **kw: {"longhubang_stock": stocks, "longhubang_seat": rows}.get(name, [])
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(seat_history_sync, "get_recent_real_trade_dates", lambda **_: [DAY])
    monkeypatch.setattr(seat_history_sync, "_load_hotmoney_seat_dict", lambda _: [])
    return seat_history_sync.backfill_lhb_seat_history(db, Settings())["saved_seats"]


@pytest.mark.parametrize("sell", [False, True])
@pytest.mark.parametrize("repeat", [False, True])
@pytest.mark.parametrize("tail,expected", [([], .62), ([23_000_000, 21_000_000, 20_000_000], 1.26)])
def test_independent_ranks_survive_rounding_in_all_five_paths(db, monkeypatch, sell, repeat, tail, expected):
    amounts = [31_007_000, 31_006_000, *tail]
    stock = dict(symbol=SYM, tradedate=DAY, name="独立排名", lhb_sell=sum(amounts) if sell else 0,
                 lhb_buy=0 if sell else sum(amounts))
    rows = [
        dict(symbol=SYM, tradedate=DAY, side=int(sell), seat_name="机构专用", seat_idx=idx, reason=reason,
             buy=0 if sell else value, sell=value if sell else 0)
        for reason in (["涨幅", "换手"] if repeat else ["涨幅"]) for idx, value in enumerate(amounts, 1)
    ]
    assert archive(db, monkeypatch, [stock], rows) == len(amounts)
    assert len(local_lhb(db, DAY)[1]) == len(amounts)
    results = [offline(db, DAY)]
    for listed, seats in (([stock], rows), ([], []), ([stock], []), ([], rows)):
        results.append(briefing_sections(
            db, DAY, mainlines=[], mem_map={}, dir_map={}, snap_by_sym={}, sealed={}, stage_key="ice",
            space_dragons=[], broken_board_watch=[], broken_boards=[], limit_downs_and_nukes=[],
            deep_retrace_traps=[], lhb_stocks=listed, lhb_seats=seats,
        ))
    for response in results:
        inst = response["capital_camps"]["camps"][0]
        assert inst["sell_yi" if sell else "buy_yi"] == expected
        assert inst["net_yi"] == (-expected if sell else expected)
        assert not response["focus_watchlist"]["blocked_symbols"]


@pytest.mark.parametrize("cap,kept", [(.31, 1), (.465, 2), (.61, 2), (.62, 2)])
def test_duplicate_removal_must_improve_the_distance_to_summary(db, cap, kept):
    summary(db)
    db.execute("UPDATE intel_lhb_summary SET buy_yi=?", [cap])
    for index in (1, 2):
        seat(db, buy=.31, idx=index)
    assert len(local_lhb(db, DAY)[1]) == kept


def version(db, vid, status, created, promoted, parent=""):
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,parent_version_id,params_json,
         summary_json,created_at,promoted_at,status)
        VALUES (?,?,'趋势样本',?,?,'{}','{"verified_picks":17}',?,?,?)""",
        [vid, SID, vid, parent, created, promoted, status],
    )


def picks(db):
    for day in (DAY, "2026-12-15", "2026-12-16"):
        for vid, symbol in (("v1", "600002.SH"), ("v2", "600003.SH"), ("v3", "600004.SH")):
            db.execute("""INSERT INTO strategy_pick_outcomes (trade_date,version_id,strategy_id,symbol)
                          VALUES (?,?,?,?)""", [day, vid, SID, symbol])
            db.execute("""INSERT INTO strategy_daily_picks (trade_date,version_id,strategy_id,symbol,name,score,factors_json)
                          VALUES (?,?,?,?,'样本',90,'{}')""", [day, vid, SID, symbol])


def active_members(db, day):
    assert not offline(db, day)["focus_watchlist"]["tier_b"]  # No dated close signal or complete window.
    version_id = review_metadata(db, day).versions.get(SID)
    return [r[0] for r in db.fetchall_tuples(
        "SELECT symbol FROM strategy_daily_picks WHERE trade_date=? AND version_id=?", [day,version_id])]


def switch(db, monkeypatch, day, vid):
    monkeypatch.setattr(lifecycle_service, "datetime", clock(day))
    monkeypatch.setattr(lifecycle_service, "_rescan_or_enqueue_version", lambda *a, **kw: False)
    return lifecycle_service.rollback_strategy_version(db, vid)


def saved(db, vid):
    raw = db.fetch_scalar("SELECT summary_json FROM strategy_versions WHERE version_id=?", [vid])
    return activation.summary_object(raw)


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("target", ["v1", "v2"])
def test_rollback_preserves_historical_membership_and_survives_rescans(db, monkeypatch, legacy, target):
    picks(db)
    if legacy:
        version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
        version(db, "v2", "ARCHIVED", "2026-12-10", "2026-12-10", "v1")
        version(db, "v3", "ACTIVE", "2026-12-15", "2026-12-15", "v2")
    else:
        version(db, "v1", "ACTIVE", "2026-12-01", None)
        version(db, "v2", "SHADOW", "2026-12-02", None, "v1")
        version(db, "v3", "SHADOW", "2026-12-10", None, "v2")
        monkeypatch.setattr(lifecycle_service.tracking, "observations", lambda *_: [])
        monkeypatch.setattr(lifecycle_service.tracking, "shadow_verdict", lambda *_: {"verdict": "READY_TO_PROMOTE"})
        assert switch(db, monkeypatch, 10, "v2")["ok"]
        assert active_members(db, DAY) == ["600003.SH"]
        assert switch(db, monkeypatch, 15, "v3")["ok"]
    assert active_members(db, DAY) == ["600003.SH"]
    assert switch(db, monkeypatch, 16, target)["ok"]
    assert switch(db, monkeypatch, 16, target)["unchanged"]
    old = saved(db, target)
    assert old["verified_picks"] == 17
    first, second = old["activation_windows"]
    start, end = ("2026-12-01", "2026-12-10") if target == "v1" else ("2026-12-10", "2026-12-15")
    assert first["from"].startswith(start) and first["to"].startswith(end)
    assert second == {"from": "2026-12-16T04:30:00Z", "to": None}
    assert saved(db, "v3")["activation_windows"][0]["to"] == second["from"]
    promoted = db.fetch_scalar("SELECT promoted_at FROM strategy_versions WHERE version_id=?", [target])
    assert str(promoted) == "2026-12-16 04:30:00"
    # Even stale metrics supplied by a worker must not replace the latest intervals.
    day = "2026-12-17"
    bundle = MarketHistoryBundle([day], {day: 0}, {}, {}, {}, {}, {}, {}, {})
    monkeypatch.setattr(verification_service, "load_market_history_bundle", lambda *_a, **_kw: bundle)
    evaluate = Mock(wraps=repository.evaluate_strategy_on_date)
    monkeypatch.setattr(repository, "evaluate_strategy_on_date", evaluate)
    monkeypatch.setattr(repository, "simulate_dual_track_metrics",
                        lambda *_a, **_kw: {"verified_picks": 42, "activation_windows": []})
    assert verification_service.rescan_single_strategy_version(db, target)["ok"]
    evaluate.assert_called_once()
    assert evaluate.call_args.args[1::2] == (SID, day)
    refreshed = saved(db, target)
    assert refreshed["verified_picks"] == 42 and refreshed["activation_windows"] == old["activation_windows"]
    assert active_members(db, DAY) == ["600003.SH"]
    assert active_members(db, "2026-12-15") == ["600004.SH"]
    assert active_members(db, "2026-12-16") == (["600002.SH"] if target == "v1" else ["600003.SH"])
    assert review_metadata(db, "2026-12-09").versions[SID] == "v1"


def test_legacy_interval_ends_at_first_sibling_window_even_after_reactivation(db, monkeypatch):
    version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
    version(db, "v2", "ARCHIVED", "2026-12-02", "2026-12-13", "v1")
    version(db, "v3", "ACTIVE", "2026-12-15", "2026-12-15", "v2")
    db.execute("""UPDATE strategy_versions SET summary_json='{"activation_windows":[
        {"from":"2026-12-10T04:30:00+08:00","to":"2026-12-11T00:00:00Z"},
        {"from":"2026-12-13T00:00:00Z","to":"2026-12-15T00:00:00Z"}]}' WHERE version_id='v2'""")
    # Neither a different strategy nor a shadow is evidence of this strategy switching.
    version(db, "other", "ACTIVE", "2026-12-02", "2026-12-02")
    db.execute("UPDATE strategy_versions SET strategy_id='other' WHERE version_id='other'")
    version(db, "shadow", "SHADOW", "2026-12-03", "2026-12-03", "v1")
    assert switch(db, monkeypatch, 16, "v1")["ok"]
    assert saved(db, "v1")["activation_windows"][0]["to"] == "2026-12-09T20:30:00Z"


@pytest.mark.parametrize("adopt", [False, True])
def test_legacy_rollback_without_evidence_does_not_resurrect_an_older_version(db, monkeypatch, adopt):
    picks(db)
    version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
    version(db, "v2", "ACTIVE", "2026-12-10", "2026-12-16", "v1")
    version(db, "v3", "ARCHIVED", "2026-12-15", "2026-12-15", "v2")
    version(db, "shadow-never", "ARCHIVED", "2026-12-13", None, "v1")
    version(db, "other", "SHADOW", "2026-12-14", None)
    assert active_members(db, DAY) == []
    assert active_members(db, "2026-12-15") == ["600004.SH"]
    assert active_members(db, "2026-12-16") == ["600003.SH"]
    if adopt:
        from tests.test_strategy_impact import proposal

        proposal(db)
        db.execute("""UPDATE strategy_evolution_proposals SET strategy_id=?,base_version_id='v2',
                      trade_date='2026-12-17', proposed_version_tag='v4'""", [SID])
        preview = impact.preview(db, "case", "adopt")
        assert preview.eligible
        monkeypatch.setattr(lifecycle_service, "datetime", clock(17))
        monkeypatch.setattr(lifecycle_service, "_rescan_or_enqueue_version", lambda *a, **kw: False)
        v4 = lifecycle_service.act_on_proposal(db, "case", "adopt", review_key=preview.review_key)["version_id"]
        assert saved(db, "v2")["activation_windows"][0]["from"].startswith("2026-12-16")
    else:
        db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE version_id='v2'")
        version(db, "v4", "ACTIVE", "2026-12-17", "2026-12-17", "v2")
        v4 = "v4"
    assert active_members(db, DAY) == []
    assert active_members(db, "2026-12-15") == ["600004.SH"]
    assert active_members(db, "2026-12-16") == ["600003.SH"]
    assert review_metadata(db, "2026-12-17").versions[SID] == v4


def test_one_future_version_cannot_count_as_two_independent_promotions(db):
    version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
    version(db, "v2", "ACTIVE", "2026-12-10", "2026-12-15", "v1")
    assert review_metadata(db, DAY).versions[SID] == "v1"
    assert review_metadata(db, "2026-12-15").versions[SID] == "v2"
    db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE version_id='v2'")
    version(db, "v3", "ACTIVE", "2026-12-17", "2026-12-17", "v2")
    assert review_metadata(db, DAY).versions[SID] == "v1"
    assert review_metadata(db, "2026-12-15").versions[SID] == "v2"


def test_explicit_windows_supersede_legacy_and_change_the_review_fingerprint(db):
    version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
    version(db, "v2", "ACTIVE", "2026-12-10", "2026-12-16", "v1")
    prior = review_metadata(db, DAY)
    assert prior.versions[SID] == "v1"
    db.execute("""UPDATE strategy_versions SET summary_json='{"activation_windows":[
        {"from":"2026-12-10T00:00:00Z","to":"2026-12-14T16:00:00Z"},
        {"from":"2026-12-16T00:00:00Z","to":null}]}' WHERE version_id='v2'""")
    actual = review_metadata(db, DAY)
    assert actual.versions[SID] == "v2" and actual.fingerprint != prior.fingerprint
    db.execute("""UPDATE strategy_versions SET summary_json='{"activation_windows":[
        {"from":"2026-12-14T16:00:00Z","to":null}]}' WHERE version_id='v2'""")
    assert review_metadata(db, DAY).versions[SID] == "v1"
    assert review_metadata(db, "2026-12-15").versions[SID] == "v2"


def test_malformed_interval_blocks_only_the_affected_strategy(db):
    version(db, "v1", "ARCHIVED", "2026-12-01", "2026-12-01")
    version(db, "v2", "ACTIVE", "2026-12-10", "2026-12-10", "v1")
    version(db, "independent", "ACTIVE", "2026-12-10", "2026-12-10")
    db.execute("UPDATE strategy_versions SET strategy_id='second' WHERE version_id='independent'")
    db.execute("""UPDATE strategy_versions SET summary_json='{"activation_windows":[
        {"from":"not-a-date","to":null}]}' WHERE version_id='v2'""")
    assert review_metadata(db, DAY).versions == {"second": "independent"}


def alias(db, monkeypatch, day, name, *, active=True):
    monkeypatch.setattr(seat_registry, "datetime", clock(day))
    return seat_registry.upsert_seat_alias(db, alias_id="sample", seat_pattern=name, trader_name="样本游资", is_active=active)


def test_future_edit_cannot_relabel_today_or_earlier_sessions(db, monkeypatch):
    summary(db)
    for day in (DAY, "2026-12-11", "2026-12-10"):
        seat(db, buy=.39, day=day)
        seat(db, BRANCH, .41, idx=2, day=day)
    complete_archive(db, SYM, (DAY, "2026-12-11", "2026-12-10"))
    alias(db, monkeypatch, 1, "星辰春风南路营业部")
    alias(db, monkeypatch, 15, BRANCH)
    # With a journal, only the original (unrelated) branch is known on DAY.
    assert [a["seat_pattern"] for a in aliases(db, DAY)] == ["星辰春风南路营业部"]
    assert offline(db, DAY)["capital_camps"]["camps"][2]["net_yi"] == 0
    # A legacy snapshot without the journal cannot reconstruct the old branch.
    db.execute("DELETE FROM platform_settings WHERE setting_key=?", [seat_revisions.KEY])
    assert aliases(db, DAY) == []
    # When the current snapshot includes the new name, earlier days still filter the edit.
    latest = aliases(db, "2026-12-15")
    assert latest and seat_registry.aliases_for_day(latest, DAY) == []
    prior_flows = []
    original = capital_camps.stock_flows

    def capture(stocks):
        flows = original(stocks)
        prior_flows.append(flows[SYM]["net"]["HOT_HIGH"])
        return flows

    monkeypatch.setattr(capital_camps, "stock_flows", capture)
    camps = offline(db, DAY)["capital_camps"]
    assert camps["camps"][2]["net_yi"] == 0 and not camps["resonance_locks"]
    assert prior_flows == [0, 0]
    assert camps["multi_day_accumulations"][0]["cum_net_yi"] == 1.17


def test_later_deactivation_still_blocks_a_previously_archived_tag(db, monkeypatch):
    summary(db)
    seat(db, BRANCH, .41)
    db.execute("UPDATE intel_lhb_seats SET hot_money_tag='样本游资'")
    alias(db, monkeypatch, 1, BRANCH)
    assert offline(db, DAY)["capital_camps"]["camps"][2]["net_yi"] == .41
    alias(db, monkeypatch, 15, BRANCH, active=False)
    # S50 records when deactivation took effect. S49 snapshots have only the current flag.
    assert offline(db, DAY)["capital_camps"]["camps"][2]["net_yi"] == .41
    assert not aliases(db, "2026-12-15")
    db.execute("DELETE FROM platform_settings WHERE setting_key=?", [seat_revisions.KEY])
    assert aliases(db, DAY) == []
    rows = aliases(db, DAY, active_only=False)
    assert rows and not rows[0]["is_active"]
    assert seat_registry.aliases_for_day(rows, DAY) == rows
    assert offline(db, DAY)["capital_camps"]["camps"][2]["net_yi"] == 0


def test_empty_dated_registry_does_not_restore_undated_defaults(db, monkeypatch):
    assert aliases(db, DAY) == []
    alias(db, monkeypatch, 15, BUILTIN)
    assert aliases(db, DAY) == []
    stock = dict(symbol=SYM, tradedate=DAY, name="样本", lhb_buy=41_000_000)
    row = dict(symbol=SYM, tradedate=DAY, side=0, seat_idx=1, seat_name=BUILTIN, buy=41_000_000)
    assert archive(db, monkeypatch, [stock], [row]) == 1
    assert db.fetch_scalar("SELECT hot_money_tag FROM intel_lhb_seats") == ""
    seat_history_sync.repair_and_retag_local_lhb_seats(db)
    assert db.fetch_scalar("SELECT hot_money_tag FROM intel_lhb_seats") == ""
    assert offline(db, DAY)["capital_camps"]["camps"][2]["net_yi"] == 0


def test_alias_update_cutoff_in_sql_and_iso_strings(db, monkeypatch):
    alias(db, monkeypatch, 1, BRANCH)
    for stamp, visible in ((None, True), ("2026-12-14T15:59:59.999999", True), ("2026-12-14T16:00:00", False)):
        db.execute("UPDATE lhb_seat_aliases SET updated_at=?", [stamp])
        raw = [{"created_at": "2026-12-14T00:00:00", "updated_at": stamp, "is_active": True}]
        assert bool(seat_registry.aliases_for_day(raw, DAY)) == visible
        assert bool(seat_registry.list_seat_aliases(db, as_of=DAY)) == visible


def test_unrelated_future_alias_leaves_empty_registry_and_history_identical(db, monkeypatch):
    summary(db)
    seat(db, buy=.39)
    seat(db, BUILTIN, .41, idx=2)
    before = review_metadata(db, DAY)
    assert before.aliases_available and before.alias_rows == []
    original = offline(db, DAY)["capital_camps"]
    assert not original["resonance_locks"] and original["camps"][2]["net_yi"] == 0
    alias(db, monkeypatch, 15, "无关东路营业部")
    assert review_metadata(db, DAY) == before
    assert offline(db, DAY)["capital_camps"] == original


def test_registry_failure_disables_all_trader_fallbacks_but_keeps_structural_roles():
    names = ["机构专用", "深股通专用", "东方财富证券拉萨团结路营业部", "量化专用", BRANCH, BUILTIN]
    rows = [dict(symbol=SYM, seat_idx=i, seat_name=name, buy=41_000_000, side=0, hot_money_tag="已停用")
            for i, name in enumerate(names, 1)]
    detail = _build_dragon_tiger_section(
        DAY, [], rows, [("星辰测试路", "在线游资", "")], {}, [], aliases_available=False, untrimmed=True,
    )
    roles = {r["seat_name"]: r["role_type"] for r in detail["listed_stocks"][0]["buy_seats"]}
    assert roles == dict(zip(names, ["INST", "NORTH", "LASA", "QUANT", "NORMAL", "NORMAL"], strict=True))


@pytest.mark.parametrize("disabled", [False, True])
def test_registry_outage_blocks_archived_tags_across_three_sessions_and_recovers(db, monkeypatch, disabled):
    summary(db)
    for day in (DAY, "2026-12-11", "2026-12-10"):
        seat(db, buy=.39, day=day)
        seat(db, BRANCH, .41, idx=2, day=day)
    complete_archive(db, SYM, (DAY, "2026-12-11", "2026-12-10"))
    db.execute("UPDATE intel_lhb_seats SET hot_money_tag='历史游资' WHERE seat_idx=2")
    if disabled:
        alias(db, monkeypatch, 1, BRANCH)
        alias(db, monkeypatch, 2, BRANCH, active=False)  # Already disabled for all three sessions.
    before = review_metadata(db, DAY)
    normal = offline(db, DAY)["capital_camps"]
    assert normal["camps"][2]["net_yi"] == (0 if disabled else .41)
    read = db.fetchall_dicts
    original = capital_camps.stock_flows
    previous = []

    def capture(stocks):
        flows = original(stocks)
        previous.append(flows[SYM]["net"]["HOT_HIGH"])
        return flows

    def fail(sql, params=None):
        if "lhb_seat_aliases" in sql:
            raise TimeoutError
        return read(sql, params)

    with monkeypatch.context() as error:
        error.setattr(db, "fetchall_dicts", fail)
        error.setattr(capital_camps, "stock_flows", capture)
        degraded = review_metadata(db, DAY)
        assert not degraded.aliases_available and degraded.versions_available
        assert degraded.alias_rows == [] and degraded.fingerprint != before.fingerprint
        camps = offline(db, DAY)["capital_camps"]
        assert camps["camps"][2]["net_yi"] == 0 and not camps["resonance_locks"]
        assert previous == [0, 0] and camps["multi_day_accumulations"] == []
        assert normal["multi_day_accumulations"][0]["cum_net_yi"] == 1.17
    assert offline(db, DAY)["capital_camps"] == normal


@pytest.mark.parametrize("table", ["lhb_seat_aliases", "strategy_versions"])
def test_metadata_timeout_never_reads_or_populates_either_cache(db, monkeypatch, table):
    from app.infra.snapshot_cache import clear_snapshot_caches

    summary(db)
    seat(db, BRANCH, .41)
    db.execute("UPDATE intel_lhb_seats SET hot_money_tag='历史游资'")
    runtime = Mock()
    runtime.get_json.return_value = None
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(service, "_query", lambda *a: [{"tradedate": DAY}] if a[2] == "emoindic_daily" else [])
    monkeypatch.setattr(service, "_fetch_theme_window_10d", lambda **_: {})
    monkeypatch.setattr(service, "get_redis_runtime", lambda _: runtime)
    clear_snapshot_caches()
    before = review_metadata(db, DAY)
    read = db.fetchall_dicts

    def online():
        return service.get_hotmoney_panoramic_review(db, DAY, Settings())["capital_camps"]["camps"][2]["net_yi"]

    def timeout(sql, params=None):
        if table in sql:
            raise TimeoutError
        return read(sql, params)

    assert online() == .41
    runtime.set_json.assert_called_once()
    runtime.reset_mock()
    with monkeypatch.context() as error:
        error.setattr(db, "fetchall_dicts", timeout)
        cache = Mock(wraps=service.snapshot_cache)
        error.setattr(service, "snapshot_cache", cache)
        bad = review_metadata(db, DAY)
        assert bad.aliases_available == (table != "lhb_seat_aliases")
        assert bad.versions_available == (table != "strategy_versions")
        assert bad.fingerprint != before.fingerprint
        assert online() == (0 if table == "lhb_seat_aliases" else .41)
        # Session-wide price evidence remains cacheable independently of the review.
        assert all(call.args[1] != "panoramic" for call in cache.call_args_list)
        runtime.get_json.assert_not_called()
        runtime.set_json.assert_not_called()
    assert online() == .41
