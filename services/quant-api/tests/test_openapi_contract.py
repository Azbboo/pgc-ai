"""The legacy dictionary schema must still accept all public auction fields and the new AI phase."""

import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_auction_fast_loop import DAY
from test_auction_fast_loop import desk as desk

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import hot_cache, live_overlay_service, pipeline_service, stage_runner
from app.domains.auction.auction_writes import write_candidates
from app.domains.market.sessions import CN
from app.infra.redis_keys import auction_frozen_matrix_key
from app.main import create_app
from app.routes import auction
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


def test_auction_contract_matches_published_operations():
    published = Path(__file__).resolve().parents[3] / "packages/api-contract/openapi.json"
    paths = json.loads(published.read_text(encoding="utf-8"))["paths"]
    current = create_app().openapi()["paths"]
    for path in ("/api/v1/auction/matrix", "/api/v1/auction/run", "/api/v1/auction/dates"):
        assert current[path] == paths[path]


def test_pending_auction_response_keeps_legacy_fields_and_private_trace_out(public_workspace, monkeypatch):
    at = datetime(2026, 12, 4, 9, 26, tzinfo=CN)
    for module in (pipeline_service, live_overlay_service):
        monkeypatch.setattr(module, "now_cn", lambda: at)
    day = at.date().isoformat()
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            assert hot_cache.save_hot_auction_matrix(
                Settings(),
                day,
                {
                    "trade_date": day,
                    "is_frozen": True,
                    "ai_status": "pending",
                    "recorded_at_utc": "2026-12-04T01:25:08+00:00",
                    "candidates": [
                        {
                            "symbol": "600410.SH",
                            "name": "样本",
                            "strategy_tags": ["auction_hunter"],
                            "m_price": 10.1,
                            "auc_pct_chg": 1,
                            "hunter_score": 70,
                            "dual_ai_prob": 66,
                            "dual_ai_raw": 66,
                            "pro_score": 70,
                            "k3_risk": 12,
                            "dual_veto": False,
                            "verdict_tier": "WATCH",
                            "peer_rank": 1,
                            "sector_score": 12,
                            "auc_amt_yi": 1.2,
                            "auc_vol_ratio": 3,
                            "auc_to_pre_vol_pct": 1.1,
                            "ai_degraded_reason": "temporary",
                            "_original_hunter_score": 70,
                            "_original_updated_at": "2026-12-04T01:25:08Z",
                            "trace_payload": {"internal": True},
                            "similar_cases": [],
                            "_tail_guard_applied": True,
                        }
                    ],
                },
            )
            # Back the legacy cache with the same frozen row and its rank-zero trace.
            saved = hot_cache.load_hot_auction_matrix(Settings(), day)
            assert saved is not None
            stamp = datetime.fromisoformat(saved["recorded_at_utc"]).replace(tzinfo=None)
            saved["observed_matches"] = {
                "600410.SH": dict(m_price=10.1, auc_pct_chg=1, auc_vol=100, auc_amt=1.2e8,
                                  auc_vol_ratio=3, auc_to_pre_vol_pct=1.1)
            }
            with db.oltp_transaction():
                write_candidates(db, day, saved, stamp, recorded=True)
            response = client.get("/api/v1/auction/matrix", params={"strategy": "auction_hunter"})
            assert response.status_code == 200
            result = response.json()
            assert {
                "trade_date",
                "phase",
                "phase_label",
                "is_frozen",
                "is_historical_replay",
                "active_sector_filter",
                "engine_mode",
                "emotion",
                "sector_board",
                "nuclear_warnings",
                "overheat_warnings",
                "locked_limit_bellwethers",
                "strategy_counts",
                "calibration_summary",
                "candidates",
            } <= result.keys()
            assert result["ai_status"] == "pending" and result["ai_status_label"] == "量化秒出 · AI 评分中"
            assert result["phase_label"] == "09:25 已定格"
            row = result["candidates"][0]
            assert not {"trace_payload", "similar_cases", "_tail_guard_applied"} & row.keys()
            assert "ai_degraded_reason" not in row and not any(k.startswith("_") for k in row)
            assert row["quote_status"] == "PRE_OPEN" and row["cur_price"] is None
    finally:
        reset_db_singleton(None)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("sector_score", "10.5"),
        ("strategy_labels", "错误"),
        ("strategy_labels", [1]),
        ("pro_score", "1e999"),
        ("k3_risk", "-1e999"),
        ("auc_net_wan", "1e999"),
        ("nested", "NaN"),
        ("nested", "Infinity"),
        ("nested", "-Infinity"),
    ],
)
def test_invalid_remote_auction_returns_archive_without_server_error(desk, monkeypatch, field, bad):
    import fakeredis

    db, cfg, _, _, rt = desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    key = auction_frozen_matrix_key(DAY)
    saved = rt.get_json(key)
    item = saved["candidates"][0]
    item["sector_name"] = ""
    item[field] = {"extra": [bad]} if field == "nested" else bad
    raw = json.dumps(saved)
    if bad in ("1e999", "-1e999", "NaN", "Infinity", "-Infinity"):
        raw = raw.replace(json.dumps(bad), bad)
    remote = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(rt, "_sync_client", remote)
    remote.set(key, raw)
    app = FastAPI()
    app.include_router(auction.router)
    app.dependency_overrides[auction.get_db] = lambda: db
    app.dependency_overrides[auction.get_settings] = lambda: cfg
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/auction/matrix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["is_frozen"] and payload["ai_status"] == "quant_only"
    row = next(c for c in payload["candidates"] if c["symbol"] == item["symbol"])
    assert type(row["sector_score"]) is int and isinstance(row["strategy_labels"], list)
    assert all(isinstance(label, str) for label in row["strategy_labels"])
    assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
    assert not hot_cache.save_hot_auction_matrix(cfg, DAY, json.loads(raw))


