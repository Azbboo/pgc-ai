"""Unit & API contract tests for the 20-Track Panoramic Structure, Geo-Event & Theme Breakdown."""

from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.review.panoramic.anatomy_service import build_hardware_anatomy_payload
from app.domains.review.panoramic.anatomy_specs import ANATOMY_TRACK_SPECS, resolve_track_key
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def test_resolve_track_key_matches_all_twenty_panoramic_tracks() -> None:
    assert resolve_track_key("机器人概念") == "humanoid_robot"
    assert resolve_track_key("算力") == "ai_compute_rack"
    assert resolve_track_key("华为概念") == "ai_compute_rack"
    assert resolve_track_key("商业航天") == "commercial_aerospace"
    assert resolve_track_key("芯片") == "semiconductor_fab"
    assert resolve_track_key("固态电池") == "solid_state_battery"
    assert resolve_track_key("低空经济") == "low_altitude_evtol"
    assert resolve_track_key("智能驾驶") == "autonomous_driving"
    assert resolve_track_key("可控核聚变") == "nuclear_fusion"
    assert resolve_track_key("AI眼镜") == "ai_edge_devices"
    assert resolve_track_key("脑机接口") == "bci_med_robot"
    assert resolve_track_key("特高压") == "uhv_smart_grid"
    assert resolve_track_key("厄尔尼诺") == "el_nino_climate"
    assert resolve_track_key("红海航运") == "red_sea_geopolitics"
    assert resolve_track_key("全球矿产") == "global_minerals_map"
    assert resolve_track_key("关税") == "tariff_substitution_map"
    assert resolve_track_key("美联储降息") == "fed_rate_cut_cycle"
    assert resolve_track_key("AI应用") == "ai_agent_apps"
    assert resolve_track_key("并购重组") == "ma_debt_soe_reform"
    assert resolve_track_key("化工涨价") == "chemical_price_cycle"
    assert resolve_track_key("稳定币") == "stablecoin_crossborder_pay"
    assert resolve_track_key("抗量子密码") == "post_quantum_crypto"
    assert resolve_track_key("密码学") == "post_quantum_crypto"
    assert resolve_track_key("大消费") == "domestic_consumer"
    assert resolve_track_key("红利防御") == "dividend_defensive"
    assert resolve_track_key("ai_compute_rack") == "ai_compute_rack"
    assert len(ANATOMY_TRACK_SPECS) == 23
    kinds = {t.kind for t in ANATOMY_TRACK_SPECS}
    assert kinds == {"hardware_3d", "geo_map", "macro_flow"}
    assert sum(1 for t in ANATOMY_TRACK_SPECS if t.kind == "hardware_3d") == 11
    assert sum(1 for t in ANATOMY_TRACK_SPECS if t.kind == "geo_map") == 4
    assert sum(1 for t in ANATOMY_TRACK_SPECS if t.kind == "macro_flow") == 8


