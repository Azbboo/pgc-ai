"""Phase 1 Tests: Notable Trader / KOL Stock Reviews, Adapters, Quotas, Scorecards & Worker."""

from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import httpx
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.kol_forum_sources import (
    EastmoneyGubaAdapter,
    JiuyanPublicAdapter,
    KolRawPost,
    TaogubaForumAdapter,
    XueqiuPublicAdapter,
    reset_kol_source_breakers,
)
from app.domains.kol.collector_service import ingest_kol_posts, passes_kol_quality_filter
from app.domains.kol.scorecard_service import backfill_kol_outcomes_and_scorecards
from app.infra.oltp_store import OLTP_TABLES, classify_sql_layer, translate_duckdb_sql_to_postgres
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

QUANT_API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = QUANT_API_ROOT.parents[1]
CN_TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture()
def kol_client(public_workspace, tmp_path: Path):
    reset_kol_source_breakers()
    db = DuckDBClient(tmp_path / "kol_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)
    reset_kol_source_breakers()


def _register_and_login(client: TestClient, username: str, *, db: DuckDBClient | None = None, role: str = "user") -> dict[str, str]:
    reg = client.post("/api/v1/auth/register", json={"username": username, "password": "password123"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    if role == "admin" and db is not None:
        uid = reg.json()["user"]["user_id"]
        db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
        from app.infra.redis_client import get_redis_runtime
        from app.infra.redis_keys import user_auth_cache_key

        get_redis_runtime().delete_key(user_auth_cache_key(uid))
    return {"Authorization": f"Bearer {token}"}


def test_alembic_0005_offline_sql_and_oltp_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")

    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()

    for tbl in ("kol_authors", "stock_kol_reviews", "kol_scorecards"):
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in up_sql
        assert tbl in OLTP_TABLES
        assert classify_sql_layer(f"SELECT * FROM {tbl}") == "oltp"

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0005_kol_reviews:0004_unified_trading_intel_agent", sql=True)
    down_sql = buf_down.getvalue()
    assert "DROP TABLE IF EXISTS kol_scorecards" in down_sql
    assert "DROP TABLE IF EXISTS stock_kol_reviews" in down_sql
    assert "DROP TABLE IF EXISTS kol_authors" in down_sql

    pg_sql, binds = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO kol_scorecards (author_id, window_days, total_calls, verified_calls) VALUES (?, ?, ?, ?)",
        ["a1", 30, 5, 4],
    )
    assert "ON CONFLICT (author_id) DO UPDATE SET" in pg_sql
    assert binds["p0"] == "a1"

    # Also validate schema.sql applies idempotently in DuckDB
    conn = duckdb.connect(":memory:")
    schema_sql = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
    conn.execute(schema_sql)
    conn.execute(schema_sql)
    tables = {r[0] for r in conn.execute("SHOW TABLES").fetchall()}
    assert {"kol_authors", "stock_kol_reviews", "kol_scorecards"}.issubset(tables)
    conn.close()


def test_public_adapters_mocked_and_circuit_breaker(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_kol_source_breakers()

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "tgb.cn/jinghua" in url:
            html_page = (
                '<div class="Nbbs-tiezi-lists">'
                '<div class="left middle-list-tittle"><a href="/a/2xmqlLTXn7P" title="华胜天成二板强承接">华胜天成二板强承接</a></div>'
                '<div class="left middle-list-talk overhide">120 / 18000</div>'
                '<div class="left middle-list-reply">12-09 13:40</div>'
                '<div class="left middle-list-user"><a href="/blog/8888" data-user-id="8888">炒股养家</a></div>'
                '<div class="clear"></div>'
            )
            return httpx.Response(200, text=html_page)
        if "tgb.cn/a/" in url:
            return httpx.Response(
                200,
                text='<div id="first">华胜天成今日放量换手封板，留意次日竞价+1%~+4%温和承接。</div><div class="article-label"></div>',
            )
        if "tgb.cn/new/nrnt/getNoticeStock" in url:
            return httpx.Response(
                200,
                json={
                    "dto": [
                        {
                            "fullCode": "sh600410",
                            "stockName": "华胜天成",
                            "ranking": 3,
                            "reason": "算力分支领涨换手",
                            "popularValue": 72,
                        }
                    ]
                },
            )
        if "jiuyangongshe" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "article_id": "jy-99",
                            "author": "呼家楼",
                            "title": "算力容量中军逻辑拆解",
                            "content": "华胜天成回踩5日线放量承接，趋势逻辑未破。",
                            "like_count": 48,
                        }
                    ]
                },
            )
        if "guba.eastmoney.com" in url:
            em_html = (
                "<!doctype html><html><script>var article_list = "
                '{"re":[{"post_id":1807223994,"post_title":"华胜天成午盘观察",'
                '"post_content":"华胜天成放量换手承接良好，关注5日线支撑。",'
                '"post_user":{"user_id":"9349","user_nickname":"短狙亮哥","user_influ_level":6},'
                '"post_like_count":98,"post_comment_count":66,"post_publish_time":"2026-12-09 13:07:34","post_type":20}]};'
                "</script></html>"
            )
            return httpx.Response(200, text=em_html)
        # Xueqiu returns 403 -> triggers immediate breaker open without throwing
        return httpx.Response(403, text="blocked")

    transport = httpx.MockTransport(_mock_handler)
    real_client = httpx.Client

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    tgb_posts = TaogubaForumAdapter().fetch_stock_posts("600410.SH", "华胜天成")
    jy_posts = JiuyanPublicAdapter().fetch_stock_posts("600410.SH", "华胜天成")
    em_posts = EastmoneyGubaAdapter().fetch_stock_posts("600410.SH", "华胜天成")
    xq = XueqiuPublicAdapter()
    xq_posts = xq.fetch_stock_posts("600410.SH", "华胜天成")

    assert len(tgb_posts) >= 1 and tgb_posts[0].author_name == "炒股养家"
    assert "温和承接" in tgb_posts[0].content
    assert len(jy_posts) == 1 and jy_posts[0].source_platform == "韭研公社"
    assert len(em_posts) == 1 and em_posts[0].author_name == "短狙亮哥" and em_posts[0].likes == 98
    assert xq_posts == []
    assert xq.resilience.is_open() is True

    # While breaker is open, second call immediately degrades to []
    assert xq.fetch_stock_posts("600410.SH", "华胜天成") == []


