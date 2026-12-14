"""Run Alembic against the same database configured for the API."""

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.database import database_url
from app.sessions import metadata
from app.settings import get_settings

url = database_url(get_settings())
version_schema = "game" if url.get_backend_name() == "postgresql" else None
if context.is_offline_mode():
    context.configure(
        url=url, target_metadata=metadata, version_table_schema=version_schema, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=metadata, version_table_schema=version_schema
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
