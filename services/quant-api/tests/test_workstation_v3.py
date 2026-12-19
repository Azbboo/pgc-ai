"""v3.0 Trading Workstation Tests: Full-Market Pinyin Search, Multi-Period K-Line + MACD, Watchlist, Monitor Rules & 3 AI Agents."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.services.monitor_service import evaluate_rules_for_ticks
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from tests._us_test_helpers import seed_test_ashare_daily_history


@pytest.fixture()
def v3_client(public_workspace, tmp_path,monkeypatch):
    from datetime import datetime

    from app.domains.market import radar_service
    from app.domains.market.sessions import CN
    monkeypatch.setattr(radar_service,"now_cn",lambda:datetime(2026,12,8,10,0,tzinfo=CN))
    db = DuckDBClient(tmp_path / "v3_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    seed_test_ashare_daily_history(db, symbol="600519.SH", name="贵州茅台", trading_days=260, base_price=1520.0)
    app = create_app()
    with TestClient(app) as c:
        # Explicit auction + limit observations, independent of ordinary OHLC bars.
        db.execute("""INSERT OR REPLACE INTO daily_auction
            (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol, auc_vol_ratio)
            SELECT DATE '2026-12-08', symbol, name, 10.0, 1.5, 45000000, 4500000, 1.8 FROM (SELECT symbol, MAX(name) AS name FROM daily_quotes GROUP BY symbol)""")
        db.execute("""INSERT OR REPLACE INTO limit_pool_history
            (trade_date, symbol, name, close, pct_chg, limit_type, fd_amount_yi)
            SELECT DATE '2026-12-07', symbol, name, 10.0, 10, 'u', 0.5 FROM (SELECT symbol, MAX(name) AS name FROM daily_quotes GROUP BY symbol) LIMIT 10""")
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

    # Universal K-line across day / week / month / intraday (coerced -> day) without synthetic intraday curve
    for period in ("day", "week", "month", "intraday"):
        res = client.get("/api/v1/market/kline/600519.SH", params={"period": period})
        assert res.status_code == 200
        d = res.json()
        assert d["symbol"] == "600519.SH"
        assert d["name"] == "贵州茅台"
        assert len(d["bars"]) >= 10
        assert d["intraday_bars"] == []
        assert d["intraday_available"] is False
        assert len(d["chip_bins"]) == 16
        assert "dif" in d["bars"][-1] and "macd" in d["bars"][-1] and "ma60" in d["bars"][-1]

    unseeded = client.get("/api/v1/market/kline/601318.SH", params={"period": "day"})
    assert unseeded.status_code == 200
    ud = unseeded.json()
    assert ud["data_origin"] == "unavailable"
    assert ud["bars"] == []

    auc_items = client.get("/api/v1/market/auction-scan").json()
    assert len(auc_items) >= 5
    assert all(isinstance(x.get("aucStrength"), int) and 0 <= x["aucStrength"] <= 100 for x in auc_items)
    strengths = [x["aucStrength"] for x in auc_items]
    assert strengths == sorted(strengths, reverse=True)
    assert len(client.get("/api/v1/market/limit-radar").json()) >= 5


def test_watchlist_monitor_rules_and_trigger_engine(v3_client) -> None:
    client, db = v3_client
    reg = client.post("/api/v1/auth/register", json={"username": "watch_user", "password": "password123"})
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    uid = reg.json()["user"]["user_id"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # GET watchlist first initializes default seeded watchlist items with real quote + auction strength
    wl_init = client.get("/api/v1/watchlist", headers=hdr)
    assert wl_init.status_code == 200
    priced_wl = [x for x in wl_init.json()["items"] if x.get("price") is not None]
    assert len(priced_wl) >= 1
    for item in priced_wl:
        assert isinstance(item.get("aucStrength"), int)
        assert 0 <= item["aucStrength"] <= 100
        assert item.get("aucSignal") in ("极强抢筹", "竞价偏强", "平开承接", "竞价偏弱", "竞价核警")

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
    assert alerts[0]["rule_type"] == "PRICE_BELOW"
    assert alerts[0]["message"] == "华胜天成 观测价 13.85 元，符合股价 ≤ 14.00 元"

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
    assert diag.json()["name"]=="华胜天成" and diag.json()["degraded"] and "未扣除" in txt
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
    assert sent.json()["degraded"] and sent.json()["symbol"] == "603366.SH" and "未扣除" in sent.json()["content"]

    # 3. Daily Reviewer Agent
    rev = client.post("/api/v1/agents/daily-review", headers=hdr)
    assert rev.status_code == 200
    assert rev.json()["degraded"] and rev.json()["degraded_reason"] == rev.json()["content"]


def test_auction_strength_formula_monotonic_and_nan_safe() -> None:
    from app.domains.market.auction_strength import compute_auction_strength

    strong = compute_auction_strength(auc_pct=5.2, auc_amt_yi=1.2, auc_vol_ratio=4.5, auc_to_pre_vol_pct=4.2)
    flat = compute_auction_strength(auc_pct=0.0, auc_amt_yi=0.05, auc_vol_ratio=1.0, auc_to_pre_vol_pct=0.4)
    nuke = compute_auction_strength(auc_pct=-5.5, auc_amt_yi=1.5, auc_vol_ratio=5.0, auc_to_pre_vol_pct=4.0)
    nan_safe = compute_auction_strength(
        auc_pct=float("nan"),
        auc_amt_yi=float("inf"),
        auc_vol_ratio=float("nan"),
        auc_to_pre_vol_pct=0.0,
    )

    assert strong.score >= 80 and strong.signal == "极强抢筹"
    assert 45 <= flat.score <= 60 and flat.signal == "平开承接"
    assert nuke.score < 30 and nuke.signal == "竞价核警"
    assert strong.score > flat.score > nuke.score
    assert 0 <= nan_safe.score <= 100

def test_auction_and_limit_board_require_observed_records(v3_client) -> None:
    client, db = v3_client
    db.execute("DELETE FROM daily_auction")
    db.execute("DELETE FROM limit_pool_history")
    assert client.get("/api/v1/market/auction-scan").json() == []
    assert client.get("/api/v1/market/limit-radar").json() == []


def test_research_evidence_uses_observation_date_and_no_invented_targets(v3_client) -> None:
    from app.domains.trading_agent.advisor_views import facts_snapshot
    from app.services.agent_service import _build_stock_grounding_context

    _, db = v3_client
    historical = _build_stock_grounding_context(db, "600519.SH")
    snapshot = facts_snapshot({}, historical)
    assert historical["as_of"] and historical["as_of"] == snapshot["as_of"]
    assert "实时" not in str(snapshot) and snapshot["price"] == historical["price"]
    missing = _build_stock_grounding_context(db, "601318.SH")
    unknown = facts_snapshot({}, missing)
    assert not missing["quote_available"] and "price" not in unknown and "target_price" not in unknown
