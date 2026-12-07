"""User admin, membership, announcements, AI usage, and audit OLTP tables.

Revision ID: 0003_user_admin_membership_audit
Revises: 0002_multi_market_and_us_options
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "0003_user_admin_membership_audit"
down_revision = "0002_multi_market_and_us_options"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Extend users with soft-control, profile & activity tracking columns
    op.execute(
        """
        ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(128);
        ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(32);
        ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(16) NOT NULL DEFAULT 'active';
        ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(256);
        ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_at TIMESTAMP;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMP;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_note VARCHAR(512);
        CREATE INDEX IF NOT EXISTS ix_users_status ON users (status);
        CREATE INDEX IF NOT EXISTS ix_users_last_active_at ON users (last_active_at)
        """
    )

    # 2. Extend refresh_tokens with session & device metadata
    op.execute(
        """
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS session_id VARCHAR(36);
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS ip_address VARCHAR(64);
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS user_agent VARCHAR(256);
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS device_label VARCHAR(96);
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP;
        ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS revoke_reason VARCHAR(64);
        CREATE INDEX IF NOT EXISTS ix_refresh_tokens_session_id ON refresh_tokens (session_id)
        """
    )

    # 3. Audit & login event tables
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS login_events (
            event_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36),
            username VARCHAR(64) NOT NULL,
            outcome VARCHAR(16) NOT NULL,
            failure_reason VARCHAR(32),
            ip_address VARCHAR(64) NOT NULL DEFAULT '',
            device_label VARCHAR(96) NOT NULL DEFAULT '',
            user_agent VARCHAR(256) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_login_events_user_created ON login_events (user_id, created_at);
        CREATE INDEX IF NOT EXISTS ix_login_events_created ON login_events (created_at);

        CREATE TABLE IF NOT EXISTS audit_logs (
            log_id VARCHAR(36) PRIMARY KEY,
            category VARCHAR(24) NOT NULL,
            action VARCHAR(64) NOT NULL,
            actor_user_id VARCHAR(36),
            actor_username VARCHAR(64) NOT NULL DEFAULT '',
            target_user_id VARCHAR(36),
            resource_type VARCHAR(48) NOT NULL DEFAULT '',
            resource_id VARCHAR(64) NOT NULL DEFAULT '',
            outcome VARCHAR(24) NOT NULL DEFAULT 'SUCCESS',
            ip_address VARCHAR(64) NOT NULL DEFAULT '',
            latency_ms INTEGER,
            detail_json TEXT,
            before_json TEXT,
            after_json TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_audit_logs_cat_created ON audit_logs (category, created_at);
        CREATE INDEX IF NOT EXISTS ix_audit_logs_actor_created ON audit_logs (actor_user_id, created_at);
        CREATE INDEX IF NOT EXISTS ix_audit_logs_target_created ON audit_logs (target_user_id, created_at);
        CREATE INDEX IF NOT EXISTS ix_audit_logs_created ON audit_logs (created_at)
        """
    )

    # 4. Membership plans, subscriptions, ledger, redemption codes & overrides
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS membership_plans (
            plan_code VARCHAR(24) PRIMARY KEY,
            name VARCHAR(64) NOT NULL,
            tier_rank INTEGER NOT NULL DEFAULT 0,
            description VARCHAR(256) NOT NULL DEFAULT '',
            quotas_json TEXT NOT NULL,
            features_json TEXT NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_memberships (
            user_id VARCHAR(36) PRIMARY KEY,
            plan_code VARCHAR(24) NOT NULL DEFAULT 'free',
            status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
            starts_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP,
            source VARCHAR(24) NOT NULL DEFAULT 'DEFAULT',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_user_memberships_plan_status ON user_memberships (plan_code, status);

        CREATE TABLE IF NOT EXISTS membership_ledger (
            ledger_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            action VARCHAR(32) NOT NULL,
            from_plan VARCHAR(24),
            to_plan VARCHAR(24) NOT NULL,
            delta_days INTEGER NOT NULL DEFAULT 0,
            expires_after TIMESTAMP,
            source VARCHAR(24) NOT NULL DEFAULT 'SYSTEM',
            ref_code_id VARCHAR(36),
            order_id VARCHAR(64),
            payment_channel VARCHAR(32),
            amount_cents INTEGER,
            operator_user_id VARCHAR(36),
            note VARCHAR(256) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_membership_ledger_user_created ON membership_ledger (user_id, created_at);

        CREATE TABLE IF NOT EXISTS redemption_codes (
            code_id VARCHAR(36) PRIMARY KEY,
            code_hash VARCHAR(128) UNIQUE NOT NULL,
            code_prefix VARCHAR(24) NOT NULL DEFAULT '',
            code_display VARCHAR(48) NOT NULL DEFAULT '',
            code_type VARCHAR(16) NOT NULL,
            batch_no VARCHAR(48) NOT NULL DEFAULT '',
            plan_code VARCHAR(24),
            duration_days INTEGER NOT NULL DEFAULT 0,
            max_uses INTEGER NOT NULL DEFAULT 1,
            used_count INTEGER NOT NULL DEFAULT 0,
            status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
            expires_at TIMESTAMP,
            created_by VARCHAR(36),
            note VARCHAR(256) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_redemption_codes_batch_status ON redemption_codes (batch_no, status);
        CREATE INDEX IF NOT EXISTS ix_redemption_codes_type_status ON redemption_codes (code_type, status);

        CREATE TABLE IF NOT EXISTS user_quota_overrides (
            override_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            quota_key VARCHAR(48) NOT NULL,
            override_value_json TEXT NOT NULL,
            expires_at TIMESTAMP,
            reason VARCHAR(256) NOT NULL DEFAULT '',
            operator_user_id VARCHAR(36),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_user_quota_overrides_user_key ON user_quota_overrides (user_id, quota_key)
        """
    )

    # 5. Announcements, platform settings & AI usage telemetry
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS announcements (
            announcement_id VARCHAR(36) PRIMARY KEY,
            title VARCHAR(160) NOT NULL,
            content TEXT NOT NULL,
            kind VARCHAR(16) NOT NULL DEFAULT 'INBOX',
            severity VARCHAR(16) NOT NULL DEFAULT 'INFO',
            target_plans_json TEXT NOT NULL DEFAULT '[]',
            status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
            starts_at TIMESTAMP,
            ends_at TIMESTAMP,
            created_by VARCHAR(36),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_announcements_status_starts ON announcements (status, starts_at);

        CREATE TABLE IF NOT EXISTS announcement_reads (
            user_id VARCHAR(36) NOT NULL,
            announcement_id VARCHAR(36) NOT NULL,
            read_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, announcement_id)
        );

        CREATE TABLE IF NOT EXISTS platform_settings (
            setting_key VARCHAR(64) PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_by VARCHAR(36),
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS ai_usage_events (
            usage_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36),
            agent_role VARCHAR(32) NOT NULL,
            symbol VARCHAR(32) NOT NULL DEFAULT '',
            engine_mode VARCHAR(32) NOT NULL DEFAULT '',
            model_name VARCHAR(80) NOT NULL DEFAULT '',
            status VARCHAR(24) NOT NULL DEFAULT 'OK',
            latency_ms INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_ai_usage_events_created ON ai_usage_events (created_at);
        CREATE INDEX IF NOT EXISTS ix_ai_usage_events_user_created ON ai_usage_events (user_id, created_at)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_ai_usage_events_user_created;
        DROP INDEX IF EXISTS ix_ai_usage_events_created;
        DROP TABLE IF EXISTS ai_usage_events;
        DROP TABLE IF EXISTS platform_settings;
        DROP TABLE IF EXISTS announcement_reads;
        DROP INDEX IF EXISTS ix_announcements_status_starts;
        DROP TABLE IF EXISTS announcements;
        DROP INDEX IF EXISTS ix_user_quota_overrides_user_key;
        DROP TABLE IF EXISTS user_quota_overrides;
        DROP INDEX IF EXISTS ix_redemption_codes_type_status;
        DROP INDEX IF EXISTS ix_redemption_codes_batch_status;
        DROP TABLE IF EXISTS redemption_codes;
        DROP INDEX IF EXISTS ix_membership_ledger_user_created;
        DROP TABLE IF EXISTS membership_ledger;
        DROP INDEX IF EXISTS ix_user_memberships_plan_status;
        DROP TABLE IF EXISTS user_memberships;
        DROP TABLE IF EXISTS membership_plans;
        DROP INDEX IF EXISTS ix_audit_logs_created;
        DROP INDEX IF EXISTS ix_audit_logs_target_created;
        DROP INDEX IF EXISTS ix_audit_logs_actor_created;
        DROP INDEX IF EXISTS ix_audit_logs_cat_created;
        DROP TABLE IF EXISTS audit_logs;
        DROP INDEX IF EXISTS ix_login_events_created;
        DROP INDEX IF EXISTS ix_login_events_user_created;
        DROP TABLE IF EXISTS login_events
        """
    )

    op.execute(
        """
        DROP INDEX IF EXISTS ix_refresh_tokens_session_id;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS revoke_reason;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS last_seen_at;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS device_label;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS user_agent;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS ip_address;
        ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS session_id
        """
    )

    op.execute(
        """
        DROP INDEX IF EXISTS ix_users_last_active_at;
        DROP INDEX IF EXISTS ix_users_status;
        ALTER TABLE users DROP COLUMN IF EXISTS admin_note;
        ALTER TABLE users DROP COLUMN IF EXISTS last_active_at;
        ALTER TABLE users DROP COLUMN IF EXISTS must_change_password;
        ALTER TABLE users DROP COLUMN IF EXISTS token_version;
        ALTER TABLE users DROP COLUMN IF EXISTS disabled_at;
        ALTER TABLE users DROP COLUMN IF EXISTS disabled_reason;
        ALTER TABLE users DROP COLUMN IF EXISTS status;
        ALTER TABLE users DROP COLUMN IF EXISTS phone;
        ALTER TABLE users DROP COLUMN IF EXISTS email
        """
    )
