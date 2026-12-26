"""Static AST and pytest marker coverage auditor for tests/e2e/."""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

E2E_ROOT = Path(__file__).resolve().parents[1]
TIER_DIRS: tuple[Path, ...] = (
    E2E_ROOT / "tier1",
    E2E_ROOT / "tier2",
    E2E_ROOT / "tier3",
    E2E_ROOT / "tier4",
)

# Minimum (tier1, tier2) counts per feature after Batch A1 retired frontend /us/* pages
# while keeping all backend US API/engine tests and A-share browser coverage intact.
MIN_FEATURE_COUNTS: dict[str, tuple[int, int]] = {
    "F-U1-01": (5, 5),
    "F-U1-02": (5, 5),
    "F-U1-03": (5, 5),
    "F-U1-04": (5, 5),
    "F-U1-05": (5, 5),
    "F-U1-06": (5, 5),
    "F-U2-01": (5, 5),
    "F-U2-02": (5, 5),
    "F-U2-03": (5, 5),
    "F-U2-04": (5, 5),
    "F-U2-05": (5, 5),
    "F-U3-01": (4, 5),
    "F-U3-02": (4, 2),
    "F-U3-03": (2, 3),
    "F-U3-04": (4, 2),
    "F-U3-05": (2, 3),
    "F-U3-06": (5, 5),
    "F-U4-01": (5, 5),
    "F-U4-02": (5, 5),
}
EXPECTED_FEATURES: tuple[str, ...] = tuple(MIN_FEATURE_COUNTS.keys())
MIN_TIER1_TOTAL = sum(v[0] for v in MIN_FEATURE_COUNTS.values())
MIN_TIER2_TOTAL = sum(v[1] for v in MIN_FEATURE_COUNTS.values())
MIN_TIER3_TOTAL = 19
MIN_TIER4_TOTAL = 10
MIN_ALL_TOTAL = MIN_TIER1_TOTAL + MIN_TIER2_TOTAL + MIN_TIER3_TOTAL + MIN_TIER4_TOTAL

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"MASSIVE_API_KEY\s*=\s*['\"][A-Za-z0-9_-]{16,}['\"]"),
    re.compile(r"MEOZ_API_KEY\s*=\s*['\"][A-Za-z0-9_-]{16,}['\"]"),
)


class _CollectionAuditor:
    def __init__(self) -> None:
        self.items: list[pytest.Item] = []

    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        self.items = list(items)


def _is_trivial_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value) is True
    return False


def _is_unconditional_skip(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        func = stmt.value.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "skip"
            and isinstance(func.value, ast.Name)
            and func.value.id == "pytest"
        ):
            return True
        if isinstance(func, ast.Name) and func.id == "skip":
            return True
    return False


def audit_ast_files(root: Path | None = None) -> list[str]:
    """Inspect every test_*.py under tests/e2e/tier1..tier4 for trivial tests, unconditional skips, lazy imports, and secrets."""
    scan_roots: tuple[Path, ...]
    if root is None or root.resolve() == E2E_ROOT.resolve():
        scan_roots = TIER_DIRS
    else:
        scan_roots = (root,)
    errors: list[str] = []
    test_files_set: set[Path] = set()
    for scan_root in scan_roots:
        if scan_root.exists():
            test_files_set.update(scan_root.rglob("test_*.py"))
    test_files = sorted(test_files_set)
    if not test_files:
        return ["No test_*.py files found under tests/e2e/tier1..tier4"]

    for path in test_files:
        src = path.read_text(encoding="utf-8")
        for pat in _SECRET_PATTERNS:
            if pat.search(src):
                errors.append(f"{path}: potential hardcoded secret matching {pat.pattern}")

        tree = ast.parse(src, filename=str(path))
        # Check top-level imports for lazy-import compliance
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name.startswith(("app.", "worker.")) or alias.name in ("app", "worker"):
                        errors.append(f"{path}:{stmt.lineno}: top-level import '{alias.name}' violates lazy import rule")
            elif isinstance(stmt, ast.ImportFrom):
                mod = stmt.module or ""
                if mod.startswith(("app.", "worker.")) or mod in ("app", "worker"):
                    errors.append(f"{path}:{stmt.lineno}: top-level from-import '{mod}' violates lazy import rule")
            elif _is_unconditional_skip(stmt):
                errors.append(f"{path}:{stmt.lineno}: module-level unconditional pytest.skip")

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                body = [
                    s
                    for s in node.body
                    if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))
                ]
                if not body or all(isinstance(s, ast.Pass) for s in body):
                    errors.append(f"{path}:{node.lineno}: test '{node.name}' has pass-only/empty body")
                    continue
                for s in body:
                    if _is_unconditional_skip(s):
                        errors.append(f"{path}:{s.lineno}: test '{node.name}' has unconditional top-level pytest.skip")
                asserts = [n for n in ast.walk(node) if isinstance(n, ast.Assert)]
                if asserts and all(_is_trivial_assert(a) for a in asserts):
                    errors.append(f"{path}:{node.lineno}: test '{node.name}' only contains trivial constant assert")
    return errors


