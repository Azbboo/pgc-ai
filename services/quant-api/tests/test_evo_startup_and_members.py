"""Exercise actual scheduler ticks and dated DuckDB membership, with no wall-clock sleeps."""

import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.cross_market.members import constituents
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.market import sessions
from app.domains.strategy import repository
from app.domains.strategy import verification_service as verify
from app.engines.strategy_arena import BUILTIN_UPGRADES, LIVE_STRATEGY_IDS
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-25"  # Friday
ROBOTS = "SUB:ROBOTICS"


def local(hhmm, day=DAY):
    return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=sessions.CN)


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield store
    store.close()


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        at = local("15:15")

        @classmethod
        def now(cls, tz=UTC):
            return cls.at.astimezone(tz)

    monkeypatch.setattr(verify, "datetime", Clock)
    monkeypatch.setattr(repository, "datetime", Clock)
    monkeypatch.setattr(sessions, "now_cn", lambda: Clock.at)
    monkeypatch.setattr(verify, "release_os_memory", lambda: None)
    return Clock


def drive(db, clock, monkeypatch, start, *ticks, ready=None):
    """Keep the first daily tick, even when starting after 15:25."""
    clock.at = start
    later = iter(ticks)
    scheduler = verify.StrategyEvolutionScheduler(db, Settings())
    calls = []

    def wait(seconds):
        if seconds == 3 and ready:
            clock.at = ready
        if seconds == 60:
            if (at := next(later, None)) is None:
                scheduler._stop_event.set()
            else:
                clock.at = at
        return scheduler._stop_event.is_set()

    def run(*args, **kwargs):
        assert kwargs["run_evolution"]
        calls.append(clock.at)
        return {"ok": True, "latest_trade_date": str(clock.at.date()), "verified_day": kwargs["expected_day"]}

    with monkeypatch.context() as patch:
        patch.setattr(scheduler._stop_event, "wait", wait)
        patch.setattr(verify, "sync_and_verify_strategy_arena", run)
        scheduler._run_loop()
    return calls


@pytest.mark.parametrize("wall_time", ["09:20", "10:30", "14:59", "15:14:59"])
def test_intraday_skip_then_daily_at_1525(clock, monkeypatch, caplog, wall_time):
    caplog.set_level(logging.INFO)
    db = Mock()
    morning = local(wall_time)
    daily = local("15:25")
    cleanup = Mock()
    monkeypatch.setattr(verify, "clear_bundle_cache", cleanup)
    assert drive(db, clock, monkeypatch, morning, local("15:24"), daily, local("15:26")) == [daily]
    assert not db.mock_calls and cleanup.call_count == 1
    assert any("intraday" in r.message and r.levelno == logging.INFO for r in caplog.records)


def test_unverified_close_keeps_schedule_without_double_catch_up(db, clock, monkeypatch):
    before, close, daily, late = map(local, ["09:19:59", "15:15", "15:25", "17:20"])
    assert drive(db, clock, monkeypatch, before) == [before]
    assert drive(db, clock, monkeypatch, close, daily) == [close, daily]
    assert drive(db, clock, monkeypatch, late, local("17:21")) == [late]
    assert not verify._evo_lock.locked()


def test_startup_delay_cannot_cross_intraday_protection_or_consume_1525(market, clock, monkeypatch):
    assert not drive(market, clock, monkeypatch, local("09:19:59"), ready=local("09:20:02"))
    assert not drive(market, clock, monkeypatch, local("15:14:59"), ready=local("15:15:02"))
    evolve(market)
    tick = local("15:25:02")
    assert drive(market, clock, monkeypatch, local("15:24:59"), ready=tick) == [tick]


@pytest.fixture
def market(db, clock, monkeypatch):
    db.execute(
        """INSERT INTO screener_daily_snapshot VALUES
        (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""",
        [DAY],
    )
    monkeypatch.setattr(verify, "build_attribution_and_proposal", Mock(return_value=None))
    return db


def evolve(db):
    result = verify.sync_and_verify_strategy_arena(db)
    assert result["ok"] and result["strategies_verified"] == len(LIVE_STRATEGY_IDS) == 6
    assert result["latest_trade_date"] == DAY and not verify._evo_lock.locked()


