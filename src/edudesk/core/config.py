"""Typed application settings.

All configuration comes from environment variables (12-factor). Nothing else in the
codebase reads `os.environ` directly, so every knob is discoverable in one place.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class EmbeddingProvider(StrEnum):
    FAKE = "fake"  # deterministic, offline: for tests and CI without API keys
    OPENAI = "openai"
    GEMINI = "gemini"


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

    redis_url: str = "redis://localhost:6379/0"

    # Embeddings. The vector size is fixed by the schema (knowledge.models.EMBEDDING_DIM).
    embedding_provider: EmbeddingProvider = EmbeddingProvider.FAKE
    embedding_model: str = "text-embedding-3-small"
    embedding_batch_size: int = 64

    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    # Chunking
    chunk_max_tokens: int = 350
    chunk_overlap_tokens: int = 50

    # Hybrid retrieval
    search_candidate_k: int = Field(default=20, description="Candidates per retriever")
    search_top_k: int = 5
    rrf_k: int = Field(default=60, description="Reciprocal Rank Fusion constant")


@lru_cache
def get_settings() -> Settings:
    return Settings()