def test_hardware_anatomy_aggregates_real_5d_and_flags_high_chasing(public_workspace, tmp_path) -> None:
    db = DuckDBClient(tmp_path / "anatomy.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)

    base = date(2026, 11, 20)
    rows = []
    # Seed 5 days of screener_daily_snapshot for 3 humanoid_robot head stocks:
    # - 688400.SH (凌云光): leader +10% today
    # - 688322.SH (奥比中光-W): surged +30% over 5 days -> MUST be flagged HIGH (高位观察), not LURK/CATCHUP!
    # - 002415.SZ (海康威视): +2.4% today, +3.6% over 5 days, volume expanding -> CATCHUP (低位补涨)!
    # - 688088.SH (虹软科技): +0.4% today, +0.9% over 5 days -> LURK (滞涨潜伏)!
    for d_off in range(5):
        td = base + timedelta(days=d_off)
        is_last = d_off == 4
        rows.extend(
            [
                (td, "688400.SH", "凌云光", 30.0, 33.0, 29.8, 33.0 if is_last else 30.0, 30.0, 10.0 if is_last else 1.5, 220000.0 if is_last else 120000.0, 12.5),
                (td, "688322.SH", "奥比中光-W", 45.0, 52.0, 44.5, 52.0 if is_last else 40.0 + d_off * 2.5, 40.0 if d_off == 0 else 40.0 + (d_off - 1) * 2.5, 4.0 if is_last else 6.5, 180000.0, 9.8),
                (td, "002415.SZ", "海康威视", 31.0, 32.0, 30.8, 31.8 if is_last else 30.9, 30.7 if d_off == 0 else 31.0, 2.4 if is_last else 0.3, 260000.0 if is_last else 130000.0, 18.2),
                (td, "688088.SH", "虹软科技", 40.0, 40.6, 39.8, 40.3 if is_last else 40.1, 40.0 if d_off == 0 else 40.1, 0.4 if is_last else 0.1, 100000.0, 4.1),
            ]
        )
    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    td_last = (base + timedelta(days=4)).isoformat()
    db.execute(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, '688400.SH', '凌云光', 'u', FALSE, 2, 1.5, '09:42', 0, 33.0, 10.0, 12.5)
        """,
        [td_last],
    )

    payload = build_hardware_anatomy_payload(db, track_key="humanoid_robot", trade_date=td_last)
    assert payload["has_live_quotes"] is True
    assert len(payload["tracks_index"]) == 23
    at = payload["active_track"]
    assert at["track_key"] == "humanoid_robot"
    assert at["kind"] == "hardware_3d"
    assert len(at["parts"]) == 6

    head = next(p for p in at["parts"] if p["part_id"] == "robot_head")
    assert head["zt_count"] == 1
    by_sym = {s["symbol"]: s for s in head["stocks"]}
    assert by_sym["688400.SH"]["role_type"] == "ANCHOR"
    assert by_sym["688322.SH"]["role_type"] == "HIGH"
    assert by_sym["002415.SZ"]["role_type"] == "CATCHUP"
    assert by_sym["688088.SH"]["role_type"] == "LURK"
    assert by_sym["688322.SH"]["cum_5d_pct"] == 30
    assert by_sym["002415.SZ"]["vol_mult_5d"] is None
    assert by_sym["002415.SZ"]["vol_mult_1d"] == 2
    assert "上一交易日" in by_sym["002415.SZ"]["reason"]
    assert head["cum_20d_pct"] is None and head["sample_20d"] == 0
    assert head["sample_5d"] == 4
    assert at["strongest_part_code"] == head["code"]
    earlier = build_hardware_anatomy_payload(db, track_key="humanoid_robot", trade_date="1990-01-01")
    assert not earlier["has_live_quotes"] and earlier["emerging_radar"] == []
    assert earlier["active_track"]["cum_5d_pct"] is None
    assert all(p["stage_key"] == "UNKNOWN" for p in earlier["active_track"]["parts"])

    # Zero forbidden tech jargon check across all 20 tracks (AGENTS.md Redline 2)
    for spec in ANATOMY_TRACK_SPECS:
        track_payload = build_hardware_anatomy_payload(db, track_key=spec.track_key, trade_date=td_last)
        serialized = json.dumps(track_payload, ensure_ascii=False)
        for forbidden in ("VWAP", "VBP", "SOP", "DuckDB", "MeoZ", "JWT", "JSON", "Treemap", "NaN", "Infinity", "工程"):
            assert forbidden not in serialized, f"Forbidden token {forbidden!r} in {spec.track_key}"

    # Verify HTTP API endpoint contract for hardware, geo_map (El Nino), and macro_flow (Fed Rate Cut)
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/review/hardware-anatomy", params={"theme": "商业航天", "trade_date": td_last})
        assert resp.status_code == 200
        body = resp.json()
        assert body["active_track"]["track_key"] == "commercial_aerospace"
        assert len(body["active_track"]["parts"]) == 5

        resp_geo = client.get("/api/v1/review/hardware-anatomy", params={"track": "el_nino_climate", "trade_date": td_last})
        assert resp_geo.status_code == 200
        geo_at = resp_geo.json()["active_track"]
        assert geo_at["kind"] == "geo_map"
        assert geo_at["geo_origin"] is not None
        assert all(p["geo_lon"] is not None and p["geo_lat"] is not None for p in geo_at["parts"])

        resp_macro = client.get("/api/v1/review/hardware-anatomy", params={"track": "fed_rate_cut_cycle", "trade_date": td_last})
        assert resp_macro.status_code == 200
        macro_at = resp_macro.json()["active_track"]
        assert macro_at["kind"] == "macro_flow"
        assert macro_at["causal_root"]
        assert all(p["causal_bridge"] for p in macro_at["parts"])

        # Auth gate check: unauthenticated write/generate must be 401
        assert client.post("/api/v1/review/panoramic-tracks/generate", json={"concept_name": "宠物经济"}).status_code == 401
        assert client.post("/api/v1/review/panoramic-tracks", json={"track": {}}).status_code == 401
        assert client.post("/api/v1/review/panoramic-tracks/publish", json={"track": {}}).status_code == 401

    reset_db_singleton(None)


def test_dynamic_track_anti_hallucination_isolation_and_fallback(tmp_path) -> None:
    import asyncio

    from app.config import Settings
    from app.domains.review.panoramic.ai_track_factory import generate_dynamic_track_draft
    from app.domains.review.panoramic.custom_tracks_store import (
        delete_public_track,
        delete_user_track,
        publish_public_track,
        save_user_track,
    )

    db = DuckDBClient(tmp_path / "dynamic_atlas.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)

    td = "2026-11-24"
    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (td, "002415.SZ", "海康威视", 31.0, 32.0, 30.8, 31.8, 31.0, 2.58, 200000.0, 15.0),
            (td, "688489.SH", "三未信安", 42.0, 46.2, 41.8, 46.2, 42.0, 10.0, 120000.0, 8.2),
            (td, "603232.SH", "格尔软件", 16.0, 17.6, 15.9, 17.6, 16.0, 10.0, 180000.0, 6.5),
            (td, "688027.SH", "国盾量子", 210.0, 224.0, 208.0, 222.0, 210.0, 5.71, 90000.0, 19.4),
        ],
    )

    # 1. Anti-hallucination verifier: fixes typo digit by stock name AND discards fake stock
    saved, discarded = save_user_track(
        db,
        "user_alpha",
        {
            "name": "深海科技探索",
            "short_name": "深海科技",
            "kind": "macro_flow",
            "parts": [
                {
                    "name": "深海传感探测",
                    "cost_share_pct": 50,
                    "stocks": [
                        {"name": "海康威视", "symbol": "002499.SZ", "part_note": "故意写错代码靠名称纠偏"},
                        {"name": "宇宙虚构股份", "symbol": "999999.SH", "part_note": "不存在的幻觉股"},
                    ],
                }
            ],
        },
    )
    assert saved["parts"][0]["core_stocks"][0][0] == "002415.SZ"
    assert "宇宙虚构股份" in discarded

    # 2. Strict per-user tenant isolation: user_alpha sees 24 tracks, user_beta still sees 23
    p_alpha = build_hardware_anatomy_payload(db, track_key=saved["track_key"], trade_date=td, user_id="user_alpha")
    p_beta = build_hardware_anatomy_payload(db, trade_date=td, user_id="user_beta")
    assert len(p_alpha["tracks_index"]) == 24
    assert p_alpha["active_track"]["source"] == "user"
    assert len(p_beta["tracks_index"]) == 23
    assert all(t["track_key"] != saved["track_key"] for t in p_beta["tracks_index"])

    # 3. Admin public promotion makes track visible to ALL users
    pub, _ = publish_public_track(db, "admin_root", saved)
    p_anon = build_hardware_anatomy_payload(db, track_key=pub["track_key"], trade_date=td, user_id=None)
    assert len(p_anon["tracks_index"]) == 24
    assert p_anon["active_track"]["source"] == "public"

    # 4. Zero-LLM deterministic quant fallback works cleanly offline
    offline_cfg = Settings(llm_api_key="", meoz_api_key="")
    gen = asyncio.run(
        generate_dynamic_track_draft(
            db,
            "user_alpha",
            concept_name="宠物经济",
            catalyst_note="国产宠粮出海高景气",
            trade_date=td,
            settings=offline_cfg,
        )
    )
    assert gen["verification"]["engine"] == "本地量化引擎"
    assert gen["verification"]["verified_stock_count"] >= 1
    assert len(gen["draft"]["parts"]) >= 1

    # 5. Clean deletion
    assert delete_user_track(db, "user_alpha", saved["track_key"]) is True
    assert delete_public_track(db, "admin_root", pub["track_key"]) is True
    assert len(build_hardware_anatomy_payload(db, trade_date=td, user_id="user_alpha")["tracks_index"]) == 23
    reset_db_singleton(None)


def test_missing_day_does_not_shift_anatomy_windows_or_infer_limits(tmp_path):
    from app.domains.review.panoramic.anatomy_quotes import load_snapshots
    db = DuckDBClient(tmp_path / "periods.duckdb", DEFAULT_SCHEMA_PATH)
    db.init_schema()
    base = date(2026, 11, 1)
    symbols = ["688400.SH", "688322.SH", "002415.SZ"]
    rows = [
        (base+timedelta(days=i), s, "样本", 100+i,100+i, 99+i,100+i, 99+i, 12, 200 if i==20 else 100, 1)
        for i in range(21) for s in symbols
        if not (s==symbols[1] and i==17 or s==symbols[2] and i==15)
    ]
    db.executemany("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""", rows)
    out = load_snapshots(db, str(base+timedelta(days=20)), symbols)
    assert out[symbols[0]]["cum_20d_pct"]==20
    assert out[symbols[0]]["vol_mult_5d"]==2
    assert out[symbols[0]]["boards"]==0
    assert out[symbols[1]]["cum_5d_pct"] is None
    assert out[symbols[2]]["cum_5d_pct"]==4.35
    assert out[symbols[2]]["vol_mult_5d"] is None
    assert out[symbols[2]]["cum_20d_pct"] is None
    db.close()