@pytest.mark.parametrize("collection", ["candidates", "bellwethers"])
def test_candidate_fields_checked_before_write_and_on_read(desk, collection):
    db, cfg, _, _, rt = desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    key = auction_frozen_matrix_key(DAY)
    saved = rt.get_json(key)
    candidate = saved["candidates"][0]

    def reject(item):
        data = {**saved, collection: [item]}
        assert not hot_cache.save_hot_auction_matrix(cfg, DAY, data)
        rt.set_json(key, data)
        assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None

    for field in (
        "sector_score",
        "peer_rank",
        "m_price",
        "auc_pct_chg",
        "hunter_score",
        "dual_ai_prob",
        "dual_ai_raw",
        "pro_score",
        "k3_risk",
        "auc_amt_yi",
        "auc_vol_ratio",
        "auc_to_pre_vol_pct",
        "auc_net_wan",
    ):
        for value in (True, "2", None, float("nan"), float("inf")):
            reject({**candidate, field: value})
        if field != "auc_net_wan":
            reject({k: v for k, v in candidate.items() if k != field})
    for field in ("sector_score", "peer_rank"):
        reject({**candidate, field: 10.0})
    for field in ("strategy_tags", "strategy_labels"):
        reject({**candidate, field: ["样本", 4]})
        reject({**candidate, field: "错误"})


def test_immediate_read_after_manual_publication_rechecks_already_open_reader(tmp_path, monkeypatch):
    from app.domains.auction import history_query_service
    from app.storage import duckdb_client
    from app.storage.snapshot_publisher import publish_duckdb_snapshot

    monkeypatch.setattr(duckdb_client, "_RO_STAT_POLL_SECONDS", 120)
    monkeypatch.setattr(history_query_service, "now_cn", lambda: datetime(2026, 12, 7, 15, 5, tzinfo=CN))
    path = tmp_path / "reader.duckdb"
    writer = DuckDBClient(tmp_path / "writer.duckdb", DEFAULT_SCHEMA_PATH)
    reader = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    app = FastAPI()
    app.include_router(auction.router)
    app.dependency_overrides[auction.get_db] = lambda: reader
    try:
        with TestClient(app) as client:
            assert client.get("/auction/dates").json()["dates"] == []
            for index in (1, 2):
                writer.execute(
                    """INSERT INTO daily_auction(trade_date, symbol, m_price, auc_amt, auc_vol, auc_pct_chg)
                       VALUES (?, ?, 10.3, 150000000, 10000, 3)""",
                    [DAY, f"60000{index}.SH"],
                )
                assert publish_duckdb_snapshot(writer, path)
                response = client.get("/auction/dates")
                assert response.json()["dates"][0]["stock_count"] == index
    finally:
        reader.close()
        writer.close()


@pytest.mark.parametrize("collection", ["candidates", "bellwethers", "nuclear_warnings", "overheat_warnings"])
@pytest.mark.parametrize("name", [None, "   ", ""])
def test_missing_auction_name_rejected_and_restored_from_archive(desk, collection, name):
    db, cfg, _, adapter, rt = desk
    adapter.fetch_daily_auc.return_value[-1].update(auc_pct_chg=10.0, m_price=11.0)
    adapter.fetch_auc_kp_down.return_value = [adapter.fetch_daily_auc.return_value[0]]
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    key = auction_frozen_matrix_key(DAY)
    saved = rt.get_json(key)
    item = saved[collection][0]
    original = item.pop("name")
    if name is not None:
        item["name"] = name
    assert not hot_cache.save_hot_auction_matrix(cfg, DAY, saved)
    rt.set_json(key, saved)
    assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
    app = FastAPI()
    app.include_router(auction.router, prefix="/api/v1")
    app.dependency_overrides[auction.get_db] = lambda: db
    app.dependency_overrides[auction.get_settings] = lambda: cfg
    with TestClient(app) as client:
        response = client.get("/api/v1/auction/matrix")
    assert response.status_code == 200
    field = "locked_limit_bellwethers" if collection == "bellwethers" else collection
    found = next(row for row in response.json()[field] if row["symbol"] == item["symbol"])
    assert found["name"] == original == "样本股"
