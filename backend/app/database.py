"""Database configuration for local sessions and the Compose PostgreSQL service."""

from sqlalchemy import URL, make_url

from app.settings import Settings


def database_url(settings: Settings) -> URL:
    """Resolve the configured database, with SQLite as the local default."""
    if settings.database_url is not None:
        return make_url(settings.database_url.get_secret_value())
    if settings.db_host is None:
        return make_url("sqlite:///./game-sessions.db")
    return URL.create(
        "postgresql+psycopg",
        username=settings.app_db_user,
        password=settings.app_db_password.get_secret_value(),
        host=settings.db_host,
        port=settings.db_port,
        database=settings.postgres_db,
    )
