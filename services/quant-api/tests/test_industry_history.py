"""Historical board membership must be known before the selected close."""

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market.industry_history import industries_at, record_industries
from app.domains.screener.fundamental_sector_hydrator import hydrate_sector_member_map
from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.storage.duckdb_client import DuckDBClient


def test_post_close_change_survives_directory_refresh_without_backdating():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        db.execute("""INSERT INTO stock_directory(symbol,code,name,industry,updated_at)
                      VALUES ('600410.SH','600410','测试','通信设备','2026-11-30 07:00')""")
        record_industries(db)
        db.execute("UPDATE stock_directory SET updated_at='2026-12-01 01:00'")
        record_industries(db)
        assert db.fetch_scalar("SELECT COUNT(*) FROM stock_industry_history") == 1
        db.execute("UPDATE stock_directory SET updated_at='2026-12-01 07:00:01',industry='汽车零部件'")
        record_industries(db)
        db.execute("UPDATE stock_directory SET updated_at='2026-12-02 07:01',industry=''")
        record_industries(db)
        assert db.fetch_scalar("SELECT COUNT(*) FROM stock_industry_history") == 3
        assert industries_at(db, "2026-11-27") == {}
        assert industries_at(db, "2026-11-30") == {"600410.SH": "通信设备"}
        assert industries_at(db, "2026-12-01") == {"600410.SH": "通信设备"}
        assert industries_at(db, "2026-12-02") == {"600410.SH": "汽车零部件"}
        assert industries_at(db, "2026-12-03") == {}
        assert hydrate_sector_member_map(db, "2026-12-01") > 0
        assert db.fetch_scalar("SELECT sector_name FROM sector_member_map WHERE level='INDUSTRY'") == "通信设备"
        db.execute("DROP TABLE stock_industry_history")
        assert industries_at(db, "2026-12-01") == {}
    finally:
        db.close()


def test_board_distinguishes_missing_directory_from_missing_close():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        for i in range(5):
            code = str(600410 + i)
            db.execute("""INSERT INTO stock_directory(symbol,code,name,industry,updated_at)
                          VALUES (?,?,'样本','通信设备','2026-12-01 07:00:01')""", [code + ".SH", code])
            for day in ("2026-12-01", "2026-12-02"):
                db.execute("""INSERT INTO screener_daily_snapshot
                    (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
                    VALUES(?,?,'样本',10,11,9,10,10,0,100,2)""", [day, code + ".SH"])
        assert get_dual_engine_sector_board(db, trade_date="2026-12-01")["coverage"] == "no_members"
        assert get_dual_engine_sector_board(db, trade_date="2026-12-03")["coverage"] == "no_quotes"
        current = get_dual_engine_sector_board(db, trade_date="2026-12-02")
        assert current["level"] == "INDUSTRY" and current["coverage"] == "computed"
        assert current["sectors"][0]["consecutive_days"] == 1
    finally:
        db.close()
