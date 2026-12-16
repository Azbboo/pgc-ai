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

    pgc_env: Literal["development", "staging", "production"] = Field(default="development", alias="PGC_ENV")
    meoz_api_key: SecretStr | None = Field(default=None, alias="MEOZ_API_KEY")
    meoz_auth_mode: Literal["body_transport", "header"] = Field(
        default="body_transport", alias="MEOZ_AUTH_MODE"
    )
    meoz_intraday_primary: str = Field(default="https://sz.meoz.cn:6688/api", alias="MEOZ_INTRADAY_PRIMARY")
    meoz_intraday_fallback: str = Field(default="https://sh.meoz.cn:6688/api", alias="MEOZ_INTRADAY_FALLBACK")
    meoz_history_endpoint: str = Field(default="https://hist.meoz.cn:6688/api", alias="MEOZ_HISTORY_ENDPOINT")
    meoz_manifest_url: str = Field(default="https://meoz.cn/api/docs/manifest", alias="MEOZ_MANIFEST_URL")
    meoz_timeout_seconds: float = Field(default=15.0, alias="MEOZ_TIMEOUT_SECONDS")

    duckdb_path: str = Field(default="./data/pgc_ai_20d.duckdb", alias="DUCKDB_PATH")
    duckdb_read_only: bool = Field(default=False, alias="DUCKDB_READ_ONLY")
    duckdb_memory_limit: str = Field(default="512MB", alias="DUCKDB_MEMORY_LIMIT")
    duckdb_threads: int = Field(default=2, ge=1, le=16, alias="DUCKDB_THREADS")
    schema_sql_path: str = Field(default=str(DEFAULT_SCHEMA_PATH), alias="SCHEMA_SQL_PATH")
    database_url: str = Field(default="", alias="DATABASE_URL")
    redis_url: str = Field(default="", alias="REDIS_URL")

    jwt_secret_key: SecretStr = Field(
        default=SecretStr(DEV_DEFAULT_JWT_SECRET),
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60, alias="JWT_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=14, ge=1, le=90, alias="REFRESH_TOKEN_EXPIRE_DAYS")
    login_rate_limit_attempts: int = Field(default=5, ge=1, le=50, alias="LOGIN_RATE_LIMIT_ATTEMPTS")
    login_rate_limit_window_seconds: int = Field(
        default=300, ge=30, le=3600, alias="LOGIN_RATE_LIMIT_WINDOW_SECONDS"
    )
    trust_proxy_headers: bool = Field(default=False, alias="TRUST_PROXY_HEADERS")
    cookie_secure: bool | None = Field(default=None, alias="COOKIE_SECURE")
    cookie_samesite: Literal["lax", "strict", "none"] = Field(default="lax", alias="COOKIE_SAMESITE")
    admin_bootstrap_username: str = Field(default="", alias="ADMIN_BOOTSTRAP_USERNAME")
    admin_bootstrap_password: SecretStr | None = Field(default=None, alias="ADMIN_BOOTSTRAP_PASSWORD")

    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000", alias="CORS_ORIGINS")
    default_registration_mode: Literal["open", "invite_only", "closed"] = Field(
        default="invite_only", alias="PGC_DEFAULT_REGISTRATION_MODE"
    )
    allow_guest_workspace: bool = Field(default=False, alias="PGC_ALLOW_GUEST_WORKSPACE")
    default_us_market_enabled: bool | None = Field(default=None, alias="PGC_DEFAULT_US_MARKET_ENABLED")
    auto_seed_fallback: bool = Field(default=False, alias="AUTO_SEED_FALLBACK")
    enable_embedded_schedulers: bool = Field(default=True, alias="ENABLE_EMBEDDED_SCHEDULERS")

    # --- Optional Encrypted Config Master Key (falls back to HKDF from JWT_SECRET_KEY) ---
    pgc_config_enc_key: SecretStr | None = Field(default=None, alias="PGC_CONFIG_ENC_KEY")

    # --- Optional OpenAI-Compatible LLM Configuration & Platform Quota ---
    # Operator-provisioned, per-member compatible services. Never accept provider secrets via the workspace.
    personal_research_routes: SecretStr | None = Field(default=None, alias="PGC_PERSONAL_RESEARCH_ROUTES")
    llm_base_url: str = Field(default="https://api.deepseek.com/v1", alias="LLM_BASE_URL")
    llm_api_key: SecretStr | None = Field(default=None, alias="LLM_API_KEY")
    llm_model: str = Field(default="deepseek-chat", alias="LLM_MODEL")
    llm_fast_model: str = Field(default="", alias="LLM_FAST_MODEL")
    llm_reasoning_model: str = Field(default="", alias="LLM_REASONING_MODEL")
    llm_pro_model: str = Field(default="", alias="LLM_PRO_MODEL")
    llm_risk_model: str = Field(default="", alias="LLM_RISK_MODEL")
    llm_quota_per_hour_user: int = Field(default=30, ge=1, le=1000, alias="LLM_QUOTA_PER_HOUR_USER")
    llm_quota_per_hour_guest: int = Field(default=5, ge=0, le=200, alias="LLM_QUOTA_PER_HOUR_GUEST")

    # --- Optional External Web Search Adapters (Bocha CN + Tavily Global, zero-key fallback) ---
    bocha_api_key: SecretStr | None = Field(default=None, alias="BOCHA_API_KEY")
    tavily_api_key: SecretStr | None = Field(default=None, alias="TAVILY_API_KEY")

    # --- US Market / Massive Options & Independent US DuckDB/Parquet ---
    massive_api_key: SecretStr | None = Field(default=None, alias="MASSIVE_API_KEY")
    massive_base_url: str = Field(default="https://api.massive.com", alias="MASSIVE_BASE_URL")
    massive_ws_url: str = Field(default="wss://socket.massive.com/options", alias="MASSIVE_WS_URL")
    massive_tier: Literal["auto", "starter", "advanced"] = Field(default="auto", alias="MASSIVE_TIER")
    massive_timeout_seconds: float = Field(default=15.0, alias="MASSIVE_TIMEOUT_SECONDS")
    fmp_api_key: SecretStr | None = Field(default=None, alias="FMP_API_KEY")
    finnhub_api_key: SecretStr | None = Field(default=None, alias="FINNHUB_API_KEY")
    us_duckdb_path: str = Field(default="./data/pgc_us_options.duckdb", alias="US_DUCKDB_PATH")
    us_duckdb_read_only: bool = Field(default=False, alias="US_DUCKDB_READ_ONLY")
    world_closes_file: str = Field(default="", alias="WORLD_CLOSES_FILE")
    us_filings_file: str = Field(default="", alias="US_FILINGS_FILE")
    us_directory_file: str = Field(default="", alias="US_DIRECTORY_FILE")
    us_directory_as_of: str = Field(default="", alias="US_DIRECTORY_AS_OF")
    us_research_eod: str = Field(default="", alias="US_RESEARCH_EOD")
    us_parquet_dir: str = Field(default="./data/us_parquet", alias="US_PARQUET_DIR")

    def allow_market_demo_seed(self) -> bool:
        """Sample quotes and intelligence are opt-in and restricted to offline development."""
        return self.pgc_env == "development" and self.auto_seed_fallback and not self.has_meoz_api_key()

    def resolved_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return bool(self.cookie_secure)
        return self.pgc_env in ("staging", "production")

    def resolve_config_encryption_secret(self) -> str:
        """Resolve server-side master secret for encrypting persisted credentials (never log)."""
        if self.pgc_config_enc_key is not None:
            val = self.pgc_config_enc_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme", "change-me")):
                return val
        env_val = os.environ.get("PGC_CONFIG_ENC_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme", "change-me")):
            return env_val
        jwt_val = self.jwt_secret_key.get_secret_value().strip()
        return jwt_val or DEV_DEFAULT_JWT_SECRET

    def resolve_llm_api_key(self) -> str | None:
        if self.llm_api_key is not None:
            val = self.llm_api_key.get_secret_value().strip()
            if val and not val.startswith("your_"):
                return val
        env_val = os.environ.get("LLM_API_KEY", "").strip()
        if env_val and not env_val.startswith("your_"):
            return env_val
        return None

    def resolve_bocha_api_key(self) -> str | None:
        """Resolve BOCHA_API_KEY from Settings or environment. Never log or echo."""
        if self.bocha_api_key is not None:
            val = self.bocha_api_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme")):
                return val
        env_val = os.environ.get("BOCHA_API_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme")):
            return env_val
        return None

    def resolve_tavily_api_key(self) -> str | None:
        """Resolve TAVILY_API_KEY from Settings or environment. Never log or echo."""
        if self.tavily_api_key is not None:
            val = self.tavily_api_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme")):
                return val
        env_val = os.environ.get("TAVILY_API_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme")):
            return env_val
        return None

    def resolve_fmp_api_key(self) -> str | None:
        """Resolve optional free-tier FMP_API_KEY from Settings or env. Never log or echo."""
        if self.fmp_api_key is not None:
            val = self.fmp_api_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme")):
                return val
        env_val = os.environ.get("FMP_API_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme")):
            return env_val
        return None

    def resolve_finnhub_api_key(self) -> str | None:
        """Resolve optional free-tier FINNHUB_API_KEY from Settings or env. Never log or echo."""
        if self.finnhub_api_key is not None:
            val = self.finnhub_api_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme")):
                return val
        env_val = os.environ.get("FINNHUB_API_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme")):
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

    def resolve_massive_api_key(self) -> str | None:
        """Resolve MASSIVE_API_KEY from Settings or environment. Never log or echo result."""
        if self.massive_api_key is not None:
            val = self.massive_api_key.get_secret_value().strip()
            if val and not val.lower().startswith(("your_", "changeme")):
                return val
        env_val = os.environ.get("MASSIVE_API_KEY", "").strip()
        if env_val and not env_val.lower().startswith(("your_", "changeme")):
            return env_val
        return None

    def has_massive_api_key(self) -> bool:
        return self.resolve_massive_api_key() is not None

    def resolved_duckdb_path(self) -> Path:
        p = Path(self.duckdb_path)
        if not p.is_absolute():
            p = (SERVICE_ROOT / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def resolved_us_duckdb_path(self) -> Path:
        p = Path(self.us_duckdb_path)
        if not p.is_absolute():
            p = (SERVICE_ROOT / p).resolve()
        if not self.us_duckdb_read_only:
            p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def resolved_us_parquet_dir(self) -> Path:
        p = Path(self.us_parquet_dir)
        if not p.is_absolute():
            p = (SERVICE_ROOT / p).resolve()
        if not self.us_duckdb_read_only:
            p.mkdir(parents=True, exist_ok=True)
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
        if self.pgc_config_enc_key is not None:
            enc_val = self.pgc_config_enc_key.get_secret_value().strip()
            if enc_val and (
                enc_val.lower().startswith(("your_", "changeme", "change-me")) or len(enc_val) < 16
            ):
                raise RuntimeError(
                    "PGC_ENV is staging/production, but PGC_CONFIG_ENC_KEY is placeholder or shorter than 16 chars."
                )


@lru_cache
def get_settings() -> Settings:
    return Settings()
