"""Member-authorized research queue, run receipts, delivery versions and action history."""

from alembic import op

revision = "0024_research_jobs"
down_revision = "0023_private_library"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_jobs (
            user_id VARCHAR(64) NOT NULL,
            job_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL,
            status VARCHAR(16) NOT NULL,
            priority INTEGER NOT NULL,
            scheduled_at TIMESTAMP NOT NULL,
            expires_at TIMESTAMP NOT NULL,
            lease_until TIMESTAMP,
            attempt_id VARCHAR(32),
            issue VARCHAR(40),
            finished INTEGER NOT NULL DEFAULT 0,
            spent INTEGER NOT NULL DEFAULT 0,
            spec TEXT NOT NULL,
            digest VARCHAR(64) NOT NULL,
            authorized_cost INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,job_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_research_poll ON user_research_jobs(status,priority,scheduled_at)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_actions (
            user_id VARCHAR(64) NOT NULL,
            job_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL,
            action VARCHAR(20) NOT NULL,
            status VARCHAR(16) NOT NULL,
            issue VARCHAR(40),
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,job_id,revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_reports (
            user_id VARCHAR(64) NOT NULL,
            job_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL,
            attempt_id VARCHAR(32) NOT NULL UNIQUE,
            digest VARCHAR(64) NOT NULL,
            cost INTEGER NOT NULL,
            provider VARCHAR(16) NOT NULL,
            captured_at TIMESTAMP NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(user_id,job_id,revision)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_research_reuse ON user_research_reports(user_id,digest,recorded_at)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_billing (
            user_id VARCHAR(64) NOT NULL,
            job_id VARCHAR(32) NOT NULL,
            attempt_id VARCHAR(32) NOT NULL UNIQUE,
            provider VARCHAR(16) NOT NULL,
            status VARCHAR(16) NOT NULL,
            reserved INTEGER NOT NULL,
            settled INTEGER NOT NULL DEFAULT 0,
            issue VARCHAR(40),
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,job_id,attempt_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_research_billing")
    op.execute("DROP TABLE IF EXISTS user_research_reports")
    op.execute("DROP TABLE IF EXISTS user_research_actions")
    op.execute("DROP TABLE IF EXISTS user_research_jobs")
