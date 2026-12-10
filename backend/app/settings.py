"""Application configuration loaded from environment variables."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Runtime settings for the API service."""

    app_name: str = "The Color of Tomorrow"
