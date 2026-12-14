"""Tests for Multi-Target Intel Follows (STOCK / SEAT / KOL), Alembic 0007, RBAC & Unread Feed."""

from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

import duckdb
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.review.seat_registry import ensure_seed_seat_aliases
from app.infra.oltp_store import OLTP_TABLES, classify_sql_layer, translate_duckdb_sql_to_postgres
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

QUANT_API_ROOT = Path(__file__).resolve().parents[1]
CN_TZ = timezone(timedelta(hours=8))


@pytest.fixture()
def follow_client(public_workspace, tmp_path: Path):
    db = DuckDBClient(tmp_path / "intel_follows.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    ensure_seed_seat_aliases(db)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def _register_and_login(client: TestClient, username: str) -> dict[str, str]:
    reg = client.post("/api/v1/auth/register", json={"username": username, "password": "password123"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_alembic_0007_and_oltp_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")

    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()

    assert "CREATE TABLE IF NOT EXISTS user_intel_follows" in up_sql
    assert "user_intel_follows" in OLTP_TABLES
    assert classify_sql_layer("SELECT * FROM user_intel_follows") == "oltp"

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0007_intel_follows:0006_lhb_seat_aliases", sql=True)
    assert "DROP TABLE IF EXISTS user_intel_follows" in buf_down.getvalue()

    pg_sql, _ = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO user_intel_follows (follow_id, user_id, target_type, target_key, target_name) "
        "VALUES (?, ?, ?, ?, ?)",
        ["f1", "u1", "STOCK", "600089.SH", "特变电工"],
    )
    assert "ON CONFLICT (follow_id) DO UPDATE SET" in pg_sql

    conn = duckdb.connect(":memory:")
    sql_txt = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
    conn.execute(sql_txt)
    conn.execute(sql_txt)
    assert "user_intel_follows" in {r[0] for r in conn.execute("SHOW TABLES").fetchall()}
    conn.close()


def test_intel_follows_requires_auth_and_enforces_user_isolation(
    follow_client: tuple[TestClient, DuckDBClient],
) -> None:
    client, _db = follow_client

    # Guest blocked with 401 across all endpoints
    assert client.get("/api/v1/intel/follows").status_code == 401
    assert client.get("/api/v1/intel/follows/feed").status_code == 401
    assert (
        client.post(
            "/api/v1/intel/follows",
            json={"target_type": "STOCK", "target_key": "600089.SH", "target_name": "特变电工"},
        ).status_code
        == 401
    )
    assert client.post("/api/v1/intel/follows/mark-read", json={}).status_code == 401

    hdr_a = _register_and_login(client, "follow_user_a")
    hdr_b = _register_and_login(client, "follow_user_b")

    res_a = client.post(
        "/api/v1/intel/follows",
        headers=hdr_a,
        json={"target_type": "STOCK", "target_key": "600089", "target_name": "特变电工"},
    )
    assert res_a.status_code == 200
    data_a = res_a.json()
    assert data_a["target_key"] == "600089.SH"
    assert data_a["created"] is True
    fid_a = data_a["follow_id"]

    # Idempotent upsert keeps same follow_id
    dup_a = client.post(
        "/api/v1/intel/follows",
        headers=hdr_a,
        json={"target_type": "STOCK", "target_key": "600089.SH", "target_name": "特变电工"},
    )
    assert dup_a.status_code == 200
    assert dup_a.json()["follow_id"] == fid_a
    assert dup_a.json()["created"] is False

    # User B sees 0 follows and cannot delete or mark-read User A's follow
    assert client.get("/api/v1/intel/follows", headers=hdr_b).json() == []
    assert client.delete(f"/api/v1/intel/follows/{fid_a}", headers=hdr_b).status_code == 404
    assert (
        client.post("/api/v1/intel/follows/mark-read", headers=hdr_b, json={"follow_id": fid_a}).status_code
        == 404
    )

    # User A deletes own follow cleanly
    del_a = client.delete(f"/api/v1/intel/follows/{fid_a}", headers=hdr_a)
    assert del_a.status_code == 200 and del_a.json()["deleted"] is True
    assert client.get("/api/v1/intel/follows", headers=hdr_a).json() == []


def test_intel_follows_feed_aggregation_and_unread_lifecycle(
    follow_client: tuple[TestClient, DuckDBClient],
) -> None:
    client, db = follow_client
    hdr = _register_and_login(client, "follow_feed_trader")

    now_cn = datetime.now(CN_TZ).replace(tzinfo=None, microsecond=0)
    today_iso = now_cn.strftime("%Y-%m-%d")
    # Ensure watermark precedes both newer_ts and date-only post-market LHB timestamps (17:30:00)
    past_seen_dt = min(
        now_cn - timedelta(hours=3),
        now_cn.replace(hour=9, minute=0, second=0),
    )
    past_seen = past_seen_dt.strftime("%Y-%m-%d %H:%M:%S")
    newer_ts = (now_cn + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")

    # Follow STOCK + SEAT + KOL
    f_stock = client.post(
        "/api/v1/intel/follows",
        headers=hdr,
        json={"target_type": "STOCK", "target_key": "600089.SH", "target_name": "特变电工"},
    ).json()
    f_seat = client.post(
        "/api/v1/intel/follows",
        headers=hdr,
        json={"target_type": "SEAT", "target_key": "陈小群", "target_name": "陈小群"},
    ).json()
    f_kol = client.post(
        "/api/v1/intel/follows",
        headers=hdr,
        json={"target_type": "KOL", "target_key": "kol-seed-yangjia", "target_name": "炒股养家"},
    ).json()

    # Roll watermarks back so newly inserted test events are definitely unread
    db.execute(
        "UPDATE user_intel_follows SET last_seen_at = ? WHERE follow_id IN (?, ?, ?)",
        [past_seen, f_stock["follow_id"], f_seat["follow_id"], f_kol["follow_id"]],
    )

    # Seed OLTP stock_kol_reviews + intel_raw_items + OLAP intel_lhb_seats matching those follows
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, source_url, content_hash, published_at, stance, summary_text,
            is_ai_simulated
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)
        """,
        [
            "rev-follow-test-1",
            today_iso,
            "600089.SH",
            "特变电工",
            "kol-seed-yangjia",
            "炒股养家",
            "S",
            "淘股吧",
            "https://www.tgb.cn/a/1",
            "hash-follow-test-1",
            newer_ts,
            "BULL",
            "主升承接极强，继续聚焦核心。",
        ],
    )
    db.execute(
        """
        INSERT INTO intel_raw_items (
            item_id, market, trade_date, source_tier, source_name, category,
            title, summary, url, content_hash, published_at, symbols_json
        ) VALUES (?, 'CN_A', ?, 'PUBLIC_FEED', '财联社', 'FLASH', ?, ?, '', ?, ?, ?)
        """,
        [
            "raw-follow-test-1",
            today_iso,
            "特变电工特高压项目获批",
            "特变电工中标重大工程订单",
            "raw-hash-follow-1",
            newer_ts,
            '["600089.SH"]',
        ],
    )
    db.execute(
        """
        INSERT INTO intel_lhb_seats (
            trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category,
            buy_yi, sell_yi, net_yi
        ) VALUES (?, '300059.SZ', 'BUY', 9, ?, '陈小群', 'HOT_MONEY', 0.85, 0.02, 0.83)
        """,
        [today_iso, "中国银河证券股份有限公司大连黄河路证券营业部"],
    )

    feed_res = client.get("/api/v1/intel/follows/feed", headers=hdr)
    assert feed_res.status_code == 200
    feed = feed_res.json()
    assert len(feed["follows"]) == 3
    # Expect KOL_REVIEW (matches both KOL and STOCK), CATALYST_NEWS (matches STOCK), and LHB_SEAT (matches SEAT)
    assert feed["unread_count"] >= 4
    kinds = {ev["event_kind"] for ev in feed["events"]}
    assert kinds == {"KOL_REVIEW", "CATALYST_NEWS", "LHB_SEAT"}

    # Mark single follow read -> unread decreases
    mark_one = client.post(
        "/api/v1/intel/follows/mark-read",
        headers=hdr,
        json={"follow_id": f_seat["follow_id"]},
    )
    assert mark_one.status_code == 200 and mark_one.json()["updated"] is True
    after_one = client.get("/api/v1/intel/follows/feed", headers=hdr).json()
    assert after_one["unread_by_follow"].get(f_seat["follow_id"], 0) == 0
    assert after_one["unread_count"] >= 3

    # Mark all read -> unread_count drops cleanly to 0
    mark_all = client.post("/api/v1/intel/follows/mark-read", headers=hdr, json={})
    assert mark_all.status_code == 200 and mark_all.json()["updated"] is True
    after_all = client.get("/api/v1/intel/follows/feed", headers=hdr).json()
    assert after_all["unread_count"] == 0
