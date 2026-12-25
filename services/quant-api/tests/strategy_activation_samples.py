"""Historical ledgers require versions already active on their sample dates."""
import json
from datetime import datetime

from app.domains.strategy.activation import initial_summary
from app.engines.strategy_arena import STRATEGY_BY_ID


def activate_fixture_versions(db):
    start = datetime(2025, 1, 1)
    db.execute("""UPDATE strategy_versions SET created_at=?, promoted_at=?, summary_json=?
                  WHERE status='ACTIVE'""", [start, start, initial_summary({}, start)])


def seed_retired_fixture(db, sid):
    """Persist the version that generated historical picks without enabling live scans."""
    start, end = datetime(2025, 1, 1), datetime(2026, 12, 23)
    spec = STRATEGY_BY_ID[sid]
    summary = initial_summary({"retired_at": end.isoformat() + "Z", "retired_from": "ACTIVE"}, start, end)
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at,promoted_at)
        VALUES (?,?,?,'v2.0','RETIRED',?,?,?,?)""",
        [sid + "@v2.0", sid, spec["name"], json.dumps(spec["default_params"]), summary, start, start])
