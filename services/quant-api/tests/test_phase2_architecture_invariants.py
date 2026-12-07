"""Architectural fitness tests locking Phase 2 invariants against regressions."""

from __future__ import annotations

import re
from pathlib import Path

from app.config import Settings
from app.connectors.meoz_adapter import close_shared_meoz_adapter, get_meoz_adapter

APP_DIR = Path(__file__).resolve().parents[1] / "app"


def test_zero_raw_sql_in_route_handlers() -> None:
    """Enforce AGENTS.md rule: HTTP routes MUST NOT execute raw SQL directly."""
    sql_call_re = re.compile(
        r"\.(fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany|execute_returning_dicts|execute_returning_one)\s*\("
    )
    offenders: list[str] = []
    for py_file in sorted((APP_DIR / "routes").glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        if sql_call_re.search(src):
            offenders.append(py_file.name)
    assert offenders == [], f"Raw SQL found in route modules: {offenders}"


def test_zero_direct_meoz_adapter_instantiations_outside_connector() -> None:
    """Enforce pooled singleton get_meoz_adapter() everywhere outside meoz_adapter.py."""
    offenders: list[str] = []
    for py_file in sorted(APP_DIR.rglob("*.py")):
        if py_file.name == "meoz_adapter.py":
            continue
        src = py_file.read_text(encoding="utf-8")
        if "MeoZAdapter(" in src:
            offenders.append(str(py_file.relative_to(APP_DIR)))
    assert offenders == [], f"Direct MeoZAdapter() instantiation found in: {offenders}"


def test_pooled_meoz_adapter_singleton_lifecycle() -> None:
    close_shared_meoz_adapter()
    cfg = Settings()
    a1 = get_meoz_adapter(cfg)
    a2 = get_meoz_adapter(cfg)
    assert a1 is a2
    # Calling close() on a managed singleton is a safe no-op until shutdown
    a1.close()
    assert a1._client.is_closed is False
    close_shared_meoz_adapter()
    assert a1._client.is_closed is True
