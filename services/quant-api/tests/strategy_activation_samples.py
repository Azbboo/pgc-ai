"""Historical ledgers require versions already active on their sample dates."""
from datetime import datetime

from app.domains.strategy.activation import initial_summary


def activate_fixture_versions(db):
    start = datetime(2025, 1, 1)
    db.execute("""UPDATE strategy_versions SET created_at=?, promoted_at=?, summary_json=?
                  WHERE status='ACTIVE'""", [start, start, initial_summary({}, start)])