def collect_marker_counts(paths: list[str] | None = None) -> dict[str, Any]:
    """Run pytest --collect-only in-process and tally tier and feature markers."""
    collector = _CollectionAuditor()
    target_paths = paths or [str(p) for p in TIER_DIRS]
    rc = pytest.main(
        ["-c", str(E2E_ROOT / "pytest.ini"), "--collect-only", "-q", *target_paths],
        plugins=[collector],
    )
    if rc != 0:
        raise RuntimeError(f"pytest --collect-only failed with exit code {rc}")

    tier_counts: Counter[str] = Counter()
    t1_features: Counter[str] = Counter()
    t2_features: Counter[str] = Counter()

    for item in collector.items:
        markers = {m.name for m in item.iter_markers()}
        for t in ("tier1", "tier2", "tier3", "tier4"):
            if t in markers:
                tier_counts[t] += 1
        feat_ids = [m.args[0] for m in item.iter_markers("feature") if m.args]
        for fid in feat_ids:
            if "tier1" in markers:
                t1_features[fid] += 1
            if "tier2" in markers:
                t2_features[fid] += 1

    return {
        "total": len(collector.items),
        "tiers": dict(tier_counts),
        "t1_features": dict(t1_features),
        "t2_features": dict(t2_features),
    }


def run_audit(*, require_tier3_tier4: bool = True) -> tuple[bool, list[str], dict[str, Any]]:
    """Run full AST + collection count audit."""
    errors = audit_ast_files()
    paths = None if require_tier3_tier4 else [str(E2E_ROOT / "tier1"), str(E2E_ROOT / "tier2")]
    counts = collect_marker_counts(paths)

    tiers = counts["tiers"]
    if tiers.get("tier1", 0) < MIN_TIER1_TOTAL:
        errors.append(f"tier1 count {tiers.get('tier1', 0)} < {MIN_TIER1_TOTAL}")
    if tiers.get("tier2", 0) < MIN_TIER2_TOTAL:
        errors.append(f"tier2 count {tiers.get('tier2', 0)} < {MIN_TIER2_TOTAL}")
    for fid, (min_t1, min_t2) in MIN_FEATURE_COUNTS.items():
        c1 = counts["t1_features"].get(fid, 0)
        c2 = counts["t2_features"].get(fid, 0)
        if c1 < min_t1:
            errors.append(f"tier1 feature {fid} count {c1} < {min_t1}")
        if c2 < min_t2:
            errors.append(f"tier2 feature {fid} count {c2} < {min_t2}")

    if require_tier3_tier4:
        if tiers.get("tier3", 0) < MIN_TIER3_TOTAL:
            errors.append(f"tier3 count {tiers.get('tier3', 0)} < {MIN_TIER3_TOTAL}")
        if tiers.get("tier4", 0) < MIN_TIER4_TOTAL:
            errors.append(f"tier4 count {tiers.get('tier4', 0)} < {MIN_TIER4_TOTAL}")
        if counts["total"] < MIN_ALL_TOTAL:
            errors.append(f"total collected count {counts['total']} < {MIN_ALL_TOTAL}")

    return (len(errors) == 0), errors, counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit PGC-AI E2E test suite integrity and coverage counts.")
    parser.add_argument(
        "--tier1-2-only",
        action="store_true",
        help="Audit Tier 1 & Tier 2 thresholds only (before Tier 3/4 land).",
    )
    args = parser.parse_args(argv)
    ok, errors, counts = run_audit(require_tier3_tier4=not args.tier1_2_only)
    print(f"Collected: total={counts['total']} tiers={counts['tiers']}")
    if not ok:
        for err in errors:
            print(f"AUDIT ERROR: {err}", file=sys.stderr)
        return 1
    print("AUDIT PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
