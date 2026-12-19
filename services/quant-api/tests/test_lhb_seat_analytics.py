"""Tests for Emerging Hot-Money Seats, 4-Layer Registry, _to_yi Fix, Win-Rate Leaderboard & Dossier."""

from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import duckdb
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.intel_sources import _to_yi, classify_lhb_seat
from app.domains.review.seat_analytics_service import (
    get_emerging_untagged_seats,
    get_seat_leaderboard,
    repair_and_retag_local_lhb_seats,
)
from app.domains.review.seat_registry import (
    ensure_seed_seat_aliases,
    resolve_seat_identity,
    upsert_seat_alias,
)
from app.infra.oltp_store import OLTP_TABLES, classify_sql_layer, translate_duckdb_sql_to_postgres
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

QUANT_API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = QUANT_API_ROOT.parents[1]


@pytest.fixture()
def seat_client(public_workspace, tmp_path: Path):
    db = DuckDBClient(tmp_path / "seat_analytics.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def _register_and_login(
    client: TestClient, username: str, *, db: DuckDBClient | None = None, role: str = "user"
) -> dict[str, str]:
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


def test_alembic_0006_and_oltp_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")

    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()

    assert "CREATE TABLE IF NOT EXISTS lhb_seat_aliases" in up_sql
    assert "lhb_seat_aliases" in OLTP_TABLES
    assert classify_sql_layer("SELECT * FROM lhb_seat_aliases") == "oltp"

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0006_lhb_seat_aliases:0005_kol_reviews", sql=True)
    assert "DROP TABLE IF EXISTS lhb_seat_aliases" in buf_down.getvalue()

    pg_sql, _ = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO lhb_seat_aliases (alias_id, seat_pattern, normalized_pattern, trader_name) VALUES (?, ?, ?, ?)",
        ["a1", "华泰深圳彩田路", "华泰深圳彩田路", "彩田路"],
    )
    assert "ON CONFLICT (alias_id) DO UPDATE SET" in pg_sql

    conn = duckdb.connect(":memory:")
    sql_txt = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
    conn.execute(sql_txt)
    conn.execute(sql_txt)
    assert "lhb_seat_aliases" in {r[0] for r in conn.execute("SHOW TABLES").fetchall()}
    conn.close()


def test_to_yi_fix_and_four_layer_seat_resolution(tmp_path: Path) -> None:
    # Regression guard: 14,160 yuan MUST convert to ~0.0001 亿元, NEVER 14160.0 亿元!
    assert _to_yi(14160) == 0.0001
    assert _to_yi(252200000) == 2.522

    # Built-in 4-layer resolution recognizes 彩田路 & 国泰海通 merger seats immediately
    cat1, lbl1 = classify_lhb_seat("华泰证券股份有限公司深圳彩田路证券营业部")
    assert cat1 == "HOT_MONEY" and lbl1 == "彩田路"

    cat2, lbl2 = classify_lhb_seat("国泰海通证券股份有限公司上海长宁区江苏路证券营业部")
    assert cat2 == "HOT_MONEY" and lbl2 == "章盟主"

    # Priority: built-in 彩田路 MUST override legacy MeoZ 红岭路 on 华泰深圳彩田路
    role, lbl, _, _ = resolve_seat_identity(
        "华泰证券股份有限公司深圳彩田路证券营业部",
        hm_entries=[("华泰深圳彩田路", "红岭路", "old")],
    )
    assert role == "HOT" and lbl == "彩田路"

    # Admin alias takes top priority over built-in & MeoZ dict
    db = DuckDBClient(tmp_path / "registry.duckdb", DEFAULT_SCHEMA_PATH)
    ensure_seed_seat_aliases(db)
    upsert_seat_alias(
        db,
        seat_pattern="深圳神秘黑马路",
        trader_name="新生代神秘哥",
        tier="S",
        source="ADMIN",
    )
    from app.domains.review.seat_registry import list_seat_aliases

    r_adm, l_adm, _, _ = resolve_seat_identity(
        "中信证券股份有限公司深圳神秘黑马路证券营业部",
        alias_rows=list_seat_aliases(db, active_only=True),
    )
    assert r_adm == "HOT" and l_adm == "新生代神秘哥"


