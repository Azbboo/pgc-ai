"""Full selector, durable close namespace, recovery and monitor filters."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import duckdb
import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.admin.quality.sources import archives
from app.domains.cross_market import subtheme_pulse
from app.domains.market import sessions
from app.domains.screener.daily_batch import daily_batch, save_batch
from app.domains.sector import archive
from app.storage.duckdb_client import DuckDBClient
from test_cross_market_worker import Runtime

from worker import cross_market_sync as sync
from worker.ignition_latent import previous_pool

SEC = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ"]
GAS = [f"605{i:03}.SH" for i in range(10)]
SYMS = SEC + GAS + [f"606{i:03}.SH" for i in range(18)]
SQL = "SELECT level,payload FROM sector_close_archive WHERE level LIKE 'LP:%' ORDER BY level"

@pytest.fixture
def desk(tmp_path, monkeypatch, request):
    day = getattr(request, "param", "2026-12-28")
    dates = sessions.recent_sessions(day, 22)
    at = datetime.fromisoformat(day + "T17:30:00").replace(tzinfo=sessions.CN)
    morning = datetime.combine(sessions.domestic_day(at.date()), at.time().replace(hour=9, minute=35), sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    db = DuckDBClient(tmp_path / "latent.db", DEFAULT_SCHEMA_PATH)
    db.execute("""INSERT INTO screener_daily_snapshot
       (trade_date,symbol,name,open,high,low,prev_close,close,vol,amount_yi,pct_chg)
       SELECT d,s,'样本',10,10.1,9.8,10,10,100,1,0 FROM unnest(?::DATE[]) t(d), unnest(?::VARCHAR[]) u(s)""",
               [dates[:-1], SYMS])
    for table, field, value in [("daily_valuation", "circ_mv_yi", 20), ("stock_capital_flow_daily", "main_net_yi", 0.1)]:
        db.execute(f"INSERT INTO {table}(trade_date,symbol,{field}) SELECT ?,unnest(?::VARCHAR[]),?", [day, SYMS, value])
    db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
                  SELECT ?,'CONCEPT','gas','燃气轮机',unnest(?::VARCHAR[])""", [day, GAS])
    db.executemany("""INSERT INTO sector_universe_daily(trade_date,level,sector_code,sector_name,parent_sector_id,
                member_count,avg_pct,rs_1d_pct,rs_20d_pct,red_ratio_pct,mf_net_yi,vol_ratio_5d)
                VALUES (?,'CONCEPT','gas','燃气轮机','lag1-v1:',10,3,3,18,80,1,1.3)""",
                   [(d,) for d in dates[-2:]])
    rt = Runtime()
    monkeypatch.setattr(sync, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(sync, "sync_subtheme_kpl_members", Mock(return_value=1))
    monkeypatch.setattr(sync, "MeoZAdapter", Mock())
    key = "pgc:cross_market:latent_pool:" + day
    scheduler = sync.CrossMarketSync(db, Settings(_env_file=None))

    def quotes(symbols=SYMS, strong=True):
        observations = []
        for sym in symbols:
            hot = sym in GAS or (strong and sym in SEC)
            observations.append(dict(symbol=sym, name="样本", trade_date=day, open=10, high=10.4,
                                     low=9.8, pre_close=10, close=10.3 if hot else 10, vol=130 if hot else 100,
                                     amount=1e8, pct_chg=3 if hot else 0))
        return observations

    def receipt(symbols=SYMS, minute=5, strong=True):
        observations = quotes(symbols, strong)
        start = at.replace(hour=15, minute=minute)
        rid = save_batch(db, daily_batch(day, observations), started=start.timestamp(),
                         received=start.timestamp(), is_close=True)
        rt.cache["pgc:screener:last_sync:" + day] = dict(
            trade_date=day, verified_symbols=sorted(symbols), ts=start.timestamp(), is_closed_final=True,
            receipt_id=rid, receipt_count=db.fetch_scalar("SELECT count(*) FROM market_feed_receipts"),
            quotes_observed_at=start.astimezone(UTC).isoformat(), accepted=len(symbols),
        )

    receipt()
    yield SimpleNamespace(db=db, at=at, rt=rt, key=key, day=day, morning=morning, scheduler=scheduler, receipt=receipt, quotes=quotes)
    db.close()

@pytest.mark.parametrize("desk", ["2026-12-18", "2026-02-13"], indirect=True)
def test_mixed_recovery_after_holiday_and_cache_loss(desk):
    d = desk
    pulses = subtheme_pulse.compute_pulses(d.db, d.day, cutoff_cn=d.at)
    selected = subtheme_pulse.latent_directions(d.db, d.day, pulses, d.at)
    assert [len(r["picks"]) for r in selected] == [3, 2]
    d.rt.set_json = Mock(wraps=d.rt.set_json)
    d.scheduler._refresh(d.at)
    d.rt.set_json.assert_called_once_with(d.key, selected, ttl_seconds=1209600, shared=True)
    assert len(d.db.fetchall_tuples(SQL)) == 1
    d.db.execute("DELETE FROM sector_member_map")
    d.db.execute("DELETE FROM stock_directory")
    d.db.close()
    reboot = DuckDBClient(d.db.db_path, DEFAULT_SCHEMA_PATH)
    try:
        for value in (None, [], [1], selected[:1]):
            d.rt.cache[d.key] = value
            assert previous_pool(reboot, d.rt, d.morning) == selected
        assert d.morning.day == (24 if d.at.month == 2 else 21)
    finally:
        reboot.close()

@pytest.mark.parametrize("kind", ["dynamic", "curated", "no_picks", "empty"])
def test_direction_contract_and_valid_empty(desk, kind):
    d = desk
    if kind in ("dynamic", "empty"):
        d.receipt(strong=False)
    if kind in ("curated", "empty"):
        d.db.execute("UPDATE sector_universe_daily SET avg_pct=0,rs_1d_pct=0")
    if kind == "no_picks":
        d.db.execute("UPDATE daily_valuation SET circ_mv_yi=1")
    d.scheduler._refresh(d.at)
    versions = d.db.fetchall_tuples(SQL)
    assert len(versions) == 1
    payload = json.loads(versions[0][1])
    assert payload["directions"] == d.rt.cache[d.key]
    assert payload["pool_status"] == ("valid_empty" if kind in ("empty", "no_picks") else "ok")
    d.rt.cache[d.key] = [dict(code="bad", name="bad", members=SEC, picks=[dict(symbol=SEC[0])])]
    active = previous_pool(d.db, d.rt, d.morning)
    if kind in ("empty", "no_picks"):
        assert not active
        assert bool(payload["directions"]) == (kind == "no_picks")
    else:
        assert [r["source"] for r in active] == ["DYNAMIC_CONCEPT" if kind == "dynamic" else "SUBTHEME_18"]
        assert set(active[0]["members"]) == set(GAS if kind == "dynamic" else SEC)
    groups = d.db.fetchall_tuples("SELECT top_members_json FROM subtheme_daily_pulse WHERE trade_date=?", [d.day])
    assert len(groups) == 18
    for (group,) in groups:
        for r in json.loads(group):
            assert {"symbol", "name", "pct_chg", "amount_yi"} <= r.keys()
            assert r.keys() <= {"symbol", "name", "pct_chg", "amount_yi", "latent_selected",
                                "latent_score", "latent_wave", "latent_reason"}

def reject_archive(d, monkeypatch):
    execute = d.db.execute
    def reject(sql, params=None):
        if "INSERT INTO sector_close_archive" in sql:
            raise RuntimeError("archive")
        execute(sql, params)

    with monkeypatch.context() as patch:
        patch.setattr(d.db, "execute", reject)
        with pytest.raises(RuntimeError, match="archive"):
            d.scheduler._refresh(d.at)

def test_version_retry_rollback_and_corruption(desk, monkeypatch, caplog):
    d, write = desk, desk.rt.set_json
    d.rt.cache.clear()
    d.rt.set_json = Mock(return_value=False)
    d.scheduler._refresh(d.at)
    versions = d.db.fetchall_tuples(SQL)
    assert len(versions) == 1 and d.key not in d.rt.cache
    assert "latent" in caplog.text.lower()
    d.rt.set_json = write
    d.scheduler._refresh(d.at)
    assert d.db.fetchall_tuples(SQL) == versions and d.rt.cache[d.key]
    rows = d.db.fetchall_tuples("SELECT * FROM subtheme_daily_pulse ORDER BY 1,2")
    d.receipt(strong=False)
    reject_archive(d, monkeypatch)
    assert d.db.fetchall_tuples("SELECT * FROM subtheme_daily_pulse ORDER BY 1,2") == rows
    assert d.db.fetchall_tuples(SQL) == versions
    d.scheduler._refresh(d.at)
    versions = d.db.fetchall_tuples(SQL)
    assert [v[0] for v in versions] == ["LP:000001", "LP:000002"]
    assert previous_pool(d.db, d.rt, d.morning) == d.rt.cache[d.key]
    for expr in ("ruleset='wrong'", "payload='{}', ruleset='latent_pool_v1'"):
        caplog.clear()
        d.db.execute(f"UPDATE sector_close_archive SET {expr} WHERE level='LP:000002'")
        assert not previous_pool(d.db, d.rt, d.morning)
        assert "latent" in caplog.text.lower()

@pytest.mark.parametrize("reason", ["early", "partial", "zero", "missing", "unrelated", "changed", "tomorrow", "weekend"])
def test_no_legacy_revival_after_cutover(desk, reason, monkeypatch):
    d = desk
    if reason == "early":
        d.receipt(minute=4)
    if reason == "partial":
        d.receipt(symbols=SEC)
    if reason == "zero":
        d.receipt(symbols=[])
    if reason == "missing":
        d.db.execute("DELETE FROM daily_valuation")
    if reason == "unrelated":
        d.db.execute("DELETE FROM daily_valuation WHERE symbol IN (SELECT unnest(?::VARCHAR[]))", [SEC + GAS])
    if reason in ("tomorrow", "changed"):
        refresh = sync.refresh_pulses

        def race(*args, **kwargs):
            result = refresh(*args, **kwargs)
            if reason == "tomorrow":
                monkeypatch.setattr(sessions, "now_cn", lambda: d.morning)
            else:
                d.db.execute("UPDATE daily_valuation SET circ_mv_yi=1")
            return result

        monkeypatch.setattr(sync, "refresh_pulses", race)
    at = d.at if reason != "weekend" else d.at + timedelta(days=5)
    d.scheduler._refresh(at)
    assert not d.db.fetchall_tuples(SQL) and d.key not in d.rt.cache
    d.rt.cache[d.key] = [dict(code="bad", name="bad", members=SEC, picks=[dict(symbol=SEC[0])])]
    assert not previous_pool(d.db, d.rt, d.morning)
    d.rt.cache.pop(d.key)
    assert not previous_pool(d.db, d.rt, d.morning)

@pytest.mark.parametrize("main_first", [True, False])
def test_main_archive_both_orders(desk, monkeypatch, main_first):
    d = desk
    monkeypatch.setattr("app.domains.sector.inputs._load_sector_inputs_from_db", lambda *a, **kw: {"dates": [d.day]})
    monkeypatch.setattr(archive, "_capture_universe", lambda *a: {"stocks": {}})
    monkeypatch.setattr(archive, "close_facts", lambda *a, **kw: {"x": {"score": 1}})
    monkeypatch.setattr(archive, "imported_returns", Mock(return_value=None))
    monkeypatch.setattr(archive, "style_at_close", Mock(return_value=None))
    if main_first:
        assert archive.capture_close(d.db, d.at, set(SYMS)) == 3
    d.scheduler._refresh(d.at)
    assert len(d.db.fetchall_tuples(SQL)) == 1
    assert not archive.read_closes(d.db, d.day, d.day, "LP:000001")
    if not main_first:
        check = archives(SimpleNamespace(clock=d.at, db=d.db, tables={"sector_close_archive"}))
        assert "主线" in check.examples[0].note
        assert archive.capture_close(d.db, d.at, set(SYMS)) == 3
    assert archive.read_closes(d.db, d.day, d.day, "CONCEPT")[d.day]["x"] == {"score": 1}
    assert not archive.capture_close(d.db, d.at, set(SYMS))

def test_quality_empty_then_pool_then_real_concept(desk):
    from app.domains.admin.quality.local import Context

    d, context = desk, Context.read(desk.db, desk.at)

    def missing():
        try:
            check = archives(context)
        except duckdb.ConversionException as exc:
            pytest.fail(f"Archive coverage must accept nonempty JSON rows: {exc}")
        return next((e.note for e in check.examples if e.label == d.day), "")

    assert "主线" in missing()
    stamp = d.at.astimezone(UTC).replace(tzinfo=None)
    insert = "INSERT INTO sector_close_archive VALUES (?,?,?,?,?)"
    d.db.execute(insert, [d.day, "LP:000001", "latent_pool_v1", '{"directions":[]}', stamp])
    assert "主线" in missing()
    # Even a mislabeled LP must never satisfy the coverage rule.
    d.db.execute("UPDATE sector_close_archive SET ruleset=?", [archive.RULESET])
    assert "主线" in missing()
    d.db.execute(insert, [d.day, "CONCEPT", archive.RULESET, '{"gas":{"score":80}}', stamp])
    assert "主线" not in missing() and "策略" in missing()

@pytest.mark.parametrize("desk", ["2027-01-08"], indirect=True)
def test_failed_first_version_and_saturday_recompute_do_not_create_authority(desk, monkeypatch):
    d = desk
    reject_archive(d, monkeypatch)
    assert not d.db.fetchall_tuples(SQL) and d.key not in d.rt.cache
    saturday = d.at + timedelta(days=1)
    monkeypatch.setattr(sessions, "now_cn", lambda: saturday)
    d.scheduler._refresh(saturday)
    assert d.db.fetch_scalar("SELECT count(*) FROM subtheme_daily_pulse WHERE trade_date=?", [d.day]) == 18
    assert not d.db.fetchall_tuples(SQL) and not previous_pool(d.db, d.rt, d.morning)

@pytest.mark.parametrize("desk", ["2026-12-18"], indirect=True)
def test_legacy_malformed_cache_does_not_hide_marked_members(desk):
    d = desk
    subtheme_pulse.refresh_pulses(d.db, d.day, cutoff_cn=d.at)
    d.rt.cache[d.key] = [{"code": 2, "picks": "malformed"}]
    recovered = previous_pool(d.db, d.rt, d.morning)
    assert recovered and len(recovered[0]["picks"]) == 3
    assert set(recovered[0]["members"]) == set(SEC)
    d.rt.cache[d.key] = []
    assert not previous_pool(d.db, d.rt, d.morning)

def test_r1_08_partial_first_close_is_not_complete(desk):
    d = desk
    d.db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [d.day])
    d.db.execute("DELETE FROM market_feed_receipts")
    rows = [dict(symbol=s, name="样本", trade_date=d.day, open=10, high=10.4, low=9.8, pre_close=10,
                 close=0 if s in GAS+SEC else 10, vol=100, amount=1e8, pct_chg=0) for s in SYMS]
    start = d.at.replace(hour=15, minute=6).timestamp()
    save_batch(d.db, daily_batch(d.day, rows), started=start, received=start, is_close=True)
    assert d.db.fetchall_tuples("SELECT submitted,accepted,rejected FROM market_feed_receipts") == [(32, 18, 14)]
    d.scheduler._refresh(d.at)
    assert not d.db.fetchall_tuples(SQL) and d.key not in d.rt.cache
    d.receipt(minute=7)
    d.scheduler._refresh(d.at)
    assert len(d.db.fetchall_tuples(SQL)) == 1 and previous_pool(d.db, d.rt, d.morning)