def test_noise_filter_multistock_mapping_and_dedup(kol_client: tuple[TestClient, DuckDBClient]) -> None:
    _client, db = kol_client
    dir_rows = db.fetchall_dicts("SELECT symbol, name FROM stock_directory LIMIT 2")
    assert len(dir_rows) >= 2
    s1, n1 = str(dir_rows[0]["symbol"]), str(dir_rows[0]["name"])
    s2, n2 = str(dir_rows[1]["symbol"]), str(dir_rows[1]["name"])

    authors = [{"author_id": "kol-seed-yangjia", "display_name": "炒股养家", "tier": "S", "platform_handles": {"淘股吧": "炒股养家"}}]
    spam_post = KolRawPost(
        source_platform="东财股吧",
        author_name="推销号",
        author_handle="spam-1",
        title="明天必涨停",
        content=f"{n1}加微信领牛股内部消息明天一字",
        source_url="",
        published_at="2026-12-08 20:00:00",
        likes=500,
    )
    ok_spam, _, reason_spam = passes_kol_quality_filter(spam_post, authors)
    assert ok_spam is False and reason_spam == "spam_keyword"

    short_noise = KolRawPost(
        source_platform="东财股吧",
        author_name="路人甲",
        author_handle="u1",
        title="看看",
        content=f"{n1}冲啊",
        source_url="",
        published_at="2026-12-08 20:00:00",
        likes=2,
    )
    ok_noise, _, _ = passes_kol_quality_filter(short_noise, authors)
    assert ok_noise is False

    multi_post = KolRawPost(
        source_platform="淘股吧",
        author_name="炒股养家",
        author_handle="炒股养家",
        title="明日核心聚焦与低吸计划",
        content=f"主线龙头继续看多进攻 {n1}，明日回踩5日线低吸承接；同时 {n2} 分歧偏大注意回避兑现风险。",
        source_url="https://www.tgb.cn/Article/1001/1",
        published_at="2026-12-08 20:30:00",
        likes=180,
        replies=40,
        is_essence=True,
    )
    st1 = ingest_kol_posts(db, [spam_post, short_noise, multi_post])
    assert st1["saved_reviews"] == 2
    assert st1["skipped_noise"] == 2

    # Re-ingesting identical multi_post MUST deduplicate by per-stock content_hash
    st2 = ingest_kol_posts(db, [multi_post])
    assert st2["saved_reviews"] == 0
    assert st2["deduped"] == 2

    rows1 = db.fetchall_dicts("SELECT * FROM stock_kol_reviews WHERE symbol = ?", [s1])
    rows2 = db.fetchall_dicts("SELECT * FROM stock_kol_reviews WHERE symbol = ?", [s2])
    assert len(rows1) == 1 and rows1[0]["author_tier"] == "S" and rows1[0]["crosscheck_grade"]
    assert len(rows2) == 1 and rows2[0]["author_tier"] == "S"


