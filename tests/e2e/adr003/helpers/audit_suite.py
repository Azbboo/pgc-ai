"""Static AST, file-size, and pytest marker coverage auditor scoped strictly to tests/e2e/adr003/."""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

ADR003_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_FEATURES: tuple[str, ...] = (
    "F-A3-01",
    "F-A3-02",
    "F-A3-03",
    "F-A3-04",
    "F-A3-05",
    "F-A3-06",
    "F-A3-07",
)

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
    """Inspect every test_*.py and suite file under tests/e2e/adr003/ for AST hygiene & size limits."""
    base = root or ADR003_ROOT
    errors: list[str] = []

    for ext in ("*.py", "*.mjs", "*.sh"):
        for fpath in sorted(base.rglob(ext)):
            line_cnt = len(fpath.read_text(encoding="utf-8").splitlines())
            if line_cnt >= 500:
                errors.append(f"{fpath}: {line_cnt} lines >= 500 line limit")

    test_files = sorted(base.rglob("test_*.py"))
    if not test_files:
        return ["No test_*.py files found under tests/e2e/adr003/"]

    for path in test_files:
        src = path.read_text(encoding="utf-8")
        for pat in _SECRET_PATTERNS:
            if pat.search(src):
                errors.append(f"{path}: potential hardcoded secret matching {pat.pattern}")

        tree = ast.parse(src, filename=str(path))
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name.startswith(("app.", "worker.")) or alias.name in ("app", "worker"):
                        errors.append(
                            f"{path}:{stmt.lineno}: top-level import '{alias.name}' violates lazy import rule"
                        )
            elif isinstance(stmt, ast.ImportFrom):
                mod = stmt.module or ""
                if mod.startswith(("app.", "worker.")) or mod in ("app", "worker"):
                    errors.append(
                        f"{path}:{stmt.lineno}: top-level from-import '{mod}' violates lazy import rule"
                    )
            elif _is_unconditional_skip(stmt):
                errors.append(f"{path}:{stmt.lineno}: module-level unconditional pytest.skip")

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                body = [
                    s
                    for s in node.body
                    if not (
                        isinstance(s, ast.Expr)
                        and isinstance(s.value, ast.Constant)
                        and isinstance(s.value.value, str)
                    )
                ]
                if not body or all(isinstance(s, ast.Pass) for s in body):
                    errors.append(f"{path}:{node.lineno}: test '{node.name}' has pass-only/empty body")
                    continue
                for s in body:
                    if _is_unconditional_skip(s):
                        errors.append(
                            f"{path}:{s.lineno}: test '{node.name}' has unconditional top-level pytest.skip"
                        )
                asserts = [n for n in ast.walk(node) if isinstance(n, ast.Assert)]
                if asserts and all(_is_trivial_assert(a) for a in asserts):
                    errors.append(
                        f"{path}:{node.lineno}: test '{node.name}' only contains trivial constant assert"
                    )
    return errors


def collect_marker_counts(paths: list[str] | None = None) -> dict[str, Any]:
    """Run pytest --collect-only in-process and tally tier and feature markers."""
    collector = _CollectionAuditor()
    target_paths = paths or [str(ADR003_ROOT)]
    rc = pytest.main(
        ["-c", str(ADR003_ROOT / "pytest.ini"), "--collect-only", "-q", *target_paths],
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


def run_audit() -> tuple[bool, list[str], dict[str, Any]]:
    """Run full AST + ADR-003 collection count audit."""
    errors = audit_ast_files()
    counts = collect_marker_counts()

    tiers = counts["tiers"]
    if tiers.get("tier1", 0) < 45:
        errors.append(f"tier1 count {tiers.get('tier1', 0)} < 45")
    if tiers.get("tier2", 0) < 35:
        errors.append(f"tier2 count {tiers.get('tier2', 0)} < 35")
    if tiers.get("tier3", 0) < 12:
        errors.append(f"tier3 count {tiers.get('tier3', 0)} < 12")
    if tiers.get("tier4", 0) < 8:
        errors.append(f"tier4 count {tiers.get('tier4', 0)} < 8")
    if counts["total"] < 100:
        errors.append(f"total collected count {counts['total']} < 100")

    for fid in EXPECTED_FEATURES:
        c1 = counts["t1_features"].get(fid, 0)
        c2 = counts["t2_features"].get(fid, 0)
        if c1 < 5:
            errors.append(f"tier1 feature {fid} count {c1} < 5")
        if c2 < 5:
            errors.append(f"tier2 feature {fid} count {c2} < 5")

    return (len(errors) == 0), errors, counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit PGC-AI ADR-003 E2E test suite.")
    parser.parse_args()
    ok, errors, counts = run_audit()
    print(f"ADR-003 Collected: total={counts['total']} tiers={counts['tiers']}")
    print(f"T1 Features: {counts['t1_features']}")
    print(f"T2 Features: {counts['t2_features']}")
    if not ok:
        for err in errors:
            print(f"AUDIT ERROR: {err}", file=sys.stderr)
        return 1
    print("ADR-003 AUDIT PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
