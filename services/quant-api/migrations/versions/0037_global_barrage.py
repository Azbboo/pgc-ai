"""Add the shared barrage feed, reactions and user mutes."""

from alembic import op

revision = "0037_global_barrage"
down_revision = "0036_simulation_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS barrage_messages (
        message_id VARCHAR(32) PRIMARY KEY,
        channel VARCHAR(8) NOT NULL,
        user_id VARCHAR(64) NOT NULL,
        author_name VARCHAR(64) NOT NULL DEFAULT '',
        is_anonymous BOOLEAN NOT NULL DEFAULT FALSE,
        content VARCHAR(120) NOT NULL,
        stance VARCHAR(16) NOT NULL DEFAULT 'CHAT',
        symbol VARCHAR(32) NOT NULL DEFAULT '',
        symbol_name VARCHAR(64) NOT NULL DEFAULT '',
        symbol_market VARCHAR(8) NOT NULL DEFAULT '',
        mentions_json TEXT NOT NULL DEFAULT '[]',
        like_count INTEGER NOT NULL DEFAULT 0,
        is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
        deleted_by VARCHAR(64) NOT NULL DEFAULT '',
        created_at TIMESTAMP NOT NULL
    )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_barrage_msg_channel_ts ON barrage_messages (channel, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_barrage_msg_sym_ts ON barrage_messages (symbol, created_at)")
    op.execute("""CREATE TABLE IF NOT EXISTS barrage_reactions (
        message_id VARCHAR(32) NOT NULL,
        user_id VARCHAR(64) NOT NULL,
        created_at TIMESTAMP NOT NULL,
        PRIMARY KEY (message_id, user_id)
    )""")
    op.execute("""CREATE TABLE IF NOT EXISTS barrage_mutes (
        user_id VARCHAR(64) PRIMARY KEY,
        muted_until TIMESTAMP,
        reason VARCHAR(160) NOT NULL DEFAULT '',
        muted_by VARCHAR(64) NOT NULL DEFAULT '',
        created_at TIMESTAMP NOT NULL
    )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS barrage_mutes")
    op.execute("DROP TABLE IF EXISTS barrage_reactions")
    op.execute("DROP TABLE IF EXISTS barrage_messages")