@pytest.mark.parametrize("gap", ["valuation", "flow", "invalid_flow", "member_map", "short_map"])
def test_r1_09_incomplete_sources_keep_last_pool(desk, gap):
    d = desk
    if gap in ("member_map", "short_map"):
        d.receipt(strong=False)
    if gap == "valuation":
        d.db.execute("UPDATE daily_valuation SET circ_mv_yi=1 WHERE symbol IN (?,?)", [SEC[0], GAS[0]])
    d.scheduler._refresh(d.at)
    versions, saved = d.db.fetchall_tuples(SQL), d.rt.cache[d.key]
    assert sum(len(r["picks"]) for r in saved) == (3 if "map" in gap else 5)
    if gap in ("valuation", "flow"):
        table = "daily_valuation" if gap == "valuation" else "stock_capital_flow_daily"
        d.db.execute(f"DELETE FROM {table} WHERE symbol NOT IN (?,?)", [SEC[0], GAS[0]])
    if gap == "invalid_flow":
        d.db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=999")
    if gap == "member_map":
        d.db.execute("UPDATE sector_member_map SET sector_code='unrelated'")
    if gap == "short_map":
        d.db.execute("DELETE FROM sector_member_map WHERE symbol<>?", [GAS[0]])
    d.rt.set_json = Mock(wraps=d.rt.set_json)
    d.scheduler._refresh(d.at)
    assert d.db.fetchall_tuples(SQL) == versions
    d.rt.set_json.assert_not_called()
    assert previous_pool(d.db, d.rt, d.morning) == saved
    if gap == "valuation":
        d.db.execute("""INSERT INTO daily_valuation(trade_date,symbol,circ_mv_yi)
            SELECT ?,unnest(?::VARCHAR[]),1""", [d.day, [s for s in SYMS if s not in (SEC[0], GAS[0])]])
        d.scheduler._refresh(d.at)
        assert json.loads(d.db.fetchall_tuples(SQL)[-1][1])["pool_status"] == "valid_empty"

