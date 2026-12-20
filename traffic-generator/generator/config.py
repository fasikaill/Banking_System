"""Configuration for the synthetic banking traffic generator."""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BranchId = Literal["BR-01", "BR-02", "BR-03", "BR-04", "BR-05", "HO-01"]
Channel = Literal["BRANCH", "ATM", "POS", "API"]


class GeneratorConfig(BaseSettings):
    """Runtime parameters for synthetic traffic generation and reconciliation."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="TG_",
    )

    target_base_url: str = Field(default="http://api:8000")
    branches: tuple[BranchId, ...] = ("BR-01", "BR-02", "BR-03")
    channels: tuple[Channel, ...] = ("BRANCH", "ATM", "POS", "API")
    request_rate_per_sec: float = Field(default=2.0, ge=0.0, le=5000.0)
    concurrency: int = Field(default=1, ge=1, le=64)
    max_requests: int = Field(default=0, ge=0)
    duration_seconds: float = Field(default=0.0, ge=0.0)
    random_seed: int = Field(default=20261205)
    deterministic: bool = Field(default=True)
    bootstrap_accounts_per_branch: int = Field(default=3, ge=2, le=50)
    request_timeout_seconds: float = Field(default=5.0, ge=0.5, le=60.0)
    metrics_port: int = Field(default=9105, ge=1024, le=65535)
    enable_metrics_server: bool = Field(default=False)
    database_url: str | None = Field(default=None)
