"""Contract, list extraction, NaN/Inf, CSV sanitization, and terminology helpers."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

ADR003_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ADR003_ROOT / "fixtures"
REPO_ROOT = ADR003_ROOT.parents[2]

_FORBIDDEN_SENTINEL_RE = re.compile(r"(?:\bNaN\b|\bInfinity\b|\bundefined\b|\[object Object\])")
_COMMENT_BLOCK_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_COMMENT_LINE_RE = re.compile(r"(^|[^\S\r\n])//.*$", re.MULTILINE)
_UI_ATTR_NAMES = frozenset({"title", "placeholder", "aria-label", "description", "label", "alt", "helperText", "message"})
_UI_ATTR_RE = re.compile(
    r"""(?:title|placeholder|aria-label|description|label|alt|helperText|message)\s*[:=]\s*(["'`])((?:\\.|(?!\1).)*)\1"""
)
_TOAST_CALL_RE = re.compile(
    r"""\btoast(?:\.(?:success|error|info|warning|warn|loading|message))?\s*\(\s*(["'`])((?:\\.|(?!\1).)*)\1"""
)
_CMP_STR_RE = re.compile(
    r"""(?:===|!==|==|!=)\s*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')\s*(?:===|!==|==|!=)"""
)
_TEMPLATE_INTERP_RE = re.compile(r"\$\{[^}]*\}")


def load_fixture(name: str) -> dict[str, Any] | list[Any]:
    """Load a JSON fixture from tests/e2e/adr003/fixtures/."""
    candidate = FIXTURES_DIR / name
    if not candidate.is_file() and not name.endswith(".json"):
        candidate = FIXTURES_DIR / f"{name}.json"
    if not candidate.is_file():
        raise FileNotFoundError(f"Fixture not found: {candidate}")
    return json.loads(candidate.read_text(encoding="utf-8"))


def extract_items(body: Any) -> list[Any]:
    """Opaque-box extractor for list or paginated-dict API payloads."""
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in (
            "items",
            "rows",
            "data",
            "users",
            "logs",
            "codes",
            "announcements",
            "sessions",
            "rules",
            "plans",
            "ledger",
            "recent_ledger",
            "results",
            "events",
        ):
            val = body.get(key)
            if isinstance(val, list):
                return val
    return []


def assert_no_nan_inf(obj: Any, context: str = "") -> None:
    """Recursively verify a JSON/Python structure has no NaN, Inf, undefined, or [object Object]."""
    prefix = f"[{context}] " if context else ""

    def _walk(val: Any, path: str) -> None:
        if isinstance(val, bool) or val is None or isinstance(val, int):
            return
        if isinstance(val, float):
            if math.isnan(val) or math.isinf(val):
                raise AssertionError(f"{prefix}Invalid float {val!r} at {path}")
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

    _walk(obj, "$")


def scan_forbidden_terms(text: str, scope: str = "all") -> list[str]:
    """Scan user-facing rendered text for forbidden technical/vendor terms."""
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
        elif term in text:
            hits.append(term)
    return hits


def _skip_quoted(text: str, idx: int) -> int:
    """Advance past a JS string or template literal starting at text[idx]."""
    quote = text[idx]
    n = len(text)
    i = idx + 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
            i += 2
            depth = 1
            while i < n and depth > 0:
                if text[i] in ("'", '"', "`"):
                    i = _skip_quoted(text, i)
                elif text[i] == "{":
                    depth += 1
                    i += 1
                elif text[i] == "}":
                    depth -= 1
                    i += 1
                else:
                    i += 1
            continue
        if ch == quote:
            return i + 1
        i += 1
    return n


def _extract_expr_ui_strings(expr: str, out: list[str]) -> None:
    """Extract rendered string/template literals from a JSX expression, ignoring comparison operands."""
    masked = _CMP_STR_RE.sub(" ", expr)
    n = len(masked)
    i = 0
    while i < n:
        ch = masked[i]
        if ch in ('"', "'", "`"):
            end = _skip_quoted(masked, i)
            raw = masked[i + 1 : end - 1] if end > i + 1 and masked[end - 1] == ch else masked[i + 1 :]
            if ch == "`":
                raw = _TEMPLATE_INTERP_RE.sub(" ", raw)
            cleaned = raw.strip()
            if cleaned:
                out.append(cleaned)
            i = end
        else:
            i += 1


def _try_parse_jsx_open_tag(text: str, idx: int, out: list[str]) -> tuple[str, bool, int] | None:
    """Attempt to parse a JSX opening tag at '<'. Returns (tag_name, self_closing, next_idx) or None."""
    n = len(text)
    if idx + 1 >= n:
        return None
    if text[idx : idx + 2] == "<>":
        return ("", False, idx + 2)
    if not (text[idx + 1].isalpha() or text[idx + 1] == "_"):
        return None
    if idx > 0 and (text[idx - 1].isalnum() or text[idx - 1] in "_$])"):
        return None
    if re.match(r"[A-Za-z0-9_]+\s+extends\b", text[idx + 1 : idx + 45]):
        return None

    j = idx + 1
    while j < n and (text[j].isalnum() or text[j] in "_.$"):
        j += 1
    tag_name = text[idx + 1 : j]
    if j < n and text[j] == ",":
        return None

    brace_depth = 0
    while j < n:
        ch = text[j]
        if ch in ('"', "'", "`"):
            j = _skip_quoted(text, j)
            continue
        if ch == "{":
            brace_depth += 1
            j += 1
            continue
        if ch == "}":
            if brace_depth > 0:
                brace_depth -= 1
            j += 1
            continue
        if brace_depth == 0:
            if ch == ";":
                return None
            if text[j : j + 2] == "/>":
                return (tag_name, True, j + 2)
            if ch == ">":
                return (tag_name, False, j + 1)
            if ch.isalpha() or ch == "_":
                attr_start = j
                while j < n and (text[j].isalnum() or text[j] in "_-"):
                    j += 1
                attr_name = text[attr_start:j]
                k = j
                while k < n and text[k].isspace():
                    k += 1
                if attr_name in _UI_ATTR_NAMES and k < n and text[k] == "=":
                    k += 1
                    while k < n and text[k].isspace():
                        k += 1
                    if k < n and text[k] == "{":
                        expr_end = _scan_js_expr(text, k, out)
                        _extract_expr_ui_strings(text[k + 1 : expr_end - 1], out)
                        j = expr_end
                        continue
                continue
        j += 1
    return None


def _scan_js_expr(text: str, start_brace: int, out: list[str], *, extract_strings: bool = False) -> int:
    """Scan a {...} JS expression, recursing into nested JSX tags, returning index after '}'."""
    n = len(text)
    i = start_brace + 1
    depth = 1
    non_jsx_buf: list[str] = []
    while i < n and depth > 0:
        ch = text[i]
        if ch in ('"', "'", "`"):
            end = _skip_quoted(text, i)
            if extract_strings:
                non_jsx_buf.append(text[i:end])
            i = end
        elif ch == "{":
            depth += 1
            if extract_strings:
                non_jsx_buf.append(ch)
            i += 1
        elif ch == "}":
            depth -= 1
            if depth > 0 and extract_strings:
                non_jsx_buf.append(ch)
            i += 1
        elif ch == "<":
            parsed = _try_parse_jsx_open_tag(text, i, out)
            if parsed is not None:
                tag_name, self_closing, next_i = parsed
                i = next_i if self_closing else _scan_jsx_children(text, next_i, tag_name, out)
                if extract_strings:
                    non_jsx_buf.append(" ")
            else:
                if extract_strings:
                    non_jsx_buf.append(ch)
                i += 1
        else:
            if extract_strings:
                non_jsx_buf.append(ch)
            i += 1
    if extract_strings and non_jsx_buf:
        _extract_expr_ui_strings("".join(non_jsx_buf), out)
    return i


def _scan_jsx_children(text: str, idx: int, open_tag: str, out: list[str]) -> int:
    """Scan inside a JSX element's children until matching closing tag, extracting text & child expressions."""
    n = len(text)
    i = idx
    buf: list[str] = []

    def _flush() -> None:
        if buf:
            txt = " ".join("".join(buf).split())
            if txt:
                out.append(txt)
            buf.clear()

    while i < n:
        ch = text[i]
        if ch == "{":
            _flush()
            i = _scan_js_expr(text, i, out, extract_strings=True)
        elif ch == "<":
            if text[i : i + 2] == "</":
                _flush()
                close_end = text.find(">", i + 2)
                return n if close_end == -1 else close_end + 1
            parsed = _try_parse_jsx_open_tag(text, i, out)
            if parsed is not None:
                _flush()
                child_tag, self_closing, next_i = parsed
                i = next_i if self_closing else _scan_jsx_children(text, next_i, child_tag, out)
            else:
                buf.append(ch)
                i += 1
        else:
            buf.append(ch)
            i += 1
    _flush()
    return n


def extract_user_facing_ui_text(source_text: str) -> str:
    """Extract rendered JSX text (single/multiline/interpolated), UI props, and toast calls without TS leaks."""
    stripped = _COMMENT_BLOCK_RE.sub(" ", source_text)
    stripped = _COMMENT_LINE_RE.sub(" ", stripped)
    lines = [
        ln
        for ln in stripped.splitlines()
        if not ln.lstrip().startswith(("import ", "export type ", "type ", "interface "))
    ]
    cleaned = "\n".join(lines)
    chunks: list[str] = []

    n = len(cleaned)
    i = 0
    while i < n:
        ch = cleaned[i]
        if ch in ('"', "'", "`"):
            i = _skip_quoted(cleaned, i)
        elif ch == "<":
            parsed = _try_parse_jsx_open_tag(cleaned, i, chunks)
            if parsed is not None:
                tag_name, self_closing, next_i = parsed
                i = next_i if self_closing else _scan_jsx_children(cleaned, next_i, tag_name, chunks)
            else:
                i += 1
        else:
            i += 1

    for m in _UI_ATTR_RE.finditer(cleaned):
        val = _TEMPLATE_INTERP_RE.sub(" ", m.group(2)).strip() if m.group(1) == "`" else m.group(2).strip()
        if val:
            chunks.append(val)
    for m in _TOAST_CALL_RE.finditer(cleaned):
        val = _TEMPLATE_INTERP_RE.sub(" ", m.group(2)).strip() if m.group(1) == "`" else m.group(2).strip()
        if val:
            chunks.append(val)

    return "\n".join(dict.fromkeys(chunks))


def load_openapi_contract() -> dict[str, Any]:
    """Load packages/api-contract/openapi.json."""
    openapi_path = REPO_ROOT / "packages" / "api-contract" / "openapi.json"
    if not openapi_path.is_file():
        raise FileNotFoundError(f"OpenAPI contract file not found: {openapi_path}")
    return json.loads(openapi_path.read_text(encoding="utf-8"))


def assert_contract_paths_present(paths: list[str]) -> None:
    """Assert every path exists in packages/api-contract/openapi.json and src/index.ts."""
    contract = load_openapi_contract()
    openapi_paths = set(contract.get("paths", {}).keys())

    index_ts_path = REPO_ROOT / "packages" / "api-contract" / "src" / "index.ts"
    index_ts = index_ts_path.read_text(encoding="utf-8")

    missing_openapi = [p for p in paths if p not in openapi_paths]
    missing_ts = [p for p in paths if f'"{p}"' not in index_ts]
    assert not missing_openapi, f"Missing paths in packages/api-contract/openapi.json: {missing_openapi}"
    assert not missing_ts, f"Missing paths in packages/api-contract/src/index.ts: {missing_ts}"
