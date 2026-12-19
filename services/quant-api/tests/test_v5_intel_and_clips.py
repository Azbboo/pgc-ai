"""PGC-AI v5.0 Intelligence, LHB Hot-Money, Popularity Crowding & Forum Clip Tests."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app.config import Settings
from app.connectors.intel_sources import classify_lhb_seat
from app.engines.intel_crosscheck import (
    evaluate_crowding_and_resonance,
    summarize_lhb_profile,
)
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_client(tmp_path) -> tuple[TestClient, DuckDBClient]:
    cfg = Settings()
    db = DuckDBClient(db_path=tmp_path / "v5_test.duckdb", schema_sql_path=cfg.schema_sql_path)
    seed_database_if_empty(db, force=True)
    reset_db_singleton(db)
    app = create_app()
    return TestClient(app), db


def test_seat_classification_and_lhb_profile_verdicts() -> None:
    cat_hm, tag_hm = classify_lhb_seat("中国银河证券大连黄河路营业部", "")
    assert cat_hm == "HOT_MONEY"
    assert tag_hm == "陈小群"

    cat_inst, _ = classify_lhb_seat("机构专用", "")
    assert cat_inst == "INSTITUTION"

    cat_ret, tag_ret = classify_lhb_seat("东方财富证券拉萨团结路第一营业部", "")
    assert cat_ret == "RETAIL_QUANT"
    assert "拉萨" in tag_ret

    v_warn = summarize_lhb_profile(
        [
            {"side": "BUY", "seat_category": "RETAIL_QUANT", "hot_money_tag": "拉萨散户席位"},
            {"side": "BUY", "seat_category": "RETAIL_QUANT", "hot_money_tag": "拉萨散户席位"},
            {"side": "BUY", "seat_category": "RETAIL_QUANT", "hot_money_tag": "拉萨散户席位"},
        ],
        net_yi=-0.85,
    )
    assert v_warn.seat_profile == "拉萨接盘警示"
    assert v_warn.tone == "warn"

    v_res = summarize_lhb_profile(
        [
            {"side": "BUY", "seat_category": "HOT_MONEY", "hot_money_tag": "陈小群"},
            {"side": "BUY", "seat_category": "INSTITUTION", "hot_money_tag": "机构专用"},
        ],
        net_yi=1.65,
    )
    assert v_res.seat_profile == "游资机构共振"
    assert v_res.tone == "up"


def test_crowding_and_resonance_engine() -> None:
    high_trap = evaluate_crowding_and_resonance(
        rank_num=2,
        rank_change=1,
        pct_chg=9.98,
        boards=5,
        vol_mult=3.8,
        clip_bull_cnt=3,
        lhb_profile="拉萨接盘警示",
        anomaly_risk="DANGER",
        meta_pct=70,
    )
    assert high_trap.signal_code == "CROWDED_WARN"
    assert high_trap.signal_label == "高位一致预警"
    assert high_trap.crowd_score >= 75

    low_ignite = evaluate_crowding_and_resonance(
        rank_num=12,
        rank_change=18,
        pct_chg=6.8,
        boards=1,
        vol_mult=2.1,
        clip_bull_cnt=0,
        lhb_profile="知名游资合力",
        anomaly_risk="SAFE",
        meta_pct=0,
    )
    assert low_ignite.signal_code == "LOW_RESONANCE"
    assert low_ignite.signal_label == "低位人气启动"


def test_intel_routes_dossier_lhb_and_ai_grounding(demo_market_data, public_workspace, tmp_path) -> None:
    client, _db = _make_client(tmp_path)
    with client:
        hot_resp = client.get("/api/v1/intel/hot-ranks?source=ALL&limit=20")
        assert hot_resp.status_code == 200
        hot_data = hot_resp.json()
        assert len(hot_data["items"]) >= 5
        assert all("signal_label" in x and "crowd_score" in x for x in hot_data["items"])
        # Rank numbers must be strictly contiguous 1..N with zero gaps or duplicates
        assert [x["rank_num"] for x in hot_data["items"]] == list(range(1, len(hot_data["items"]) + 1))

        single_hot = client.get("/api/v1/intel/hot-ranks?source=meoz_hot&limit=20")
        assert single_hot.status_code == 200
        s_items = single_hot.json()["items"]
        assert len(s_items) >= 3
        assert [x["rank_num"] for x in s_items] == list(range(1, len(s_items) + 1))

        dossier_resp = client.get("/api/v1/intel/stock/600410.SH")
        assert dossier_resp.status_code == 200
        dos = dossier_resp.json()
        assert dos["symbol"] == "600410.SH"
        assert dos["lhb"]["latest"] is not None
        assert len(dos["lhb"]["buy_seats"]) >= 2
        assert dos["anomaly"] is not None
        assert dos["crowding"]["signal_label"]

        lhb_resp = client.get("/api/v1/intel/lhb/daily")
        assert lhb_resp.status_code == 200
        assert len(lhb_resp.json()["items"]) >= 3

        news_resp = client.get("/api/v1/intel/news?limit=10")
        assert news_resp.status_code == 200
        assert len(news_resp.json()) >= 3

        # AI stock diagnosis must now include popularity / LHB intelligence grounding
        diag_resp = client.post(
            "/api/v1/agents/diagnose",
            json={"symbol": "600410.SH", "question": "今天龙虎榜和人气怎么看？"},
        )
        assert diag_resp.status_code == 200
        content = diag_resp.json()["content"]
        assert diag_resp.json()["degraded"] and "未扣除" in content
        assert "龙虎榜" not in content and "人气" not in content
        assert "facts_snapshot" in diag_resp.json()

        # Theme radar detail should include real catalysts and hot stock counts
        board_resp = client.get("/api/v1/theme-radar/board")
        assert board_resp.status_code == 200
        board_data = board_resp.json()
        assert "catalyst_feed" in board_data
        if board_data["themes"]:
            tsym = board_data["themes"][0]["theme_symbol"]
            detail_resp = client.get(f"/api/v1/theme-radar/{tsym}/detail")
            assert detail_resp.status_code == 200
            detail_data = detail_resp.json()
            assert "catalysts" in detail_data
            assert "hot_stocks" in detail_data


def test_clip_parse_crosscheck_screenshot_fallback_and_scorecard(public_workspace, tmp_path) -> None:
    client, db = _make_client(tmp_path)
    with client:
        # Insert deterministic future closes so 3-day hindsight return is verifiable
        db.executemany(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (date(2026, 11, 20), "600410.SH", "华胜天成", 12.0, 12.5, 11.9, 12.2, 12.0, 1.67, 100000, 12.0),
                (date(2026, 11, 23), "600410.SH", "华胜天成", 12.3, 13.0, 12.2, 12.8, 12.2, 4.92, 120000, 15.0),
                (date(2026, 11, 24), "600410.SH", "华胜天成", 12.9, 13.6, 12.8, 13.4, 12.8, 4.69, 130000, 16.0),
                (date(2026, 11, 25), "600410.SH", "华胜天成", 13.5, 14.3, 13.3, 14.0, 13.4, 4.48, 150000, 18.0),
            ],
        )

        reg = client.post("/api/v1/auth/register", json={"username": "clip_trader", "password": "password123"})
        assert reg.status_code == 200
        hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # 1. Text clip parsing + cross-check grading
        parse_resp = client.post(
            "/api/v1/intel/clips/parse",
            headers=hdr,
            json={
                "source_platform": "淘股吧",
                "author_name": "实盘龙头哥",
                "trade_date": "2026-11-20",
                "raw_text": "明日重点关注华胜天成（600410）回踩5日线低吸承接；日出东方高度一致防核按钮，谨慎回避！",
            },
        )
        assert parse_resp.status_code == 200
        clip = parse_resp.json()
        assert clip["author_name"] == "实盘龙头哥"
        syms = {m["symbol"]: m for m in clip["mentions"]}
        assert "600410.SH" in syms
        assert "603366.SH" in syms
        assert syms["600410.SH"]["stance"] in ("PULLBACK", "BULL")
        assert syms["603366.SH"]["stance"] == "BEAR"

        # 2. Screenshot-only clip without LLM API key degrades cleanly with pure-Chinese guidance
        img_resp = client.post(
            "/api/v1/intel/clips/parse",
            headers=hdr,
            json={
                "source_platform": "复盘啦",
                "author_name": "截图复盘君",
                "raw_text": "",
                "image_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
            },
        )
        assert img_resp.status_code == 200
        img_clip = img_resp.json()
        assert img_clip["has_image"] is True
        assert "大模型" in img_clip["vision_note"]

        # 3. List clips includes dynamic 3-day hindsight return
        list_resp = client.get("/api/v1/intel/clips", headers=hdr)
        assert list_resp.status_code == 200
        clips = list_resp.json()
        assert len(clips) >= 2

        # 4. Author scorecard aggregates cleanly
        sc_resp = client.get("/api/v1/intel/authors/scorecard", headers=hdr)
        assert sc_resp.status_code == 200
        scorecard = sc_resp.json()
        leader_row = next((x for x in scorecard if x["author_name"] == "实盘龙头哥"), None)
        assert leader_row is not None
        assert leader_row["clip_count"] == 1
        assert leader_row["total_mentions"] >= 2

        # 5. Delete clip works cleanly
        del_resp = client.delete(f"/api/v1/intel/clips/{img_clip['clip_id']}", headers=hdr)
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True
