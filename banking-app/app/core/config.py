"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the synthetic banking API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="banking-observability-api", alias="APP_NAME")
    app_env: str = Field(default="lab", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_file_path: str | None = Field(default=None, alias="LOG_FILE_PATH")
    default_currency: str = Field(default="ETB", alias="DEFAULT_CURRENCY")

    database_url: str = Field(
        default="postgresql+psycopg://banking_app:change_me@postgres:5432/banking_lab",
        alias="DATABASE_URL",
    )
    db_pool_size: int = Field(default=5, ge=1, le=50, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, ge=0, le=50, alias="DB_MAX_OVERFLOW")
    db_connect_max_retries: int = Field(default=15, ge=1, le=60, alias="DB_CONNECT_MAX_RETRIES")
    db_connect_retry_delay_seconds: float = Field(
        default=2.0, ge=0.1, le=30.0, alias="DB_CONNECT_RETRY_DELAY_SECONDS"
    )

    seed_account_count: int = Field(default=500, ge=1, alias="SEED_ACCOUNT_COUNT")
    seed_random_seed: int = Field(default=20261205, alias="SEED_RANDOM_SEED")
    lab_fault_control_enabled: bool = Field(default=False, alias="LAB_FAULT_CONTROL_ENABLED")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
