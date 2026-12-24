"""Read version parameters identically from API rows and locked database records."""

import json
from math import isfinite
from typing import Any

from app.engines.strategy_arena.exit_risk import exit_version_tag
from app.engines.strategy_arena.models import STRATEGY_BY_ID
from app.engines.strategy_arena.upgrades import LEGACY_V1_PARAMS, LEGACY_V2_PARAMS

Row = dict[str, Any]


def version_params(row: Row) -> Row:
    raw = row.get("params", row.get("params_json"))
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def version_exit(row: Row) -> str | None:
    return exit_version_tag(row.get("version_tag"), row.get("version_id"), version_params(row))


def _valid(value: Any, example: Any) -> bool:
    if isinstance(example, list):
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if type(example) in (float, int):
        return type(value) in (float, int) and isfinite(value)
    return isinstance(value, type(example))


def comparable(version: Row, parent: Row) -> bool:
    sid = version["strategy_id"]
    vid = version.get("parent_version_id")
    if not vid or vid != parent.get("version_id") or parent.get("strategy_id", sid) != sid:
        return False
    base, target = version_params(parent), version_params(version)
    schema = STRATEGY_BY_ID.get(sid, {}).get("default_params")
    if (vid == sid + "@v1.0" or version_exit(parent) == "v1.0") and sid in LEGACY_V1_PARAMS:
        schema = LEGACY_V1_PARAMS[sid]
    elif vid == sid + "@v2.0" and sid in LEGACY_V2_PARAMS:
        schema = LEGACY_V2_PARAMS[sid]
    if not schema or not schema.keys() <= base.keys() <= target.keys():
        return False
    if base.get("entry_mode") != target.get("entry_mode") or base.get("entry_mode") != schema.get("entry_mode"):
        return False
    return all(_valid(base[k], v) and _valid(target[k], v) for k, v in (schema | base).items()) and all(
        _valid(base[k], v) for k, v in schema.items()
    )
