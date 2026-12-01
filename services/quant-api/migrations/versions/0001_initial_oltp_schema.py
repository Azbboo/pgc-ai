"""Initial PostgreSQL OLTP schema for PGC-AI commercial multi-user deployment.

Revision ID: 0001_initial_oltp
Revises:
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_oltp"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), unique=True, nullable=False),
        sa.Column("display_name", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="trader"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("token_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), unique=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])

    op.create_table(
        "user_risk_book",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("sop_regime", sa.String(128), nullable=True),
        sa.Column("sop_theme", sa.String(128), nullable=True),
        sa.Column("sop_picks_json", sa.Text(), nullable=True),
        sa.Column("slots_json", sa.Text(), nullable=False),
        sa.Column("trade_logs_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )

    op.create_table(
        "user_watchlists",
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("group_name", sa.String(32), server_default="默认自选"),
        sa.Column("sort_order", sa.Integer(), server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("user_id", "symbol"),
    )

    op.create_table(
        "monitor_rules",
        sa.Column("rule_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("rule_type", sa.String(24), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("note", sa.String(256), server_default=""),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("TRUE")),
        sa.Column("last_triggered_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_monitor_rules_user_id", "monitor_rules", ["user_id"])

    op.create_table(
        "agent_messages",
        sa.Column("msg_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("agent_role", sa.String(24), nullable=False),
        sa.Column("symbol", sa.String(12), server_default=""),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_agent_messages_user_created", "agent_messages", ["user_id", "created_at"])

    op.create_table(
        "user_research_pool",
        sa.Column("pool_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("source_tag", sa.String(32), server_default="手动加入"),
        sa.Column("ai_grade", sa.String(12), server_default="A"),
        sa.Column("pattern_label", sa.String(128), server_default=""),
        sa.Column("ai_summary_json", sa.Text(), nullable=False),
        sa.Column("strike_low", sa.Float(), server_default="0"),
        sa.Column("strike_high", sa.Float(), server_default="0"),
        sa.Column("stop_price", sa.Float(), server_default="0"),
        sa.Column("target_price", sa.Float(), server_default="0"),
        sa.Column("rr_ratio", sa.Float(), server_default="0"),
        sa.Column("added_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("analyzed_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_user_research_pool_user", "user_research_pool", ["user_id"])

    op.create_table(
        "user_battle_plan_meta",
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("plan_status", sa.String(16), server_default="READY"),
        sa.Column("planned_pct", sa.Integer(), server_default="15"),
        sa.Column("source_strategy", sa.String(48), server_default=""),
        sa.Column("added_trade_date", sa.Date(), nullable=True),
        sa.Column("alerts_mounted", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("ma5", sa.Float(), server_default="0"),
        sa.Column("ma10", sa.Float(), server_default="0"),
        sa.Column("peak_chip", sa.Float(), server_default="0"),
        sa.Column("audit_t1_open_pct", sa.Float(), nullable=True),
        sa.Column("audit_t1_high_pct", sa.Float(), nullable=True),
        sa.Column("audit_t1_close_pct", sa.Float(), nullable=True),
        sa.Column("audit_t3_close_pct", sa.Float(), nullable=True),
        sa.Column("audit_note", sa.String(256), server_default=""),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("user_id", "symbol"),
    )

    op.create_table(
        "intel_clips",
        sa.Column("clip_id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("source_platform", sa.String(32), server_default="淘股吧"),
        sa.Column("author_name", sa.String(64), server_default="未署名博主"),
        sa.Column("title", sa.String(160), server_default=""),
        sa.Column("raw_text", sa.Text(), server_default=""),
        sa.Column("has_image", sa.Boolean(), server_default=sa.text("FALSE")),
        sa.Column("ai_summary", sa.Text(), server_default=""),
        sa.Column("overall_stance", sa.String(24), server_default="中性观察"),
        sa.Column("crowding_warning", sa.String(256), server_default=""),
        sa.Column("parse_engine", sa.String(32), server_default="内置规则引擎"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_intel_clips_user_date", "intel_clips", ["user_id", "trade_date"])

    op.create_table(
        "intel_clip_mentions",
        sa.Column("mention_id", sa.String(36), primary_key=True),
        sa.Column("clip_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("stance", sa.String(16), server_default="BULL"),
        sa.Column("logic_note", sa.String(512), server_default=""),
        sa.Column("mention_price", sa.Float(), server_default="0"),
        sa.Column("cross_grade", sa.String(24), server_default="分歧观察"),
        sa.Column("cross_reason", sa.String(512), server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_intel_clip_mentions_clip_id", "intel_clip_mentions", ["clip_id"])

    op.create_table(
        "strategy_versions",
        sa.Column("version_id", sa.String(48), primary_key=True),
        sa.Column("strategy_id", sa.String(32), nullable=False),
        sa.Column("strategy_name", sa.String(64), nullable=False),
        sa.Column("version_tag", sa.String(24), nullable=False),
        sa.Column("parent_version_id", sa.String(48), server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("params_json", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("change_note", sa.String(512), server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("promoted_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "strategy_evolution_proposals",
        sa.Column("proposal_id", sa.String(48), primary_key=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("strategy_id", sa.String(32), nullable=False),
        sa.Column("strategy_name", sa.String(64), nullable=False),
        sa.Column("base_version_id", sa.String(48), nullable=False),
        sa.Column("proposed_version_tag", sa.String(24), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("diagnosis_text", sa.Text(), nullable=False),
        sa.Column("diff_items_json", sa.Text(), nullable=False),
        sa.Column("proposed_params_json", sa.Text(), nullable=False),
        sa.Column("baseline_metrics_json", sa.Text(), nullable=False),
        sa.Column("proposed_metrics_json", sa.Text(), nullable=False),
        sa.Column("attribution_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PROPOSED"),
        sa.Column("shadow_version_id", sa.String(48), server_default=""),
        sa.Column("engine_mode", sa.String(32), server_default="量化归因引擎"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "sync_job_runs",
        sa.Column("job_id", sa.String(36), primary_key=True),
        sa.Column("source_mode", sa.String(16), nullable=False),
        sa.Column("target_trade_date", sa.Date(), nullable=True),
        sa.Column("manifest_revision", sa.String(128), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    for tbl in (
        "sync_job_runs",
        "strategy_evolution_proposals",
        "strategy_versions",
        "intel_clip_mentions",
        "intel_clips",
        "user_battle_plan_meta",
        "user_research_pool",
        "agent_messages",
        "monitor_rules",
        "user_watchlists",
        "user_risk_book",
        "refresh_tokens",
        "users",
    ):
        op.drop_table(tbl)
