"""v3.0 Trading Workstation Tests: Full-Market Pinyin Search, Multi-Period K-Line + MACD, Watchlist, Monitor Rules & 3 AI Agents."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.services.monitor_service import evaluate_rules_for_ticks
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def v3_client(tmp_path):
    db = DuckDBClient(tmp_path / "v3_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as c:
        yield c, db
    reset_db_singleton(None)


def test_full_market_search_by_pinyin_and_multi_period_kline(v3_client) -> None:
    client, _db = v3_client

    # Search by pinyin initials (gzmt -> 贵州茅台, hstc -> 华胜天成)
    r_gzmt = client.get("/api/v1/market/search", params={"q": "gzmt"})
    assert r_gzmt.status_code == 200
    assert any(x["symbol"] == "600519.SH" for x in r_gzmt.json())

    r_hstc = client.get("/api/v1/market/search", params={"q": "hstc"})
    assert r_hstc.status_code == 200
    assert r_hstc.json()[0]["symbol"] == "600410.SH"

    # Universal K-line across day / week / month / intraday including non-seeded arbitrary A-share 600519.SH
    for period in ("day", "week", "month", "intraday"):
        res = client.get("/api/v1/market/kline/600519.SH", params={"period": period})
        assert res.status_code == 200
        d = res.json()
        assert d["symbol"] == "600519.SH"
        assert d["name"] == "贵州茅台"
        assert len(d["bars"]) >= 10
        assert len(d["intraday_bars"]) >= 15
        assert len(d["chip_bins"]) == 16
        assert "dif" in d["bars"][-1] and "macd" in d["bars"][-1] and "ma60" in d["bars"][-1]

    assert len(client.get("/api/v1/market/auction-scan").json()) >= 5
    assert len(client.get("/api/v1/market/limit-radar").json()) >= 5


def test_watchlist_monitor_rules_and_trigger_engine(v3_client) -> None:
    client, db = v3_client
    reg = client.post("/api/v1/auth/register", json={"username": "watch_user", "password": "password123"})
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["user_id"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # Add 贵州茅台 to watchlist
    wl_add = client.post("/api/v1/watchlist", headers=hdr, json={"symbol": "600519", "group_name": "核心观察"})
    assert wl_add.status_code == 200
    assert any(x["symbol"] == "600519.SH" for x in wl_add.json()["items"])

    # Create monitor rule and evaluate against live ticks
    cr = client.post(
        "/api/v1/monitor/rules",
        headers=hdr,
        json={"symbol": "600410.SH", "name": "华胜天成", "rule_type": "PRICE_BELOW", "threshold": 14.0, "note": "5日线低吸"},
    )
    assert cr.status_code == 200
    rule_id = cr.json()["rule_id"]

    alerts = evaluate_rules_for_ticks(db, uid, {"600410.SH": {"price": 13.85, "pct_chg": -1.2}})
    assert len(alerts) == 1
    assert "到价低吸" in alerts[0]["message"]

    # Toggle & Delete rule
    tg = client.patch(f"/api/v1/monitor/rules/{rule_id}", headers=hdr, json={"enabled": False})
    assert tg.status_code == 200
    assert tg.json()[0]["enabled"] is False
    dl = client.delete(f"/api/v1/monitor/rules/{rule_id}", headers=hdr)
    assert dl.status_code == 200
    assert len(dl.json()) == 0


def test_three_stock_ai_agents_and_zero_key_leak(v3_client) -> None:
    client, db = v3_client
    reg = client.post("/api/v1/auth/register", json={"username": "ai_trader", "password": "password123"})
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["user_id"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # Ordinary trader MUST be blocked from overwriting platform LLM config (403 RBAC)
    denied = client.put(
        "/api/v1/agents/config",
        headers=hdr,
        json={"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": "sk-secret-do-not-leak"},
    )
    assert denied.status_code == 403

    # Promote account to platform admin and verify config update + zero key leak
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    cfg = client.put(
        "/api/v1/agents/config",
        headers=hdr,
        json={"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": "sk-secret-do-not-leak"},
    )
    assert cfg.status_code == 200
    assert cfg.json()["llm_configured"] is True
    assert "sk-secret-do-not-leak" not in str(cfg.json())

    # Clear runtime key to exercise built-in quant fallback deterministically
    client.put("/api/v1/agents/config", headers=hdr, json={"api_key": ""})

    # 1. Stock Analyst Agent (JSON + SSE streaming)
    diag = client.post(
        "/api/v1/agents/diagnose",
        headers=hdr,
        json={"symbol": "600410.SH", "question": "现在能低吸吗？"},
    )
    assert diag.status_code == 200
    txt = diag.json()["content"]
    assert "华胜天成" in txt
    assert "DuckDB" not in txt and "VWAP" not in txt

    stream_res = client.post(
        "/api/v1/agents/diagnose/stream",
        headers=hdr,
        json={"symbol": "600519.SH", "question": "帮我看看筹码和均线"},
    )
    assert stream_res.status_code == 200
    assert "[DONE]" in stream_res.text

    # 2. Intraday Sentinel Agent
    sent = client.post(
        "/api/v1/agents/sentinel-brief",
        headers=hdr,
        json={"symbol": "603366.SH", "event_text": "早盘放量急杀跌破均价线"},
    )
    assert sent.status_code == 200
    assert "日出东方" in sent.json()["content"]

    # 3. Daily Reviewer Agent
    rev = client.post("/api/v1/agents/daily-review", headers=hdr)
    assert rev.status_code == 200
    assert "明日交易计划" in rev.json()["content"]
