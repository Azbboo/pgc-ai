"""Only real, newly completed snapshots can update opted-in research tasks."""

from worker.config import ensure_quant_api_importable
from worker.research_checks import evaluate_research_tracking

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH  # noqa: E402
from app.domains.account.research_notes import (  # noqa: E402
    NoteDraft,
    TrackRequest,
    create_note,
    notebook,
    set_tracking,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def test_dated_research_evidence_and_stop():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute(
        "INSERT INTO users (user_id,username,display_name,password_hash) VALUES ('a','a','a','unused')"
    )
    draft = NoteDraft(symbol="600410.SH", title="测试", thesis="测试论点", deadline="2025-02-13")
    note_id = create_note(db, "a", draft)["notes"][0]["id"]
    set_tracking(db, "a", note_id, TrackRequest(active=True))
    assert evaluate_research_tracking(db) == {"as_of": None, "updated": 0}
    sql = """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES (?, ?, '测试标的', 10, 14, 10, 11, 10, 10, 100)"""
    db.execute(sql, ["2025-02-11", "000001.SZ"])
    assert evaluate_research_tracking(db)["updated"] == 0
    assert notebook(db, "a")["notes"][0]["tracking"]["evidence"] == ""
    db.execute(sql, ["2025-02-12", "600410.SH"])
    assert evaluate_research_tracking(db)["updated"] == 1
    assert evaluate_research_tracking(db)["updated"] == 0
    track = notebook(db, "a")["notes"][0]["tracking"]
    assert track["status"] == "updated"
    assert "11.00" in track["evidence"] and "+10.00%" in track["evidence"]
    db.execute(sql, ["2025-02-13", "600410.SH"])
    assert evaluate_research_tracking(db)["updated"] == 1
    assert notebook(db, "a")["notes"][0]["tracking"]["status"] == "due"
    set_tracking(db, "a", note_id, TrackRequest(active=False))
    db.execute(sql, ["2025-02-14", "600410.SH"])
    assert evaluate_research_tracking(db)["updated"] == 0
    assert str(notebook(db, "a")["notes"][0]["tracking"]["as_of"]) == "2025-02-13"
    set_tracking(db, "a", note_id, TrackRequest(active=True))
    assert evaluate_research_tracking(db)["updated"] == 1
    assert str(notebook(db, "a")["notes"][0]["tracking"]["as_of"]) == "2025-02-14"
    db.close()


def test_invited_member_sees_worker_evidence_after_local_one_shot(tmp_path, monkeypatch):
    """Real sign-up and tracking routes, separate worker process, no shared database or live credentials."""
    import secrets
    import subprocess
    import sys
    from hashlib import sha256
    from pathlib import Path

    from app.config import Settings, get_settings
    from app.domains.admin.settings_store import set_registration_mode
    from app.routes import auth, research_notes
    from app.storage.duckdb_client import get_db
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()
    path = tmp_path / "research-sandbox.duckdb"
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    set_registration_mode(db, "invite_only")
    code = secrets.token_hex(12).upper()
    db.execute(
        """INSERT INTO redemption_codes
        (code_id, code_hash, code_prefix, code_display, code_type, batch_no, max_uses, used_count, status)
        VALUES ('check-01',?,'INV','INV***','INVITE','QA',1,0,'ACTIVE')""",
        [sha256(code.encode()).hexdigest()],
    )
    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(research_notes.router)
    app.dependency_overrides[get_db] = lambda: db
    base = "/user/research-notes"
    with TestClient(app) as client:
        signup = {"username": "member_test", "password": secrets.token_urlsafe(12)}
        assert client.post("/auth/register", json=signup).status_code == 400
        assert client.post("/auth/register", json={**signup, "invite_code": code}).status_code == 200
        created = client.post(
            base, json={"symbol": "600410.SH", "title": "当日复核", "thesis": "检查价格变化"}
        )
        assert created.status_code == 200
        note_id = created.json()["notes"][0]["id"]
        task = client.post(f"{base}/{note_id}/track", json={"active": True})
        assert task.json()["notes"][0]["tracking"]["status"] == "waiting"
        db.execute("""INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES ('2025-02-12','600410.SH','测试标的',10,14,10,11,10,10,100)""")
        db.close()
        proc = subprocess.run(
            [sys.executable, "-m", "worker.research_checks", "--local-db", str(path)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=45,
            check=True,
        )
        assert "'updated': 1" in proc.stdout
        db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
        tracking = client.get(base).json()["notes"][0]["tracking"]
        assert tracking["as_of"] == "2025-02-12"
        assert tracking["status"] == "updated"
        assert "+10.00%" in tracking["evidence"]
    db.close()


def test_worker_retains_prior_evidence_and_retries_invalid_quotes():
    from app.domains.account.research_history import history

    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute(
        "INSERT INTO users (user_id,username,display_name,password_hash) VALUES ('a','a','a','unused')"
    )
    draft = NoteDraft(symbol="600410.SH", title="测试", thesis="趋势判断", horizon="trend")
    note_id = create_note(db, "a", draft)["notes"][0]["id"]
    set_tracking(db, "a", note_id, TrackRequest(active=True))

    def latest():
        return notebook(db, "a")["notes"][0]

    assert evaluate_research_tracking(db)["updated"] == 0
    assert latest()["last_attempt"]["issue"] == "no_snapshot"
    insert = """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES (?, ?, '测试标的', 10, 14, 10, ?, ?, 10, 100)"""
    db.execute(insert, ["2025-02-10", "600410.SH", 10, 0])
    assert evaluate_research_tracking(db)["updated"] == 1
    first = latest()
    assert first["history_count"] == 1
    assert first["last_attempt"]["issue"] is None
    assert "%" not in first["tracking"]["evidence"]
    db.execute(insert, ["2025-02-11", "000001.SZ", 10, 10])
    assert evaluate_research_tracking(db)["updated"] == 0
    assert latest()["last_attempt"]["issue"] == "missing_stock"
    assert latest()["tracking"] == first["tracking"]
    db.execute(insert, ["2025-02-11", "600410.SH", float("nan"), 10])
    assert evaluate_research_tracking(db)["updated"] == 0
    assert latest()["last_attempt"]["issue"] == "invalid_close"
    assert latest()["history_count"] == 1
    db.execute("UPDATE screener_daily_snapshot SET close=11 WHERE trade_date='2025-02-11'")
    assert evaluate_research_tracking(db)["updated"] == 1
    assert latest()["history_count"] == 2
    assert latest()["last_attempt"]["issue"] is None
    assert history(db, "a", note_id, 0, 1).checks[0].close == 11
    assert history(db, "a", note_id, 1, 1).checks[0].prev_close is None
    assert history(db, "a", note_id, 1, 1).checks[0].checked_at is not None
    for price in [11, 12]:
        db.execute("UPDATE screener_daily_snapshot SET close=? WHERE trade_date='2025-02-11'", [price])
        set_tracking(db, "a", note_id, TrackRequest(active=False))
        set_tracking(db, "a", note_id, TrackRequest(active=True))
        assert evaluate_research_tracking(db)["updated"] == 1
    assert latest()["history_count"] == 3
    assert [r.close for r in history(db, "a", note_id, 0, 10).checks] == [12, 11, 10]
    db.execute(insert, ["2025-02-15", "600410.SH", 20, 12])
    assert evaluate_research_tracking(db)["updated"] == 0
    db.close()


def test_task_order_and_rejected_stale_check():
    from datetime import date

    from worker.research_checks import _pending, _write

    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute(
        "INSERT INTO users (user_id,username,display_name,password_hash) VALUES ('a','a','a','unused')"
    )
    ids = []
    for horizon, deadline in [("trend", None), ("short", None), ("trend", "2025-02-11")]:
        note = NoteDraft(symbol="600410.SH", title="样本", thesis="论点", horizon=horizon, deadline=deadline)
        note_id = create_note(db, "a", note)["notes"][0]["id"]
        ids.append(note_id)
        set_tracking(db, "a", note_id, TrackRequest(active=True))
    tasks = _pending(db, date(2025, 2, 12))
    assert [r["note_id"] for r in tasks] == ids[::-1]
    set_tracking(db, "a", ids[-1], TrackRequest(active=False))
    set_tracking(db, "a", ids[-1], TrackRequest(active=True))
    assert not _write(db, tasks[0], "track_evidence = ?", ["已过时"])
    db.execute("UPDATE users SET status='disabled' WHERE user_id='a'")
    assert not _write(db, tasks[1], "track_evidence = ?", ["未授权"])
    assert _pending(db, date(2025, 2, 12)) == []
    db.close()


def _queue_db():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute(
        """INSERT INTO users (user_id,username,display_name,password_hash)
           VALUES ('a','a','a','unused'),('b','b','b','unused')"""
    )
    return db


def _watch(db, owner, symbol, horizon="trend", deadline=None):
    draft = NoteDraft(symbol=symbol, title="核验", thesis="核对收盘", horizon=horizon, deadline=deadline)
    key = create_note(db, owner, draft)["notes"][0]["id"]
    set_tracking(db, owner, key, TrackRequest(active=True))
    return key


def _quote(db, symbol, price=10):
    db.execute(
        """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES ('2025-02-12', ?, '核验样本', 10, 14, 10, ?, 10, 0, 100)""",
        [symbol, price],
    )


def test_bounded_checks_follow_only_same_owner_unvoided_actual_inventory_then_deadlines():
    from datetime import date

    from app.domains.review.personal_trades import ChangeRequest, load_journal

    from worker.research_checks import _pending

    db = _queue_db()
    held, flat, void, paper = ["600410.SH", "600411.SH", "600412.SH", "600413.SH"]
    for symbol in [held, flat, void, paper]:
        _quote(db, symbol)

    def append(owner, revision, symbol=None, side="buy", account="actual"):
        event = (
            dict(
                kind="fill",
                symbol=symbol,
                name="测试",
                side=side,
                price=10,
                quantity=100,
                at="2025-02-10T10:10",
            )
            if symbol
            else dict(kind="void", seq=revision)
        )
        load_journal(db, owner, account, ChangeRequest(account=account, revision=revision, event=event))

    append("a", 0, held)
    append("a", 1, flat)
    append("a", 2, flat, "sell")
    append("b", 0, void)
    append("b", 1)  # Voiding b's first fill must never cancel a's first fill.
    append("b", 0, paper, account="paper")

    ordinary = [
        _watch(db, "a", flat),
        _watch(db, "b", void),
        _watch(db, "b", paper),
        _watch(db, "b", held),
    ]
    far = _watch(db, "b", held, deadline="2025-03-28")
    short = _watch(db, "a", flat, "short")
    near = _watch(db, "b", paper, deadline="2025-02-19")
    due = _watch(db, "a", flat, deadline="2025-02-12")
    important = _watch(db, "a", held)
    for expected in [important, due, near, short]:
        assert [t["note_id"] for t in _pending(db, date(2025, 2, 12), 1)] == [expected]
        assert evaluate_research_tracking(db, batch_size=1)["updated"] == 1
        assert (
            db.fetch_scalar("SELECT check_count FROM user_research_notes WHERE note_id = ?", [expected]) == 1
        )
    batch = _pending(db, date(2025, 2, 12), 2)
    assert {t["user_id"] for t in batch} == {"a", "b"}
    assert evaluate_research_tracking(db, batch_size=2)["updated"] == 2
    assert evaluate_research_tracking(db)["updated"] == len(ordinary) + 1 - 2
    assert evaluate_research_tracking(db)["updated"] == 0
    assert db.fetch_scalar("SELECT MAX(check_count) FROM user_research_notes") == 1
    assert (
        db.fetch_scalar("SELECT track_status FROM user_research_notes WHERE note_id = ?", [far]) == "updated"
    )
    db.close()


def test_single_slot_ignores_repeated_quote_gaps_and_retries_when_repaired():
    db = _queue_db()
    missing = _watch(db, "a", "600410.SH", deadline="2025-02-10")
    invalid = _watch(db, "b", "600411.SH", deadline="2025-02-11")
    ready = _watch(db, "b", "600412.SH")

    def run():
        return evaluate_research_tracking(db, batch_size=1)["updated"]

    def state(key):
        return db.fetchone_dict(
            "SELECT check_issue,check_count,track_generation FROM user_research_notes WHERE note_id = ?",
            [key],
        )

    for _ in range(3):
        assert run() == 0
    assert all(state(key)["check_issue"] == "no_snapshot" for key in (missing, invalid, ready))
    _quote(db, "600411.SH", float("inf"))
    _quote(db, "600412.SH")
    assert run() == 1
    assert state(ready)["check_count"] == 1
    assert run() == run() == 0
    assert state(missing)["check_issue"] == "missing_stock"
    assert state(invalid)["check_issue"] == "invalid_close"
    before = [state(key) for key in (missing, invalid, ready)]
    assert run() == 0
    assert [state(key) for key in (missing, invalid, ready)] == before
    db.execute("UPDATE screener_daily_snapshot SET close=11 WHERE symbol='600411.SH'")
    assert run() == 1
    assert state(invalid)["check_issue"] is None
    _quote(db, "600410.SH")
    assert run() == 1
    assert state(missing)["check_issue"] is None
    assert run() == 0
    db.close()


def test_equal_priority_rotates_owners_even_when_only_one_slot_is_available():
    db = _queue_db()
    symbol = "600410.SH"
    _quote(db, symbol)
    for _ in range(3):
        _watch(db, "a", symbol)
    _watch(db, "b", symbol)
    assert evaluate_research_tracking(db, batch_size=1)["updated"] == 1
    assert evaluate_research_tracking(db, batch_size=1)["updated"] == 1
    assert db.fetch_scalar("SELECT COUNT(DISTINCT user_id) FROM user_research_notes WHERE check_count=1") == 2
    db.close()


def test_new_evidence_is_deduped_across_periods_without_changing_the_thesis():
    from datetime import UTC, datetime, timedelta

    from worker.thesis_notices import check_releases

    db = _queue_db()
    one = _watch(db, "a", "600410.SH", "short")
    two = _watch(db, "a", "600410.SH")
    _watch(db, "b", "600411.SH")
    start = datetime(2025, 1, 3, 8, tzinfo=UTC)
    db.execute("UPDATE user_research_notes SET tracking_since='2025-01-03 08:00'")
    for hour in (7, 9, 10):
        db.execute(
            """INSERT INTO intel_raw_items(item_id,title,trade_date,symbols_json,content_hash,category)
                   VALUES (?,?,'2025-01-03','["600410"]','a','REPORT')""",
            [str(hour), f"披露{hour}"],
        )
        db.execute(
            "INSERT INTO intel_release_times VALUES (?, 'a','2025-01-03 06:00',?)",
            [str(hour), datetime(2025, 1, 3, hour)],
        )
    assert check_releases(db, start + timedelta(minutes=61)) == 1
    assert check_releases(db, start + timedelta(minutes=62)) == 0
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history WHERE user_id='a' AND hits=1") == 1
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history WHERE user_id='b'") == 0
    for note in (one, two):
        set_tracking(db, "a", note, TrackRequest(active=False))
    assert check_releases(db, start + timedelta(hours=3)) == 0
    assert db.fetch_scalar("SELECT MAX(revision) FROM user_thesis_versions") == 1
    db.close()


def test_tracking_waits_for_settlement_skips_exchange_holiday_and_suspension():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    db = _queue_db()
    symbol = "600410.SH"
    _watch(db, "a", symbol)
    sql = """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol)
            VALUES (?, ?, '核验样本', 10, 14, 10, 11, 10, 10, ?)"""
    db.execute(sql, ["2026-10-01", symbol, 20])
    db.execute(sql, ["2026-10-08", symbol, 0])
    at = datetime(2026, 10, 8, 15, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert evaluate_research_tracking(db, now_cn=at) == {"as_of": None, "updated": 0}
    assert evaluate_research_tracking(db, now_cn=at.replace(minute=5)) == {"as_of": "2026-10-08", "updated": 0}
    db.execute("UPDATE screener_daily_snapshot SET vol=120 WHERE trade_date='2026-10-08'")
    assert evaluate_research_tracking(db, now_cn=at.replace(minute=6)) == {"as_of": "2026-10-08", "updated": 1}
    db.close()
