"""Application settings, loaded from environment variables (and backend/.env)."""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AI Sports Intelligence Platform"
    environment: str = "development"

    # PostgreSQL in production, e.g. postgresql+psycopg://user:pass@host:5432/sportsintel
    database_url: str = f"sqlite:///{(DATA_DIR / 'sportsintel.db').as_posix()}"
    redis_url: str | None = None

    jwt_secret: str = secrets.token_urlsafe(48)  # override in .env; a random value invalidates tokens on restart
    jwt_ttl_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    rate_limit_per_minute: int = 240

    # External providers (never sent to the frontend)
    balldontlie_api_key: str | None = None
    odds_api_key: str | None = None
    api_football_key: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"

    # Ingestion
    http_concurrency: int = 6
    http_timeout: float = 30.0
    raw_cache_dir: Path = DATA_DIR / "raw"
    scheduler_enabled: bool = False
    scheduler_interval_minutes: int = 30
    upcoming_days: int = 7

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    s.raw_cache_dir.mkdir(parents=True, exist_ok=True)
    return s
