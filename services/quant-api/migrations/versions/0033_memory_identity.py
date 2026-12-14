"""Keep identifiers unique after erasing the original memory and its content."""

from alembic import op

revision = "0033_memory_identity"
down_revision = "0032_advisor_consent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_issued_memory_keys (
            user_id VARCHAR(64) NOT NULL,
            memory_id VARCHAR(32) NOT NULL,
            PRIMARY KEY (user_id,memory_id)
        )
    """)
    op.execute("""
        INSERT INTO user_issued_memory_keys (user_id,memory_id)
            SELECT user_id,memory_id FROM user_research_memories
            UNION
            SELECT actor_user_id,resource_id FROM audit_logs
            WHERE resource_type='personal_research' AND action='memory_delete'
              AND actor_user_id IS NOT NULL AND length(resource_id)=32
            ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_issued_memory_keys")