def test_guest_readonly_ondemand_shared_cache_and_ai_fallback(
    kol_client: tuple[TestClient, DuckDBClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = kol_client
    sym = "600410.SH"

    # 1. Guest can read reviews (even if empty)
    guest_get = client.get(f"/api/v1/kol/stocks/{sym}/reviews")
    assert guest_get.status_code == 200
    body = guest_get.json()
    assert body["symbol"] == sym
    assert "不构成任何投资建议" in body["disclaimer"]

    # 2. Guest CANNOT trigger on-demand live fetch / AI synthesis
    guest_post = client.post(f"/api/v1/kol/stocks/{sym}/refresh")
    assert guest_post.status_code == 401

    # 3. Logged-in user triggers on-demand refresh (public sources return []) -> falls back to explicit AI school views
    monkeypatch.setattr("app.domains.kol.review_service.fetch_public_stock_posts", lambda *a, **kw: [])
    u1_hdr = _register_and_login(client, "kol_user_1")
    r1 = client.post(f"/api/v1/kol/stocks/{sym}/refresh", headers=u1_hdr)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["cache_hit"] is False
    assert d1["quota_consumed"] is True
    assert d1["consensus"]["real_count"] == 0
    assert d1["consensus"]["ai_count"] >= 2
    for rev in d1["reviews"]:
        assert rev["is_ai_simulated"] is True
        assert rev["author_tier"] == "AI"
        assert "AI推演" in rev["author_name"]

    # 4. Second logged-in user hits 2-hour shared cache without consuming quota or duplicating rows
    u2_hdr = _register_and_login(client, "kol_user_2")
    r2 = client.post(f"/api/v1/kol/stocks/{sym}/refresh", headers=u2_hdr)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cache_hit"] is True
    assert d2["quota_consumed"] is False
    assert len(d2["reviews"]) == len(d1["reviews"])


def test_admin_rbac_whitelist_and_public_clip_bridge(kol_client: tuple[TestClient, DuckDBClient]) -> None:
    client, db = kol_client
    trader_hdr = _register_and_login(client, "kol_normal_trader")
    admin_hdr = _register_and_login(client, "kol_admin_user", db=db, role="admin")

    # Normal user blocked with 403 on all admin mutations
    assert client.post("/api/v1/kol/authors", headers=trader_hdr, json={"display_name": "测试大V"}).status_code == 403
    assert client.patch("/api/v1/kol/authors/kol-seed-yangjia", headers=trader_hdr, json={"tier": "A"}).status_code == 403
    assert client.delete("/api/v1/kol/authors/kol-seed-yangjia", headers=trader_hdr).status_code == 403
    assert (
        client.post(
            "/api/v1/kol/clips/public",
            headers=trader_hdr,
            json={"author_name": "VIP博主", "raw_text": "华胜天成 600410 看好"},
        ).status_code
        == 403
    )
    assert client.post("/api/v1/kol/sync", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/kol/backfill-scorecards", headers=trader_hdr).status_code == 403

    # Admin can create, update, list, delete author & publish public clip
    created = client.post(
        "/api/v1/kol/authors",
        headers=admin_hdr,
        json={
            "display_name": "私域特邀选手",
            "tier": "S",
            "school_tag": "龙头接力与复利派",
            "platform_handles": {"淘股吧": "特邀ID88"},
        },
    )
    assert created.status_code == 200
    aid = created.json()["author_id"]

    patched = client.patch(f"/api/v1/kol/authors/{aid}", headers=admin_hdr, json={"tier": "A"})
    assert patched.status_code == 200 and patched.json()["tier"] == "A"

    dir_row = db.fetchone_dict("SELECT symbol, name FROM stock_directory LIMIT 1")
    assert dir_row is not None
    clip_res = client.post(
        "/api/v1/kol/clips/public",
        headers=admin_hdr,
        json={
            "source_platform": "知识星球摘录",
            "author_name": "私域特邀选手",
            "title": "盘后精选点拨",
            "raw_text": f"明日重点跟踪 {dir_row['name']}，若早盘回踩5日线企稳可低吸。",
        },
    )
    assert clip_res.status_code == 200
    assert clip_res.json()["saved_reviews"] >= 1

    reviews = client.get(f"/api/v1/kol/stocks/{dir_row['symbol']}/reviews").json()["reviews"]
    assert any(r["author_name"] == "私域特邀选手" and r["is_ai_simulated"] is False for r in reviews)

    deleted = client.delete(f"/api/v1/kol/authors/{aid}", headers=admin_hdr)
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True


def test_postmarket_backfill_and_scorecards_including_inverse_beacon(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "kol_scorecard.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)

    sym_row = db.fetchone_dict("SELECT symbol, name FROM stock_directory LIMIT 1")
    sym = str(sym_row["symbol"]) if sym_row else "600410.SH"
    name = str(sym_row["name"]) if sym_row else "华胜天成"

    # Create two authors: strong winner & inverse beacon ("反向明灯")
    db.execute(
        "INSERT OR REPLACE INTO kol_authors (author_id, display_name, tier, school_tag) VALUES (?, ?, 'S', '情绪周期派')",
        ["a-strong", "稳赢选手"],
    )
    db.execute(
        "INSERT OR REPLACE INTO kol_authors (author_id, display_name, tier, school_tag) VALUES (?, ?, 'A', '反向指标')",
        ["a-beacon", "大面选手"],
    )

    # Insert deterministic future trading days so latest_db_trade_date & T+1/T+3 backfill work cleanly
    test_days = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]
    for i, td in enumerate(test_days):
        cl = 10.0 + i * 0.5
        db.execute(
            "INSERT OR REPLACE INTO screener_daily_snapshot "
            "(trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 8.0, 100000.0, 5.0)",
            [td, sym, name, cl, cl, cl, cl, max(0.1, cl - 0.5)],
        )

    from app.domains.kol.collector_service import _collect_hot_target_stocks

    assert len(_collect_hot_target_stocks(db, max_symbols=5)) >= 1

    # Strong author: BULL before rising closes (5 wins)
    for i in range(5):
        db.execute(
            """
            INSERT INTO stock_kol_reviews (
                review_id, trade_date, symbol, stock_name, author_id, author_name,
                author_tier, source_platform, content_hash, stance, summary_text,
                is_ai_simulated, entry_close, outcome_status
            ) VALUES (?, ?, ?, ?, 'a-strong', '稳赢选手', 'S', '淘股吧', ?, 'BULL', '看多主线', FALSE, NULL, 'PENDING')
            """,
            [f"r-strong-{i}", test_days[i], sym, name, f"h-strong-{i}"],
        )

    # Inverse beacon author: BULL at inflated entry_close so T+1 drops >5% every time (5 big noodles)
    for i in range(5):
        db.execute(
            """
            INSERT INTO stock_kol_reviews (
                review_id, trade_date, symbol, stock_name, author_id, author_name,
                author_tier, source_platform, content_hash, stance, summary_text,
                is_ai_simulated, entry_close, outcome_status
            ) VALUES (?, ?, ?, ?, 'a-beacon', '大面选手', 'A', '东财股吧', ?, 'BULL', '盲目追高', FALSE, 15.0, 'PENDING')
            """,
            [f"r-beacon-{i}", test_days[i], sym, name, f"h-beacon-{i}"],
        )

    summary = backfill_kol_outcomes_and_scorecards(db, window_days=90)
    assert summary["updated_reviews"] == 10
    assert summary["updated_scorecards"] >= 2

    strong_card = db.fetchone_dict("SELECT * FROM kol_scorecards WHERE author_id = 'a-strong'")
    beacon_card = db.fetchone_dict("SELECT * FROM kol_scorecards WHERE author_id = 'a-beacon'")
    assert strong_card is not None and strong_card["t1_win_rate"] == 100.0
    assert strong_card["reliability_tag"] == "实盘强手"
    assert beacon_card is not None and beacon_card["t1_win_rate"] == 0.0
    assert beacon_card["noodle_rate"] == 100.0
    assert beacon_card["reliability_tag"] == "反向明灯"


def test_worker_kol_scheduler_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    worker_root = str(REPO_ROOT / "services" / "quant-worker")
    if worker_root not in sys.path:
        sys.path.insert(0, worker_root)

    from worker.kol_scheduler import KolReviewScheduler

    from app.config import Settings

    db = DuckDBClient(tmp_path / "kol_worker.duckdb", DEFAULT_SCHEMA_PATH)
    sched = KolReviewScheduler(db, Settings())

    calls: list[str] = []
    monkeypatch.setattr("worker.kol_scheduler.run_kol_sync_once", lambda *a, **kw: calls.append("sync") or {})
    monkeypatch.setattr("worker.kol_scheduler.run_kol_backfill_once", lambda *a, **kw: calls.append("backfill") or {})

    # Weekend -> triggers nothing
    sat = datetime(2026, 12, 5, 8, 45, tzinfo=CN_TZ)
    assert sched.tick_once(sat) == []

    # Weekday 4 golden crawl slots + 15:35 backfill
    assert sched.tick_once(datetime(2026, 12, 7, 8, 45, tzinfo=CN_TZ)) == ["KOL_0845"]
    assert sched.tick_once(datetime(2026, 12, 7, 12, 0, tzinfo=CN_TZ)) == ["KOL_1200"]
    assert sched.tick_once(datetime(2026, 12, 7, 15, 35, tzinfo=CN_TZ)) == ["KOL_BACKFILL_1535"]
    assert sched.tick_once(datetime(2026, 12, 7, 16, 0, tzinfo=CN_TZ)) == ["KOL_1600"]
    assert sched.tick_once(datetime(2026, 12, 7, 20, 30, tzinfo=CN_TZ)) == ["KOL_2030"]
    # Second tick same day in same slot is idempotent
    assert sched.tick_once(datetime(2026, 12, 7, 20, 35, tzinfo=CN_TZ)) == []
    assert calls == ["sync", "sync", "backfill", "sync", "sync"]


def test_phase2_author_detail_and_batch_screener_badges(kol_client: tuple[TestClient, DuckDBClient]) -> None:
    client, db = kol_client
    dir_row = db.fetchone_dict("SELECT symbol, name FROM stock_directory LIMIT 1")
    assert dir_row is not None
    sym = str(dir_row["symbol"])
    name = str(dir_row["name"])

    # Ingest a real review by 炒股养家
    post = KolRawPost(
        source_platform="淘股吧",
        author_name="炒股养家",
        author_handle="炒股养家",
        title="核心二波关注",
        content=f"{name} 分歧换手充分，留意次日低吸承接。",
        source_url="https://www.tgb.cn/Article/2002/1",
        published_at="2026-12-09 10:00:00",
        likes=88,
        is_essence=True,
    )
    ingest_kol_posts(db, [post])

    # 1. GET /api/v1/kol/authors/{author_id}
    detail = client.get("/api/v1/kol/authors/kol-seed-yangjia")
    assert detail.status_code == 200
    d_json = detail.json()
    assert d_json["author"]["display_name"] == "炒股养家"
    assert len(d_json["recent_reviews"]) >= 1
    assert d_json["recent_reviews"][0]["symbol"] == sym

    assert client.get("/api/v1/kol/authors/nonexistent-id").status_code == 404

    # 2. POST /api/v1/kol/stocks/batch-badges
    badges_res = client.post("/api/v1/kol/stocks/batch-badges", json={"symbols": [sym, "000001.SZ"]})
    assert badges_res.status_code == 200
    badges = badges_res.json()["badges"]
    assert sym in badges
    assert badges[sym]["real_count"] >= 1
    assert badges[sym]["top_tier"] == "S"

    # 3. GET /api/v1/kol/reviews/recent
    recent_res = client.get("/api/v1/kol/reviews/recent?limit=10")
    assert recent_res.status_code == 200
    assert recent_res.json()["total"] >= 1
    assert recent_res.json()["reviews"][0]["symbol"] == sym


def test_kol_hot_directions_and_stocks_rankings_and_route(kol_client: tuple[TestClient, DuckDBClient]) -> None:
    from app.domains.kol.rankings_service import get_kol_hot_rankings

    client, db = kol_client
    rows = db.fetchall_dicts("SELECT symbol, name, industry FROM stock_directory LIMIT 2")
    assert len(rows) == 2
    sym1, name1 = str(rows[0]["symbol"]), str(rows[0]["name"])
    sym2, name2 = str(rows[1]["symbol"]), str(rows[1]["name"])

    # Prepare S, A, and inverse-beacon authors
    db.execute(
        "INSERT OR REPLACE INTO kol_authors (author_id, display_name, tier, school_tag) VALUES (?, ?, 'S', '龙头接力')",
        ["rank-s", "顶级一线"],
    )
    db.execute(
        "INSERT OR REPLACE INTO kol_authors (author_id, display_name, tier, school_tag) VALUES (?, ?, 'A', '情绪趋势')",
        ["rank-a", "活跃先锋"],
    )
    db.execute(
        "INSERT OR REPLACE INTO kol_authors (author_id, display_name, tier, school_tag) VALUES (?, ?, 'A', '反向参考')",
        ["rank-beacon", "踩坑专家"],
    )
    db.execute(
        """
        INSERT OR REPLACE INTO kol_scorecards (
            author_id, window_days, total_calls, verified_calls, t1_win_rate, t1_avg_pct, t3_avg_pct, noodle_rate, reliability_tag
        ) VALUES ('rank-beacon', 30, 8, 8, 12.5, -4.5, -6.2, 62.5, '反向明灯')
        """
    )

    td = "2026-12-09"
    # Bind sym1 to mainline theme via echelon_ladder_daily
    db.execute(
        """
        INSERT OR REPLACE INTO echelon_ladder_daily (
            trade_date, symbol, name, theme_id, theme_name, board_count,
            tier_role, drv_class, drv_label, seal_time, pct_chg, promotion_status
        ) VALUES (?, ?, ?, 'TH_AI_TEST', 'AI算力测试主线', 3, 'CORE', 'MAIN', '强逻辑', '09:40', 10.0, 'PROMOTED')
        """,
        [td, sym1, name1],
    )
    db.execute(
        """
        INSERT OR REPLACE INTO theme_rotation_daily (trade_date, theme_id, theme_name, heat_score, sector_gain_pct)
        VALUES (?, 'TH_AI_TEST', 'AI算力测试主线', 3, 4.8)
        """,
        [td],
    )

    # S+A real reviews on sym1 (same author posts twice -> counted as 1 unique author)
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, content_hash, published_at, stance, summary_text, is_ai_simulated
        ) VALUES ('rk-1', ?, ?, ?, 'rank-s', '顶级一线', 'S', '淘股吧', 'hk-1', '2026-12-09 10:00:00', 'BULL', '算力核心放量转强', FALSE)
        """,
        [td, sym1, name1],
    )
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, content_hash, published_at, stance, summary_text, is_ai_simulated
        ) VALUES ('rk-2', ?, ?, ?, 'rank-s', '顶级一线', 'S', '东财股吧', 'hk-2', '2026-12-09 11:00:00', 'PULLBACK', '盘中承接良好', FALSE)
        """,
        [td, sym1, name1],
    )
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, content_hash, published_at, stance, summary_text, is_ai_simulated
        ) VALUES ('rk-3', ?, ?, ?, 'rank-a', '活跃先锋', 'A', '淘股吧', 'hk-3', '2026-12-09 12:00:00', 'BULL', '主线共振换手连板', FALSE)
        """,
        [td, sym1, name1],
    )

    # B-tier high-risk + inverse beacon review on sym2 (plus AI simulated post that MUST be excluded)
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, content_hash, published_at, stance, summary_text,
            crosscheck_grade, crosscheck_note, is_ai_simulated
        ) VALUES ('rk-4', ?, ?, ?, 'rank-beacon', '踩坑专家', 'A', '东财股吧', 'hk-4', '2026-12-09 13:00:00', 'BULL', '人形机器人满仓干',
                  '吹票预警', '高换手出货分歧', FALSE)
        """,
        [td, sym2, name2],
    )
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name, author_tier,
            source_platform, content_hash, published_at, stance, summary_text, is_ai_simulated
        ) VALUES ('rk-ai', ?, ?, ?, NULL, '游资风格AI', 'AI', 'AI流派推演', 'hk-ai', '2026-12-09 13:30:00', 'BULL', 'AI推演排除测试', TRUE)
        """,
        [td, sym2, name2],
    )

    res = get_kol_hot_rankings(db, days=3, hide_high_risk=False)
    assert res["total_reviews"] == 4  # AI review excluded
    assert len(res["stocks"]) == 2
    top_st = res["stocks"][0]
    assert top_st["symbol"] == sym1
    assert top_st["unique_authors"] == 2  # rank-s deduplicated across 2 posts + rank-a
    assert top_st["sa_author_count"] == 2
    assert top_st["primary_direction"] == "AI算力测试主线"
    assert top_st["direction_source"] == "主线题材"
    assert res["directions"][0]["direction_name"] == "AI算力测试主线"
    assert res["directions"][0]["sector_gain_pct"] == 4.8

    risk_st = next(s for s in res["stocks"] if s["symbol"] == sym2)
    assert risk_st["is_high_risk"] is True
    assert "吹票警惕" in risk_st["risk_flags"]
    assert "明灯扎堆" in risk_st["risk_flags"]

    filtered = get_kol_hot_rankings(db, days=3, hide_high_risk=True)
    assert [s["symbol"] for s in filtered["stocks"]] == [sym1]

    # Route contract check (guest read-only)
    r_ok = client.get("/api/v1/kol/rankings?days=3")
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["stocks"][0]["symbol"] == sym1
    assert body["directions"][0]["direction_name"] == "AI算力测试主线"

    r_filtered = client.get("/api/v1/kol/rankings?days=3&hide_high_risk=true")
    assert r_filtered.status_code == 200
    assert len(r_filtered.json()["stocks"]) == 1


def test_auto_enroll_live_authors_skips_system_and_repairs_t1_anomalies(
    kol_client: tuple[TestClient, DuckDBClient],
) -> None:
    client, db = kol_client
    sym_row = db.fetchone_dict("SELECT symbol, name FROM stock_directory LIMIT 1")
    assert sym_row is not None
    sym = str(sym_row["symbol"])
    name = str(sym_row["name"])

    # Create rising closes across 12-01..12-09 for sym, plus an isolated synthetic symbol with a >7d gap
    days_prices = [
        ("2026-12-01", 10.0),
        ("2026-12-02", 10.5),
        ("2026-12-03", 11.0),
        ("2026-12-04", 11.6),
        ("2026-12-07", 12.2),
        ("2026-12-08", 12.8),
        ("2026-12-09", 14.0),
    ]
    for td, cl in days_prices:
        db.execute(
            "INSERT OR REPLACE INTO screener_daily_snapshot "
            "(trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 5.0, 120000.0, 6.0)",
            [td, sym, name, cl, cl, cl, cl, max(0.1, cl - 0.5)],
        )
    gap_sym = "688998.SH"
    for td, cl in [("2026-11-10", 8.0), ("2026-12-01", 10.0)]:
        db.execute(
            "INSERT OR REPLACE INTO screener_daily_snapshot "
            "(trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) "
            "VALUES (?, ?, '断层测试股', ?, ?, ?, ?, ?, 5.0, 120000.0, 6.0)",
            [td, gap_sym, cl, cl, cl, cl, max(0.1, cl - 0.5)],
        )

    # 1. Insert unlinked human reviews including a 12-08 review with contaminated 12-09 price (14.0)
    for idx, (td, entry_override) in enumerate(
        [
            ("2026-12-01", None),
            ("2026-12-02", None),
            ("2026-12-03", None),
            ("2026-12-04", None),
            ("2026-12-08", 14.0),
        ]
    ):
        db.execute(
            """
            INSERT INTO stock_kol_reviews (
                review_id, trade_date, symbol, stock_name, author_id, author_name,
                author_tier, source_platform, content_hash, published_at, stance,
                summary_text, is_ai_simulated, entry_close, t1_close_pct, outcome_status
            ) VALUES (?, ?, ?, ?, NULL, '淘股吧实盘手', 'B', '淘股吧', ?, ?, 'BULL',
                      '主线换手承接', FALSE, ?, ?, 'PARTIAL')
            """,
            [
                f"live-r-{idx}",
                td,
                sym,
                name,
                f"live-h-{idx}",
                f"{td} 10:00:00",
                entry_override,
                0.0 if entry_override == 14.0 else None,
            ],
        )

    # 2. Insert a system aggregator review (MUST NOT enroll into kol_authors)
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name,
            author_tier, source_platform, content_hash, published_at, stance,
            summary_text, is_ai_simulated, outcome_status
        ) VALUES ('sys-hot-1', '2026-12-09', ?, ?, NULL, '淘股吧人气热榜', 'B', '淘股吧',
                  'sys-h-1', '2026-12-09 11:00:00', 'DIVERGE', '人气第1名', FALSE, 'PENDING')
        """,
        [sym, name],
    )

    # 3. Insert an isolated 11-10 review (>7d gap to 12-01) -> must stay PENDING
    db.execute(
        """
        INSERT INTO stock_kol_reviews (
            review_id, trade_date, symbol, stock_name, author_id, author_name,
            author_tier, source_platform, content_hash, published_at, stance,
            summary_text, is_ai_simulated, outcome_status
        ) VALUES ('gap-r-1', '2026-11-10', ?, '断层测试股', NULL, '断层老帖', 'B', '东财股吧',
                  'gap-h-1', '2026-11-10 14:00:00', 'BULL', '断层测试', FALSE, 'PENDING')
        """,
        [gap_sym],
    )

    res = backfill_kol_outcomes_and_scorecards(db, window_days=30, recompute_all=True)
    assert res["enrolled_authors"] >= 2
    assert res["skipped_system"] >= 1
    assert res["deactivated_legacy"] >= 1

    # System aggregator MUST NOT be in kol_authors
    assert (
        db.fetch_scalar("SELECT COUNT(*) FROM kol_authors WHERE display_name = '淘股吧人气热榜'")
        == 0
    )

    # Contaminated 12-08 row repaired from 14.0/0.0% -> 12.8/+9.38%
    repaired_row = db.fetchone_dict(
        "SELECT author_id, entry_close, t1_close_pct FROM stock_kol_reviews WHERE review_id = 'live-r-4'"
    )
    assert repaired_row is not None
    assert repaired_row["author_id"] and str(repaired_row["author_id"]).startswith("kol-live-")
    assert repaired_row["entry_close"] == 12.8
    assert repaired_row["t1_close_pct"] is not None and repaired_row["t1_close_pct"] > 5.0

    # Gap row stays PENDING
    gap_row = db.fetchone_dict(
        "SELECT t1_close_pct, outcome_status FROM stock_kol_reviews WHERE review_id = 'gap-r-1'"
    )
    assert gap_row is not None
    assert gap_row["t1_close_pct"] is None
    assert gap_row["outcome_status"] == "PENDING"

    # Legacy 0-post seed deactivated; /authors?has_reviews_only=true returns only live authors
    authors_resp = client.get("/api/v1/kol/authors?active_only=true&has_reviews_only=true")
    assert authors_resp.status_code == 200
    a_names = {a["display_name"]: a for a in authors_resp.json()["authors"]}
    assert "淘股吧实盘手" in a_names
    assert "炒股养家" not in a_names
    assert a_names["淘股吧实盘手"]["scorecard"]["verified_calls"] >= 5
    assert a_names["淘股吧实盘手"]["scorecard"]["reliability_tag"] == "实盘强手"

    # /reviews/recent attaches scorecard & is_system_hot flag
    recent_resp = client.get("/api/v1/kol/reviews/recent?limit=20")
    assert recent_resp.status_code == 200
    rec_rows = recent_resp.json()["reviews"]
    sys_item = next(r for r in rec_rows if r["review_id"] == "sys-hot-1")
    live_item = next(r for r in rec_rows if r["review_id"] == "live-r-4")
    assert sys_item["is_system_hot"] is True
    assert live_item["is_system_hot"] is False
    assert live_item["scorecard"] is not None
    assert live_item["scorecard"]["reliability_tag"] == "实盘强手"


