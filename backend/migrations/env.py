"""Run versioned PostgreSQL migrations using the application connection settings."""

from alembic import context
from sqlalchemy import create_engine

from app.db.connection import database_url
from app.settings import get_settings

url = database_url(get_settings())
if url is None:
    raise RuntimeError("Configure DATABASE_URL or DB_HOST before running Alembic.")

options = {"version_table_schema": "integration", "include_schemas": True}
if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