def test_post_close_whole_run_no_picks_survives_restart_and_holidays(market, clock, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    evolve(market)
    assert market.fetch_scalar("SELECT count(*) FROM strategy_daily_picks") == 0
    generation = market.snapshot_version
    assert drive(market, clock, monkeypatch, local("15:18"), local("15:25")) == [local("15:25")]
    assert not drive(market, clock, monkeypatch, local("17:00"), local("17:01"))
    assert not drive(market, clock, monkeypatch, local("10:30", "2026-12-26"))
    assert market.snapshot_version == generation
    assert any(DAY in r.message and r.levelno == logging.INFO for r in caplog.records)
    monday = local("16:00", "2026-12-28")
    assert drive(market, clock, monkeypatch, monday) == [monday]  # stale Friday snapshot
    holiday = local("16:00", "2027-01-01")
    assert drive(market, clock, monkeypatch, holiday) == [holiday]


@pytest.mark.parametrize(
    "change", ["upgrade", "missing", "reactivated", "incomplete", "new_builtin", "future"]
)
def test_version_change_or_incomplete_evidence_forces_catch_up(market, clock, monkeypatch, change):
    evolve(market)
    late = local("17:00")
    sid, vid, raw = market.fetchall_tuples(
        "SELECT strategy_id,version_id,summary_json FROM strategy_versions WHERE status='ACTIVE' ORDER BY version_id"
    )[0]
    if change == "upgrade":
        market.execute("UPDATE strategy_versions SET version_id=? WHERE version_id=?", [vid + "-new", vid])
    elif change == "missing":
        market.execute(
            "UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
            [json.dumps({"end_date": DAY}), vid],
        )
    elif change == "reactivated":
        market.execute(
            "UPDATE strategy_versions SET promoted_at='2026-12-25 08:00' WHERE version_id=?", [vid]
        )
    elif change == "incomplete":
        market.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE version_id=?", [vid])
    elif change == "new_builtin":
        monkeypatch.setitem(BUILTIN_UPGRADES, sid, {"version_tag": "next"})
    else:
        # The same stamp on every version still cannot prove a future completion.
        for row_id, summary in market.fetchall_tuples(
            "SELECT version_id,summary_json FROM strategy_versions WHERE status='ACTIVE'"
        ):
            data = json.loads(summary)
            data.setdefault("post_close_verification", {})["verified_at"] = local("18:00").isoformat()
            market.execute(
                "UPDATE strategy_versions SET summary_json=? WHERE version_id=?", [json.dumps(data), row_id]
            )
    assert json.loads(raw)["end_date"] == DAY
    assert drive(market, clock, monkeypatch, late) == [late]


def test_hydrated_close_read_via_postgres_router(market, clock, monkeypatch):
    def hydrate(*args, **kwargs):
        market.execute(
            """INSERT INTO market_feed_receipts VALUES
            ('test',?, '2026-12-25 07:15:00+00', '2026-12-25 07:15:01+00',true,1,1,0,0,0,'[]')""",
            [DAY],
        )
        clock.at = local("15:16")
        return {"synced": True, "latest_trade_date": DAY}

    monkeypatch.setattr(verify, "ensure_screener_window", hydrate)
    assert verify.sync_and_verify_strategy_arena(market, hydrate_remote=True, settings=Mock())["ok"]
    versions = repository.list_strategy_versions(market, "ACTIVE")
    assert all("post_close_verification" not in v["summary"] for v in versions)
    rows = market.fetchall_dicts("SELECT * FROM strategy_versions WHERE status='ACTIVE'")
    for row in rows[::2]:
        row["summary_json"] = json.loads(row["summary_json"])
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.fetchall.return_value = [SimpleNamespace(_mapping=r) for r in rows]
    db = DualLayerStorageClient(market, PostgresOLTPStore("", engine=engine))
    generation = db.snapshot_version
    assert not drive(db, clock, monkeypatch, local("17:00"))
    connection.execute.assert_called_once()
    assert "FROM strategy_versions" in str(connection.execute.call_args.args[0])
    engine.begin.assert_not_called()
    assert db.snapshot_version == generation
    market.execute("UPDATE market_feed_receipts SET receipt_id='revision'")
    assert drive(db, clock, monkeypatch, local("17:00")) == [local("17:00")]


@pytest.mark.parametrize("interrupt", ["promotion", "write_error"])
def test_promotion_or_interrupted_marker_commit_never_certifies_partial_batch(
    market, clock, monkeypatch, interrupt
):
    triggered = []
    if interrupt == "promotion":
        original = verify._run_track_verification

        def promote(*args, **kwargs):
            result = original(*args, **kwargs)
            if kwargs["audit_battle_plan"]:
                market.execute("""UPDATE strategy_versions SET promoted_at='2026-12-25 07:16'
                    WHERE version_id=(SELECT min(version_id) FROM strategy_versions WHERE status='ACTIVE')""")
                triggered.append("promotion")
            return result

        monkeypatch.setattr(verify, "_run_track_verification", promote)
    else:
        write = market.executemany

        def interrupt_batch(sql, rows):
            if "UPDATE strategy_versions SET summary_json" in sql:
                write(sql, rows[:1])
                triggered.append("write_error")
                raise RuntimeError("transaction interrupted")
            return write(sql, rows)

        monkeypatch.setattr(market, "executemany", interrupt_batch)
    evolve(market)
    assert triggered == [interrupt]
    summaries = market.fetchall_tuples("SELECT summary_json FROM strategy_versions WHERE status='ACTIVE'")
    assert len(summaries) == 6 and all("post_close_verification" not in json.loads(r[0]) for r in summaries)
    late = local("17:00")
    assert drive(market, clock, monkeypatch, late) == [late]


@pytest.mark.parametrize(
    "case", ["before_close", "stale_at_close", "verify_only", "failed_track", "intraday_feed", "refresh_failed"]
)
def test_unfinished_or_intraday_data_cannot_certify_close(market, clock, monkeypatch, case):
    if case == "before_close":
        clock.at = local("10:30")
        evolve(market)
    elif case == "stale_at_close":
        clock.at = local("15:14:59", "2026-12-28")
        evolve(market)
        assert not market.fetch_scalar(
            "SELECT count(*) FROM strategy_versions WHERE summary_json LIKE '%post_close_verification%'"
        )
    elif case == "verify_only":
        assert verify.sync_and_verify_strategy_arena(market, run_evolution=False)["ok"]
    elif case == "failed_track":
        monkeypatch.setattr(verify, "upsert_track_proposals", Mock(side_effect=[(0, 0), RuntimeError]))
        with pytest.raises(RuntimeError):
            evolve(market)
    elif case == "intraday_feed":
        market.execute(
            """INSERT INTO market_feed_receipts VALUES
            ('test',?, '2026-12-25 04:00:00+00', '2026-12-25 04:00:01+00',false,1,1,0,0,0,'[]')""",
            [DAY],
        )
        evolve(market)
    else:
        settings = Mock()
        settings.has_meoz_api_key.return_value = True
        monkeypatch.setattr(verify, "ensure_screener_window", Mock(return_value={"synced": False}))
        assert verify.sync_and_verify_strategy_arena(market, hydrate_remote=True, settings=settings)["ok"]
    assert not verify._evo_lock.locked()
    late = local("17:00")
    assert drive(market, clock, monkeypatch, late) == [late]


def quotes(db, rows, day=DAY):
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,vol,amount_yi,pct_chg)
        VALUES(?,?,'样本',10,11,9,10,10,100,?,?)""",
        [(day, symbol, amount, pct) for symbol, amount, pct in rows],
    )


def directory(db, symbols):
    db.executemany(
        "INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,'样本')", [(s, s[:6]) for s in symbols]
    )


def concepts(db, rows, day=DAY):
    db.executemany(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol,source)
        VALUES(?,'CONCEPT',?,?,?,'jx')""",
        [(day, label, label, sym) for sym, label in rows],
    )


