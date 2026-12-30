"""ADR-006 Phase 3 AI Unification, Playbooks, Multi-Turn Memory, Tooling & Bug Regression Tests."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.copilot import us_copilot_service as us_cop
from app.domains.copilot.us_options_context import (
    format_us_analyze_prompt_context,
    format_us_draft_prompt_context,
)
from app.domains.review.diffusion_ai_service import run_diffusion_ai_deepdive
from app.domains.review.panoramic.ai_track_factory import generate_dynamic_track_draft
from app.domains.strategy.service import polish_top_pending_proposal_with_llm
from app.domains.trading_agent import runtime as agent_runtime
from app.domains.trading_agent.copilot_bridge import (
    build_unified_stock_diagnosis,
    load_recent_agent_history,
)
from app.domains.trading_agent.funnel_engine import _optional_llm_refine_picks
from app.domains.trading_agent.playbook_loader import (
    format_playbooks_prompt_block,
    load_distilled_playbooks,
)
from app.domains.trading_agent.tool_registry import execute_tool_call, get_openai_tool_schemas
from app.main import create_app
from app.services import agent_service
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def phase3_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "adr006_phase3.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_playbook_loader_bundled_json_and_zero_jargon() -> None:
    data = load_distilled_playbooks()
    assert len(data.get("global_empirical_guardrails") or []) >= 4
    block = format_playbooks_prompt_block("退潮", "auction")
    assert "明确立场" in block
    assert "反方唱空" in block
    for forbidden in ("ARB_0", "R08", "R03", "R09", "O2C", "MAIN_UP", "EBB"):
        assert forbidden not in block


def test_tool_registry_auction_snapshot_and_enriched_dossier(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "tools.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    d0 = date(2026, 11, 27)
    now = datetime(2026, 11, 27, 9, 25, 15)
    db.execute(
        """
        INSERT INTO daily_auction (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol, auc_vol_ratio, auc_to_pre_vol_pct, auc_net, kp_nuke_flag)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [d0, "600410.SH", "华胜天成", 14.5, 3.2, 4.2e7, 2.9e6, 2.8, 5.1, 1.5e7, False],
    )
    db.execute(
        """
        INSERT INTO auction_candidates_daily
        (candidate_id, trade_date, symbol, name, strategy_tags_json, hunter_score, hunter_grade, sector_name, sector_score, dual_ai_prob, verdict_tier, is_frozen, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ["c1", d0, "600410.SH", "华胜天成", '["r08_weak_to_strong"]', 82.0, "A", "算力", 17, 74.0, "CORE_MEAT", True, now],
    )

    schemas = get_openai_tool_schemas("CN_A")
    names = {s["function"]["name"] for s in schemas}
    assert "get_auction_snapshot" in names

    gate = {"emotion_stage": "主升", "position_cap_pct": 70, "allow_new_buy": True}
    res_auc, _ = execute_tool_call(
        db, tool_name="get_auction_snapshot", arguments={"symbol": "600410.SH"}, user_id="", run_id="r1", market_gate=gate
    )
    assert res_auc["auction"]["auc_pct_chg"] == pytest.approx(3.2)
    assert res_auc["matrix_candidate"] == {}
    assert res_auc["trade_date"] == d0.isoformat()

    res_dos, _ = execute_tool_call(
        db, tool_name="get_stock_full_dossier", arguments={"symbol": "600410.SH"}, user_id="", run_id="r1", market_gate=gate
    )
    for k in ("ma60", "dif", "peak_chip_price", "ret_5d", "ret_10d", "t1_safe_cap_price", "auction_snapshot"):
        assert k in res_dos


def test_multiturn_memory_and_golden_scenarios(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "mem.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)

    # 1. Multi-turn memory in agent_service + non-naked sentinel + honest offline fallback
    captured_msgs: list[list[dict[str, str]]] = []

    async def _fake_llm(system_prompt, user_prompt, _settings=None, *, db=None, history_messages=None, usage_out=None):
        msgs = [{"role": "system", "content": system_prompt}, *(history_messages or []), {"role": "user", "content": user_prompt}]
        captured_msgs.append(msgs)
        return "立场：观望。触发价位：回踩5日线。失效条件：跌破10日线。反方风险：警惕高开兑现。"

    monkeypatch.setattr(agent_service, "_call_openai_compat_llm", _fake_llm)

    from app.domains.trading_agent import advisor_v2_stream

    async def step(_client, *, payload, **_):
        msgs=payload["messages"]
        text=await _fake_llm(msgs[0]["content"],msgs[-1]["content"],history_messages=msgs[1:-1])
        yield dict(kind="delta", text=text)
        yield dict(kind="step_complete",content=text,tool_calls=[],prompt_tokens=10,completion_tokens=20,truncated=False)

    monkeypatch.setattr(advisor_v2_stream,"post_step",step)
    monkeypatch.setattr(agent_runtime,"resolve_llm_route_chain",lambda *a,**k:[("https://fixture.invalid","test","unused")])
    asyncio.run(agent_service.run_stock_analyst(db, "u1", "600410.SH", "华胜天成第一问"))
    asyncio.run(agent_service.run_stock_analyst(db, "u1", "600410.SH", "第二问：如果明天高开8%怎么办？"))
    assert len(captured_msgs) == 2
    assert len(captured_msgs[1]) >= 4
    assert "华胜天成第一问" in json.dumps(captured_msgs[1], ensure_ascii=False)

    # Golden eval on unified diagnosis (ebb/anomaly/consistent high-open playbooks injected)
    ctx_anom = {
        "symbol": "600410.SH",
        "name": "华胜天成",
        "industry": "软件服务",
        "price": 15.0,
        "pctChg": 9.8,
        "volMult": 2.2,
        "ma5": 13.8,
        "ma10": 12.9,
        "ma20": 11.5,
        "ma60": 10.2,
        "ma_trend": "多头排列",
        "macd_state": "金叉",
        "peak_chip_price": 13.6,
        "strike_low": 13.7,
        "strike_high": 14.0,
        "stop_price": 12.6,
        "intel": {"anomaly_risk": "DANGER", "lhb_profile": "拉萨天团", "crowd_label": "过热"},
    }
    sys_p, usr_p = build_unified_stock_diagnosis(
        db, "u1", ctx_anom, "能追高吗", base_system_prompt=agent_service.SYSTEM_TRADER_PROMPT
    )
    assert "10天100%异动红线" in sys_p
    assert "反高开一致性铁律" in sys_p
    assert "ARB_0" not in usr_p and "ARB_0" not in sys_p

    # Sentinel must inject real stock & market context (no naked prompt)
    captured_msgs.clear()
    asyncio.run(agent_service.run_sentinel_brief(db, "u1", "600410.SH", "分时放量急拉"))
    assert "600410.SH" in captured_msgs[0][-1]["content"]
    assert "emotion_stage" in captured_msgs[0][-1]["content"]

    # Runtime session multi-turn loader
    now = datetime(2026, 12, 8, 10, 0, 0)
    db.execute(
        """
        INSERT INTO agent_runs (run_id, session_id, owner_user_id, market, trade_date, run_kind, symbol, query_text, status, brief_summary, started_at, finished_at)
        VALUES (?, ?, ?, 'CN_A', ?, 'USER_CHAT', '600410.SH', ?, 'COMPLETED', ?, ?, ?)
        """,
        ["r_prev", "ses_test_1", "u1", date(2026, 12, 8), "上一轮问600410", "上一轮回答建议观望低吸", now, now],
    )
    hist = agent_runtime._load_session_history_messages(db, session_id="ses_test_1", user_id="u1")
    assert len(hist) == 2 and hist[0]["content"] == "上一轮问600410"
    assert len(load_recent_agent_history(db, "u1", "analyst", "600410.SH")) >= 2


def test_honest_fallback_and_parse_failure_downgrade(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "fallback.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    db.execute(
        "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi) VALUES (?, '600410.SH', '华胜天成', 14.0, 15.0, 13.8, 14.8, 13.5, 9.6, 12.0)",
        [date(2026, 11, 27)],
    )

    # 1. ai_track_factory must NOT crash with Settings(llm_api_key=None)
    res_track = asyncio.run(
        generate_dynamic_track_draft(
            db, "u1", concept_name="软件服务", catalyst_note="算力国产替代", settings=Settings(llm_api_key=None, meoz_api_key="")
        )
    )
    assert res_track["verification"]["engine"] == "本地量化引擎"

    # 2. Daily reviewer, diffusion deepdive & strategy evolution report "量化规则视图" when offline
    cfg_none = Settings(llm_api_key=None, meoz_api_key="")
    rev = asyncio.run(agent_service.run_daily_reviewer(db, "u1", settings=cfg_none))
    assert rev["engine"] == "量化规则视图"
    assert rev["degraded"] and rev["degraded_reason"] == rev["content"] and "明日交易计划" not in rev["content"]

    diff = asyncio.run(run_diffusion_ai_deepdive(db, "u1", theme_name="算力", settings=cfg_none))
    assert diff["engine"] == "量化规则视图"

    # Strategy attribution review uses structured columns & skips template polish when offline
    db.execute(
        """
        INSERT INTO strategy_evolution_proposals
        (proposal_id, trade_date, strategy_id, strategy_name, base_version_id, proposed_version_tag,
         title, diagnosis_text, diff_items_json, proposed_params_json, baseline_metrics_json,
         proposed_metrics_json, attribution_json, status, engine_mode, created_at)
        VALUES (?, ?, 'r08_weak_to_strong', '主线分歧弱转强', 'v1', 'v1.1',
                '收严承接', '原摘要', '[]', '{}', '{}', '{}', '{}', 'PROPOSED', '内置量化', ?)
        """,
        ["prop_1", date(2026, 12, 8), datetime(2026, 12, 8, 16, 0, 0)],
    )
    reviewed = asyncio.run(polish_top_pending_proposal_with_llm(db))
    assert type(reviewed) is int and reviewed == 0
    assert db.fetch_scalar(
        "SELECT engine_mode FROM strategy_evolution_proposals WHERE proposal_id = 'prop_1'"
    ) == "内置量化"

    # 3. funnel_engine bad JSON downgrades honestly to FALLBACK / "量化规则视图"
    class _BadResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "非JSON乱码回复"}}]}

    class _FakeClient:
        def __init__(self, *a, **kw) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a) -> None:
            pass

        async def post(self, *a, **kw):
            return _BadResp()

    import app.domains.trading_agent.funnel_engine as fe

    monkeypatch.setattr(fe.httpx, "AsyncClient", _FakeClient)
    picks = [
        {
            "symbol": "600410.SH",
            "name": "华胜天成",
            "grade": "A",
            "_has_hard_veto": False,
            "quant_facts": {"pct_chg": 3.0},
            "conviction_summary": "x",
            "risk_counterpoints": ["r1"],
        }
    ]
    eng, tier, ttl, summ = asyncio.run(
        _optional_llm_refine_picks(
            db,
            picks,
            [{"title": "催化", "event_type": "POLICY", "strength": "HIGH"}],
            {"emotion_stage": "主升", "index_regime": "多头", "position_cap_pct": 70, "hard_vetoes": []},
            settings=Settings(llm_api_key="sk-test"),
        )
    )
    assert eng == "量化规则视图" and tier == "ENGINE_B" and ttl is None and summ is None


def test_us_copilot_word_boundary_and_prompt_enrichment() -> None:
    # Word-boundary prevents false positives on "capital"/"rapid" while blocking "API"/"Redis"/"工程"
    assert us_cop._contains_forbidden_terms("Strong capital inflow triggers rapid gamma squeeze.") is False
    assert us_cop._contains_forbidden_terms("Use Massive API key") is True
    assert us_cop._contains_forbidden_terms("Redis cache alert") is True
    assert us_cop._contains_forbidden_terms("内部工程调试") is True

    ctx = {
        "underlying": "NVDA",
        "spot_price": 140.0,
        "pct_chg": 2.4,
        "ivr": 62.5,
        "call_wall": 145.0,
        "put_wall": 135.0,
        "zero_gamma_flip": 138.0,
        "max_pain": 140.0,
        "total_net_gex": 12500000.0,
        "expirations": [{"expiration": "2026-12-18", "dte": 9}],
        "recent_flow_30m": [
            {
                "option_type": "call",
                "strike": 142.0,
                "expiration": "2026-12-18",
                "notional_usd": 350000.0,
                "side_sentiment": "ASK_BUY",
                "flow_tag": "SWEEP",
            }
        ],
    }
    txt_analyze = format_us_analyze_prompt_context(ctx)
    assert "Total Net GEX=12500000.0" in txt_analyze
    assert "SWEEP" in txt_analyze

    chain = {
        "calls": [{"occ_symbol": "O:NVDA261218C00140000", "strike": 140.0, "bid": 4.1, "ask": 4.3, "delta": 0.52, "iv": 0.45, "open_interest": 1200}],
        "puts": [{"occ_symbol": "O:NVDA261218P00140000", "strike": 140.0, "bid": 3.9, "ask": 4.1, "delta": -0.48, "iv": 0.46, "open_interest": 1100}],
    }
    txt_draft = format_us_draft_prompt_context(ctx, chain, None)
    assert "自适应控仓" in txt_draft
    assert "O:NVDA261218C00140000" in txt_draft
    assert "'delta': 0.52" in txt_draft


def test_review_endpoints_quota_enforcement(phase3_client) -> None:
    client, _db = phase3_client
    reg = client.post("/api/v1/auth/register", json={"username": "quota_user", "password": "password123"})
    assert reg.status_code == 200
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Exhaust user's real AI hourly quota via sentinel calls, then confirm both review endpoints enforce 429
    hit_limit = False
    for _ in range(60):
        resp = client.post("/api/v1/agents/sentinel-brief", headers=hdr, json={"symbol": "600410.SH", "event_text": "异动"})
        if resp.status_code == 429:
            hit_limit = True
            break
    assert hit_limit is True

    r1 = client.post("/api/v1/review/diffusion-ai-deepdive", headers=hdr, json={"theme_name": "算力"})
    r2 = client.post("/api/v1/review/panoramic-tracks/generate", headers=hdr, json={"concept_name": "软件服务"})
    assert r1.status_code == 429
    assert r2.status_code == 429
