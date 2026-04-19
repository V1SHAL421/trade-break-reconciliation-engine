"""
Centralised application settings.

All environment variable access lives here. Every other module imports from
this file — no more scattered os.getenv() calls with magic defaults.

Pydantic BaseSettings validates types at startup and raises immediately if a
required value is missing or malformed, rather than failing at first use.
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # --- Anthropic ---
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    llm_model: str = Field(default="claude-opus-4-6", alias="LLM_MODEL")
    llm_max_tokens: int = Field(default=4096, alias="LLM_MAX_TOKENS")
    max_breaks_for_llm: int = Field(default=50, alias="MAX_BREAKS_FOR_LLM")

    # --- Confidence routing ---
    confidence_auto_resolve: float = Field(default=0.90, alias="CONFIDENCE_AUTO_RESOLVE")
    confidence_human_required: float = Field(default=0.75, alias="CONFIDENCE_HUMAN_REQUIRED")

    # --- API ---
    max_upload_bytes: int = Field(
        default=10 * 1024 * 1024, alias="MAX_UPLOAD_BYTES"
    )  # 10 MB
    allowed_origins: list[str] = Field(default_factory=list, alias="ALLOWED_ORIGINS")

    # --- Application ---
    environment: str = Field(default="development", alias="ENVIRONMENT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # --- Database ---
    database_url: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/reconciliation",
        alias="DATABASE_URL",
    )

    @field_validator("confidence_auto_resolve", "confidence_human_required")
    @classmethod
    def must_be_probability(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"Confidence threshold must be in [0.0, 1.0], got {v}")
        return v

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v  # type: ignore[return-value]

    model_config = {"populate_by_name": True, "env_file": ".env", "extra": "ignore"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the singleton Settings instance. Cached after first call."""
    return Settings()
