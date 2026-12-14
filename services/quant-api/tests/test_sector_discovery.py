"""Projection and pagination regression checks. All data live in temporary storage."""

from pathlib import Path

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.sector.constituent_service import query_sector_constituents
from app.domains.sector.discovery import discover_sectors
from app.storage.duckdb_client import DuckDBClient


def test_ranked_discovery_separates_short_trend_and_stage_before_pagination() -> None:
    def day(code: str, stage: str, i: int) -> dict:
        return {
            "sector_code": code, "trade_date": f"2026-11-{i:02d}", "lifecycle_stage": stage,
            "rs_5d_pct": 1.1, "rs_20d_pct": 2, "rs_1d_pct": 1, "rank_delta_3d": 2,
            "rank_today": 7, "red_ratio_pct": 60, "resonance_score": 65, "above_ma20": True,
            "zt_cnt": 0 if code == "T" else 2,
        }

    history = [day("A", "FERMENTING" if i == 30 else "EMERGING", i) for i in range(1, 31)]
    trend = [day("T", "NEUTRAL", i) for i in range(1, 31)]
    insufficient = [day("P", "FERMENTING", 30)]
    ranked = [history[-1], trend[-1], insufficient[-1]]
    series = history + trend + insufficient
    data = discover_sectors(ranked, series, track="all", limit=1, offset=0)
    assert data["discovery_counts"] == {
        "all": 3, "short": 2, "trend": 2, "confirmed": 1, "rotation": 1, "emerging": 0, "crowded": 0,
    }
    assert data["has_more"]
    first = data["sectors"][0]
    assert first["discovery_tracks"] == ["short", "trend", "confirmed"]
    assert len(first["stage_history"]) == 10
    assert first["stage_history"][0]["lifecycle_stage"] == "EMERGING"
    assert first["stage_history"][-1]["rank_today"] == 7
    short = discover_sectors(ranked, series, track="short", limit=1, offset=1)
    assert short["sectors"][0]["discovery_tracks"] == ["short"]
    assert not short["sectors"][0]["stage_history"] and not short["has_more"]
    assert "stage_history" not in ranked[0]


def test_member_pages_cover_only_eligible_rows_with_missing_values_marked(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "members.duckdb", DEFAULT_SCHEMA_PATH)
    members = [f"{i:06d}.SZ" for i in range(172)]
    try:
        db.executemany(
            """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi, adj_factor)
            VALUES (?, ?, ?, 10, 10, 10, 10, 10, 0, 10, 10, 1)""",
            [("2026-11-02", symbol, "退市样本" if i == 170 else "样本") for i, symbol in enumerate(members[:-1])],
        )

        def page(offset: int) -> dict:
            return query_sector_constituents(
                db, td_iso="2026-11-02", level="CONCEPT", sector_code="C", sector_name="样本",
                members=members, offset=offset, limit=120,
            )

        one, two = page(0), page(100)
        assert one["member_count"] == 172 and one["eligible_count"] == 170
        assert len(one["items"]) == 100 and one["has_more"]
        assert len(two["items"]) == 70 and not two["has_more"]
        assert [r["symbol"] for r in one["items"] + two["items"]] == members[:170]
        assert not any(one["items"][0][k] for k in ("has_ret_5d", "has_mf", "has_vol_5d"))
        db.execute("DROP TABLE daily_valuation")
        assert page(100) == two
    finally:
        db.close()


def test_rotation_never_fills_missing_sessions_or_daily_flows() -> None:
    from app.domains.sector.rotation import comparison

    sample = {"has_mf":True, "mf_net_yi":0., "avg_pct":3, "mkt_amt_share_pct":10, "rank_today":1,
              "red_ratio_pct":71., "phase":"初现迹象"}
    result = comparison({"1":sample, "3":{**sample, "has_mf":False}}, ["1","2","3"])
    assert result["cum_series"] == [0.,None,None]
    assert result["mf_series"] == [0.,None,None]
    assert result["observations"][1] is None and result["cum_window_pct"] is None


def test_sparkline_uses_returns_from_the_last_unbroken_run() -> None:
    from app.domains.sector.rotation import trailing_returns

    assert trailing_returns({"1": 9, "3": -5, "4": 10, "5": -10}, list("12345")) == [0, 10, -1]
    assert trailing_returns({}, list("123")) == []


def test_trend_leaders_use_all_eligible_names_across_pages_and_focus(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "leaders.duckdb", DEFAULT_SCHEMA_PATH)
    members = [f"{i:06d}.SZ" for i in range(125)]
    try:
        facts = {
            symbol: {
                "symbol": symbol, "code": symbol[:6], "name": "样本", "boards": 0, "amount_yi": 2.0,
                "pct_chg": -1 if i >= 100 else 1, "has_ret_5d": i < 124, "ret_5d_pct": i / 10,
                "has_vol_5d": True, "vol_ratio_5d": 0.9,
            }
            for i, symbol in enumerate(members)
        }

        def page(**kw):
            return query_sector_constituents(
                db, td_iso="2026-11-02", level="CONCEPT", sector_code="C", sector_name="样本",
                members=members, limit=100, facts=facts, **kw,
            )

        first, second, focused = page(), page(offset=100), page(focus=[members[0]])
        assert first["trend_count"] == 124 and first["eligible_count"] == 125
        assert members[123] not in {s["symbol"] for s in first["items"]}
        assert first["trend_leaders"] == second["trend_leaders"] == focused["trend_leaders"]
        assert [s["symbol"] for s in first["trend_leaders"]] == members[123:118:-1]
        assert len(focused["items"]) == 1 and focused["eligible_count"] == 125
    finally:
        db.close()