def test_rank_by_activity_preserves_anchors_breaks_ties_and_ignores_future(db):
    anchors = [code + (".SH" if code.startswith("6") else ".SZ") for code in BY_CODE[ROBOTS].anchors]
    quiet = [f"{i:06}.SZ" for i in range(1, 11)]
    leaders = ["300258.SZ", "300100.SZ", "688123.SH"]
    directory(db, anchors + quiet + leaders)
    quotes(
        db, [(s, 1, 0) for s in anchors + quiet] + list(zip(leaders, [60, 50, 50], [5, 9, 7], strict=True))
    )
    concepts(db, [(s, "减速器") for s in anchors + quiet + leaders])
    db.execute("INSERT INTO theme_kpl_members VALUES (?, 'k1', ?, '人形机器人', 'kpl')", [DAY, leaders[0]])
    before = constituents(db, DAY)
    tomorrow = "2026-12-28"
    quotes(db, [(quiet[0], 100, 10), (quiet[-1], 200, 10)], tomorrow)
    concepts(db, [(s, "减速器") for s in (quiet[0], quiet[-1])], tomorrow)
    assert constituents(db, DAY) == before
    assert before[ROBOTS] == anchors + leaders + quiet[:5]
    assert constituents(db, tomorrow)[ROBOTS] == [quiet[-1], quiet[0]]
    assert not any(constituents(db, "2026-12-24").values())