def test_repair_leaderboard_emerging_and_dossier(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "lhb_analytics.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)

    sym_row = db.fetchone_dict("SELECT symbol, name FROM stock_directory LIMIT 1")
    sym = str(sym_row["symbol"]) if sym_row else "002268.SZ"
    name = str(sym_row["name"]) if sym_row else "电科网安"

    # Seed 6 clean trading days of OHLC closes for T+1 open/close and T+3 calculations
    closes = [10.0, 10.6, 11.2, 11.8, 12.2, 12.5]
    tds = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"]
    for i, td in enumerate(tds):
        cl = closes[i]
        op = cl - 0.1
        db.execute(
            "INSERT OR REPLACE INTO screener_daily_snapshot "
            "(trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 5.0, 100000.0, 5.0)",
            [td, sym, name, op, cl + 0.1, op, cl, cl - 0.2],
        )

    # Clear LHB tables and insert controlled seats including corrupted >500-yi row, 彩田路, 混居量化, and untagged seat
    db.execute("DELETE FROM intel_lhb_seats")
    db.execute("DELETE FROM intel_lhb_summary")
    db.execute(
        "INSERT INTO intel_lhb_summary (trade_date, symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note) "
        "VALUES ('2026-12-01', ?, ?, '连板', 10.0, 10.0, 3.0, 0.5, 2.5, '游资合力', '')",
        [sym, name],
    )
    # 1. 彩田路 BUY with corrupted sell_yi = 14160.0 (yuan leak!)
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) "
        "VALUES ('2026-12-01', ?, 'BUY', 1, '华泰证券股份有限公司深圳彩田路证券营业部', '', 'NORMAL', 0.85, 14160.0, -14159.15)",
        [sym],
    )
    # 2. 混居量化席 (should be excluded when verified_only=True)
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) "
        "VALUES ('2026-12-01', ?, 'BUY', 2, '中国国际金融股份有限公司上海分公司', '', 'NORMAL', 0.55, 0.0, 0.55)",
        [sym],
    )
    # 3. Untagged active NORMAL branch (appears twice -> surfaced by emerging seats)
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) "
        "VALUES ('2026-12-01', ?, 'BUY', 3, '银河证券福州新锐路证券营业部', '', 'NORMAL', 0.72, 0.0, 0.72)",
        [sym],
    )
    db.execute(
        "INSERT INTO intel_lhb_seats (trade_date, symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi) "
        "VALUES ('2026-12-02', ?, 'BUY', 3, '银河证券福州新锐路证券营业部', '', 'NORMAL', 0.68, 0.0, 0.68)",
        [sym],
    )

    # The fixture must have a matching alias before the first archived session.
    ensure_seed_seat_aliases(db)
    db.execute("UPDATE lhb_seat_aliases SET created_at='2026-11-30', updated_at='2026-11-30' WHERE trader_name='彩田路'")
    rep = repair_and_retag_local_lhb_seats(db)
    assert rep["repaired_amounts"] == 1
    assert rep["retagged_rows"] >= 2

    fixed_row = db.fetchone_dict(
        "SELECT hot_money_tag, seat_category, buy_yi, sell_yi FROM intel_lhb_seats "
        "WHERE seat_name LIKE '%彩田路%' LIMIT 1"
    )
    assert fixed_row is not None
    assert fixed_row["hot_money_tag"] == "彩田路"
    assert fixed_row["seat_category"] == "HOT_MONEY"
    assert fixed_row["sell_yi"] < 0.01

    lb_verified = get_seat_leaderboard(db, days=30, group_by="trader", verified_only=True)
    names_v = [x["display_name"] for x in lb_verified["items"]]
    assert "彩田路" in names_v
    assert "混居量化席" not in names_v
    ctl = next(x for x in lb_verified["items"] if x["display_name"] == "彩田路")
    assert ctl["t1_win_rate"] == 100.0
    assert ctl["t1_close_avg_pct"] == 6.0
    assert ctl["t3_close_avg_pct"] == 18.0

    lb_branch = get_seat_leaderboard(db, days=30, group_by="branch", verified_only=False)
    assert any("彩田路" in x["display_name"] for x in lb_branch["items"])

    emerging = get_emerging_untagged_seats(db, days=30)
    em_names = [x["seat_name"] for x in emerging["items"]]
    assert "银河证券福州新锐路证券营业部" in em_names
    assert not any("机构专用" in n or "拉萨" in n for n in em_names)


def test_seat_routes_admin_rbac_and_dossier(seat_client: tuple[TestClient, DuckDBClient]) -> None:
    client, db = seat_client
    trader_hdr = _register_and_login(client, "seat_normal_trader")
    admin_hdr = _register_and_login(client, "seat_admin_user", db=db, role="admin")

    # Public read-only endpoints
    assert client.get("/api/v1/review/seats/leaderboard?days=30&group_by=trader").status_code == 200
    assert client.get("/api/v1/review/seats/emerging?days=30").status_code == 200
    aliases_res = client.get("/api/v1/review/seats/aliases")
    assert aliases_res.status_code == 200 and aliases_res.json()["total"] >= 10
    dossier_res = client.get("/api/v1/review/seat-dossier?trader=彩田路&days=60")
    assert dossier_res.status_code == 200 and "t3_close_avg_pct" in dossier_res.json()["stats"]

    # Normal user blocked with 403 on all mutations
    assert (
        client.post(
            "/api/v1/review/seats/aliases",
            headers=trader_hdr,
            json={"seat_pattern": "测试营业部", "trader_name": "测试游资"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/api/v1/review/seats/aliases/seat-builtin-caitianlu",
            headers=trader_hdr,
            json={"tier": "B"},
        ).status_code
        == 403
    )
    assert client.delete("/api/v1/review/seats/aliases/seat-builtin-caitianlu", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/review/seats/backfill", headers=trader_hdr).status_code == 403

    # Admin CRUD succeeds
    created = client.post(
        "/api/v1/review/seats/aliases",
        headers=admin_hdr,
        json={"seat_pattern": "银河证券福州新锐路", "trader_name": "福州新锐", "tier": "A"},
    )
    assert created.status_code == 200
    aid = created.json()["alias_id"]
    assert client.patch(f"/api/v1/review/seats/aliases/{aid}", headers=admin_hdr, json={"tier": "S"}).status_code == 200
    assert client.post("/api/v1/review/seats/backfill?days=30", headers=admin_hdr).status_code == 200
    assert client.delete(f"/api/v1/review/seats/aliases/{aid}", headers=admin_hdr).json()["deleted"] is True


def test_seat_ui_pure_chinese_terminology() -> None:
    ui_paths = (
        REPO_ROOT / "apps" / "web" / "src" / "components" / "deduction" / "SeatLeaderboardPanel.tsx",
        REPO_ROOT / "apps" / "web" / "src" / "components" / "deduction" / "SeatAliasAdminModal.tsx",
    )
    forbidden = ("DuckDB", "PostgreSQL", "Redis", "Alembic", "JSON", "WebSocket", "Polygon", "Massive", "OPRA", "MeoZ", "VWAP", "VBP", "爬虫")
    for p in ui_paths:
        src = p.read_text(encoding="utf-8")
        for bad in forbidden:
            assert bad not in src, f"Forbidden jargon '{bad}' found in {p.name}"
