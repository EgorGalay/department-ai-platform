from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Department AI Platform"
    app_version: str = "0.1.0"
    environment: str = "development"
    offline_mode: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:3000"]
    database_url: str = (
        "postgresql+psycopg://department_ai:development-only@localhost:5432/department_ai"
    )
    jwt_secret_key: SecretStr = SecretStr("development-only-change-me-not-for-production")
    access_token_expire_minutes: int = Field(default=30, gt=0)
    ollama_base_url: str = "http://127.0.0.1:11435"
    ollama_model: str = "qwen3:8b"
    ollama_timeout_seconds: int = Field(default=180, gt=0)
    ollama_keep_alive: str = "30m"
    ollama_think: bool = False
    ollama_num_predict: int = Field(default=2048, gt=0)
    ollama_num_ctx: int = Field(default=8192, gt=0)
    embedding_model: str = "bge-m3:latest"
    embedding_dimensions: int = Field(default=1024, gt=0)
    qdrant_url: str = "http://127.0.0.1:6333"
    rag_min_score: float = Field(default=0.45, ge=0, le=1)

    @model_validator(mode="after")
    def validate_production_secret(self) -> Self:
        secret = self.jwt_secret_key.get_secret_value()
        if self.offline_mode and (
            self.environment.lower() != "development" or not self.database_url.startswith("sqlite:///")
        ):
            raise ValueError("Offline mode requires a local development SQLite database")
        if self.environment.lower() == "production" and (
            len(secret) < 32 or secret.startswith(("replace-", "development-only"))
        ):
            raise ValueError("Set JWT_SECRET_KEY to at least 32 random characters in production")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
