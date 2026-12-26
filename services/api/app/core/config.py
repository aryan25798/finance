from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[4] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_ROOT_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "personal-finance-api"
    log_level: str = "INFO"

    default_currency: str = Field(default="INR", min_length=3, max_length=3)
    default_fy_start_month: int = Field(default=4, ge=1, le=12)

    cors_allowed_origins: str = "http://localhost:8081,http://localhost:3000,http://localhost:5173"

    # Supabase Auth & PostgreSQL
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_jwt_audience: str = "authenticated"
    database_url: str = ""
    database_direct_url: str = ""

    # Upstash Redis (REST + native TLS URL)
    upstash_redis_rest_url: str = ""
    upstash_redis_rest_token: str = ""
    redis_url: str = ""

    # Security secrets
    cursor_hmac_secret: str = Field(
        default="dev-only-replace-me-with-32-byte-secret",
        min_length=16,
    )
    admin_bootstrap_token: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def supabase_jwks_url(self) -> str:
        base = self.supabase_url.rstrip("/")
        return f"{base}/auth/v1/.well-known/jwks.json" if base else ""


def get_settings() -> Settings:
    return Settings()
