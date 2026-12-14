"""Anti-regression tests for MeoZ daily sync & real-market Trading/Intel Agent quality."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, Settings
from app.connectors.research_sources.base import RawIntelRecord
from app.connectors.sync_meoz_daily import sync_rolling_20d_from_meoz
from app.domains.trading_agent.collector_service import _normalize_source_label
from app.domains.trading_agent.funnel_engine import (
    build_structured_catalysts,
    get_current_market_gate,
)
from app.domains.trading_agent.mapper_service import map_text_to_atlas_tracks
from app.storage.duckdb_client import DuckDBClient


class _FakeMeoZAdapter:
    """Minimal MeoZ adapter returning daily quotes WITHOUT vol_mult_5d / turnover_rate / OHLC."""

    def sync_manifest(self) -> dict[str, Any]:
        return {"revision": "test-rev-001", "interface_count": 90}

    def query(
        self,
        apiname: str,
        *,
        params: dict[str, Any] | None = None,
        fields: str | None = None,
        task_id: str | None = None,
        force_history: bool = False,
    ) -> list[dict[str, Any]]:
        if apiname == "tradecal":
            return [{"tradedate": "20261202"}, {"tradedate": "20261203"}]
        if apiname == "indexdaily":
            return [
                {"symbol": "000001.SH", "close": 3350.0, "pct_chg": -0.35},
                {"symbol": "399006.SZ", "close": 2210.0, "pct_chg": -0.82},
            ]
        if apiname == "emoindic_daily":
            return [{"limit_up_cnt": 88, "limit_down_cnt": 15, "seal_rate": 77.2, "max_board": 6, "turnover_yi": 16444.0}]
        if apiname == "daily":
            # Deliberately omit vol_mult_5d, turnover_rate, open, high, low, pre_close, and set name=None on row 2
            return [
                {"tradedate": "20261203", "symbol": "002281.SZ", "name": "光迅科技", "close": 123.7, "pct_chg": 6.76, "amount": 111.68e8},
                {"tradedate": "20261203", "symbol": "600839.SH", "name": None, "close": 7.82, "pct_chg": 2.76, "amount": 55.74e8},
            ]
        if apiname == "limit_pool":
            return [{"symbol": "002281.SZ", "consec_boards": 2}]
        if apiname == "longhubang_stock":
            return [{"symbol": "002281.SZ", "net_buy_amount": 1.8e8}]
        return []


def _make_db(tmp_path: Path, name: str) -> DuckDBClient:
    cfg = Settings(duckdb_path=str(tmp_path / name))
    return DuckDBClient(cfg.resolved_duckdb_path(), PROJECT_ROOT / "sql" / "schema.sql")


def test_sync_meoz_daily_handles_missing_numeric_columns(tmp_path: Path) -> None:
    db = _make_db(tmp_path, "sync_test.duckdb")
    cfg = Settings(meoz_api_key="test-key-redacted", duckdb_path=str(tmp_path / "sync_test.duckdb"))
    res = sync_rolling_20d_from_meoz(db, adapter=_FakeMeoZAdapter(), settings=cfg)

    assert res["status"] in ("success", "partial"), f"Expected sync success, got: {res}"
    assert res["latest_trade_date"] == "2026-12-03"
    assert res["synced_quotes"] == 2

    rows = db.fetchall_dicts("SELECT symbol, name, close, turnover_yi, vol_mult_5d FROM daily_quotes ORDER BY symbol")
    assert len(rows) == 2
    assert rows[0]["symbol"] == "002281.SZ"
    assert rows[0]["name"] == "光迅科技"
    assert abs(float(rows[0]["turnover_yi"]) - 111.68) < 0.05
    # Row with None name safely falls back to symbol instead of "None"
    assert rows[1]["name"] == "600839.SH"


def test_atlas_mapper_blocks_english_substring_false_positives() -> None:
    noise_headlines = [
        "Flock to lay off 28% of its staff",
        "Someone made a website to help you find your Spotify playlists",
        "Tiger Global in talks to back India's BharatPe at lower valuation",
        "This geothermal startup is betting lasers can slash drilling costs",
    ]
    for headline in noise_headlines:
        matches = map_text_to_atlas_tracks(headline)
        assert matches == [], f"Unexpected false-positive Atlas match for {headline!r}: {matches}"

    nvda_matches = map_text_to_atlas_tracks("Nvidia Blackwell GB200 liquid cooling datacenter demand surges")
    assert any(m["track_key"] == "ai_compute_rack" for m in nvda_matches)

    robot_matches = map_text_to_atlas_tracks("Tesla Optimus humanoid robot actuator supply chain update")
    assert any(m["track_key"] == "humanoid_robot" for m in robot_matches)


def test_market_gate_parses_real_emotion_header(tmp_path: Path, monkeypatch: Any) -> None:
    db = _make_db(tmp_path, "gate_test.duckdb")

    def _fake_panoramic(_db: DuckDBClient, trade_date: str | None = None) -> dict[str, Any]:
        return {
            "trade_date": "2026-12-03",
            "emotion_header": {
                "stage_key": "ebb",
                "stage_label": "退潮",
                "position_cap_pct": 15,
                "pulse_metrics": {
                    "zt_count": 88,
                    "dt_count": 15,
                    "break_rate_pct": 22.8,
                },
            },
        }

    monkeypatch.setattr("app.domains.trading_agent.funnel_engine.get_hotmoney_panoramic_review", _fake_panoramic)
    gate = get_current_market_gate(db, trade_date="2026-12-03")
    assert gate["emotion_stage"] == "退潮"
    assert gate["zt_cnt"] == 88
    assert gate["dt_cnt"] == 15
    assert gate["break_rate"] == 22.8
    assert gate["position_cap_pct"] <= 15
    assert gate["allow_new_buy"] is False


def test_domestic_catalyst_leads_overseas_and_source_labels_localized(tmp_path: Path) -> None:
    db = _make_db(tmp_path, "cat_test.duckdb")
    assert _normalize_source_label("yicai_home") == "第一财经"
    assert _normalize_source_label("cls_telegraph") == "财联社电报"

    raw = [
        RawIntelRecord(
            item_id="raw_overseas_1",
            trade_date="2026-12-03",
            source_tier="PUBLIC_FEED",
            source_name="海外产业RSS",
            category="OVERSEAS",
            title="Nvidia Blackwell GB200 servers ramp in Q4",
            summary="Datacenter rack shipments accelerating",
            atlas_tracks=["ai_compute_rack"],
            themes=["AI算力机柜"],
            symbols=["002837.SZ"],
        ),
        RawIntelRecord(
            item_id="raw_domestic_1",
            trade_date="2026-12-03",
            source_tier="INTERNAL",
            source_name="第一财经",
            category="FLASH",
            title="普洛斯算力中心引入浙江国资战略股东，国产液冷算力加速落地",
            summary="液冷与光模块产业链景气持续",
            atlas_tracks=["ai_compute_rack"],
            themes=["AI算力机柜"],
            symbols=["002837.SZ", "300502.SZ"],
        ),
    ]
    catalysts = build_structured_catalysts(db, "run_test", "2026-12-03", raw)
    assert len(catalysts) == 1
    assert "普洛斯算力中心" in catalysts[0]["title"]


def test_pulse_missing_fields_and_true_zero_survive_import(tmp_path: Path) -> None:
    import json

    from app.connectors.pulse_snapshot import daily_observations, store_pulse
    from app.connectors.sync_meoz_daily import import_local_snapshot

    db = _make_db(tmp_path, "incomplete.duckdb")
    row = daily_observations(
        [{"symbol": "000001.SH", "close": 3587.5, "pct_chg": 0}],
        {"limit_up_cnt": 0, "limit_down_cnt": 0, "seal_rate": 0, "turnover_yi": float("nan")},
    )
    assert store_pulse(db, "2026-12-04", row)
    assert not store_pulse(db, "2026-12-04", {"cy_pct": 1.4})
    import_local_snapshot(db, {"market_pulse_daily": [
        {"trade_date": "2026-12-02", "promotion_rate": 0}, {"trade_date": "2026-12-03"},
    ]})
    imported, synced = db.fetchall_dicts("SELECT * FROM market_pulse_daily ORDER BY trade_date")
    missing = set(json.loads(synced["missing_fields_json"]))
    assert missing == {"amtYi", "temp", "consecTotal", "promRate", "ceil", "cyPct", "kcPct"}
    assert synced["sh_close"] == 3587.5 and synced["sh_pct"] == 0 and synced["regime_label"] == "待补齐"
    assert "promRate" not in json.loads(imported["missing_fields_json"])
    assert {"shClose", "amtYi"}.issubset(json.loads(imported["missing_fields_json"]))
