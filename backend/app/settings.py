"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the API service."""

    model_config = SettingsConfigDict(env_ignore_empty=True)

    app_name: str = "The Color of Tomorrow"
    api_access_key: SecretStr | None = None
    jwt_secret_key: SecretStr | None = None
    jwt_expire_seconds: Annotated[int, Field(gt=0)] = 3600


@lru_cache
def get_settings() -> Settings:
    """Load runtime settings once per process."""
    return Settings()
