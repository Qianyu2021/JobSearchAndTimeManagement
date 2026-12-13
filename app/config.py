from functools import lru_cache
from typing import Literal

from pydantic import PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "sqlite:///./jobpilot.db"
    llm_provider: Literal["openai", "anthropic", "ollama", "openai-compatible"] = (
        "openai"
    )
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: PositiveFloat = 30
    serpapi_key: SecretStr | None = None
    max_evaluations_per_run: PositiveInt = 50
    session_secret: SecretStr | None = None
    session_cookie_secure: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
