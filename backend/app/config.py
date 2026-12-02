"""
ATLAS Enterprise AI — Application Configuration
Validates and exposes all environment variables at startup.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------ #
    # Application
    # ------------------------------------------------------------------ #
    app_name: str = "ATLAS Enterprise AI"
    app_version: str = "0.1.0"
    debug: bool = False
    log_level: Literal["debug", "info", "warning", "error", "critical"] = "info"
    secret_key: str = Field(..., min_length=32)
    frontend_url: str = "http://localhost:3000"
    port: int = 8000
    rate_limit_requests: int = Field(60, ge=1)
    rate_limit_window_seconds: int = Field(60, ge=1)

    @property
    def allowed_origins(self) -> list[str]:
        """Parse comma-separated FRONTEND_URL values into a normalized origin allowlist."""
        return [
            origin.strip().rstrip("/")
            for origin in self.frontend_url.split(",")
            if origin.strip()
        ]

    # ------------------------------------------------------------------ #
    # Supabase
    # ------------------------------------------------------------------ #
    supabase_url: str = Field(...)
    supabase_anon_key: str = Field(...)
    supabase_service_role_key: str = Field(...)
    supabase_db_url: str = Field(...)

    # ------------------------------------------------------------------ #
    # Gemini
    # ------------------------------------------------------------------ #
    gemini_api_key: str = Field(...)
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "models/gemini-embedding-001"
    embedding_dimension: int = Field(768, gt=0)

    # ------------------------------------------------------------------ #
    # RAG / Retrieval
    # ------------------------------------------------------------------ #
    rag_top_k: int = Field(5, ge=1, le=20)
    rag_similarity_threshold: float = Field(0.58, ge=0.0, le=1.0)
    chunk_size: int = Field(1000, ge=100)
    chunk_overlap: int = Field(200, ge=0)
    memory_window: int = Field(10, ge=1, le=50)

    # ------------------------------------------------------------------ #
    # Observability — GlassFlow RIUS (optional)
    # ------------------------------------------------------------------ #
    rius_disabled: bool = True
    rius_api_key: str = ""
    rius_service_name: str = "atlas-ai-enterprise"

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #
    @field_validator("chunk_overlap")
    @classmethod
    def overlap_less_than_size(cls, v: int, info) -> int:  # noqa: ANN001
        # We cannot access chunk_size here via model_validator order;
        # validated again in model_validator below.
        return v

    @model_validator(mode="after")
    def validate_chunk_overlap(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be less than CHUNK_SIZE")
        return self

    @model_validator(mode="after")
    def rius_key_required_if_enabled(self) -> "Settings":
        if not self.rius_disabled and not self.rius_api_key:
            raise ValueError(
                "RIUS_API_KEY is required when RIUS_DISABLED=false"
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()  # type: ignore[call-arg]
