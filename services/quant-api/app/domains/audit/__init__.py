"""Structured audit logging, secret redaction, and user presence tracking."""

from app.domains.audit.logger import (
    extract_client_context,
    parse_device_label,
    write_audit_log,
    write_login_event,
)
from app.domains.audit.presence import (
    clear_user_presence,
    get_online_count,
    get_online_user_ids,
    record_user_activity,
)
from app.domains.audit.redaction import (
    REDACTED_VALUE,
    is_sensitive_key,
    redact_payload,
    redact_sensitive,
    redact_sensitive_fields,
    safe_json_dumps,
)

__all__ = [
    "REDACTED_VALUE",
    "clear_user_presence",
    "extract_client_context",
    "get_online_count",
    "get_online_user_ids",
    "is_sensitive_key",
    "parse_device_label",
    "record_user_activity",
    "redact_payload",
    "redact_sensitive",
    "redact_sensitive_fields",
    "safe_json_dumps",
    "write_audit_log",
    "write_login_event",
]
