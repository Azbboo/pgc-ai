"""Version the stored sector calculation without a new table or a second write.

Only the storage representation of the parent reference is namespaced. Old writers
use a bare ID (or an empty string), so even a partial refresh cannot attest other
rows for the same date. Logical sector IDs and the primary key remain unchanged.
"""

PARENT_PREFIX = "lag1-v1:"
CAUSAL_SECTOR_SQL = f"starts_with(parent_sector_id, '{PARENT_PREFIX}')"
