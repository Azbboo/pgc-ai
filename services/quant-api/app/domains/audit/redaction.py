"""Recursive secret redaction for structured audit logs and telemetry."""

from __future__ import annotations

import json
import re
from typing import Any

REDACTED_VALUE = "***REDACTED***"

SAFE_KEY_EXCEPTIONS: frozenset[str] = frozenset(
    {
        "token_version",
        "token_type",
        "has_api_key",
        "llm_configured",
        "meoz_configured",
        "massive_configured",
        "code_type",
        "code_prefix",
        "code_display",
        "max_tokens",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "must_change_password",
        "password_changed",
    }
)

SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password_hash",
    "password",
    "passwd",
    "pwd",
    "secret",
    "api_key",
    "api-key",
    "x-api-key",
    "x-goog-api-key",
    "apikey",
    "refresh_token",
    "access_token",
    "token",
    "cookie",
    "authorization",
    "private_key",
    "credential",
)

_SENSITIVE_TOKEN_ALT = "|".join(re.escape(tok) for tok in SENSITIVE_KEY_TOKENS)
_SAFE_KEY_ALT = "|".join(
    re.escape(tok) for tok in sorted(SAFE_KEY_EXCEPTIONS, key=len, reverse=True)
)
_ESC1_DQ = r'(?<!\\)\\"(?:[^"\\\r\n]|\\(?:\\{3}|\\{2}"|\\{0,2}[^"\\\r\n]))*?\\"'
_ESC1_SQ = r"(?<!\\)\\'(?:[^'\\\r\n]|\\(?:\\{3}|\\{2}'|\\{0,2}[^'\\\r\n]))*?\\'"
_ESC3_DQ = r'(?<!\\)\\{3}"(?:[^"\\\r\n]|\\(?:\\{7}|\\{6}"|\\{0,6}[^"\\\r\n]))*?\\{3}"'
_ESC3_SQ = r"(?<!\\)\\{3}'(?:[^'\\\r\n]|\\(?:\\{7}|\\{6}'|\\{0,6}[^'\\\r\n]))*?\\{3}'"
_ESCN_DQ = r'(?<!\\)\\{2,7}"(?:[^"\r\n\\]|\\.)*?\\{2,7}"'
_ESCN_SQ = r"(?<!\\)\\{2,7}'(?:[^'\r\n\\]|\\.)*?\\{2,7}'"
_AUTH_SCHEME_KV_RE = re.compile(
    rf"""(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]++\s*+[:=]\s*+(?:Bearer|Basic|Token)[ \t]+)(?!(?:{_SAFE_KEY_ALT})(?![A-Za-z0-9_.-]))(?=[A-Za-z0-9_.-]*(?:{_SENSITIVE_TOKEN_ALT}))([A-Za-z0-9_.-]++)(\s*+[:=]\s*+)(?:Bearer|Basic|Token)[ \t]+([^\s&;,\]}})'"`<>]+)""",
    re.IGNORECASE,
)
_KV_INLINE_RE = re.compile(
    rf"""(?<![A-Za-z0-9_.-])(?=[A-Za-z0-9_.-]++(?:\\{{0,7}}["'])?\s*+[:=])(?!(?:{_SAFE_KEY_ALT})(?![A-Za-z0-9_.-]))(?=[A-Za-z0-9_.-]*(?:{_SENSITIVE_TOKEN_ALT}))([A-Za-z0-9_.-]++)((?:\\{{0,7}}["'])?\s*+[:=]\s*+)({_ESC1_DQ}|{_ESC1_SQ}|{_ESC3_DQ}|{_ESC3_SQ}|{_ESCN_DQ}|{_ESCN_SQ}|"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|\\{{0,7}}["'][^\s&;,\]}})'"`<>]+|[^\s&;,\]}})'"`<>]+)""",
    re.IGNORECASE,
)
_BEARER_INLINE_RE = re.compile(
    r"(\btoken_type\s*[:=]\s*bearer\b)|\b(Bearer\s+)[A-Za-z0-9._\-~+/]+=*",
    re.IGNORECASE,
)
_URL_USERINFO_RE = re.compile(
    r"(?<![A-Za-z0-9+.-])([a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s@]*:)([^@/\s?#\"'<>]+)(@)"
)
_JWT_INLINE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
)
_GEMINI_INLINE_RE = re.compile(r"AIza[0-9A-Za-z_-]{25,}")
_SK_INLINE_RE = re.compile(r"\bsk-[A-Za-z0-9._\-]{8,}")


