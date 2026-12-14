"""Check forward/backward PostgreSQL DDL for 0012–0036 on an isolated compatibility fixture."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import duckdb
import pytest
from alembic import command
from alembic.config import Config

from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.infra.oltp_store import OLTP_TABLES

ROOT = Path(__file__).resolve().parents[1]
BASE = "0011_dual_engine_track"
END = "0036_simulation_receipts"


def _ddl(upgrade: bool) -> str:
    out = StringIO()
    cfg = Config(output_buffer=out)
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", "postgresql://localhost/offline_only")
    if upgrade:
        command.upgrade(cfg, f"{BASE}:{END}", sql=True)
    else:
        command.downgrade(cfg, f"{END}:{BASE}", sql=True)
    return out.getvalue()


def test_personal_workspace_forward_backward_and_fresh_install(monkeypatch):
    """Generate actual Alembic SQL offline. Execute only on a fresh in-memory database."""
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    forward = _ddl(True)
    # DuckDB has no partial indexes. Its unique indexes already admit multiple NULLs.
    assert "WHERE direct_share_id IS NOT NULL" in forward
    forward = forward.replace(" WHERE direct_share_id IS NOT NULL", "")
    backward = _ddl(False)
    assert (
        forward.index("user_trade_journal")
        < forward.index("resume_json")
        < forward.index("user_research_notes")
    )
    assert (
        backward.index("user_research_notes")
        < backward.index("resume_json")
        < backward.index("user_trade_journal")
    )
    assert {
        "user_research_notes",
        "user_trade_journal",
        "user_plan_versions",
        "user_alert_history",
        "user_alert_actions",
        "user_alert_preferences",
        "admin_research_assessments",
        "admin_metric_exclusions",
        "user_plan_measures",
        "admin_quality_runs",
        "admin_quality_cases",
        "user_research_access",
        "user_market_studies",
        "user_capital_events",
        "user_us_journal",
        "user_us_position_receipts",
        "user_research_jobs",
        "user_research_actions",
        "user_research_reports",
        "user_research_billing",
        "user_research_materials",
        "user_method_versions",
        "user_research_memories",
        "user_issued_memory_keys",
        "user_thesis_versions",
        "user_research_preferences",
        "user_strategy_experiments",
        "user_screen_preferences",
        "user_sector_reviews",
        "intel_release_times",
        "user_discovery_decisions",
        "user_workspace_profiles",
        "user_advisor_profile_versions",
    } <= OLTP_TABLES
    with duckdb.connect(":memory:") as db:
        # Minimal 0011 baseline, with a pre-upgrade membership we must preserve.
        db.execute(
            """CREATE TABLE audit_logs (resource_type TEXT, action TEXT, actor_user_id TEXT, resource_id TEXT)"""
        )
        db.execute(
            "INSERT INTO audit_logs VALUES ('personal_research','memory_delete','member',?)", ["a" * 32]
        )
        db.execute("CREATE TABLE us_option_positions(position_id VARCHAR(36) PRIMARY KEY, review_note VARCHAR(512))")
        db.execute("INSERT INTO us_option_positions VALUES ('old', '平仓后补记')")
        db.execute("CREATE TABLE alembic_version(version_num VARCHAR(32) PRIMARY KEY)")
        db.execute("INSERT INTO alembic_version VALUES (?)", [BASE])
        db.execute("CREATE TABLE user_memberships(user_id VARCHAR(64) PRIMARY KEY,plan_code VARCHAR(32))")
        db.execute("INSERT INTO user_memberships VALUES ('member','basic')")
        db.execute(
            "CREATE TABLE user_trading_profiles(user_id VARCHAR(64) PRIMARY KEY, auto_sync_enabled BOOLEAN DEFAULT TRUE)"
        )
        db.execute("CREATE TABLE user_risk_book(user_id VARCHAR(64) PRIMARY KEY)")
        db.execute("INSERT INTO user_risk_book VALUES ('member')")
        db.execute(forward)
        assert db.execute("SELECT * FROM user_issued_memory_keys").fetchall() == [("member", "a" * 32)]
        assert db.execute("SELECT review_note,entry_note FROM us_option_positions").fetchone() == ("平仓后补记", "")
        assert db.execute("SELECT revision FROM user_risk_book").fetchone() == (0,)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (END,)
        assert db.execute("SELECT user_id,plan_code,resume_json FROM user_memberships").fetchone() == (
            "member",
            "basic",
            None,
        )
        db.execute(
            "INSERT INTO user_trade_journal(user_id,account,seq,payload) VALUES ('member','actual',1,'{}')"
        )
        db.execute("""INSERT INTO user_research_notes
            (note_id,user_id,symbol,title,thesis,counter_evidence,evidence,created_at)
            VALUES ('n1','member','600410.SH','test','test','','',CURRENT_TIMESTAMP)""")
        assert db.execute(
            "SELECT horizon,check_count,checked_at,check_issue,track_generation,check_read_count FROM user_research_notes"
        ).fetchone() == ("general", 0, None, None, 0, 0)
        db.execute("UPDATE user_research_notes SET direct_members = ?", [["a", "b"]])
        assert db.execute(
            "SELECT note_id FROM user_research_notes WHERE ? = ANY(direct_members)", ["b"]
        ).fetchall() == [("n1",)]
        # DuckDB rejects DROP COLUMN when *any* secondary index exists, even on other columns.
        # PostgreSQL preserves the owner index until 0014 drops the table on rollback.
        db.execute("DROP INDEX ix_research_notes_owner")
        db.execute("DROP INDEX ix_research_notes_direct_share")
        db.execute(backward)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (BASE,)
        assert db.execute("SELECT * FROM user_memberships").fetchone() == ("member", "basic")
        assert {r[0] for r in db.execute("SHOW TABLES").fetchall()} == {
            "user_memberships",
            "alembic_version",
            "audit_logs",
            "user_risk_book",
            "user_trading_profiles",
            "us_option_positions",
        }
        assert db.execute("SELECT * FROM user_risk_book").fetchall() == [("member",)]
        db.execute(forward)
        assert db.execute("SELECT * FROM user_issued_memory_keys").fetchall() == [("member", "a" * 32)]
        assert db.execute("SELECT review_note,entry_note FROM us_option_positions").fetchone() == ("平仓后补记", "")
        assert db.execute("SELECT revision FROM user_risk_book").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM user_trade_journal").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM user_research_notes").fetchone() == (0,)
    with duckdb.connect(":memory:") as db:
        schema = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
        db.execute(schema)
        db.execute(schema)
        for table in (
            "user_trade_journal",
            "user_research_notes",
            "user_plan_versions",
            "user_alert_history",
            "user_alert_actions",
            "user_alert_preferences",
            "admin_research_assessments",
            "admin_metric_exclusions",
            "user_plan_measures",
            "admin_quality_runs",
            "admin_quality_cases",
            "user_research_access",
            "user_market_studies",
            "user_capital_events",
            "user_us_journal",
            "user_us_position_receipts",
            "user_research_jobs",
            "user_research_actions",
            "user_research_reports",
            "user_research_billing",
            "user_research_materials",
            "user_method_versions",
            "user_research_memories",
            "user_issued_memory_keys",
            "user_thesis_versions",
            "user_research_preferences",
            "user_strategy_experiments",
            "user_screen_preferences",
            "user_sector_reviews",
            "intel_release_times",
            "user_discovery_decisions",
            "user_workspace_profiles",
            "user_advisor_profile_versions",
        ):
            assert db.execute("SELECT count(*) FROM " + table).fetchone() == (0,)
        assert db.execute("SELECT resume_json FROM user_memberships").fetchall() == []


def test_existing_local_notebook_gains_tracking_fields_without_reset():
    schema = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
    previous, marker, _ = schema.partition("-- 0015.")
    assert marker
    with duckdb.connect(":memory:") as db:
        db.execute(previous)
        db.execute("""INSERT INTO user_research_notes
            (note_id,user_id,symbol,title,thesis,counter_evidence,evidence,created_at,tracking,
             track_date,track_status,track_evidence)
            VALUES ('n1','member','600410.SH','研究','原判断','','',CURRENT_TIMESTAMP,TRUE,
                    '2025-02-12','updated','收盘核验记录')""")
        db.execute(schema)
        db.execute(schema)
        assert db.execute(
            """SELECT thesis,horizon,tracking,track_status,track_evidence,check_count,check_read_count
               FROM user_research_notes WHERE user_id = 'member'"""
        ).fetchone() == ("原判断", "general", True, "updated", "收盘核验记录", 0, 0)


def test_pg_router_ignores_null_comparisons_upsert_keywords_and_cte_aliases():
    from app.infra.oltp_store import classify_sql_layer

    assert classify_sql_layer("SELECT user_id FROM users FOR UPDATE NOWAIT") == "oltp"
    assert classify_sql_layer("SELECT * FROM user_research_jobs FOR UPDATE SKIP LOCKED") == "oltp"

    assert (
        classify_sql_layer("""SELECT user_id,MAX(checked_at) FROM user_research_notes
        WHERE check_day IS NOT DISTINCT FROM CAST(? AS DATE) GROUP BY user_id""")
        == "oltp"
    )
    assert (
        classify_sql_layer("""INSERT INTO users (user_id) VALUES (?)
        ON CONFLICT(user_id) DO UPDATE SET display_name='FROM stock_directory'""")
        == "oltp"
    )
    assert (
        classify_sql_layer("""WITH current_notes AS (SELECT * FROM user_research_notes)
        SELECT * FROM current_notes n JOIN users u ON u.user_id=n.user_id""")
        == "oltp"
    )
    assert (
        classify_sql_layer("""WITH current_notes AS (SELECT * FROM user_research_notes)
        SELECT * FROM current_notes JOIN stock_directory USING(symbol)""")
        == "hybrid"
    )


def test_local_share_index_and_null_backfill_on_repeat_init():
    schema = DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8")
    with duckdb.connect(":memory:") as db:
        db.execute(schema)
        db.execute("""INSERT INTO user_research_notes
            (note_id,user_id,symbol,title,thesis,counter_evidence,evidence,created_at)
            VALUES ('n1','a','600410.SH','a','a','','',CURRENT_TIMESTAMP),
                   ('n2','b','600410.SH','b','b','','',CURRENT_TIMESTAMP)""")
        db.execute("UPDATE user_research_notes SET direct_share_id='shared' WHERE note_id='n1'")
        with pytest.raises(duckdb.ConstraintException):
            db.execute("UPDATE user_research_notes SET direct_share_id='shared' WHERE note_id='n2'")
        db.execute("ALTER TABLE user_risk_book ALTER COLUMN revision DROP NOT NULL")
        db.execute("INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json,revision) VALUES ('u','[]','[]',NULL)")
        db.execute("ALTER TABLE us_option_positions ALTER COLUMN entry_note DROP NOT NULL")
        db.execute("""INSERT INTO us_option_positions
            (position_id,user_id,underlying,contract_symbol,option_type,strike,expiration,side,entry_price,entry_note)
            VALUES ('old','u','SPY','SPY270115C00600000','call',600,'2027-01-15','BUY',1,NULL)""")
        db.execute(schema)
        assert db.execute("SELECT revision FROM user_risk_book").fetchone() == (0,)
        assert db.execute("SELECT entry_note FROM us_option_positions").fetchone() == ("",)
        with pytest.raises(duckdb.ConstraintException):
            db.execute("UPDATE us_option_positions SET entry_note=NULL")
        with pytest.raises(duckdb.ConstraintException):
            db.execute("UPDATE user_risk_book SET revision=NULL")


def test_bound_postgres_sql_keeps_quoted_json_and_skips_comment_placeholders():
    from sqlalchemy import text

    from app.infra.oltp_store import translate_duckdb_sql_to_postgres

    sql, binds = translate_duckdb_sql_to_postgres(
        """SELECT '{"trig":10,"name":"it''s ?"}', /* ? */ ?::integer, '?' -- :ignored ?""", [12]
    )
    statement = text(sql).compile()
    assert statement.params.keys() == binds.keys() == {"p0"}
    assert binds == {"p0": 12}
    assert str(statement) == """SELECT '{"trig":10,"name":"it''s ?"}', /* ? */ (:p0)::integer, '?' -- :ignored ?"""
