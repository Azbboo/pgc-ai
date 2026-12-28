"""PGC-S65 R2. One end-to-end regression per finding on disposable local data."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.kol_forum_sources import KolRawPost
from app.domains.admin.settings_store import set_setting
from app.domains.intel.clip_parser import _extract_mentions_from_text_offline, _infer_local_stance
from app.domains.kol import collector_service
from app.domains.kol.accounts import is_automated_kol_account
from app.domains.kol.leaderboard_service import get_recent_kol_reviews
from app.domains.kol.rankings_service import get_kol_hot_rankings
from app.domains.review import seat_window
from app.domains.review.panoramic.briefing import briefing_sections
from app.domains.review.panoramic.lhb_loader import local_lhb
from app.domains.review.panoramic.metadata import review_metadata
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.domains.review.seat_analytics_service import get_seat_leaderboard
from app.domains.review.seat_dossier_service import get_seat_dossier
from app.domains.review.seat_registry import normalize_seat_pattern
from app.domains.review.seat_revisions import KEY
from app.infra.oltp_store import DualLayerStorageClient
from app.routes import kol
from app.storage.duckdb_client import DuckDBClient
from tests.test_kol_lhb_p0_remediation import DAY, SYM, directory, quote, review, seat


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(seat_window, "_load_hotmoney_seat_dict", lambda cfg: [])
    monkeypatch.setattr(collector_service, "get_stock_intel_dossier", lambda *_: {})
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield client
    finally:
        client.close()


def client_for(db):
    app = FastAPI()
    app.include_router(kol.router)
    app.dependency_overrides[kol.get_db] = lambda: db
    app.dependency_overrides[kol.get_settings] = lambda: Settings(meoz_api_key=None)
    app.dependency_overrides[kol.get_optional_user] = lambda: None
    return TestClient(app, raise_server_exceptions=False)


def feed(db, name, count):
    db.execute("""INSERT INTO stock_kol_reviews (review_id,trade_date,symbol,author_name,content_hash,published_at)
        SELECT i, ?, ?, ?, i, TIMESTAMP '2026-12-25 12:00:00' + i * INTERVAL 1 SECOND FROM range(?) t(i)""",
               [DAY, SYM, name, count])


def test_p1_01_all_filtered_empty_olap_returns_today_and_empty_rankings(db):
    feed(db, "淘股吧人气热榜", 502)
    empty = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        with client_for(DualLayerStorageClient(empty, db)) as client:
            response = client.get("/kol/rankings")
        assert response.status_code == 200
        data = response.json()
        assert data["anchor_date"] == datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        assert data["total_reviews"] == 0 and data["directions"] == data["stocks"] == []
    finally:
        empty.close()


def ingest(db, body, title=""):
    post = KolRawPost("东财股吧", "实盘甲", "甲", title, body, "", DAY)
    return collector_service.ingest_kol_posts(
        db, [post], default_symbol="300024.SZ", default_stock_name="机器人", force_admit=True, trade_date_iso=DAY,
    )["saved_reviews"]


def test_p1_02_topic_punctuation_rejected_at_ingest_and_read(db):
    directory(db)
    topics = ["【机器人】：板块指数大涨", "题材催化 、 $机器人$看多", "行业：【机器人】大涨"]
    topics.extend("$机器人$ 、 " + term + "大涨" for term in ("概念", "行业", "产业链", "赛道", "题材", "方向", "指数"))
    admitted = ingest(db, topics[0])
    for i, topic in enumerate(topics, 1):
        review(db, i, "300024.SZ", name="机器人", text=topic)
    review(db, 21, "300024.SZ", name="机器人", text="【机器人】：板块指数大涨，300024.SZ 看多")
    review(db, 22, "300024.SZ", name="机器人", text="【机器人】：加仓")
    ranked = get_kol_hot_rankings(db)
    assert (admitted, ranked["total_reviews"]) == (0, 2)
    assert all(not _extract_mentions_from_text_offline(db, t) for t in topics)


def test_p1_03_long_posts_retain_per_symbol_evidence_through_revalidation(db):
    directory(db)
    body = "文" * 610 + "机器人（300024）看多" + "文" * 700 + "【数字人】回踩"
    assert ingest(db, body, title="题" * 120) == 2
    rows = db.fetchall_dicts("SELECT symbol,raw_excerpt,summary_text FROM stock_kol_reviews ORDER BY symbol")
    ranked = get_kol_hot_rankings(db)
    assert {s["symbol"] for s in ranked["stocks"]} == {"300024.SZ", "920670.BJ"}
    assert "300024" in rows[0]["raw_excerpt"] and "【数字人】" in rows[1]["raw_excerpt"]
    assert all(len(r["raw_excerpt"]) <= 600 and len(r["summary_text"]) <= 180 for r in rows)


def test_p1_04_whitespace_accounts_filtered_before_sql_limit(db):
    review(db)
    review(db, 2, author="飞火资讯\t")
    assert get_recent_kol_reviews(db, limit=1)["reviews"][0]["author_name"] == "实盘甲"
    spaces = [chr(i) for i in range(0x3001) if chr(i).isspace()]
    for i, pad in enumerate(spaces, 3):
        name = pad + "飞火资讯" + pad
        assert is_automated_kol_account(name)
        review(db, i, author=name)
    db.execute("INSERT INTO kol_authors (author_id,display_name) VALUES ('bot',?)", ["东财人气榜\t"])
    review(db, 45, author="旧昵称", aid="bot")
    assert [r["author_name"] for r in get_recent_kol_reviews(db, limit=1)["reviews"]] == ["实盘甲"]
    assert get_recent_kol_reviews(db)["total"] == 1


def test_p1_05_public_recent_limit_matches_route(db):
    feed(db, "实盘乙", 200)
    with client_for(db) as client:
        response = client.get("/kol/reviews/recent?limit=150")
        assert response.status_code == 200
        assert client.get("/kol/reviews/recent?limit=151").status_code == 422
    result = response.json()
    assert result["total"] == len(result["reviews"]) == 150
    assert [r["review_id"] for r in result["reviews"]] == [str(i) for i in range(199, 49, -1)]


def test_p1_06_negated_actions_cannot_suggest_an_entry(db):
    directory(db)
    examples = ["东方财富(300059)不建议介入", "【中国软件】不建议建仓", "【数字人】不要抄底"]
    assert [_extract_mentions_from_text_offline(db, t)[0]["stance"] for t in examples] == ["BEAR"] * 3
    for prefix in "不建议 不要 别 切忌 勿 暂不 不适合 慎".split():
        for action in "介入 建仓 追高 打板 抄底 低吸 买入 加仓 上车 进场 参与 追涨 接盘".split():
            assert _infer_local_stance(prefix + action) == "BEAR", (prefix, action)
    assert _infer_local_stance("不看空") == "WATCH"
    assert _infer_local_stance("不建议打板，但是等分歧低吸") == "PULLBACK"


def test_p1_07_branch_search_selects_whole_trader_before_display_cap(db, monkeypatch):
    branches = ["北京总部", *[f"沪上分部{i}" for i in range(7)]]
    monkeypatch.setattr(seat_window, "_load_hotmoney_seat_dict",
                        lambda cfg: [(b, "呼家楼", "") for b in branches])
    for i, name in enumerate(reversed(branches), 1):
        seat(db, name, "2026-12-24", i)
    quote(db, "2026-12-24", 10)
    quote(db, DAY, 11)
    trader = get_seat_leaderboard(db, search="呼家楼", verified_only=True)["items"]
    assert len(trader) == 1 and trader[0]["appearances"] == 8
    assert get_seat_leaderboard(db, search="北京总部")["items"] == trader
    assert get_seat_leaderboard(db, group_by="branch", search="北京总部")["items"][0]["appearances"] == 1
    for day in (None, "2026-12-24"):
        stats = get_seat_dossier(db, "呼家楼", trade_date=day, verified_only=True)["stats"]
        assert stats["tracked_next_count"] == trader[0]["tracked_calls"] == 8


def test_p1_08_live_and_historical_forward_cutoffs_when_quotes_lead_lhb(db):
    name = "样本东路营业部"
    for day, price in zip(range(22, 26), (10, 11, 12, 13), strict=True):
        quote(db, f"2026-12-{day}", price)
    seat(db, name, "2026-12-22")
    seat(db, name, "2026-12-24")
    leader = get_seat_leaderboard(db, group_by="branch", verified_only=False)["items"][0]
    for day in (None, "2026-12-24", "20261224", DAY):
        stats = get_seat_dossier(db, name, trade_date=day)["stats"]
        assert stats["tracked_next_count"] == leader["tracked_calls"] == 2
        assert stats["t3_close_avg_pct"] == leader["t3_close_avg_pct"] == 30
    replay = get_seat_dossier(db, name, trade_date="2026-12-22")["stats"]
    assert replay["tracked_next_count"] == 0 and replay["t3_close_avg_pct"] is None


def brief(db, day, **kwargs):
    return briefing_sections(
        db, day, mainlines=[], mem_map={}, dir_map={SYM: {"industry": "未来行业"}}, snap_by_sym={},
        sealed={}, stage_key="", space_dragons=[], broken_board_watch=[], broken_boards=[],
        limit_downs_and_nukes=[], deep_retrace_traps=[], **kwargs,
    )


def test_p1_09_no_future_industries_in_local_remote_and_offline_panorama(db):
    past = "2026-12-10"
    for day in (past, DAY):
        seat(db, "本地样本", day)
        db.execute("INSERT INTO intel_lhb_summary (trade_date,symbol,name) VALUES (?,?,'样本')", [day, SYM])
    db.execute("""INSERT INTO stock_directory (symbol,code,name,industry,updated_at)
               VALUES (?, '600001', '样本', '未来行业', '2026-12-13')""", [SYM])
    stocks, seats = local_lhb(db, past)
    local = _build_offline_panoramic(db, past)
    remote = brief(db, past, lhb_stocks=[{"symbol": SYM, "industry": "未知来源"}], lhb_seats=seats)
    assert [stocks[0]["industry"], *(p["dragon_tiger"]["listed_stocks"][0]["industry"]
                                    for p in (local, remote))] == ["A股"] * 3
    db.execute("INSERT INTO stock_industry_history VALUES (?, '2026-12-10 07:00:00', '当时行业')", [SYM])
    assert brief(db, past)["dragon_tiger"]["listed_stocks"][0]["industry"] == "当时行业"
    assert brief(db, DAY)["dragon_tiger"]["listed_stocks"][0]["industry"] == "未来行业"


def test_p1_10_panoramic_replays_admin_alias_and_fingerprints_effective_revision(db):
    branch = "华鑫证券有限责任公司上海徐汇区瑞平路证券营业部"
    for date in ("2026-12-18", "2026-12-24", DAY):
        seat(db, branch, date)
    key = normalize_seat_pattern(branch)
    db.execute("""INSERT INTO lhb_seat_aliases
               (alias_id, seat_pattern, normalized_pattern, trader_name, source, created_at, updated_at)
               VALUES ('alias', ?, ?, '新名', 'ADMIN', '2026-12-20', '2026-12-26')""", [branch, key])
    base = dict(alias_id="alias", seat_pattern=branch, normalized_pattern=key, tier="S",
                shared_branch_risk=False, style_tag="", source="ADMIN", is_active=True)
    changes = [{**base, "effective_at": f"2026-12-{d} 00:00:00", "trader_name": label}
               for d, label in ((20, "旧名"), (26, "新名"))]
    set_setting(db, KEY, changes)
    rows, _, _ = seat_window._load_window_lhb_rows(db, days=1, as_of_day=DAY)
    assert rows[0]["trader_name"] == "旧名"
    snapshot = review_metadata(db, DAY)
    result = brief(db, DAY, metadata=snapshot)
    actual = result["dragon_tiger"]["listed_stocks"][0]["buy_seats"][0]
    assert (actual["role_type"], actual["trader_name"]) == ("HOT", "旧名")
    assert snapshot.cacheable
    assert snapshot.prior_aliases["2026-12-18"] == []
    assert snapshot.prior_aliases["2026-12-24"][0]["trader_name"] == "旧名"
    changes[1]["trader_name"] = "隔日再改名"
    set_setting(db, KEY, changes)
    assert review_metadata(db, DAY).fingerprint == snapshot.fingerprint
    changes[0]["trader_name"] = "修正历史"
    set_setting(db, KEY, changes)
    assert review_metadata(db, DAY).fingerprint != snapshot.fingerprint
    assert review_metadata(db, "2026-12-26").alias_rows[0]["trader_name"] == "隔日再改名"
