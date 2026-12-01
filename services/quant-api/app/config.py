"""Configuration loader with zero-leak handling for MEOZ_API_KEY and JWT secrets."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SERVICE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA_PATH = PROJECT_ROOT / "sql" / "schema.sql"
DEV_DEFAULT_JWT_SECRET = "pgc-ai-dev-jwt-secret-change-in-production-32bytes"


def _load_meoz_key_from_home_config() -> str | None:
    """Safely inspect ~/.meoz/config.json for an API key without ever logging it."""
    try:
        cfg_path = Path.home() / ".meoz" / "config.json"
        if not cfg_path.is_file():
            return None
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    for key_name in ("MEOZ_API_KEY", "api_key", "apikey", "key"):
        val = raw.get(key_name)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(SERVICE_ROOT / ".env"), str(PROJECT_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    pgc_env: Literal["development", "staging", "production"] = Field(
        default="development", alias="PGC_ENV"
    )
    meoz_api_key: SecretStr | None = Field(default=None, alias="MEOZ_API_KEY")
    meoz_auth_mode: Literal["body_transport", "header"] = Field(
        default="body_transport", alias="MEOZ_AUTH_MODE"
    )
    meoz_intraday_primary: str = Field(
        default="https://sz.meoz.cn:6688/api", alias="MEOZ_INTRADAY_PRIMARY"
    )
    meoz_intraday_fallback: str = Field(
        default="https://sh.meoz.cn:6688/api", alias="MEOZ_INTRADAY_FALLBACK"
    )
    meoz_history_endpoint: str = Field(
        default="https://hist.meoz.cn:6688/api", alias="MEOZ_HISTORY_ENDPOINT"
    )
    meoz_manifest_url: str = Field(
        default="https://meoz.cn/api/docs/manifest", alias="MEOZ_MANIFEST_URL"
    )
    meoz_timeout_seconds: float = Field(default=15.0, alias="MEOZ_TIMEOUT_SECONDS")

    duckdb_path: str = Field(default="./data/pgc_ai_20d.duckdb", alias="DUCKDB_PATH")
    duckdb_read_only: bool = Field(default=False, alias="DUCKDB_READ_ONLY")
    schema_sql_path: str = Field(default=str(DEFAULT_SCHEMA_PATH), alias="SCHEMA_SQL_PATH")
    database_url: str = Field(default="", alias="DATABASE_URL")
    redis_url: str = Field(default="", alias="REDIS_URL")

    jwt_secret_key: SecretStr = Field(
        default=SecretStr(DEV_DEFAULT_JWT_SECRET),
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60 * 24 * 7, alias="JWT_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=14, ge=1, le=90, alias="REFRESH_TOKEN_EXPIRE_DAYS")
    cookie_secure: bool | None = Field(default=None, alias="COOKIE_SECURE")
    cookie_samesite: Literal["lax", "strict", "none"] = Field(default="lax", alias="COOKIE_SAMESITE")
    admin_bootstrap_username: str = Field(default="", alias="ADMIN_BOOTSTRAP_USERNAME")
    admin_bootstrap_password: SecretStr | None = Field(
        default=None, alias="ADMIN_BOOTSTRAP_PASSWORD"
    )

    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", alias="CORS_ORIGINS"
    )
    auto_seed_fallback: bool = Field(default=True, alias="AUTO_SEED_FALLBACK")
    enable_embedded_schedulers: bool = Field(default=True, alias="ENABLE_EMBEDDED_SCHEDULERS")

    # --- Optional OpenAI-Compatible LLM Configuration & Platform Quota ---
    llm_base_url: str = Field(default="https://api.deepseek.com/v1", alias="LLM_BASE_URL")
    llm_api_key: SecretStr | None = Field(default=None, alias="LLM_API_KEY")
    llm_model: str = Field(default="deepseek-chat", alias="LLM_MODEL")
    llm_quota_per_hour_user: int = Field(default=30, ge=1, le=1000, alias="LLM_QUOTA_PER_HOUR_USER")
    llm_quota_per_hour_guest: int = Field(default=5, ge=0, le=200, alias="LLM_QUOTA_PER_HOUR_GUEST")

    def resolved_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return bool(self.cookie_secure)
        return self.pgc_env in ("staging", "production")

    def resolve_llm_api_key(self) -> str | None:
        if self.llm_api_key is not None:
            val = self.llm_api_key.get_secret_value().strip()
            if val and not val.startswith("your_"):
                return val
        env_val = os.environ.get("LLM_API_KEY", "").strip()
        if env_val and not env_val.startswith("your_"):
            return env_val
        return None

    def resolve_meoz_api_key(self) -> str | None:
        """Resolve MEOZ_API_KEY from env first, then ~/.meoz/config.json. Never log result."""
        if self.meoz_api_key is not None:
            val = self.meoz_api_key.get_secret_value().strip()
            if val and not val.startswith("your_local_"):
                return val
        env_val = os.environ.get("MEOZ_API_KEY", "").strip()
        if env_val and not env_val.startswith("your_local_"):
            return env_val
        return _load_meoz_key_from_home_config()

    def has_meoz_api_key(self) -> bool:
        return self.resolve_meoz_api_key() is not None

    def resolved_duckdb_path(self) -> Path:
        p = Path(self.duckdb_path)
        if not p.is_absolute():
            p = (SERVICE_ROOT / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def resolved_manifest_cache_path(self) -> Path:
        data_dir = self.resolved_duckdb_path().parent
        return data_dir / "meoz_manifest_cache.json"

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_security_posture(self) -> None:
        """Fail fast in staging/production when critical secrets are weak or default."""
        if self.pgc_env == "development":
            return
        secret = self.jwt_secret_key.get_secret_value().strip()
        if (
            not secret
            or secret == DEV_DEFAULT_JWT_SECRET
            or secret.startswith("change-me")
            or len(secret) < 32
        ):
            raise RuntimeError(
                "PGC_ENV is staging/production, but JWT_SECRET_KEY is unset, default, or shorter than 32 chars."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