@pytest.mark.parametrize("source", ["same", "peer", "generation_only"])
def test_r1_10_intel_changed_at_same_cutoff_during_refresh(desk, monkeypatch, source):
    from app.infra.oltp_store import DualLayerStorageClient

    peer = source == "peer"

    d = desk
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    mixed = d.scheduler.db = DualLayerStorageClient(d.db, store)
    writer = DualLayerStorageClient(d.db, store) if peer else mixed
    ts = d.at.astimezone(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    if source == "generation_only":
        ts += timedelta(seconds=2)
    refresh = sync.refresh_pulses

    def update(*args, **kwargs):
        data = refresh(*args, **kwargs)
        if kwargs.get("commit", True):
            return data
        generation = d.db.publish_generation
        with writer.oltp_transaction() as tx:
            tx.execute("""INSERT INTO intel_raw_items(item_id,trade_date,title,content_hash,created_at,materiality_passed)
                VALUES('n',?, '网络安全', 'news', ?,true)""", [d.day, ts])
            tx.execute("INSERT INTO intel_release_times VALUES ('n','news',?,?)", [ts, ts])
        assert mixed.oltp_write_gen == int(not peer)
        assert d.db.publish_generation == generation
        return data

    try:
        query = """SELECT catalyst_cnt_72h,early_ignition_score FROM subtheme_daily_pulse
                   WHERE trade_date=? AND subtheme_code='SUB:CYBERSEC'"""
        with monkeypatch.context() as patch:
            patch.setattr(sync, "refresh_pulses", update)
            d.scheduler._refresh(d.at)
        assert d.db.fetchall_tuples(query, [d.day]) == []
        assert not d.db.fetchall_tuples(SQL) and d.key not in d.rt.cache
        d.scheduler._refresh(d.at)
        assert d.db.fetchall_tuples(query, [d.day]) == ([(0, 60)] if source == "generation_only" else [(1, 70)])
        assert len(d.db.fetchall_tuples(SQL)) == 1 and d.rt.cache[d.key]
    finally:
        store.close()

@pytest.mark.parametrize("rejected", [0, 1, 2])
def test_r2_00_close_with_halts_and_rare_rejections(desk, rejected):
    d = desk
    rows = [dict(symbol=f"607{i:03}.SH", name="常态", trade_date=d.day, close=10, open=10, high=10,
                 low=10, pre_close=10, vol=100, amount=1e8) for i in range(400)]
    for row in rows[:10]:
        row.update(open=0, high=0, low=0, vol=0, amount=0)
    rows[10].update(vol=0, amount=0)
    for i in range(rejected):
        rows[-1-i].update(close=0)
    rows.extend(dict(rows[11], symbol=s) for s in SYMS)

    def close():
        ts = d.at.timestamp()
        save_batch(d.db, daily_batch(d.day, rows), started=ts, received=ts, is_close=True)
        d.scheduler._refresh(d.at)

    close()
    assert len(d.db.fetchall_tuples(SQL)) == 1 and d.key in d.rt.cache
    d.rt.cache.clear()
    rows[11].update(open=0)
    close()
    assert d.key not in d.rt.cache
    rows[11].update(open=10)
    rows[20].update(close=0)
    rows[21].update(close=0)
    rows[22].update(close=0)
    close()
    assert d.key not in d.rt.cache

def add_concepts(d, pools, with_data):
    for i, symbols in enumerate(pools):
        code = f"other_{i}"
        d.db.execute("""INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
                   SELECT ?,'CONCEPT',?,'精密机床',unnest(?::VARCHAR[])""", [d.day, code, symbols])
        d.db.execute("""INSERT INTO sector_universe_daily(trade_date,level,sector_code,sector_name,parent_sector_id,
                 member_count) SELECT trade_date,'CONCEPT',?,'精密机床','lag1-v1:',?
                 FROM sector_universe_daily WHERE sector_code='gas'""", [code, len(symbols)])
    for table, col in [("daily_valuation", "circ_mv_yi"), ("stock_capital_flow_daily", "main_net_yi")]:
        d.db.execute(f"INSERT INTO {table}(trade_date,symbol,{col}) SELECT ?,unnest(?::VARCHAR[]),1",
                     [d.day, with_data])

def test_r2_00_bj_and_sparse_mainland_feed(desk):
    d, bj = desk, [f"920{i:03}.BJ" for i in range(357)]
    mainland = [f"607{i:03}.SH" for i in range(100)]
    d.receipt(SYMS + bj + mainland)
    add_concepts(d, [bj[:180], bj[180:], mainland], mainland[1:])
    d.scheduler._refresh(d.at)
    assert previous_pool(d.db, d.rt, d.morning)
    d.rt.cache.clear()
    d.db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=999 WHERE symbol=?", [mainland[1]])
    d.scheduler._refresh(d.at)
    assert d.key not in d.rt.cache
    d.db.execute("DELETE FROM stock_capital_flow_daily WHERE symbol IN (SELECT unnest(?::VARCHAR[]))", [mainland[:5]])
    d.scheduler._refresh(d.at)
    assert d.key not in d.rt.cache

@pytest.mark.parametrize("gap", ["D1", "D3", "factor", "prev_close", "high"])
def test_r2_09_continuous_history(desk, gap):
    d = desk
    d.scheduler._refresh(d.at)
    saved = d.db.fetchall_tuples(SQL)
    assert len(saved) == 1
    d.rt.set_json = Mock(wraps=d.rt.set_json)
    date = sessions.recent_sessions(d.day, 20)[-4 if gap == "D3" else -2]
    where = " WHERE trade_date=? AND symbol IN (SELECT unnest(?::VARCHAR[]))"
    action = {"factor": "adj_factor=NULL", "prev_close": "prev_close=0", "high": "high=0"}.get(gap)
    stmt = f"UPDATE screener_daily_snapshot SET {action}" if action else "DELETE FROM screener_daily_snapshot"
    d.db.execute(stmt + where, [date, SEC + GAS])
    d.scheduler._refresh(d.at)
    assert d.db.fetchall_tuples(SQL) == saved
    d.rt.set_json.assert_not_called()
    if gap == "factor":
        d.db.execute("""INSERT INTO stock_adj_factors(trade_date,symbol,adj_factor)
                     SELECT ?,unnest(?::VARCHAR[]),1""", [date, SEC + GAS])
        d.scheduler._refresh(d.at)
        d.rt.set_json.assert_called_once()

@pytest.mark.parametrize("flag", ["is_st_official", "is_suspended"])
def test_r2_12_new_risk_exclusion_updates_pool(desk, flag):
    d = desk
    d.scheduler._refresh(d.at)

    def picks():
        return [p["symbol"] for r in previous_pool(d.db, d.rt, d.morning) for p in r["picks"]]

    assert GAS[0] in picks()
    d.db.execute(f"INSERT INTO stock_fundamental_risk(as_of_date,symbol,{flag}) VALUES (?,?,true)", [d.day, GAS[0]])
    d.scheduler._refresh(d.at)
    assert len(d.db.fetchall_tuples(SQL)) == 2 and GAS[0] not in picks() and GAS[2] in picks()
    assert d.rt.cache[d.key] == previous_pool(d.db, d.rt, d.morning)

@pytest.mark.parametrize("case", ["retained", "moved", "missing", "history", "calendar", "price", "mixed", "unit"])
def test_r3_03_04_05_unverified_bars(desk, case):
    d = desk
    if case == "retained":
        d.receipt(strong=False)
    d.scheduler._refresh(d.at)
    original, cache = d.db.fetchall_tuples(SQL), d.rt.cache[d.key]
    assert len(original) == 1 and [len(r["picks"]) for r in cache] == ([3] if case == "retained" else [3, 2])
    d.rt.set_json = Mock(wraps=d.rt.set_json)
    prior = sessions.recent_sessions(d.day, 2)[0]
    if case in ("retained", "missing", "moved"):
        rows = d.quotes(SYMS + [f"607{i:03}.SH" for i in range(168)])
        ts = d.at.replace(hour=10, minute=30).timestamp()
        save_batch(d.db, daily_batch(d.day, rows), started=ts, received=ts, is_close=False)
        row = next(r for r in rows if r["symbol"] == GAS[0])
        if case == "retained":
            row["close"] = 0
        else:
            for k in ("open", "high", "low", "vol", "amount"):
                row[k] = 0 if case == "moved" else None
        ts = d.at.replace(hour=15, minute=6).timestamp()
        save_batch(d.db, daily_batch(d.day, rows), started=ts, received=ts, is_close=True)
    elif case == "calendar":
        d.db.execute("INSERT INTO screener_daily_snapshot SELECT '2026-12-27',* EXCLUDE(trade_date) "
                     "FROM screener_daily_snapshot WHERE symbol=? AND trade_date=?", [SYMS[-1], prior])
    elif case in ("mixed", "unit"):
        d.db.execute("UPDATE screener_daily_snapshot SET adj_factor=2 WHERE symbol=?", [GAS[0]])
        if case == "mixed":
            d.db.execute("INSERT INTO stock_adj_factors(trade_date,symbol,adj_factor) VALUES(?,?,2)", [prior, GAS[0]])
        else:
            d.db.execute("UPDATE screener_daily_snapshot SET adj_factor=1 WHERE trade_date=? AND symbol=?", [prior, GAS[0]])
    else:
        edit = "prev_close=9" if case == "price" else "vol=0,amount_yi=0,open=0,high=0,low=0,close=10.3,pct_chg=3"
        d.db.execute(f"UPDATE screener_daily_snapshot SET {edit} WHERE trade_date=? AND symbol=?", [prior, GAS[0]])
    d.scheduler._refresh(d.at)
    assert d.db.fetchall_tuples(SQL) == original and previous_pool(d.db, d.rt, d.morning) == cache
    d.rt.set_json.assert_not_called()

@pytest.mark.parametrize("first", [False, True])
def test_r3_06_missing_decisive_flow(desk, first):
    d, others = desk, [f"607{i:03}.SH" for i in range(36)]
    d.receipt(SYMS + others, strong=False)
    add_concepts(d, [others], others)
    d.db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=0 WHERE symbol IN (SELECT unnest(?::VARCHAR[]))", [GAS[1:]])
    if not first:
        d.scheduler._refresh(d.at)
        assert d.rt.cache[d.key][0]["picks"][0]["symbol"] == GAS[0]
    saved = d.db.fetchall_tuples(SQL)
    d.db.execute("DELETE FROM stock_capital_flow_daily WHERE symbol=?", [GAS[0]])
    d.scheduler._refresh(d.at)
    assert d.db.fetchall_tuples(SQL) == saved and (first or d.rt.cache[d.key][0]["picks"])
    d.db.execute("INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,0.1)", [d.day, GAS[0]])
    d.scheduler._refresh(d.at)
    assert len(d.db.fetchall_tuples(SQL)) == 1 and d.rt.cache[d.key][0]["picks"][0]["symbol"] == GAS[0]
