"""Application settings, read from environment variables (and an untracked .env for local development)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+psycopg://predictai:predictai_local_pw@localhost:5432/predictai"
    database_pool_size: int = 10
    database_max_overflow: int = 10
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"

    jwt_secret: str = Field(min_length=32)
    jwt_issuer: str = "predictai-api"
    jwt_audience: str = "predictai-web"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    cors_origins: str = "http://localhost:5175"

    rate_limit_enabled: bool = True
    cache_enabled: bool = True
    cache_ttl_seconds: int = 30
    log_level: str = "INFO"

    model_dir: Path = REPO_ROOT / "machine_learning" / "artifacts"
    report_dir: Path = REPO_ROOT / "storage" / "reports"
    report_ttl_hours: int = 24
    smtp_url: str = ""
    mail_from: str = "PredictAI <alerts@predictai.example>"

    # Labor cost used when technicians record hours (synthetic, documented assumption).
    labor_rate_per_hour: float = 45.0

    @field_validator("model_dir", "report_dir", mode="after")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
