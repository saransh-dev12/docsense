"""Runtime configuration, read from environment variables (and an optional .env file)."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The vector dimension is part of the schema (migration 0001) and is requested from the embedding
# model on every call. It is deliberately not configurable: changing it requires a migration and a
# full re-embedding of every chunk.
EMBEDDING_DIM = 768


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://docsense:docsense@localhost:5432/docsense"
    # Serverless deployments (Vercel) should open a fresh connection per request instead of
    # keeping a pool alive between invocations.
    db_nullpool: bool = False
    db_pool_size: int = Field(default=5, ge=1, le=50)

    llm_provider: Literal["fake", "openrouter"] = "fake"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Gemini models served through OpenRouter. The embedding model must produce EMBEDDING_DIM
    # dimensions (requested explicitly); see docs/DESIGN.md before changing it.
    openrouter_chat_model: str = "google/gemini-3.1-flash-lite"
    openrouter_embedding_model: str = "google/gemini-embedding-001"
    openrouter_app_title: str = "docsense"
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    # Every provider call (generation, tool turn, embedding batch) counts against this cap.
    llm_daily_call_cap: int = Field(default=500, ge=0)

    admin_token: SecretStr | None = None
    max_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)
    max_pdf_pages: int = Field(default=30, ge=1, le=200)
    rate_limit_per_minute: int = Field(default=30, ge=1)
    # Only set to true behind a proxy that overwrites X-Forwarded-For (Vercel does).
    trust_proxy_headers: bool = False
    # Questions one visitor may ask per UTC day, counted in Postgres so it holds across instances.
    public_daily_questions_per_client: int = Field(default=40, ge=0)

    retrieval_candidates: int = Field(default=20, ge=1, le=100)
    retrieval_min_similarity: float = Field(default=0.5, ge=-1.0, le=1.0)
    invoice_auto_approve_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    invoice_amount_tolerance: Decimal = Decimal("0.01")
    agent_max_steps: int = Field(default=4, ge=1, le=8)

    cors_origins: str = "http://localhost:5173"

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        # Hosting providers hand out plain postgres:// URLs; SQLAlchemy needs the driver named.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @property
    def admin_enabled(self) -> bool:
        return self.admin_token is not None and bool(self.admin_token.get_secret_value())

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
