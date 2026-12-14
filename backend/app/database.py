"""Database configuration for local sessions and the Compose PostgreSQL service."""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, event, make_url
from sqlalchemy.engine import Engine
from sqlalchemy.pool import ConnectionPoolEntry, Pool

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


def game_engine(url: URL, *, poolclass: type[Pool] | None = None) -> Engine:
    """Configure a game database engine and enforce SQLite foreign keys."""
    sqlite = url.get_backend_name() == "sqlite"
    engine = create_engine(
        url,
        pool_pre_ping=True,
        poolclass=poolclass,
        connect_args={"autocommit": False} if sqlite else {},
    )
    if sqlite:
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def _enable_sqlite_foreign_keys(
    connection: sqlite3.Connection, _record: ConnectionPoolEntry
) -> None:
    previous = connection.autocommit
    connection.autocommit = True
    try:
        connection.execute("PRAGMA foreign_keys=ON")
    finally:
        connection.autocommit = previous


def upgrade_sqlite(engine: Engine) -> None:
    """Migrate a local database at startup, including pre-Alembic demo databases."""
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
