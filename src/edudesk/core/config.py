"""Typed application settings.

All configuration comes from environment variables (12-factor). Nothing else in the
codebase reads `os.environ` directly, so every knob is discoverable in one place.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class EmbeddingProvider(StrEnum):
    FAKE = "fake"  # deterministic, offline: for tests and CI without API keys
    OPENAI = "openai"
    GEMINI = "gemini"


class LLMProvider(StrEnum):
    FAKE = "fake"  # deterministic, rule-based: tests, CI and offline demos
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GEMINI = "gemini"


class EmailBackend(StrEnum):
    CONSOLE = "console"  # log the email instead of sending it
    SMTP = "smtp"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    env: Environment = Environment.LOCAL
    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "postgresql+psycopg://edudesk:edudesk@localhost:5432/edudesk"
    db_pool_size: int = 10
    db_max_overflow: int = 5

    # HTTP edge
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    frontend_dist: Path = Path("frontend/dist")

    # Embeddings. The vector size is fixed by the schema (knowledge.models.EMBEDDING_DIM).
    embedding_provider: EmbeddingProvider = EmbeddingProvider.FAKE
    embedding_model: str = "text-embedding-3-small"
    embedding_batch_size: int = 64

    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    # LLMs: a cheap model classifies, a strong model answers. On a provider error the
    # next provider in llm_fallback_providers is tried.
    llm_provider: LLMProvider = LLMProvider.FAKE
    llm_fallback_providers: Annotated[list[LLMProvider], NoDecode] = Field(default_factory=list)
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    anthropic_router_model: str = "claude-haiku-5-5"
    anthropic_answer_model: str = "claude-opus-5-5"
    openai_router_model: str = "gpt-4.1-mini"
    openai_answer_model: str = "gpt-4.1"
    gemini_router_model: str = "gemini-2.5-flash"
    gemini_answer_model: str = "gemini-2.5-pro"
    llm_rerank: bool = Field(default=False, description="Rerank KB hits with the router model")

    # Chunking
    chunk_max_tokens: int = 350
    chunk_overlap_tokens: int = 50

    # Hybrid retrieval
    search_candidate_k: int = Field(default=20, description="Candidates per retriever")
    search_top_k: int = 5
    rrf_k: int = Field(default=60, description="Reciprocal Rank Fusion constant")

    # Agent guardrails
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    max_agent_steps: int = 12
    max_ticket_cost_usd: float = 0.50
    max_refund_amount: float = Field(
        default=50_000,
        description="Refunds above this (in INR) are rejected outright, approval or not",
    )

    # Background worker (Postgres-backed job queue)
    worker_poll_seconds: float = 1.0
    worker_concurrency: int = 4
    job_max_attempts: int = 5
    job_lease_seconds: int = 300

    # Notifications
    email_backend: EmailBackend = EmailBackend.CONSOLE
    email_from: str = "support@edudesk.local"
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    slack_webhook_url: SecretStr | None = None
    app_base_url: str = "http://localhost:5173"

    # Observability (Langfuse). Tracing is off unless both keys are set.
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None

    @field_validator("cors_origins", "llm_fallback_providers", mode="before")
    @classmethod
    def _comma_separated(cls, value: object) -> object:
        """Lists come from the environment as `a,b,c`."""
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
