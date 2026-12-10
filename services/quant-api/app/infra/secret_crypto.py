"""Symmetric authenticated encryption helpers for persisted platform credentials (PGC-B01)."""

from __future__ import annotations

import base64
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import Settings, get_settings

logger = logging.getLogger("pgc_ai.secret_crypto")

ENC_PREFIX = "enc:v1:"
_HKDF_SALT = b"pgc-ai-platform-settings-v1"
_HKDF_INFO = b"fernet-aes128-hmac256"


def _build_fernet(settings: Settings | None = None) -> Fernet:
    cfg = settings or get_settings()
    ikm = cfg.resolve_config_encryption_secret().encode("utf-8")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    key_b64 = base64.urlsafe_b64encode(hkdf.derive(ikm))
    return Fernet(key_b64)


def is_encrypted_secret(value: Any) -> bool:
    return isinstance(value, str) and value.strip().startswith(ENC_PREFIX)


def encrypt_secret(plaintext: str | None, *, settings: Settings | None = None) -> str:
    """Encrypt a non-empty secret into `enc:v1:<fernet-token>` (idempotent for already encrypted tokens)."""
    clean = str(plaintext or "").strip()
    if not clean:
        return ""
    if clean.startswith(ENC_PREFIX):
        # Verify whether the value is already a valid encrypted token under current key
        try:
            _build_fernet(settings).decrypt(clean[len(ENC_PREFIX) :].encode("ascii"))
            return clean
        except Exception:
            pass
    token = _build_fernet(settings).encrypt(clean.encode("utf-8")).decode("ascii")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(stored: Any, *, settings: Settings | None = None) -> str:
    """Decrypt `enc:v1:...` payloads; gracefully pass through legacy plaintext values."""
    clean = str(stored or "").strip()
    if not clean:
        return ""
    if not clean.startswith(ENC_PREFIX):
        # Legacy plaintext value: caller keeps working until next write upgrades it
        return clean
    token_str = clean[len(ENC_PREFIX) :]
    try:
        raw = _build_fernet(settings).decrypt(token_str.encode("ascii"))
        return raw.decode("utf-8").strip()
    except (InvalidToken, ValueError):
        logger.warning("Failed to decrypt persisted credential token; treating as unset")
        return ""