def is_sensitive_key(key: str) -> bool:
    clean = key.strip().lower()
    if not clean or clean in SAFE_KEY_EXCEPTIONS:
        return False
    return any(tok in clean for tok in SENSITIVE_KEY_TOKENS)


def _safe_str(obj: Any) -> str:
    try:
        return str(obj)
    except Exception:
        return f"<unprintable:{type(obj).__name__}>"


def _mask_inline_kv(match: re.Match[str]) -> str:
    key = match.group(1)
    if not is_sensitive_key(key):
        return match.group(0)
    sep = match.group(2)
    return f"{key}{sep}{REDACTED_VALUE}"


def _mask_bearer(match: re.Match[str]) -> str:
    if match.group(1) is not None:
        return match.group(0)
    return f"{match.group(2)}{REDACTED_VALUE}"


def _scrub_string(val: str, *, max_str_len: int) -> str:
    if len(val) > max(max_str_len * 32, 131_072):
        return f"<truncated:{len(val)}>"
    scrubbed = _GEMINI_INLINE_RE.sub(REDACTED_VALUE, val)
    if ":" in scrubbed or "=" in scrubbed:
        low = scrubbed.lower()
        if "bearer" in low or "basic" in low or "token" in low:
            scrubbed = _AUTH_SCHEME_KV_RE.sub(_mask_inline_kv, scrubbed)
        scrubbed = _KV_INLINE_RE.sub(_mask_inline_kv, scrubbed)
    if "bearer" in scrubbed.lower():
        scrubbed = _BEARER_INLINE_RE.sub(_mask_bearer, scrubbed)
    if "://" in scrubbed:
        scrubbed = _URL_USERINFO_RE.sub(rf"\1{REDACTED_VALUE}\3", scrubbed)
    if "eyJ" in scrubbed:
        scrubbed = _JWT_INLINE_RE.sub(REDACTED_VALUE, scrubbed)
    if "sk-" in scrubbed:
        scrubbed = _SK_INLINE_RE.sub(REDACTED_VALUE, scrubbed)
    if len(scrubbed) > max_str_len:
        return f"<truncated:{len(scrubbed)}>"
    return scrubbed


def redact_sensitive(
    obj: Any,
    *,
    max_depth: int = 12,
    max_str_len: int = 2000,
    omit_keys: frozenset[str] = frozenset(),
    _depth: int = 0,
) -> Any:
    """Recursively mask sensitive fields in nested dicts/lists with `***REDACTED***`."""
    if _depth >= max_depth:
        return "<max_depth>"
    if obj is None:
        return None
    if isinstance(obj, bool | int | float):
        return obj
    if isinstance(obj, str):
        return _scrub_string(obj, max_str_len=max_str_len)
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = _safe_str(k)
            if key_str.strip().lower() in omit_keys:
                continue
            if is_sensitive_key(key_str):
                out[key_str] = REDACTED_VALUE if v is not None else None
            else:
                out[key_str] = redact_sensitive(
                    v,
                    max_depth=max_depth,
                    max_str_len=max_str_len,
                    omit_keys=omit_keys,
                    _depth=_depth + 1,
                )
        return out
    if isinstance(obj, list | tuple | set):
        return [
            redact_sensitive(
                item,
                max_depth=max_depth,
                max_str_len=max_str_len,
                omit_keys=omit_keys,
                _depth=_depth + 1,
            )
            for item in obj
        ]
    return _scrub_string(_safe_str(obj), max_str_len=max_str_len)


redact_payload = redact_sensitive
redact_sensitive_fields = redact_sensitive


def safe_json_dumps(obj: Any, *, omit_keys: frozenset[str] = frozenset()) -> str | None:
    if obj is None:
        return None
    return json.dumps(redact_sensitive(obj, omit_keys=omit_keys), ensure_ascii=False, default=str)
