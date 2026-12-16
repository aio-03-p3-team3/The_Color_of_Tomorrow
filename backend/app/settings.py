"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the API service."""

    model_config = SettingsConfigDict(env_ignore_empty=True)

    app_name: str = "The Color of Tomorrow"
    app_env: str = "production"
    api_access_key: SecretStr | None = None
    jwt_secret_key: SecretStr | None = None
    jwt_expire_seconds: Annotated[int, Field(gt=0)] = 3600
    database_url: SecretStr | None = None
    db_host: str | None = None
    db_port: int = 5432
    postgres_db: str = "the_color_of_tomorrow"
    app_db_user: str = "app_user"
    app_db_password: SecretStr = SecretStr("")
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    # Reasoning effort for most agent calls (lines, block plans, staging, analysis) and for
    # the Director's scene plan and the screenwriter's draft. Blank sends none (model default).
    openai_reasoning_effort: str = "low"
    openai_planning_effort: str = "medium"
    # AutoHealing (app/recovery.py). Seconds one call may take: lines and reactions, which the
    # player waits for, and the Director's plan and draft, mostly written ahead in the background.
    openai_timeout_seconds: Annotated[float, Field(gt=0)] = 8
    openai_planning_timeout_seconds: Annotated[float, Field(gt=0)] = 30
    # Retries of a call that timed out or failed (network, 429, 5xx) before giving up.
    openai_retries: Annotated[int, Field(ge=0, le=5)] = 2
    # The longest a player waits for one step before the urgent-call interlude takes over.
    scene_wait_seconds: Annotated[float, Field(gt=0)] = 40


@lru_cache
def get_settings() -> Settings:
    """Load runtime settings once per process."""
    return Settings()
