"""Run Alembic against the same database configured for the API."""

from alembic import context
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema

from app.database import database_url, game_engine
from app.schema import metadata
from app.settings import get_settings

LEGACY_REVISION = "20261214_game_sessions"


def run_online(connection: Connection) -> None:
    """Prepare the database and apply migrations in a transaction."""
    postgres = connection.dialect.name == "postgresql"
    with connection.begin():
        inspector = inspect(connection)
        if postgres and not inspector.has_schema("game"):
            connection.execute(CreateSchema("game", if_not_exists=True))
        if (
            not postgres
            and not inspector.has_table("alembic_version")
            and inspector.has_table("visual_novel_sessions")
        ):
            MigrationContext.configure(connection).stamp(context.script, LEGACY_REVISION)
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table_schema="game" if postgres else None,
        )
        context.run_migrations()


if "connection" in context.config.attributes:
    run_online(context.config.attributes["connection"])
else:
    url = database_url(get_settings())
    if context.is_offline_mode():
        context.configure(
            url=url,
            target_metadata=metadata,
            version_table_schema="game" if url.get_backend_name() == "postgresql" else None,
            literal_binds=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = game_engine(url, poolclass=NullPool)
        try:
            with engine.connect() as connection:
                run_online(connection)
        finally:
            engine.dispose()
