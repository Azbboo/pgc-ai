"""Contract, OCC symbol, NaN/Inf, and terminology verification helpers."""

from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path
from typing import Any

E2E_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = E2E_ROOT / "fixtures"
REPO_ROOT = E2E_ROOT.parents[1]

_OCC_RE = re.compile(r"^O:[A-Z0-9.]{1,6}(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[CP]\d{8}\Z")
_FORBIDDEN_SENTINEL_RE = re.compile(r"(?:\bNaN\b|\bInfinity\b|\bundefined\b|\[object Object\])")


def load_fixture(name: str) -> dict[str, Any] | list[Any]:
    """Load a JSON fixture from tests/e2e/fixtures/."""
    candidate = FIXTURES_DIR / name
    if not candidate.is_file() and not name.endswith(".json"):
        candidate = FIXTURES_DIR / f"{name}.json"
    if not candidate.is_file():
        raise FileNotFoundError(f"Fixture not found: {candidate}")
    return json.loads(candidate.read_text(encoding="utf-8"))


def validate_occ_symbol(symbol: str) -> bool:
    """Validate Massive/OPRA OCC option symbol (e.g. O:NVDA261218C00150000)."""
    if not isinstance(symbol, str):
        return False
    if not (18 <= len(symbol) <= 23):
        return False
    m = _OCC_RE.match(symbol)
    if not m:
        return False
    yy, mm, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(2000 + yy, mm, dd)
    except ValueError:
        return False
    return True


def assert_no_nan_inf(obj: Any, context: str = "") -> None:
    """Recursively verify that a JSON/Python structure has no NaN, Inf, undefined, or [object Object]."""
    prefix = f"[{context}] " if context else ""

    def _walk(val: Any, path: str) -> None:
        if isinstance(val, bool) or val is None:
            return
        if isinstance(val, int):
            return
        if isinstance(val, float):
            if math.isnan(val) or math.isinf(val):
                raise AssertionError(f"{prefix}Invalid float {val!r} at {path}")
            return
        if type(val).__module__.startswith("numpy"):
            if hasattr(val, "ndim") and int(val.ndim) > 0 and hasattr(val, "tolist"):
                _walk(val.tolist(), path)
                return
            if hasattr(val, "item"):
                scalar = val.item()
                _walk(scalar, path)
                return
        if isinstance(val, str):
            if _FORBIDDEN_SENTINEL_RE.search(val):
                raise AssertionError(f"{prefix}Forbidden sentinel token in string {val!r} at {path}")
            return
        if isinstance(val, dict):
            for k, v in val.items():
                if isinstance(k, str) and _FORBIDDEN_SENTINEL_RE.search(k):
                    raise AssertionError(f"{prefix}Forbidden sentinel token in key {k!r} at {path}")
                _walk(v, f"{path}.{k}")
            return
        if isinstance(val, (list, tuple)):
            for idx, item in enumerate(val):
                _walk(item, f"{path}[{idx}]")
            return
        if hasattr(val, "model_dump"):
            _walk(val.model_dump(), path)
            return
        if hasattr(val, "__dataclass_fields__"):
            for field_name in val.__dataclass_fields__:
                _walk(getattr(val, field_name), f"{path}.{field_name}")

    _walk(obj, "$")


def scan_forbidden_terms(text: str, scope: str = "all") -> list[str]:
    """Scan rendered or response text for forbidden technical/vendor terms."""
    terms_cfg = load_fixture("forbidden_terms.json")
    assert isinstance(terms_cfg, dict)
    candidates: list[str] = list(terms_cfg.get("global", []))
    if scope in ("all", "cn_a"):
        candidates.extend(terms_cfg.get("cn_a", []))

    hits: list[str] = []
    for term in candidates:
        if term.isascii():
            pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
            if pattern.search(text):
                hits.append(term)
        else:
            if term in text:
                hits.append(term)
    return hits


def load_openapi_contract() -> dict[str, Any]:
    """Load packages/api-contract/openapi.json."""
    openapi_path = REPO_ROOT / "packages" / "api-contract" / "openapi.json"
    if not openapi_path.is_file():
        raise FileNotFoundError(f"OpenAPI contract file not found: {openapi_path}")
    return json.loads(openapi_path.read_text(encoding="utf-8"))


def assert_contract_paths_present(paths: list[str]) -> None:
    """Assert every path exists in both openapi.json and packages/api-contract/src/index.ts."""
    contract = load_openapi_contract()
    openapi_paths = set(contract.get("paths", {}).keys())

    index_ts_path = REPO_ROOT / "packages" / "api-contract" / "src" / "index.ts"
    index_ts = index_ts_path.read_text(encoding="utf-8")

    missing_openapi = [p for p in paths if p not in openapi_paths]
    missing_ts = [p for p in paths if f'"{p}"' not in index_ts]
    assert not missing_openapi, f"Missing paths in packages/api-contract/openapi.json: {missing_openapi}"
    assert not missing_ts, f"Missing paths in packages/api-contract/src/index.ts: {missing_ts}"