def test_batch1_jiuyan_ssr_tgb_bbs_ths_hot_and_em_influ(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.connectors.kol_forum_sources import (
        fetch_public_author_feed,
        fetch_tgb_hot_stocks,
        fetch_ths_hot_stocks,
    )

    reset_kol_source_breakers()

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "jiuyangongshe.com" in url and "/api/" not in url:
            ssr_html = (
                '<script>window.__NUXT__={list:['
                '{article_id:"pin001",title:"官方合集：清朗行动指南",create_time:"2026-12-09 08:00:00",content:"规则说明",nickname:"官方号",stock_list:[]},'
                '{article_id:"jy1001",title:"电科数字——量子计算核心",create_time:"2026-12-09 14:41:19",'
                'content:"电科数字参与量子计算超节点核心研发。",user:{nickname:"为布道而吹"},'
                'stock_list:[{name:"电科数字",code:"sh600850"}]}'
                ']}</script>'
            )
            return httpx.Response(200, text=ssr_html)
        if "tgb.cn/bbs" in url:
            bbs_html = (
                '<div class="Nbbs-tiezi-lists">'
                '<div class="left middle-list-tittle"><a href="/a/low1" title="水贴">水贴</a></div>'
                '<div class="left middle-list-talk overhide">1 / 100</div>'
                '<div class="left middle-list-reply">12-09 12:00</div>'
                '<div class="left middle-list-user"><a href="/blog/1">路人</a></div>'
                '<div class="clear"></div>'
                '<div class="Nbbs-tiezi-lists">'
                '<div class="left middle-list-tittle"><a href="/a/hot99" title="算力前排换手研判">算力前排换手研判</a></div>'
                '<div class="left middle-list-talk overhide">25 / 3200</div>'
                '<div class="left middle-list-reply">12-09 14:15</div>'
                '<div class="left middle-list-user"><a href="/blog/202">一线复盘手</a></div>'
                '<div class="clear"></div>'
            )
            return httpx.Response(200, text=bbs_html)
        if "tgb.cn/a/hot99" in url:
            return httpx.Response(
                200,
                text='<div id="first">拓维信息今日换手承接良好，留意分歧低吸。</div><div class="article-label"></div>',
            )
        if "tgb.cn/jinghua" in url:
            return httpx.Response(200, text="<html></html>")
        if "tgb.cn/new/nrnt/getNoticeStock" in url:
            return httpx.Response(
                200,
                json={"dto": [{"fullCode": "sz002261", "stockName": "拓维信息"}]},
            )
        if "dq.10jqka.com.cn" in url:
            return httpx.Response(
                200,
                json={
                    "status_code": 0,
                    "data": {
                        "stock_list": [
                            {"code": "002131", "name": "利欧股份"},
                            {"code": "600410", "name": "华胜天成"},
                        ]
                    },
                },
            )
        if "guba.eastmoney.com" in url:
            em_html = (
                "<!doctype html><html><script>var article_list = "
                '{"re":[{"post_id":9001,"post_title":"中芯国际深度跟踪",'
                '"post_content":"中芯国际先进制程需求持续放量，关注回踩10日线低吸承接机会。",'
                '"post_user":{"user_id":"u88","user_nickname":"大V复盘记","user_influ_level":6},'
                '"post_like_count":2,"post_comment_count":1,"post_publish_time":"2026-12-09 15:10:00","post_type":0}]};'
                "</script></html>"
            )
            return httpx.Response(200, text=em_html)
        return httpx.Response(404, text="")

    transport = httpx.MockTransport(_mock_handler)
    real_client = httpx.Client

    def _patched_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    feed = fetch_public_author_feed([], limit_per_source=20)
    titles = {p.title: p for p in feed}
    assert "官方合集：清朗行动指南" not in titles
    assert "电科数字——量子计算核心" in titles
    assert titles["电科数字——量子计算核心"].author_name == "为布道而吹"
    assert "电科数字(600850)" in titles["电科数字——量子计算核心"].content
    assert "算力前排换手研判" in titles
    assert "水贴" not in titles

    ths_syms = fetch_ths_hot_stocks(limit=10)
    assert ths_syms == [("002131.SZ", "利欧股份"), ("600410.SH", "华胜天成")]
    tgb_syms = fetch_tgb_hot_stocks(limit=10)
    assert tgb_syms == [("002261.SZ", "拓维信息")]

    em_posts = EastmoneyGubaAdapter().fetch_stock_posts("688981.SH", "中芯国际")
    assert len(em_posts) == 1
    assert em_posts[0].author_name == "大V复盘记"
    assert em_posts[0].likes >= 12 and em_posts[0].is_essence is True
    reset_kol_source_breakers()


def test_pure_trader_chinese_terminology_redline() -> None:
    ui_paths = (
        REPO_ROOT / "apps" / "web" / "src" / "components" / "workstation" / "StockKolReviewsCard.tsx",
        REPO_ROOT / "apps" / "web" / "src" / "components" / "kol" / "KolLeaderboardPanel.tsx",
        REPO_ROOT / "apps" / "web" / "src" / "components" / "kol" / "KolHotRankingsPanel.tsx",
        REPO_ROOT / "apps" / "web" / "src" / "components" / "kol" / "KolRecentFeedList.tsx",
        REPO_ROOT / "apps" / "web" / "src" / "components" / "kol" / "KolAdminPanel.tsx",
    )
    forbidden = ("DuckDB", "PostgreSQL", "Redis", "Alembic", "JSON", "WebSocket", "Polygon", "Massive", "OPRA", "MeoZ", "VWAP", "VBP", "爬虫")
    for p in ui_paths:
        src = p.read_text(encoding="utf-8")
        for bad in forbidden:
            assert bad not in src, f"Forbidden jargon '{bad}' found in {p.name}"