def test_large_concept_union_has_one_shared_cap_and_excludes_untradable_leader(db):
    symbols = [f"60{i:04}.SH" for i in range(1320) if f"60{i:04}" not in BY_CODE[ROBOTS].anchors]
    directory(db, symbols)
    quotes(db, [(s, i + 1, 1) for i, s in enumerate(symbols)])
    concepts(db, [(s, "减速器") for s in symbols] + [(s, "电机电控") for s in symbols[::2]])
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_suspended) VALUES (?,?,TRUE)",
        [DAY, symbols[-1]],
    )
    assert constituents(db, DAY)[ROBOTS] == symbols[-2:-10:-1]


def test_18_original_scoring_concepts_and_exact_membership_aliases(db):
    original = {
        "CYBERSEC": "网络安全 数据安全 信息安全 商用密码 AI安全",
        "XINCHUANG": "信创 国产操作系统 国产数据库 基础软件",
        "AI_COMPUTE": "光模块 算力租赁 液冷服务器 CPO",
        "SEMI_EQUIP": "半导体设备 存储芯片 光刻机",
        "AI_EDGE": "消费电子 智能眼镜 AI手机",
        "ROBOTICS": "人形机器人 具身智能 减速器",
        "AERO_SPACE": "商业航天 卫星互联网 航天装备",
        "INNO_PHARMA": "创新药 减肥药 抗体药物",
        "NUCLEAR_PWR": "核电 核能 小型核反应堆",
        "SOLAR_STORAGE": "光伏逆变器 储能 固态电池",
        "METALS_GOLD": "黄金概念 铜矿 电解铝",
        "AUTO_DRIVE": "智能驾驶 车联网 车路协同",
        "QUANTUM": "量子通信 量子计算",
        "BCI_MEDTECH": "脑机接口 AI医疗",
        "CN_TECH_EXPORT": "跨境电商 出海品牌",
        "OIL_SHIPPING": "油气开采 航运 油运",
        "FINTECH_PAY": "金融科技 跨境支付 数字人民币",
        "CONSUMER_IP": "影视院线 潮玩经济 IP经济",
    }
    assert {k: t.concepts for k, t in BY_CODE.items()} == {
        "SUB:" + k: tuple(v.split()) for k, v in original.items()
    }
    labels = {
        "CYBERSEC": "VPN 网络安全",
        "XINCHUANG": "操作系统",
        "AI_COMPUTE": "光通信 光模块",
        "AI_EDGE": "端侧AI",
        "ROBOTICS": "减速器 电机电控",
        "SOLAR_STORAGE": "储能",
        "METALS_GOLD": "黄金",
        "NUCLEAR_PWR": "核电",
        "OIL_SHIPPING": "航运",
        "FINTECH_PAY": "跨境支付",
        "CONSUMER_IP": "文创产品",
    }
    expected = {k: [] for k in BY_CODE}
    pairs = [("609999.SH", "人工智能")]
    for code, names in labels.items():
        for name in names.split():
            sym = f"609{len(pairs):03}.SH"
            pairs.append((sym, name))
            expected["SUB:" + code].append(sym)
    directory(db, [s for s, _ in pairs])
    quotes(db, [(s, 1, 1) for s, _ in pairs])
    concepts(db, pairs)
    assert constituents(db, DAY) == expected
