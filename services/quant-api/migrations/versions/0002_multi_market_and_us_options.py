"""Multi-market schema evolution and US options OLTP tables.

Revision ID: 0002_multi_market_and_us_options
Revises: 0001_initial_oltp
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "0002_multi_market_and_us_options"
down_revision = "0001_initial_oltp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. user_watchlists: expand symbol -> VARCHAR(32), add market/asset_class, evolve PK -> (user_id, market, symbol)
    op.execute(
        """
        ALTER TABLE user_watchlists ALTER COLUMN symbol TYPE VARCHAR(32);
        ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS market VARCHAR(8) NOT NULL DEFAULT 'CN_A';
        ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY';
        DO $$
        DECLARE
            pk_name TEXT;
            pk_cols TEXT[];
        BEGIN
            SELECT c.conname,
                   ARRAY(
                       SELECT a.attname::TEXT
                       FROM unnest(c.conkey) WITH ORDINALITY AS u(attnum, ord)
                       JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = u.attnum
                       ORDER BY u.ord
                   )
            INTO pk_name, pk_cols
            FROM pg_constraint c
            WHERE c.conrelid = 'user_watchlists'::regclass AND c.contype = 'p';

            IF pk_cols IS DISTINCT FROM ARRAY['user_id', 'market', 'symbol'] THEN
                IF pk_name IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE user_watchlists DROP CONSTRAINT ' || quote_ident(pk_name);
                END IF;
                ALTER TABLE user_watchlists ADD CONSTRAINT user_watchlists_pkey PRIMARY KEY (user_id, market, symbol);
            END IF;
        END $$;
        CREATE INDEX IF NOT EXISTS ix_user_watchlists_user_market ON user_watchlists (user_id, market)
        """
    )

    # 2. monitor_rules: expand symbol -> VARCHAR(32), add market, asset_class, underlying_symbol, meta_json
    op.execute(
        """
        ALTER TABLE monitor_rules ALTER COLUMN symbol TYPE VARCHAR(32);
        ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS market VARCHAR(8) NOT NULL DEFAULT 'CN_A';
        ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY';
        ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS underlying_symbol VARCHAR(16);
        ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS meta_json TEXT;
        CREATE INDEX IF NOT EXISTS ix_monitor_rules_user_market ON monitor_rules (user_id, market)
        """
    )

    # 3. agent_messages: expand symbol -> VARCHAR(32), add market, asset_class
    op.execute(
        """
        ALTER TABLE agent_messages ALTER COLUMN symbol TYPE VARCHAR(32);
        ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS market VARCHAR(8) NOT NULL DEFAULT 'CN_A';
        ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY';
        CREATE INDEX IF NOT EXISTS ix_agent_messages_user_market_created ON agent_messages (user_id, market, created_at)
        """
    )

    # 4. New US Options OLTP tables
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS us_universe_symbols (
            symbol VARCHAR(16) PRIMARY KEY,
            name_cn VARCHAR(64) NOT NULL,
            sector VARCHAR(64) NOT NULL DEFAULT '',
            asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS us_option_strategies (
            strategy_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            underlying VARCHAR(16) NOT NULL,
            strategy_name VARCHAR(64) NOT NULL,
            strategy_type VARCHAR(32) NOT NULL,
            legs_json TEXT NOT NULL,
            notes VARCHAR(512) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_us_option_strategies_user ON us_option_strategies (user_id, underlying);

        CREATE TABLE IF NOT EXISTS us_option_positions (
            position_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            strategy_group_id VARCHAR(36) NOT NULL DEFAULT '',
            underlying VARCHAR(16) NOT NULL,
            contract_symbol VARCHAR(32) NOT NULL,
            option_type VARCHAR(4) NOT NULL,
            strike DOUBLE PRECISION NOT NULL,
            expiration DATE NOT NULL,
            side VARCHAR(8) NOT NULL,
            contracts INTEGER NOT NULL DEFAULT 1,
            entry_price DOUBLE PRECISION NOT NULL,
            close_price DOUBLE PRECISION,
            status VARCHAR(16) NOT NULL DEFAULT 'OPEN',
            opened_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            closed_at TIMESTAMP,
            review_note VARCHAR(512) NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_us_option_positions_user_status ON us_option_positions (user_id, status)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_us_option_positions_user_status;
        DROP TABLE IF EXISTS us_option_positions;
        DROP INDEX IF EXISTS ix_us_option_strategies_user;
        DROP TABLE IF EXISTS us_option_strategies;
        DROP TABLE IF EXISTS us_universe_symbols
        """
    )

    op.execute(
        """
        DROP INDEX IF EXISTS ix_agent_messages_user_market_created;
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'agent_messages' AND column_name = 'market'
            ) THEN
                DELETE FROM agent_messages WHERE market <> 'CN_A' OR LENGTH(symbol) > 12;
            END IF;
        END $$;
        ALTER TABLE agent_messages DROP COLUMN IF EXISTS asset_class;
        ALTER TABLE agent_messages DROP COLUMN IF EXISTS market;
        ALTER TABLE agent_messages ALTER COLUMN symbol TYPE VARCHAR(12) USING LEFT(symbol, 12)
        """
    )

    op.execute(
        """
        DROP INDEX IF EXISTS ix_monitor_rules_user_market;
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'monitor_rules' AND column_name = 'market'
            ) THEN
                DELETE FROM monitor_rules WHERE market <> 'CN_A' OR LENGTH(symbol) > 12;
            END IF;
        END $$;
        ALTER TABLE monitor_rules DROP COLUMN IF EXISTS meta_json;
        ALTER TABLE monitor_rules DROP COLUMN IF EXISTS underlying_symbol;
        ALTER TABLE monitor_rules DROP COLUMN IF EXISTS asset_class;
        ALTER TABLE monitor_rules DROP COLUMN IF EXISTS market;
        ALTER TABLE monitor_rules ALTER COLUMN symbol TYPE VARCHAR(12) USING LEFT(symbol, 12)
        """
    )

    op.execute(
        """
        DROP INDEX IF EXISTS ix_user_watchlists_user_market;
        DO $$
        DECLARE
            pk_name TEXT;
            pk_cols TEXT[];
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'user_watchlists' AND column_name = 'market'
            ) THEN
                DELETE FROM user_watchlists WHERE market <> 'CN_A' OR LENGTH(symbol) > 12;
            END IF;

            SELECT c.conname,
                   ARRAY(
                       SELECT a.attname::TEXT
                       FROM unnest(c.conkey) WITH ORDINALITY AS u(attnum, ord)
                       JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = u.attnum
                       ORDER BY u.ord
                   )
            INTO pk_name, pk_cols
            FROM pg_constraint c
            WHERE c.conrelid = 'user_watchlists'::regclass AND c.contype = 'p';

            IF pk_cols IS DISTINCT FROM ARRAY['user_id', 'symbol'] THEN
                IF pk_name IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE user_watchlists DROP CONSTRAINT ' || quote_ident(pk_name);
                END IF;
                ALTER TABLE user_watchlists ADD CONSTRAINT user_watchlists_pkey PRIMARY KEY (user_id, symbol);
            END IF;
        END $$;
        ALTER TABLE user_watchlists DROP COLUMN IF EXISTS asset_class;
        ALTER TABLE user_watchlists DROP COLUMN IF EXISTS market;
        ALTER TABLE user_watchlists ALTER COLUMN symbol TYPE VARCHAR(12) USING LEFT(symbol, 12)
        """
    )
