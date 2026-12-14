"""Member library, editable memory and versioned research methods."""

from alembic import op

revision = "0023_private_library"
down_revision = "0022_thesis_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_materials (
            user_id VARCHAR(64) NOT NULL,
            material_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL CHECK (revision>0),
            title VARCHAR(140) NOT NULL,
            kind VARCHAR(16) NOT NULL,
            symbol VARCHAR(16),
            archived BOOLEAN NOT NULL DEFAULT FALSE,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,material_id,revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_method_versions (
            user_id VARCHAR(64) NOT NULL,
            method_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL CHECK (revision>0),
            title VARCHAR(140) NOT NULL,
            material_id VARCHAR(32) NOT NULL,
            material_revision INTEGER NOT NULL,
            active BOOLEAN NOT NULL DEFAULT FALSE,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,method_id,revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_memories (
            user_id VARCHAR(64) NOT NULL,
            memory_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL CHECK (revision>0),
            category VARCHAR(20) NOT NULL,
            symbol VARCHAR(16),
            content TEXT NOT NULL,
            evidence_kind VARCHAR(16) NOT NULL,
            confirmed_at TIMESTAMP,
            enabled BOOLEAN NOT NULL DEFAULT FALSE,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,memory_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_research_memories")
    op.execute("DROP TABLE IF EXISTS user_method_versions")
    op.execute("DROP TABLE IF EXISTS user_research_materials")
